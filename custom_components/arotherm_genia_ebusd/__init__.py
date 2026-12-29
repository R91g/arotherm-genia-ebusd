"""The aroTHERM & GeniaAir (eBUS) integration."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
from collections.abc import Callable, Mapping
from time import monotonic as _monotonic_time
from typing import Any

try:
    import probatio as vol  # type: ignore[import-not-found]  # Home Assistant >= 2026.12
except ImportError:
    import voluptuous as vol
from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .calendar import ALL_CALENDAR_SUFFIXES, DEFAULT_ENABLED_CALENDAR_SUFFIXES
from .const import (
    CIRCUIT_BASS3,
    CIRCUIT_GLOBAL,
    CONF_EBUSD_TCP_HOST,
    CONF_EBUSD_TCP_PORT,
    CONF_ENABLE_EBUSD_TCP,
    CONF_ENABLE_SCHEDULE_CALENDARS,
    CONF_ENABLE_SEND_HEX,
    DAY_SHORT_KEYS,
    DEFAULT_EBUSD_TCP_HOST,
    DEFAULT_EBUSD_TCP_PORT,
    DEFAULT_ENABLE_EBUSD_TCP,
    DEFAULT_ENABLE_SCHEDULE_CALENDARS,
    DEFAULT_ENABLE_SEND_HEX,
    DEFAULT_HOLIDAY_TEMP,
    DEFAULT_MAX_TIMER_SLOTS,
    DEPRECATED_UNIQUE_ID_SUFFIXES,
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_DHW_TANK,
    DEVICE_MIXER_MODULE,
    DEVICE_OUTDOOR_UNIT,
    DEVICE_WIRELESS_THERMOSTAT,
    DOMAIN,
    MAX_SLOTS_BY_TIMER_PREFIX,
    OUTDOOR_MODEL_SPECS,
    PLATFORMS,
    SERVICE_CANCEL_HOLIDAY_MODE,
    SERVICE_CANCEL_QUICK_VETO,
    SERVICE_CANCEL_VENTILATION_BOOST,
    SERVICE_DUMP_MQTT_VALUES,
    SERVICE_FORCE_DHW_BOOST,
    SERVICE_QUICK_VETO,
    SERVICE_READ_PARAMETER,
    SERVICE_READ_TIME_PROGRAM,
    SERVICE_RECORD_TOPIC_CHANGES,
    SERVICE_SEND_HEX_COMMAND,
    SERVICE_SET_HOLIDAY_MODE,
    SERVICE_SET_LEGIONELLA_PROTECTION,
    SERVICE_SET_WEEKLY_TIMER,
    SERVICE_START_VENTILATION_BOOST,
    SERVICE_WRITE_PARAMETER,
    SERVICE_WRITE_TIME_PROGRAM,
    SET_CONFIRMATION_DELAY_SECONDS,
    TIMER_CIRCUIT_PREFIXES,
    WEEKDAYS_LIST,
)
from .controller_profiles import (
    VRC700_DAY_TEMP_UNIQUE_ID_SUFFIXES,
    VRC700_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES,
    VRC720_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES,
    WEEKLY_SCHEDULE_CALENDAR_UNIQUE_ID_SUFFIXES,
    WEEKLY_SCHEDULE_SENSOR_UNIQUE_ID_SUFFIXES,
    ControllerProfile,
    get_controller_profile_from_data,
    get_coordinator_profile,
)
from .coordinator import (
    SaunierGeniaCoordinator,
    validate_ebus_identifier,
    validate_ebus_write_payload,
)
from .ebusd_tcp import LOOPBACK_HOSTS, async_open_ebusd_tcp_connection
from .entity import build_device_info
from .time_programs import (
    READ_TIME_PROGRAM_SCHEMA,
    WRITE_TIME_PROGRAM_SCHEMA,
    async_ensure_program_enabled_for_write,
    async_handle_read_time_program,
    async_handle_write_time_program,
    get_schedule_backend,
    resolve_time_program_spec,
)

_LOGGER = logging.getLogger(__name__)

TIME_PATTERN = re.compile(r"^(([01]?\d|2[0-3]):([0-5]\d)|24:00)$")

DAY_NAME_MAPPING: dict[str, str] = {
    # English canonical
    "monday": "Monday",
    "tuesday": "Tuesday",
    "wednesday": "Wednesday",
    "thursday": "Thursday",
    "friday": "Friday",
    "saturday": "Saturday",
    "sunday": "Sunday",
    "weekdays": "Weekdays",
    "weekend": "Weekend",
    "all": "All",
    # Spanish localized
    "lunes": "Monday",
    "martes": "Tuesday",
    "miercoles": "Wednesday",
    "miércoles": "Wednesday",
    "jueves": "Thursday",
    "viernes": "Friday",
    "sabado": "Saturday",
    "sábado": "Saturday",
    "domingo": "Sunday",
    "laborables": "Weekdays",
    "lunes a viernes": "Weekdays",
    "entre semana": "Weekdays",
    "semana": "Weekdays",
    "fin de semana": "Weekend",
    "finde": "Weekend",
    "todos": "All",
    "toda la semana": "All",
    "lunes a domingo": "All",
    # German localized
    "montag": "Monday",
    "dienstag": "Tuesday",
    "mittwoch": "Wednesday",
    "donnerstag": "Thursday",
    "freitag": "Friday",
    "samstag": "Saturday",
    "sonnabend": "Saturday",
    "sonntag": "Sunday",
    "werktags": "Weekdays",
    "wochentage": "Weekdays",
    "montag bis freitag": "Weekdays",
    "wochenende": "Weekend",
    "alle": "All",
    "alle tage": "All",
    "ganze woche": "All",
    "jeden tag": "All",
}


def normalize_day_name(day_str: str) -> str:
    """Normalize day string (English, Spanish, or German) to canonical day name."""
    cleaned = day_str.strip().lower()
    canonical = DAY_NAME_MAPPING.get(cleaned)
    if canonical:
        return canonical
    for w in [*WEEKDAYS_LIST, "Weekdays", "Weekend", "All"]:
        if w.lower() == cleaned:
            return w
    raise HomeAssistantError(
        f"Invalid day '{day_str}'. Valid days are Monday to Sunday (or Lunes a Domingo / Montag bis Sonntag), "
        "'Weekdays' ('Laborables'), 'Weekend' ('Fin de semana'), or 'All' ('Todos')."
    )


def _finite_float_validator(value: Any) -> float:
    """Coerce value to float and reject NaN/Inf in service schemas."""
    val = float(value)
    if not math.isfinite(val):
        raise vol.Invalid("Value must be a finite number.")
    return val


def _validate_write_parameter_value(value: Any) -> str | int | float | bool:
    """Validate write_parameter value, rejecting NaN/Inf floats."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise vol.Invalid("Value must be a finite number.")
        return value
    if isinstance(value, (int, str)):
        return value
    raise vol.Invalid("Expected string, int, float, or bool.")


SET_WEEKLY_TIMER_SCHEMA = vol.Schema(
    {
        vol.Required("circuit_type"): vol.In(
            [
                "heating",
                "heating_z2",
                "heating_z3",
                "dhw",
                "cooling",
                "cooling_z2",
                "cooling_z3",
                "circulation",
                "silent",
            ]
        ),
        vol.Required("day"): cv.string,
        vol.Optional("action", default="set"): vol.In(["set", "delete", "clear"]),
        vol.Optional("slot", default=1): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=12)
        ),
        vol.Optional("start_time"): cv.string,
        vol.Optional("end_time"): cv.string,
        vol.Optional("temp"): vol.All(
            _finite_float_validator, vol.Range(min=5.0, max=80.0)
        ),
        vol.Optional("reset_remaining", default=False): cv.boolean,
        vol.Optional("entry_id"): cv.string,
    }
)

FORCE_DHW_BOOST_SCHEMA = vol.Schema(
    {
        vol.Optional("boost_temp"): vol.All(
            _finite_float_validator, vol.Range(min=40.0, max=70.0)
        ),
        vol.Optional("entry_id"): cv.string,
    }
)

SET_HOLIDAY_MODE_SCHEMA = vol.Schema(
    {
        vol.Optional("temperature", default=DEFAULT_HOLIDAY_TEMP): vol.All(
            _finite_float_validator, vol.Range(min=5.0, max=30.0)
        ),
        vol.Optional("start_date"): cv.string,
        vol.Optional("start_time"): cv.string,
        vol.Optional("end_date"): cv.string,
        vol.Optional("end_time"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

CANCEL_HOLIDAY_MODE_SCHEMA = vol.Schema({vol.Optional("entry_id"): cv.string})

SET_LEGIONELLA_PROTECTION_SCHEMA = vol.Schema(
    {
        vol.Required("day"): cv.string,
        vol.Optional("time"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)

QUICK_VETO_SCHEMA = vol.Schema(
    {
        vol.Optional("temperature"): vol.All(
            _finite_float_validator, vol.Range(min=10.0, max=30.0)
        ),
        vol.Optional("duration"): vol.All(
            _finite_float_validator, vol.Range(min=0.5, max=12.0)
        ),
        vol.Optional("zone", default=1): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=3)
        ),
        vol.Optional("entry_id"): cv.string,
    }
)

CANCEL_QUICK_VETO_SCHEMA = vol.Schema(
    {
        vol.Optional("zone", default=1): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=3)
        ),
        vol.Optional("entry_id"): cv.string,
    }
)
START_VENTILATION_BOOST_SCHEMA = vol.Schema({vol.Optional("entry_id"): cv.string})
CANCEL_VENTILATION_BOOST_SCHEMA = vol.Schema({vol.Optional("entry_id"): cv.string})

DUMP_MQTT_VALUES_SCHEMA = vol.Schema(
    {
        vol.Optional("circuit"): cv.string,
        vol.Optional("anonymize", default=True): cv.boolean,
        vol.Optional("entry_id"): cv.string,
    }
)

MAX_RECORDED_TOPIC_MESSAGES = 5000

RECORD_TOPIC_CHANGES_SCHEMA = vol.Schema(
    {
        vol.Optional("duration", default=30): vol.All(
            vol.Coerce(int), vol.Range(min=5, max=120)
        ),
        vol.Optional("circuit"): cv.string,
        vol.Optional("anonymize", default=True): cv.boolean,
        vol.Optional("entry_id"): cv.string,
    }
)

SEND_HEX_COMMAND_SCHEMA = vol.Schema(
    {
        vol.Required("command"): cv.string,
        vol.Optional("host"): cv.string,
        vol.Optional("port"): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Optional("timeout", default=5.0): vol.All(
            _finite_float_validator, vol.Range(min=1.0, max=30.0)
        ),
        vol.Optional("entry_id"): cv.string,
    }
)

READ_PARAMETER_SCHEMA = vol.Schema(
    {
        vol.Required("circuit"): cv.string,
        vol.Required("name"): cv.string,
        vol.Optional("force", default=False): cv.boolean,
        vol.Optional("timeout", default=5.0): vol.All(
            _finite_float_validator, vol.Range(min=1.0, max=30.0)
        ),
        vol.Optional("entry_id"): cv.string,
    }
)

WRITE_PARAMETER_SCHEMA = vol.Schema(
    {
        vol.Required("circuit"): cv.string,
        vol.Required("name"): cv.string,
        vol.Required("value"): _validate_write_parameter_value,
        vol.Optional("entry_id"): cv.string,
    }
)

_TIMER_CIRCUIT_REQUIRED_ZONE: dict[str, int] = {
    "heating_z2": 2,
    "cooling_z2": 2,
    "heating_z3": 3,
    "cooling_z3": 3,
}
_MAX_HEX_COMMAND_LEN = 128


async def _async_require_admin_user(
    hass: HomeAssistant, call: ServiceCall, service_name: str
) -> None:
    """Require HA admin privileges for human-initiated privileged service calls.

    System/automation calls (where ``call.context.user_id`` is ``None``) remain
    allowed so Home Assistant automations and scripts continue working normally.
    """
    context = getattr(call, "context", None)
    user_id = getattr(context, "user_id", None) if context is not None else None
    if not isinstance(user_id, str) or not user_id:
        return
    auth: Any = getattr(hass, "auth", None)
    if auth is None or not hasattr(auth, "async_get_user"):
        return
    user = await auth.async_get_user(user_id)
    if user is None or not bool(getattr(user, "is_admin", False)):
        raise HomeAssistantError(
            f"Service '{service_name}' requires Home Assistant administrator privileges."
        )


def _select_target_coordinators(
    coordinators: dict[str, SaunierGeniaCoordinator],
    entry_id: str | None = None,
) -> list[tuple[str, SaunierGeniaCoordinator]]:
    """Return target (entry_id, coordinator) pairs, filtered by optional entry_id."""
    if isinstance(entry_id, str):
        cleaned_entry_id = entry_id.strip()
        if cleaned_entry_id:
            coordinator = coordinators.get(cleaned_entry_id)
            if coordinator is None:
                raise HomeAssistantError(
                    f"No configured instance of {DOMAIN} found for entry_id '{cleaned_entry_id}'."
                )
            return [(cleaned_entry_id, coordinator)]
    snapshot = list(coordinators.items())
    if not snapshot:
        raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")
    return snapshot


def _select_service_coordinator(
    coordinators: dict[str, SaunierGeniaCoordinator],
    entry_id: str | None = None,
) -> SaunierGeniaCoordinator:
    """Select the target coordinator by entry_id or prefer an operational instance."""
    if isinstance(entry_id, str):
        cleaned_entry_id = entry_id.strip()
        if cleaned_entry_id:
            coordinator = coordinators.get(cleaned_entry_id)
            if coordinator is None:
                raise HomeAssistantError(
                    f"No configured instance of {DOMAIN} found for entry_id '{cleaned_entry_id}'."
                )
            return coordinator
    snapshot = list(coordinators.values())
    if not snapshot:
        raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")
    return next((c for c in snapshot if c.is_ebus_operational), snapshot[0])


def _assert_coordinator_has_zone(
    coordinator: SaunierGeniaCoordinator, zone: int
) -> None:
    """Raise HomeAssistantError if ``zone`` is not configured on ``coordinator``."""
    has_zone_fn = getattr(coordinator, "has_zone", None)
    if callable(has_zone_fn):
        if not has_zone_fn(zone):
            configured = getattr(coordinator, "heating_circuits", 1)
            raise HomeAssistantError(
                f"Zone {zone} is not configured (heating_circuits={configured})."
            )
    elif zone < 1 or zone > int(getattr(coordinator, "heating_circuits", 1)):
        configured = getattr(coordinator, "heating_circuits", 1)
        raise HomeAssistantError(
            f"Zone {zone} is not configured (heating_circuits={configured})."
        )


def _parse_hhmm(time_str: str, is_end: bool = False) -> tuple[int, int]:
    """Validate and parse 'HH:MM' into (hour, minute) integers."""
    raw = time_str.strip()
    match = TIME_PATTERN.match(raw)
    if not match:
        raise HomeAssistantError(
            f"Invalid time format '{time_str}'. Must be 'HH:MM' (00:00 to 24:00)."
        )
    parts = raw.split(":")
    hour, minute = int(parts[0]), int(parts[1])
    if hour == 24:
        if minute != 0:
            raise HomeAssistantError(
                f"Invalid time format '{time_str}'. 24:00 must have 00 minutes."
            )
        if not is_end:
            raise HomeAssistantError(
                "Start time cannot be '24:00'. Day must start between '00:00' and '23:59'."
            )
    return hour, minute


def _time_to_minutes(
    hour: int, minute: int, is_end: bool = False, start_minutes: int = 0
) -> int:
    """Convert hour and minute into minutes from 00:00 (0 to 1440)."""
    if is_end and (hour == 24 or (hour == 0 and minute == 0 and start_minutes > 0)):
        return 1440
    return hour * 60 + minute


def _async_cleanup_deprecated_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove obsolete entity registry entries from earlier b5 16 definitions."""
    ent_reg = er.async_get(hass)
    raw_data = getattr(entry, "data", None)
    profile = get_controller_profile_from_data(
        raw_data if isinstance(raw_data, Mapping) else {}
    )
    deprecated_uids = {
        f"{entry.entry_id}_{suffix}" for suffix in DEPRECATED_UNIQUE_ID_SUFFIXES
    }
    protected_vrc700_day_temp_uids = {
        f"{entry.entry_id}_{suffix}" for suffix in VRC700_DAY_TEMP_UNIQUE_ID_SUFFIXES
    }
    for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry.entry_id)):
        uid_lower = (reg_entry.unique_id or "").lower()
        # Never purge valid VRC 700 Z{n}DayTemp entities (even after reconfiguring to 720:
        # _async_sync_profile_entities handles reversible disabling instead).
        if uid_lower in protected_vrc700_day_temp_uids:
            continue
        if reg_entry.unique_id in deprecated_uids:
            _LOGGER.info(
                "Removing deprecated entity %s (unique_id=%s)",
                reg_entry.entity_id,
                reg_entry.unique_id,
            )
            ent_reg.async_remove(reg_entry.entity_id)
        elif profile.z1_day_temp_is_legacy_probe and (
            reg_entry.entity_id.endswith("_consigna_confort_calefaccion_zona_1_dia")
            or reg_entry.entity_id.endswith("_consigna_dia_zona_1")
            or reg_entry.entity_id.endswith("_zone_1_comfort_heating_setpoint_day")
            or reg_entry.entity_id.endswith("_zone_1_day_comfort_setpoint")
            or reg_entry.entity_id.endswith("_zone_1_day_setpoint")
        ):
            _LOGGER.info(
                "Purging legacy day setpoint entity %s (Z1DayTemp replaced by Z1CoolingManualTemp)",
                reg_entry.entity_id,
            )
            ent_reg.async_remove(reg_entry.entity_id)


def _async_sync_profile_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    profile: ControllerProfile | None = None,
) -> bool:
    """Reversibly disable inactive-family entities and re-enable active-family ones.

    - Entities whose unique_id belongs exclusively to the inactive controller family
      are disabled with ``disabled_by=RegistryEntryDisabler.INTEGRATION`` (preserving
      history if the user reverts). Entities already disabled by USER are untouched.
    - Entities exclusive to the active controller family that were previously disabled
      by ``RegistryEntryDisabler.INTEGRATION`` are re-enabled (``disabled_by=None``),
      except default-disabled exclusive entities (e.g. optional yearly energy counters
      or ``hwc_enabled``) which stay disabled by default to avoid unexpected bus polling.
      Entities disabled by ``RegistryEntryDisabler.USER`` are NEVER touched.
    """
    if profile is None:
        raw_data = getattr(entry, "data", None)
        profile = get_controller_profile_from_data(
            raw_data if isinstance(raw_data, Mapping) else {}
        )

    ent_reg = er.async_get(hass)
    entry_prefix = f"{entry.entry_id}_".lower()
    active_exclusive = profile.exclusive_unique_id_suffixes
    inactive_exclusive = profile.inactive_profile_unique_id_suffixes
    raw_options = getattr(entry, "options", None)
    options_map = raw_options if isinstance(raw_options, Mapping) else {}
    calendars_enabled = bool(
        options_map.get(
            CONF_ENABLE_SCHEDULE_CALENDARS, DEFAULT_ENABLE_SCHEDULE_CALENDARS
        )
    )
    default_enabled_calendar_suffixes = {
        sfx.lstrip("_").lower() for sfx in DEFAULT_ENABLED_CALENDAR_SUFFIXES
    }

    reopened_schedule_suffixes: frozenset[str] = (
        WEEKLY_SCHEDULE_SENSOR_UNIQUE_ID_SUFFIXES
        | WEEKLY_SCHEDULE_CALENDAR_UNIQUE_ID_SUFFIXES
        if profile.has_weekly_schedule_backend
        else frozenset()
    )

    updates: list[tuple[er.RegistryEntry, er.RegistryEntryDisabler | None]] = []
    for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry.entry_id)):
        uid_low = (reg_entry.unique_id or "").lower()
        if not uid_low.startswith(entry_prefix):
            continue
        suffix = uid_low[len(entry_prefix) :]
        disabled_by = getattr(reg_entry, "disabled_by", None)

        if suffix in inactive_exclusive and disabled_by is None:
            updates.append((reg_entry, er.RegistryEntryDisabler.INTEGRATION))
        elif (
            suffix in active_exclusive or suffix in reopened_schedule_suffixes
        ) and disabled_by == er.RegistryEntryDisabler.INTEGRATION:
            if (
                suffix in VRC720_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES
                or suffix in VRC700_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES
            ):
                continue
            if suffix in WEEKLY_SCHEDULE_CALENDAR_UNIQUE_ID_SUFFIXES and (
                not calendars_enabled or suffix not in default_enabled_calendar_suffixes
            ):
                continue
            updates.append((reg_entry, None))

    if updates:
        for reg_entry, new_disabled_by in updates:
            ent_reg.async_update_entity(
                reg_entry.entity_id, disabled_by=new_disabled_by
            )
        return True
    return False


def _async_migrate_legacy_device_names(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Migrate legacy Spanish device registry names to English for existing installations."""
    dev_reg = dr.async_get(hass)
    translations_map = {
        " (Unidad Exterior)": " (Outdoor Unit)",
        " (Regulador Climático)": " (Climate Controller)",
        " (Interfaz Hidráulica)": " (Hydraulic Interface)",
        " (Termostato Inalámbrico)": " (Wireless Thermostat)",
    }
    for device_entry in list(
        dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
    ):
        if device_entry.name_by_user is not None or not device_entry.name:
            continue
        new_name = device_entry.name
        for es_suffix, en_suffix in translations_map.items():
            if es_suffix in new_name:
                new_name = new_name.replace(es_suffix, en_suffix)
        if new_name != device_entry.name:
            _LOGGER.info(
                "Migrating device name '%s' -> '%s' (device_id=%s)",
                device_entry.name,
                new_name,
                device_entry.id,
            )
            dev_reg.async_update_device(device_entry.id, name=new_name)


def _async_cleanup_unconfigured_hardware_registry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: SaunierGeniaCoordinator,
) -> None:
    """Purge orphan Z2/Z3/VR70/VR71 entities and mixer device when circuits or modules are removed."""
    ent_reg = er.async_get(hass)
    removed_prefixes: list[str] = []
    if coordinator.heating_circuits < 3:
        removed_prefixes.extend(
            (
                "climate_zone_3",
                "calendar_z3",
                "bass3_z3",
                "bass3_hc3",
                "binary_bass3_z3",
                "binary_bass3_hc3",
                "number_bass3_z3",
                "number_bass3_hc3",
                "number_700_z3",
                "select_bass3_z3",
                "select_bass3_hc3",
                "switch_bass3_z3",
                "switch_bass3_hc3",
            )
        )
    if coordinator.heating_circuits < 2:
        removed_prefixes.extend(
            (
                "climate_zone_2",
                "calendar_z2",
                "bass3_z2",
                "bass3_hc2",
                "binary_bass3_z2",
                "binary_bass3_hc2",
                "number_bass3_z2",
                "number_bass3_hc2",
                "number_700_z2",
                "select_bass3_z2",
                "select_bass3_hc2",
                "switch_bass3_z2",
                "switch_bass3_hc2",
            )
        )
    if not coordinator.has_vr70:
        removed_prefixes.extend(("vr_70_", "binary_vr_70_"))
    if not coordinator.has_vr71:
        removed_prefixes.extend(("vr_71_", "binary_vr_71_"))
    if not getattr(coordinator, "has_ebus_dhw_tank", False):
        removed_prefixes.append("big00_")
    if not getattr(coordinator, "has_wireless_room_unit", False):
        removed_prefixes.append("04_")

    prefix_tuple = tuple(removed_prefixes)
    entry_prefix = f"{entry.entry_id}_".lower()
    if prefix_tuple:
        for reg_entry in list(
            er.async_entries_for_config_entry(ent_reg, entry.entry_id)
        ):
            uid_low = (reg_entry.unique_id or "").lower()
            if not uid_low.startswith(entry_prefix):
                continue
            suffix = uid_low[len(entry_prefix) :]
            if suffix.startswith(prefix_tuple):
                _LOGGER.info(
                    "Removing unconfigured multi-zone/mixer entity %s (unique_id=%s)",
                    reg_entry.entity_id,
                    reg_entry.unique_id,
                )
                ent_reg.async_remove(reg_entry.entity_id)

    dev_reg = dr.async_get(hass)
    mixer_identifier = (DOMAIN, f"{entry.entry_id}_{DEVICE_MIXER_MODULE}")
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        mixer_device = dev_reg.async_get_device_by_identifier(
            mixer_identifier, entry.entry_id
        )
    else:
        mixer_device = dev_reg.async_get_device(identifiers={mixer_identifier})
    if mixer_device is not None:
        if not coordinator.has_vr70 and not coordinator.has_vr71:
            _LOGGER.info(
                "Removing unconfigured mixer module device %s (device_id=%s)",
                mixer_device.name,
                mixer_device.id,
            )
            dev_reg.async_remove_device(mixer_device.id)
        else:
            dev_info = build_device_info(coordinator, DEVICE_MIXER_MODULE)
            update_kwargs: dict[str, Any] = {}
            new_model = (
                dev_info.model if hasattr(dev_info, "model") else dev_info.get("model")
            )
            if new_model and new_model != mixer_device.model:
                update_kwargs["model"] = new_model
            new_name = (
                dev_info.name if hasattr(dev_info, "name") else dev_info.get("name")
            )
            if (
                mixer_device.name_by_user is None
                and new_name
                and new_name != mixer_device.name
            ):
                update_kwargs["name"] = new_name
            if update_kwargs:
                dev_reg.async_update_device(mixer_device.id, **update_kwargs)

    dhw_tank_identifier = (DOMAIN, f"{entry.entry_id}_{DEVICE_DHW_TANK}")
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        dhw_tank_device = dev_reg.async_get_device_by_identifier(
            dhw_tank_identifier, entry.entry_id
        )
    else:
        dhw_tank_device = dev_reg.async_get_device(identifiers={dhw_tank_identifier})
    if dhw_tank_device is not None:
        if not getattr(coordinator, "has_ebus_dhw_tank", False):
            _LOGGER.info(
                "Removing unconfigured eBUS DHW cylinder device %s (device_id=%s)",
                dhw_tank_device.name,
                dhw_tank_device.id,
            )
            dev_reg.async_remove_device(dhw_tank_device.id)
        else:
            tank_info = build_device_info(coordinator, DEVICE_DHW_TANK)
            tank_update: dict[str, Any] = {}
            tank_model = (
                tank_info.model
                if hasattr(tank_info, "model")
                else tank_info.get("model")
            )
            if tank_model and tank_model != dhw_tank_device.model:
                tank_update["model"] = tank_model
            tank_name = (
                tank_info.name if hasattr(tank_info, "name") else tank_info.get("name")
            )
            if (
                dhw_tank_device.name_by_user is None
                and tank_name
                and tank_name != dhw_tank_device.name
            ):
                tank_update["name"] = tank_name
            if tank_update:
                dev_reg.async_update_device(dhw_tank_device.id, **tank_update)

    wireless_identifier = (DOMAIN, f"{entry.entry_id}_{DEVICE_WIRELESS_THERMOSTAT}")
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        wireless_device = dev_reg.async_get_device_by_identifier(
            wireless_identifier, entry.entry_id
        )
    else:
        wireless_device = dev_reg.async_get_device(identifiers={wireless_identifier})
    if wireless_device is not None and not getattr(
        coordinator, "has_wireless_room_unit", False
    ):
        ctrl_identifier = (DOMAIN, f"{entry.entry_id}_{DEVICE_CLIMATE_CONTROLLER}")
        if hasattr(dev_reg, "async_get_device_by_identifier"):
            ctrl_device = dev_reg.async_get_device_by_identifier(
                ctrl_identifier, entry.entry_id
            )
        else:
            ctrl_device = dev_reg.async_get_device(identifiers={ctrl_identifier})
        target_device_id = ctrl_device.id if ctrl_device is not None else None
        # Re-parent shared broadcast entities (Outsidetemp, Vdatetime) onto the climate
        # controller BEFORE removing the wireless device so Home Assistant's cascade
        # device deletion preserves their entity_ids and recorder history intact.
        for reg_entry in list(
            er.async_entries_for_config_entry(ent_reg, entry.entry_id)
        ):
            if getattr(reg_entry, "device_id", None) == wireless_device.id:
                _LOGGER.info(
                    "Re-parenting broadcast entity %s from unconfigured wireless device to climate controller",
                    reg_entry.entity_id,
                )
                ent_reg.async_update_entity(
                    reg_entry.entity_id, device_id=target_device_id
                )
        _LOGGER.info(
            "Removing unconfigured wireless room unit device %s (device_id=%s)",
            wireless_device.name,
            wireless_device.id,
        )
        dev_reg.async_remove_device(wireless_device.id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Saunier Duval GeniaAir Max ES & MiPro Sense from a config entry."""
    # 1. Initialize and connect the centralized eBUSd MQTT coordinator
    coordinator = SaunierGeniaCoordinator(hass, entry)
    await coordinator.async_setup()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # 2. Clean up deprecated b5 16 entities and unconfigured multi-zone/mixer hardware before forwarding setups
    _async_cleanup_deprecated_entities(hass, entry)
    _async_cleanup_unconfigured_hardware_registry(hass, entry, coordinator)
    _async_migrate_legacy_device_names(hass, entry)
    _async_sync_profile_entities(hass, entry, coordinator.controller_profile)
    _async_sync_tcp_diagnostic_entities(hass, entry, reload_on_change=False)
    _async_sync_schedule_calendar_entities(hass, entry, reload_on_change=False)

    # 3. Pre-register parent outdoor device in device registry so child devices can use via_device_id
    dev_reg = dr.async_get(hass)
    outdoor_id = f"{entry.entry_id}_{DEVICE_OUTDOOR_UNIT}"
    outdoor_model = coordinator.outdoor_model
    outdoor_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, outdoor_id)},
        name=f"{outdoor_model} (Outdoor Unit)",
        manufacturer=coordinator.manufacturer,
        model=OUTDOOR_MODEL_SPECS.get(outdoor_model, outdoor_model),
        sw_version=coordinator.get_device_sw_version(DEVICE_OUTDOOR_UNIT),
        hw_version=coordinator.get_device_hw_version(DEVICE_OUTDOOR_UNIT),
        serial_number=coordinator.get_device_serial_number(DEVICE_OUTDOOR_UNIT),
    )
    coordinator.set_outdoor_device_id(outdoor_device.id)

    # 4. Forward entry setup to all supported platforms (sensor, climate, etc.)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # 5. Listen for options updates (e.g. DHW boost temp, cooling bypass toggle)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # 6. Register custom integration services (timers, DHW boost)
    _async_register_services(hass)
    return True


def _async_sync_tcp_diagnostic_entities(
    hass: HomeAssistant, entry: ConfigEntry, reload_on_change: bool = True
) -> bool:
    """Enable or disable TCP diagnostic entities based on enable_ebusd_tcp option."""
    is_tcp_enabled = bool(
        entry.options.get(CONF_ENABLE_EBUSD_TCP, DEFAULT_ENABLE_EBUSD_TCP)
    )
    ent_reg = er.async_get(hass)
    tcp_suffixes = (
        "_global_symbol_rate_value",
        "_global_reconnects_value",
        "_global_masters_value",
        "_global_arbitration_latency_value",
        "_global_symbol_latency_value",
        "_global_missing_csv_devices_value",
        "_ebusd_symbol_rate",
        "_ebusd_reconnects",
        "_ebusd_masters",
        "_ebusd_arbitration_latency",
        "_ebusd_symbol_latency",
        "_ebusd_missing_csv_devices",
        "_button_ebusd_reload_csv",
        "_button_ebusd_restart_scan",
    )
    entities_to_update: list[
        tuple[er.RegistryEntry, er.RegistryEntryDisabler | None]
    ] = []
    for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if any(reg_entry.unique_id.endswith(sfx) for sfx in tcp_suffixes):
            if (
                is_tcp_enabled
                and reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
            ):
                entities_to_update.append((reg_entry, None))
            elif not is_tcp_enabled and not reg_entry.disabled:
                entities_to_update.append(
                    (reg_entry, er.RegistryEntryDisabler.INTEGRATION)
                )

    if entities_to_update:
        for reg_entry, disabled_by in entities_to_update:
            ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=disabled_by)
        if reload_on_change:
            hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
        return True
    return False


def _async_sync_schedule_calendar_entities(
    hass: HomeAssistant, entry: ConfigEntry, reload_on_change: bool = True
) -> bool:
    """Enable or disable weekly schedule calendar entities based on enable_schedule_calendars."""
    raw_data = getattr(entry, "data", None)
    profile = get_controller_profile_from_data(
        raw_data if isinstance(raw_data, Mapping) else {}
    )
    is_calendars_enabled = profile.has_weekly_schedule_backend and bool(
        entry.options.get(
            CONF_ENABLE_SCHEDULE_CALENDARS, DEFAULT_ENABLE_SCHEDULE_CALENDARS
        )
    )
    ent_reg = er.async_get(hass)
    entities_to_update: list[
        tuple[er.RegistryEntry, er.RegistryEntryDisabler | None]
    ] = []
    for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if not any(reg_entry.unique_id.endswith(sfx) for sfx in ALL_CALENDAR_SUFFIXES):
            continue
        if is_calendars_enabled:
            if reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION and any(
                reg_entry.unique_id.endswith(sfx)
                for sfx in DEFAULT_ENABLED_CALENDAR_SUFFIXES
            ):
                entities_to_update.append((reg_entry, None))
        elif not reg_entry.disabled:
            entities_to_update.append((reg_entry, er.RegistryEntryDisabler.INTEGRATION))

    if entities_to_update:
        for reg_entry, disabled_by in entities_to_update:
            ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=disabled_by)
        if reload_on_change:
            hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
        return True
    return False


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options and reconfigure updates in real time."""
    coordinator: SaunierGeniaCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    data_changed = coordinator is not None and dict(entry.data) != getattr(
        coordinator, "_entry_data_snapshot", dict(entry.data)
    )
    if coordinator is not None:
        coordinator.async_update_options()

    tcp_changed = _async_sync_tcp_diagnostic_entities(
        hass, entry, reload_on_change=False
    )
    cal_changed = _async_sync_schedule_calendar_entities(
        hass, entry, reload_on_change=False
    )
    if data_changed or tcp_changed or cal_changed:
        hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: SaunierGeniaCoordinator | None = hass.data.get(DOMAIN, {}).pop(
            entry.entry_id, None
        )
        if coordinator is not None:
            await coordinator.async_unload()

        if not hass.data.get(DOMAIN):
            hass.services.async_remove(DOMAIN, SERVICE_SET_WEEKLY_TIMER)
            hass.services.async_remove(DOMAIN, SERVICE_FORCE_DHW_BOOST)
            hass.services.async_remove(DOMAIN, SERVICE_SET_LEGIONELLA_PROTECTION)
            hass.services.async_remove(DOMAIN, SERVICE_SET_HOLIDAY_MODE)
            hass.services.async_remove(DOMAIN, SERVICE_CANCEL_HOLIDAY_MODE)
            hass.services.async_remove(DOMAIN, SERVICE_QUICK_VETO)
            hass.services.async_remove(DOMAIN, SERVICE_CANCEL_QUICK_VETO)
            hass.services.async_remove(DOMAIN, SERVICE_START_VENTILATION_BOOST)
            hass.services.async_remove(DOMAIN, SERVICE_CANCEL_VENTILATION_BOOST)
            hass.services.async_remove(DOMAIN, SERVICE_DUMP_MQTT_VALUES)
            hass.services.async_remove(DOMAIN, SERVICE_RECORD_TOPIC_CHANGES)
            hass.services.async_remove(DOMAIN, SERVICE_SEND_HEX_COMMAND)
            hass.services.async_remove(DOMAIN, SERVICE_READ_PARAMETER)
            hass.services.async_remove(DOMAIN, SERVICE_WRITE_PARAMETER)
            hass.services.async_remove(DOMAIN, SERVICE_READ_TIME_PROGRAM)
            hass.services.async_remove(DOMAIN, SERVICE_WRITE_TIME_PROGRAM)

    return unload_ok


def _get_active_slot_count(
    coordinator: SaunierGeniaCoordinator, prefix: str, day_name: str
) -> int | None:
    """Return the number of active slots for a day from <prefix>_Slots, or None."""
    slots_msg = coordinator.get_message(CIRCUIT_BASS3, f"{prefix}_Slots") or {}
    raw = slots_msg.get(DAY_SHORT_KEYS[day_name])
    if raw is None or isinstance(raw, bool):
        return None
    try:
        count = int(raw)
    except (TypeError, ValueError):
        return None
    max_slots = MAX_SLOTS_BY_TIMER_PREFIX.get(prefix, DEFAULT_MAX_TIMER_SLOTS)
    return count if 0 <= count <= max_slots else None


def _collect_upper_slots(
    coordinator: SaunierGeniaCoordinator,
    prefix: str,
    day_name: str,
    slot: int,
    active_count: int | None,
) -> list[tuple[int, str]]:
    """Snapshot payloads of active slots above `slot` so they can be restored."""
    if active_count is None or active_count <= slot:
        return []
    upper: list[tuple[int, str]] = []
    for upper_slot in range(slot + 1, active_count + 1):
        suffix = "" if upper_slot == 1 else f"_Slot{upper_slot}"
        msg = coordinator.get_message(CIRCUIT_BASS3, f"{prefix}_{day_name}{suffix}")
        fields = (
            [msg.get(k) for k in ("from_hour", "from_min", "to_hour", "to_min")]
            if msg
            else []
        )
        if not fields or any(v is None for v in fields):
            raise HomeAssistantError(
                f"Cannot safely modify slot {slot} on {day_name}: current data of "
                f"slot {upper_slot} is unknown, rewriting would erase it. "
                "Wait for the schedule to be read from the bus and retry."
            )
        try:
            hh1, mm1, hh2, mm2 = (int(v) for v in fields if v is not None)
        except (TypeError, ValueError) as err:
            raise HomeAssistantError(
                f"Invalid stored data for slot {upper_slot} on {day_name}."
            ) from err
        upper.append((upper_slot, f"{hh1};{mm1};{hh2};{mm2}"))
    return upper


def upper_slots_to_writes(
    prefix: str, day_name: str, upper_slots: list[tuple[int, str]]
) -> list[tuple[str, str]]:
    """Convert snapshotted upper slots into ordered (message, payload) writes."""
    return [(f"{prefix}_{day_name}_Slot{n}", data) for n, data in upper_slots]


def _get_default_circuit_temp(
    coordinator: SaunierGeniaCoordinator, circuit_type: str
) -> float:
    """Return default or active target temperature for a timer circuit."""
    if circuit_type == "dhw":
        msg = coordinator.get_message(CIRCUIT_BASS3, "HwcTempDesired") or {}
        raw = msg.get("temp", msg.get("value"))
        if raw is not None:
            try:
                return float(raw)
            except (ValueError, TypeError):
                pass
        return 50.0
    if circuit_type in ("heating", "heating_z2", "heating_z3"):
        z_prefix = (
            "Z2"
            if circuit_type == "heating_z2"
            else ("Z3" if circuit_type == "heating_z3" else "Z1")
        )
        msg = coordinator.get_message(CIRCUIT_BASS3, f"{z_prefix}ManualTemp") or {}
        raw = msg.get("temp", msg.get("value"))
        if raw is not None:
            try:
                return float(raw)
            except (ValueError, TypeError):
                pass
        return 20.0
    if circuit_type in ("cooling", "cooling_z2", "cooling_z3"):
        z_prefix = (
            "Z2"
            if circuit_type == "cooling_z2"
            else ("Z3" if circuit_type == "cooling_z3" else "Z1")
        )
        msg = (
            coordinator.get_message(CIRCUIT_BASS3, f"{z_prefix}CoolingManualTemp") or {}
        )
        raw = msg.get("temp", msg.get("value"))
        if raw is None:
            msg = (
                coordinator.get_message(CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired")
                or {}
            )
            raw = msg.get("temp", msg.get("value"))
        if raw is not None:
            try:
                return float(raw)
            except (ValueError, TypeError):
                pass
        return 22.0
    # Circulation and silent mode do not use temperature in eBUS telegrams
    return 20.0


def _normalize_slot_end_time(
    from_hour: int, from_min: int, to_hour: int, to_min: int
) -> tuple[int, int]:
    """Normalize hardware 00:00 end sentinel (when start > 00:00) to 24:00."""
    if to_hour == 24 or (
        to_hour == 0 and to_min == 0 and (from_hour * 60 + from_min) > 0
    ):
        return 24, 0
    return to_hour, to_min


async def _async_collect_day_writes(
    coordinator: SaunierGeniaCoordinator,
    prefix: str,
    day_name: str,
    new_total: int,
    target_slot: int,
    target_from_h: int,
    target_from_m: int,
    target_to_h: int,
    target_to_m: int,
    target_temp: float,
    default_temp: float,
) -> list[tuple[str, str]]:
    """Generate ordered (message, payload) writes for all active slots of day_name.

    In the b5 55 a6 protocol, all active slots for a given day must be written
    with total_slots equal to new_total and include the target temperature setpoint.
    """
    writes: list[tuple[str, str]] = []
    for s_idx in range(1, new_total + 1):
        suffix = "" if s_idx == 1 else f"_Slot{s_idx}"
        msg_name = f"{prefix}_{day_name}{suffix}"
        if s_idx == target_slot:
            fh = target_from_h
            fm = target_from_m
            th = target_to_h
            tm = target_to_m
            slot_temp = target_temp
        else:
            msg = coordinator.get_message(CIRCUIT_BASS3, msg_name)
            fields = (
                [msg.get(k) for k in ("from_hour", "from_min", "to_hour", "to_min")]
                if msg
                else []
            )
            if (not fields or any(v is None for v in fields)) and hasattr(
                coordinator, "async_request_get"
            ):
                with contextlib.suppress(Exception):
                    await coordinator.async_request_get(CIRCUIT_BASS3, msg_name)
                    for _ in range(10):
                        await asyncio.sleep(0.05)
                        msg = coordinator.get_message(CIRCUIT_BASS3, msg_name)
                        fields = (
                            [
                                msg.get(k)
                                for k in (
                                    "from_hour",
                                    "from_min",
                                    "to_hour",
                                    "to_min",
                                )
                            ]
                            if msg
                            else []
                        )
                        if fields and not any(v is None for v in fields):
                            break
            if not fields or any(v is None for v in fields):
                raise HomeAssistantError(
                    f"Cannot safely modify slot {target_slot} on {day_name}: current data of "
                    f"slot {s_idx} is unknown, rewriting would erase it. "
                    "Wait for the schedule to be read from the bus and retry."
                )
            try:
                raw_fh, raw_fm, raw_th, raw_tm = (
                    int(v) for v in fields if v is not None
                )
            except (TypeError, ValueError) as err:
                raise HomeAssistantError(
                    f"Invalid stored data for slot {s_idx} on {day_name}."
                ) from err
            fh = raw_fh
            fm = raw_fm
            th, tm = _normalize_slot_end_time(raw_fh, raw_fm, raw_th, raw_tm)
            raw_temp = msg.get("temp", msg.get("cooling_temp")) if msg else None
            try:
                slot_temp = float(raw_temp) if raw_temp is not None else default_temp
            except (ValueError, TypeError):
                slot_temp = default_temp

        if prefix in ("CirculationTimer", "SilentTimer"):
            payload = f"{new_total};{fh};{fm};{th};{tm}"
        else:
            payload = f"{new_total};{fh};{fm};{th};{tm};{slot_temp:.1f}"
        writes.append((msg_name, payload))
    return writes


async def _async_hydrate_day_schedule(
    coordinator: SaunierGeniaCoordinator,
    prefix: str,
    day_name: str,
    active_count: int,
    exclude_slot: int | None = None,
    timeout: float = 2.0,
) -> None:
    """Read all active slots for day_name from physical bus via MQTT if not already cached."""
    if not hasattr(coordinator, "async_request_get"):
        return
    for s_idx in range(1, active_count + 1):
        if s_idx == exclude_slot:
            continue
        suffix = "" if s_idx == 1 else f"_Slot{s_idx}"
        msg_name = f"{prefix}_{day_name}{suffix}"
        msg = coordinator.get_message(CIRCUIT_BASS3, msg_name)
        fields = (
            [msg.get(k) for k in ("from_hour", "from_min", "to_hour", "to_min")]
            if msg
            else []
        )
        if not fields or any(v is None for v in fields):
            with contextlib.suppress(Exception):
                await coordinator.async_request_get(CIRCUIT_BASS3, msg_name)
                for _ in range(int(timeout / 0.1)):
                    await asyncio.sleep(0.1)
                    msg = coordinator.get_message(CIRCUIT_BASS3, msg_name)
                    fields = (
                        [
                            msg.get(k)
                            for k in (
                                "from_hour",
                                "from_min",
                                "to_hour",
                                "to_min",
                            )
                        ]
                        if msg
                        else []
                    )
                    if fields and not any(v is None for v in fields):
                        break


def _validate_daily_schedule(
    coordinator: SaunierGeniaCoordinator,
    prefix: str,
    day_name: str,
    slot: int,
    from_minutes: int,
    to_minutes: int,
    start_time_str: str,
    end_time_str: str,
    active_count: int,
) -> None:
    """Validate that all slots for `day_name` are in chronological order without overlapping."""
    day_total = max(active_count, slot)
    slots_map: dict[int, tuple[int, int, str, str]] = {}
    slots_map[slot] = (from_minutes, to_minutes, start_time_str, end_time_str)

    for s_idx in range(1, day_total + 1):
        if s_idx == slot:
            continue
        suffix = "" if s_idx == 1 else f"_Slot{s_idx}"
        msg = coordinator.get_message(CIRCUIT_BASS3, f"{prefix}_{day_name}{suffix}")
        fields = (
            [msg.get(k) for k in ("from_hour", "from_min", "to_hour", "to_min")]
            if msg
            else []
        )
        if not fields or any(v is None for v in fields):
            raise HomeAssistantError(
                f"Cannot safely modify slot {slot} on {day_name}: current data of slot {s_idx} "
                "is unknown. Wait for eBUS telemetry before modifying the schedule."
            )
        try:
            h1, m1, h2, m2 = (int(v) for v in fields if v is not None)
        except (TypeError, ValueError) as err:
            raise HomeAssistantError(
                f"Invalid stored data for slot {s_idx} on {day_name}."
            ) from err

        s_start = h1 * 60 + m1
        s_end = (
            1440
            if (h2 == 24 or (h2 == 0 and m2 == 0 and s_start > 0))
            else (h2 * 60 + m2)
        )
        end_display = "24:00" if s_end == 1440 else f"{h2:02d}:{m2:02d}"
        slots_map[s_idx] = (s_start, s_end, f"{h1:02d}:{m1:02d}", end_display)

    sorted_slots = sorted(slots_map.items(), key=lambda item: item[0])
    for i in range(len(sorted_slots) - 1):
        idx_a, (_start_a, end_a, str_start_a, str_end_a) = sorted_slots[i]
        idx_b, (start_b, _end_b, str_start_b, str_end_b) = sorted_slots[i + 1]

        if start_b < end_a:
            raise HomeAssistantError(
                f"Slot {idx_b} ({str_start_b} - {str_end_b}) overlaps with "
                f"slot {idx_a} ({str_start_a} - {str_end_a}) on {day_name}. "
                "Slots must be in chronological order without overlapping."
            )


SERIAL_PATTERN = re.compile(r"^[0-9A-Za-z]{20,32}$")
_PII_REDACT_KEY_SUBSTRINGS: tuple[str, ...] = (
    "installer1",
    "installer2",
    "installer",
    "phonenumber1",
    "phonenumber2",
    "phonenumber",
    "phone",
    "keycodeforconfigmenu",
    "keycode",
)


def _is_pii_redact_key(key_name: str) -> bool:
    """Return True if key_name refers to a PII or config PIN field to redact."""
    key_lower = key_name.lower()
    return any(tok in key_lower for tok in _PII_REDACT_KEY_SUBSTRINGS)


_SEMICOLON_SERIAL_RE = re.compile(
    r"\b\d{2};\d{2};\d{2};\d{8,12};\d{3,6};\d{5,8};[A-Za-z0-9]{1,4}\b"
)
_SCAN_SERIAL_JSON_FIELDS: frozenset[str] = frozenset(
    {"prefix", "year", "week", "product", "supplier", "counter", "suffix"}
)


def _anonymize_value(val: Any, key_name: str = "") -> Any:
    """Recursively mask sensitive serial numbers, hardware identifiers, and PII."""
    if isinstance(val, dict):
        return {
            k: _anonymize_value(v, f"{key_name}/{k}" if key_name else str(k))
            for k, v in val.items()
        }
    if isinstance(val, list):
        return [_anonymize_value(item, key_name) for item in val]
    if _is_pii_redact_key(key_name):
        if val is None or (isinstance(val, str) and not val.strip()):
            return val
        return "**REDACTED**"
    key_lower = key_name.lower()
    if "scan." in key_lower and any(
        key_lower.endswith(f"/{f}") or f"/{f}/" in key_lower
        for f in _SCAN_SERIAL_JSON_FIELDS
    ):
        return "**REDACTED**"
    if isinstance(val, str):
        val_stripped = val.strip()
        if _SEMICOLON_SERIAL_RE.search(val_stripped):
            return _SEMICOLON_SERIAL_RE.sub("**REDACTED_SERIAL**", val_stripped)
        if SERIAL_PATTERN.match(val_stripped):
            if len(val_stripped) > 8:
                return f"{val_stripped[:4]}{'*' * (len(val_stripped) - 8)}{val_stripped[-4:]}"
            return "****"
        if any(s in key_lower for s in ("serial", "barcode", "ident")):
            if len(val_stripped) > 8:
                return f"{val_stripped[:4]}{'*' * (len(val_stripped) - 8)}{val_stripped[-4:]}"
            return "****"
        return val
    return val


def _async_register_services(hass: HomeAssistant) -> None:
    """Register custom domain services for weekly schedule timers and forced DHW boost."""
    if not hass.services.has_service(DOMAIN, SERVICE_SET_WEEKLY_TIMER):

        async def _async_handle_set_weekly_timer(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.set_weekly_timer service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            circuit_type: str = call.data["circuit_type"]
            raw_day: str = call.data["day"]
            day_selection = normalize_day_name(raw_day)
            action: str = str(call.data.get("action", "set")).strip().lower()
            slot: int = int(call.data.get("slot", 1))
            start_time_raw: str | None = call.data.get("start_time")
            end_time_raw: str | None = call.data.get("end_time")
            temp_input: float | None = call.data.get("temp")
            reset_remaining: bool = bool(call.data.get("reset_remaining", False))

            if action == "set":
                if not start_time_raw or not end_time_raw:
                    raise HomeAssistantError(
                        "Parameters 'start_time' and 'end_time' are required when action is 'set'."
                    )
                start_time = start_time_raw.strip()
                end_time = end_time_raw.strip()
                from_h, from_m = _parse_hhmm(start_time, is_end=False)
                to_h, to_m = _parse_hhmm(end_time, is_end=True)

                from_minutes = _time_to_minutes(from_h, from_m, is_end=False)
                to_minutes = _time_to_minutes(
                    to_h, to_m, is_end=True, start_minutes=from_minutes
                )

                if from_minutes >= to_minutes:
                    if from_minutes == 0 and to_minutes == 0:
                        raise HomeAssistantError(
                            "Start time '00:00' cannot be equal to end time '00:00'. "
                            "To program a full 24-hour day (all day), set end_time to '24:00'. "
                            "To delete this slot or clear the day, set action to 'delete' or 'clear'."
                        )
                    if from_minutes == to_minutes:
                        raise HomeAssistantError(
                            f"Start time '{start_time}' cannot be equal to end time '{end_time}'. "
                            "To delete this slot or clear the day, set action to 'delete' or 'clear'."
                        )
                    raise HomeAssistantError(
                        f"Start time '{start_time}' must be earlier than end time '{end_time}'. "
                        "Time slots cannot cross midnight into the next day."
                    )

                # Wire encoding: if end is midnight (1440 minutes), write hour 24
                wire_to_h = 24 if to_minutes == 1440 else to_h
                wire_to_m = 0 if to_minutes == 1440 else to_m
            else:
                start_time = ""
                end_time = ""
                from_h = from_m = wire_to_h = wire_to_m = 0
                from_minutes = to_minutes = 0

            prefix = TIMER_CIRCUIT_PREFIXES[circuit_type]

            if day_selection == "Weekdays":
                target_days = WEEKDAYS_LIST[:5]
            elif day_selection == "Weekend":
                target_days = WEEKDAYS_LIST[5:]
            elif day_selection == "All":
                target_days = WEEKDAYS_LIST
            else:
                target_days = [day_selection]

            required_zone = _TIMER_CIRCUIT_REQUIRED_ZONE.get(circuit_type)
            target_coordinators = _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            )
            program_spec = resolve_time_program_spec(prefix)

            # Preflight all target instances before writing anything so a multi-instance
            # call never leaves earlier instances partially updated.
            for _entry_id, coordinator in target_coordinators:
                profile = get_coordinator_profile(coordinator)
                timer_block_reason = profile.get_schedule_service_block_reason(
                    circuit_type, is_write=True
                )
                if timer_block_reason is not None:
                    raise HomeAssistantError(timer_block_reason)
                if required_zone is not None:
                    _assert_coordinator_has_zone(coordinator, required_zone)
                backend = get_schedule_backend(profile)
                backend.preflight_set_weekly_timer(
                    coordinator,
                    program_spec,
                    action=action,
                    slot=slot,
                    from_m=from_m,
                    wire_to_m=wire_to_m,
                    start_time=start_time,
                    end_time=end_time,
                    temp=temp_input,
                )
                if not coordinator.is_ebus_operational:
                    raise HomeAssistantError(
                        "Cannot execute service: eBUS communication is not operational."
                    )
                if action == "set":
                    await async_ensure_program_enabled_for_write(
                        coordinator, program_spec
                    )

            for _entry_id, coordinator in target_coordinators:
                backend = get_schedule_backend(coordinator)
                if await backend.async_handle_set_weekly_timer(
                    coordinator,
                    program_spec,
                    target_days,
                    action=action,
                    slot=slot,
                    from_h=from_h,
                    from_m=from_m,
                    wire_to_h=wire_to_h,
                    wire_to_m=wire_to_m,
                    reset_remaining=reset_remaining,
                ):
                    continue
                async with coordinator.timer_write_lock:
                    default_temp = _get_default_circuit_temp(coordinator, circuit_type)
                    target_temp = (
                        float(temp_input) if temp_input is not None else default_temp
                    )

                    # Validate every target day BEFORE writing anything, so a rejected
                    # request never leaves the schedule half-modified.
                    plans: list[tuple[str, int, list[tuple[str, str]]]] = []
                    for day_name in target_days:
                        if action == "clear":
                            clear_payload = (
                                "0;0;0;0;0"
                                if prefix in ("CirculationTimer", "SilentTimer")
                                else f"0;0;0;0;0;{default_temp:.1f}"
                            )
                            writes = [(f"{prefix}_{day_name}", clear_payload)]
                            plans.append((day_name, 0, writes))
                            continue

                        active_count = _get_active_slot_count(
                            coordinator, prefix, day_name
                        )
                        if (
                            active_count is None
                            and reset_remaining
                            and slot == 1
                            and action == "set"
                        ):
                            # Explicit single slot overwrite requested: no prior slot state needed
                            active_count = 1

                        if active_count is None and hasattr(
                            coordinator, "async_request_get"
                        ):
                            with contextlib.suppress(Exception):
                                await coordinator.async_request_get(
                                    CIRCUIT_BASS3, f"{prefix}_Slots"
                                )
                                for _ in range(25):
                                    await asyncio.sleep(0.1)
                                    active_count = _get_active_slot_count(
                                        coordinator, prefix, day_name
                                    )
                                    if active_count is not None:
                                        break

                        if active_count is None:
                            raise HomeAssistantError(
                                f"Cannot modify schedule for {day_name}: active slot count "
                                f"({prefix}_Slots) is not known yet. Wait for eBUS telemetry, "
                                "or pass 'reset_remaining: true' with slot 1 to overwrite the schedule without waiting."
                            )

                        if action == "delete":
                            if active_count <= 0 or slot > active_count:
                                # Nothing to delete on this day; never wipe existing slots
                                _LOGGER.debug(
                                    "Skipping %s slot %d deletion on %s (active_count=%d)",
                                    prefix,
                                    slot,
                                    day_name,
                                    active_count,
                                )
                                continue
                            empty_payload = (
                                "0;0;0;0;0"
                                if prefix in ("CirculationTimer", "SilentTimer")
                                else f"0;0;0;0;0;{default_temp:.1f}"
                            )

                            # Hydrate all remaining active slots of this day to preserve them
                            await _async_hydrate_day_schedule(
                                coordinator=coordinator,
                                prefix=prefix,
                                day_name=day_name,
                                active_count=active_count,
                                exclude_slot=slot,
                            )

                            if active_count <= 1:
                                # Deleting the only active slot clears the day to 0 slots
                                writes = [(f"{prefix}_{day_name}", empty_payload)]
                                plans.append((day_name, 0, writes))
                            else:
                                remaining_slots: list[
                                    tuple[int, int, int, int, float]
                                ] = []
                                for s_idx in range(1, active_count + 1):
                                    if s_idx == slot:
                                        continue
                                    suffix = "" if s_idx == 1 else f"_Slot{s_idx}"
                                    msg = (
                                        coordinator.get_message(
                                            CIRCUIT_BASS3,
                                            f"{prefix}_{day_name}{suffix}",
                                        )
                                        or {}
                                    )
                                    raw_fields = [
                                        msg.get(k)
                                        for k in (
                                            "from_hour",
                                            "from_min",
                                            "to_hour",
                                            "to_min",
                                        )
                                    ]
                                    if any(v is None for v in raw_fields):
                                        raise HomeAssistantError(
                                            f"Cannot safely delete slot {slot} on {day_name}: "
                                            f"current data of remaining slot {s_idx} is unknown, "
                                            "rewriting would erase it. Wait for the schedule to be read from the bus and retry."
                                        )
                                    try:
                                        fh, fm, raw_th, raw_tm = (
                                            int(v) for v in raw_fields if v is not None
                                        )
                                        th, tm = _normalize_slot_end_time(
                                            fh, fm, raw_th, raw_tm
                                        )
                                        raw_t = msg.get("temp", msg.get("cooling_temp"))
                                        st = (
                                            float(raw_t)
                                            if raw_t is not None
                                            else default_temp
                                        )
                                    except (TypeError, ValueError) as err:
                                        raise HomeAssistantError(
                                            f"Invalid stored data for remaining slot {s_idx} on {day_name}."
                                        ) from err
                                    remaining_slots.append((fh, fm, th, tm, st))

                                new_total = len(remaining_slots)
                                writes = []
                                for new_idx, (
                                    fh,
                                    fm,
                                    th,
                                    tm,
                                    st,
                                ) in enumerate(remaining_slots, 1):
                                    suffix = "" if new_idx == 1 else f"_Slot{new_idx}"
                                    payload = (
                                        f"{new_total};{fh};{fm};{th};{tm}"
                                        if prefix in ("CirculationTimer", "SilentTimer")
                                        else f"{new_total};{fh};{fm};{th};{tm};{st:.1f}"
                                    )
                                    writes.append(
                                        (
                                            f"{prefix}_{day_name}{suffix}",
                                            payload,
                                        )
                                    )
                                plans.append((day_name, new_total, writes))
                            continue

                        # action == "set"
                        if slot > active_count + 1:
                            raise HomeAssistantError(
                                f"Cannot write slot {slot} on {day_name}: only "
                                f"{active_count} slot(s) are currently active. "
                                f"Fill slot {active_count + 1} first."
                            )

                        new_total = slot if reset_remaining else max(active_count, slot)

                        if not (reset_remaining and slot == 1):
                            await _async_hydrate_day_schedule(
                                coordinator=coordinator,
                                prefix=prefix,
                                day_name=day_name,
                                active_count=active_count,
                                exclude_slot=slot,
                            )

                        _validate_daily_schedule(
                            coordinator=coordinator,
                            prefix=prefix,
                            day_name=day_name,
                            slot=slot,
                            from_minutes=from_minutes,
                            to_minutes=to_minutes,
                            start_time_str=start_time,
                            end_time_str=end_time,
                            active_count=new_total if reset_remaining else active_count,
                        )

                        writes = await _async_collect_day_writes(
                            coordinator=coordinator,
                            prefix=prefix,
                            day_name=day_name,
                            new_total=new_total,
                            target_slot=slot,
                            target_from_h=from_h,
                            target_from_m=from_m,
                            target_to_h=wire_to_h,
                            target_to_m=wire_to_m,
                            target_temp=target_temp,
                            default_temp=default_temp,
                        )
                        plans.append((day_name, new_total, writes))

                    # Physical eBUS bus runs at 2400 baud (~240 bytes/s) with hardware collision
                    # arbitration. Consecutive writes require pacing (~600 ms) to prevent
                    # bus arbitration collisions with MiPro Sense or buffer overflows.
                    first_write = True
                    for day_name, new_total, writes in plans:
                        try:
                            # In b5 55 a6 protocol, all active slots for a day carry total_slots = new_total
                            for message, msg_payload in writes:
                                if not first_write:
                                    await asyncio.sleep(0.6)
                                first_write = False
                                write_ok = await coordinator.async_write_parameter(
                                    CIRCUIT_BASS3, message, msg_payload
                                )
                                if write_ok is False:
                                    raise HomeAssistantError(
                                        f"eBUSd failed to write {message} after retries "
                                        "(bus communication error)."
                                    )
                            # Update optimistic counter only after the full day's cascade finishes cleanly
                            coordinator.async_set_optimistic_active_slots(
                                prefix, day_name, new_total
                            )
                        except Exception as err:
                            _LOGGER.error(
                                "Failed while writing schedule cascade for %s on %s: %s. "
                                "Invalidating cached active slot count for safety.",
                                prefix,
                                day_name,
                                err,
                            )
                            coordinator.async_invalidate_active_slots(prefix, day_name)
                            raise HomeAssistantError(
                                f"Failed to complete weekly timer write cascade on {day_name}: {err}. "
                                "Cached slot count has been invalidated for safety."
                            ) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_WEEKLY_TIMER,
            _async_handle_set_weekly_timer,
            schema=SET_WEEKLY_TIMER_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_FORCE_DHW_BOOST):

        async def _async_handle_force_dhw_boost(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.force_dhw_boost service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            boost_temp: float | None = call.data.get("boost_temp")
            for _entry_id, coordinator in _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            ):
                if not coordinator.is_ebus_operational:
                    raise HomeAssistantError(
                        "Cannot execute service: eBUS communication is not operational."
                    )
                if boost_temp is not None:
                    max_hwc_temp = get_coordinator_profile(
                        coordinator
                    ).hwc_temp_max_value
                    if boost_temp > max_hwc_temp:
                        raise HomeAssistantError(
                            f"Boost temperature {boost_temp} °C exceeds the maximum "
                            f"supported by this controller ({max_hwc_temp} °C)."
                        )
                await coordinator.async_trigger_dhw_boost(
                    override_boost_temp=boost_temp
                )

        hass.services.async_register(
            DOMAIN,
            SERVICE_FORCE_DHW_BOOST,
            _async_handle_force_dhw_boost,
            schema=FORCE_DHW_BOOST_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SET_LEGIONELLA_PROTECTION):

        async def _async_handle_set_legionella_protection(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.set_legionella_protection service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            raw_day: str = str(call.data["day"]).strip()
            raw_lower = raw_day.lower()

            day_code: str | None = None
            if raw_lower in (
                "off",
                "disabled",
                "desactivado",
                "aus",
                "deaktiviert",
                "0",
            ):
                day_code = "0"
            elif raw_lower in ("1", "2", "3", "4", "5", "6", "7"):
                day_code = raw_lower
            else:
                canonical_day = DAY_NAME_MAPPING.get(raw_lower)
                day_to_code = {
                    "Monday": "1",
                    "Tuesday": "2",
                    "Wednesday": "3",
                    "Thursday": "4",
                    "Friday": "5",
                    "Saturday": "6",
                    "Sunday": "7",
                }
                if canonical_day in day_to_code:
                    day_code = day_to_code[canonical_day]

            if day_code is None:
                raise HomeAssistantError(
                    f"Invalid day '{raw_day}'. Must be 'off' or Monday through Sunday."
                )

            time_raw: str | None = call.data.get("time")
            time_str: str | None = None
            if time_raw is not None:
                t_clean = time_raw.strip()
                if t_clean:
                    h, m = _parse_hhmm(t_clean, is_end=False)
                    time_str = f"{h:02d}:{m:02d}"

            if day_code != "0" and time_str is None:
                time_str = "04:00"

            for _entry_id, coordinator in _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            ):
                if not coordinator.is_ebus_operational:
                    raise HomeAssistantError(
                        "Cannot execute service: eBUS communication is not operational."
                    )
                if (
                    await coordinator.async_write_parameter(
                        CIRCUIT_BASS3, "HwcLegionellaDay", day_code
                    )
                    is False
                ):
                    raise HomeAssistantError(
                        "eBUSd failed to write HwcLegionellaDay after retries "
                        "(bus communication error)."
                    )
                if time_str is not None:
                    await asyncio.sleep(SET_CONFIRMATION_DELAY_SECONDS)
                    if (
                        await coordinator.async_write_parameter(
                            CIRCUIT_BASS3, "HwcLegionellaTime", time_str
                        )
                        is False
                    ):
                        raise HomeAssistantError(
                            "eBUSd failed to write HwcLegionellaTime after retries "
                            "(bus communication error)."
                        )

        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_LEGIONELLA_PROTECTION,
            _async_handle_set_legionella_protection,
            schema=SET_LEGIONELLA_PROTECTION_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SET_HOLIDAY_MODE):

        async def _async_handle_set_holiday_mode(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.set_holiday_mode service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            temp: float = float(call.data.get("temperature", DEFAULT_HOLIDAY_TEMP))
            start_date: str | None = call.data.get("start_date")
            start_time: str | None = call.data.get("start_time")
            end_date: str | None = call.data.get("end_date")
            end_time: str | None = call.data.get("end_time")

            for _entry_id, coordinator in _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            ):
                if not coordinator.is_ebus_operational:
                    raise HomeAssistantError(
                        "Cannot execute service: eBUS communication is not operational."
                    )
                max_holiday_temp = get_coordinator_profile(
                    coordinator
                ).holiday_temp_max_value
                if temp > max_holiday_temp:
                    raise HomeAssistantError(
                        f"Holiday temperature {temp} °C exceeds the maximum "
                        f"supported by this controller ({max_holiday_temp} °C)."
                    )
                await coordinator.async_activate_holiday_mode(
                    temp=temp,
                    start_date=start_date,
                    start_time=start_time,
                    end_date=end_date,
                    end_time=end_time,
                )

        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_HOLIDAY_MODE,
            _async_handle_set_holiday_mode,
            schema=SET_HOLIDAY_MODE_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CANCEL_HOLIDAY_MODE):

        async def _async_handle_cancel_holiday_mode(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.cancel_holiday_mode service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            for _entry_id, coordinator in _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            ):
                if not coordinator.is_ebus_operational:
                    raise HomeAssistantError(
                        "Cannot execute service: eBUS communication is not operational."
                    )
                await coordinator.async_cancel_holiday_mode()

        hass.services.async_register(
            DOMAIN,
            SERVICE_CANCEL_HOLIDAY_MODE,
            _async_handle_cancel_holiday_mode,
            schema=CANCEL_HOLIDAY_MODE_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_QUICK_VETO):

        async def _async_handle_quick_veto(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.quick_veto service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            temperature: float | None = call.data.get("temperature")
            duration: float | None = call.data.get("duration")
            zone: int = int(call.data.get("zone", 1))

            for _entry_id, coordinator in _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            ):
                _assert_coordinator_has_zone(coordinator, zone)
                if zone == 1 and coordinator.is_cooling_active():
                    await coordinator.async_set_cooling_quick_veto(
                        temperature=temperature,
                        duration=duration,
                    )
                elif zone != 1 and coordinator.is_cooling_active(zone=zone):
                    await coordinator.async_set_cooling_quick_veto(
                        temperature=temperature,
                        duration=duration,
                        zone=zone,
                    )
                elif zone == 1:
                    await coordinator.async_set_quick_veto(
                        temperature=temperature,
                        duration=duration,
                    )
                else:
                    await coordinator.async_set_zone_quick_veto(
                        zone=zone,
                        temperature=temperature,
                        duration=duration,
                    )

        hass.services.async_register(
            DOMAIN,
            SERVICE_QUICK_VETO,
            _async_handle_quick_veto,
            schema=QUICK_VETO_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CANCEL_QUICK_VETO):

        async def _async_handle_cancel_quick_veto(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.cancel_quick_veto service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            zone: int = int(call.data.get("zone", 1))
            for _entry_id, coordinator in _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            ):
                _assert_coordinator_has_zone(coordinator, zone)
                is_cv_active = (
                    coordinator.is_cooling_quick_veto_active(zone)
                    if hasattr(coordinator, "is_cooling_quick_veto_active")
                    else (zone == 1 and coordinator.cooling_quick_veto_active)
                )
                is_cv_pending = (
                    coordinator.is_pending_cooling_veto_restore(zone)
                    if hasattr(coordinator, "is_pending_cooling_veto_restore")
                    else (
                        zone == 1
                        and bool(
                            getattr(coordinator, "pending_cooling_veto_restore", False)
                        )
                    )
                )
                if is_cv_active or is_cv_pending:
                    if zone == 1:
                        await coordinator.async_cancel_cooling_quick_veto(restore=True)
                    else:
                        await coordinator.async_cancel_cooling_quick_veto(
                            restore=True, zone=zone
                        )
                elif zone == 1:
                    await coordinator.async_cancel_quick_veto()
                else:
                    await coordinator.async_cancel_zone_quick_veto(zone=zone)

        hass.services.async_register(
            DOMAIN,
            SERVICE_CANCEL_QUICK_VETO,
            _async_handle_cancel_quick_veto,
            schema=CANCEL_QUICK_VETO_SCHEMA,
        )

    async def _async_execute_ventilation_service(
        activate: bool, *, entry_id: str | None = None
    ) -> None:
        """Execute intensive ventilation start/cancel across target coordinator(s)."""
        coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
        if not coordinators:
            raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

        for _entry_id, coordinator in _select_target_coordinators(
            coordinators, entry_id=entry_id
        ):
            if not coordinator.is_ebus_operational:
                raise HomeAssistantError(
                    "Cannot execute service: eBUS communication is not operational."
                )
            if activate:
                await coordinator.async_activate_ventilation_boost()
            else:
                await coordinator.async_cancel_ventilation_boost()

    if not hass.services.has_service(DOMAIN, SERVICE_START_VENTILATION_BOOST):

        async def _async_handle_start_ventilation_boost(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.start_ventilation_boost service call."""
            await _async_execute_ventilation_service(
                activate=True, entry_id=call.data.get("entry_id")
            )

        hass.services.async_register(
            DOMAIN,
            SERVICE_START_VENTILATION_BOOST,
            _async_handle_start_ventilation_boost,
            schema=START_VENTILATION_BOOST_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CANCEL_VENTILATION_BOOST):

        async def _async_handle_cancel_ventilation_boost(call: ServiceCall) -> None:
            """Handle arotherm_genia_ebusd.cancel_ventilation_boost service call."""
            await _async_execute_ventilation_service(
                activate=False, entry_id=call.data.get("entry_id")
            )

        hass.services.async_register(
            DOMAIN,
            SERVICE_CANCEL_VENTILATION_BOOST,
            _async_handle_cancel_ventilation_boost,
            schema=CANCEL_VENTILATION_BOOST_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_DUMP_MQTT_VALUES):

        async def _async_handle_dump_mqtt_values(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.dump_mqtt_values service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            target_circuit: str | None = call.data.get("circuit")
            anonymize: bool = bool(call.data.get("anonymize", True))
            if not anonymize:
                await _async_require_admin_user(hass, call, SERVICE_DUMP_MQTT_VALUES)
            results: dict[str, Any] = {}

            coordinators_snapshot = _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            )
            for idx, (entry_id, coordinator) in enumerate(coordinators_snapshot, 1):
                bus_state: dict[str, dict[str, Any]] = {}
                for (circuit, msg_name), values in list(coordinator._state.items()):
                    if target_circuit and target_circuit.lower() not in circuit.lower():
                        continue
                    payload = (
                        _anonymize_value(values, key_name=msg_name)
                        if anonymize
                        else values
                    )
                    bus_state.setdefault(circuit, {})[msg_name] = payload

                safe_entry_id = (
                    (
                        f"anonymized_entry_{idx}"
                        if len(coordinators_snapshot) > 1
                        else "anonymized_entry_id"
                    )
                    if anonymize
                    else entry_id
                )

                device_versions = {
                    dev_key: {
                        k: (
                            "**REDACTED**"
                            if anonymize and k == "serial_number" and v is not None
                            else v
                        )
                        for k, v in ver_info.items()
                    }
                    for dev_key, ver_info in coordinator._device_versions.items()
                }
                ebusd_info = await coordinator.async_get_ebusd_info_lines(
                    anonymize=anonymize
                )

                entry_dump: dict[str, Any] = {
                    "domain": DOMAIN,
                    "entry_id": safe_entry_id,
                    "anonymized": anonymize,
                    "mqtt_prefix": coordinator.mqtt_prefix,
                    "is_ebus_operational": coordinator.is_ebus_operational,
                    "outdoor_model": coordinator.outdoor_model,
                    "indoor_model": coordinator.indoor_model,
                    "active_outdoor_circuit": coordinator.active_outdoor_circuit,
                    "active_controller_circuit": coordinator.active_controller_circuit,
                    "active_repair_issues": sorted(coordinator._active_repair_issues),
                    "device_versions": device_versions,
                    "cached_messages_count": sum(
                        len(msgs) for msgs in bus_state.values()
                    ),
                }
                if ebusd_info is not None:
                    entry_dump["ebusd_info"] = ebusd_info
                entry_dump["values"] = bus_state
                results[safe_entry_id] = entry_dump

            if len(results) == 1:
                return next(iter(results.values()))
            return results

        hass.services.async_register(
            DOMAIN,
            SERVICE_DUMP_MQTT_VALUES,
            _async_handle_dump_mqtt_values,
            schema=DUMP_MQTT_VALUES_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_RECORD_TOPIC_CHANGES):

        async def _async_handle_record_topic_changes(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.record_topic_changes service call."""
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

            duration: int = int(call.data.get("duration", 30))
            target_circuit: str | None = call.data.get("circuit")
            anonymize: bool = bool(call.data.get("anonymize", True))
            if not anonymize:
                await _async_require_admin_user(
                    hass, call, SERVICE_RECORD_TOPIC_CHANGES
                )

            records: list[dict[str, Any]] = []
            truncated = False

            @callback
            def _on_record_message(msg: mqtt.ReceiveMessage) -> None:
                nonlocal truncated
                topic = msg.topic
                if target_circuit and target_circuit.lower() not in topic.lower():
                    return
                if len(records) >= MAX_RECORDED_TOPIC_MESSAGES:
                    truncated = True
                    return

                raw_payload = msg.payload
                payload_str = (
                    raw_payload
                    if isinstance(raw_payload, str)
                    else raw_payload.decode("utf-8", errors="replace")
                )
                try:
                    payload_data = json.loads(payload_str)
                except (json.JSONDecodeError, ValueError):
                    payload_data = payload_str

                if anonymize:
                    payload_data = _anonymize_value(payload_data, key_name=topic)

                records.append(
                    {
                        "timestamp": dt_util.utcnow().isoformat(),
                        "topic": topic,
                        "payload": payload_data,
                        "retained": bool(msg.retain),
                        "qos": msg.qos,
                    }
                )

            target_coordinators = _select_target_coordinators(
                coordinators, entry_id=call.data.get("entry_id")
            )
            prefixes = list({coord.mqtt_prefix for _eid, coord in target_coordinators})
            unsubs: list[Callable[[], None]] = []
            try:
                for prefix in prefixes:
                    unsub = await mqtt.async_subscribe(
                        hass, f"{prefix}/#", _on_record_message, qos=0
                    )
                    unsubs.append(unsub)
                await asyncio.sleep(duration)
            except Exception as err:
                raise HomeAssistantError(f"Error recording MQTT topics: {err}") from err
            finally:
                for unsub in unsubs:
                    unsub()

            return {
                "duration_seconds": duration,
                "anonymized": anonymize,
                "mqtt_prefixes": prefixes if len(prefixes) > 1 else prefixes[0],
                "circuit_filter": target_circuit,
                "message_count": len(records),
                "truncated": truncated,
                "records": records,
            }

        hass.services.async_register(
            DOMAIN,
            SERVICE_RECORD_TOPIC_CHANGES,
            _async_handle_record_topic_changes,
            schema=RECORD_TOPIC_CHANGES_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SEND_HEX_COMMAND):

        async def _async_handle_send_hex_command(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.send_hex_command service call via TCP socket."""
            await _async_require_admin_user(hass, call, SERVICE_SEND_HEX_COMMAND)
            entries = list(hass.config_entries.async_entries(DOMAIN))
            raw_entry_id = call.data.get("entry_id")
            if raw_entry_id is not None and str(raw_entry_id).strip():
                req_entry_id = str(raw_entry_id).strip()
                matched_entry = next(
                    (e for e in entries if e.entry_id == req_entry_id), None
                )
                if matched_entry is None:
                    raise HomeAssistantError(
                        f"No configured instance of {DOMAIN} found for entry_id '{req_entry_id}'."
                    )
                if not matched_entry.options.get(
                    CONF_ENABLE_SEND_HEX, DEFAULT_ENABLE_SEND_HEX
                ):
                    raise HomeAssistantError(
                        "The send_hex_command service is disabled for security reasons on this instance. "
                        "To enable it, navigate to Settings > Devices & Services > "
                        "aroTHERM & GeniaAir (eBUS) > Configure and enable 'send_hex_command'."
                    )
                enabled_entries = [matched_entry]
            else:
                enabled_entries = [
                    entry
                    for entry in entries
                    if entry.options.get(CONF_ENABLE_SEND_HEX, DEFAULT_ENABLE_SEND_HEX)
                ]
            if not enabled_entries:
                raise HomeAssistantError(
                    "The send_hex_command service is disabled for security reasons. "
                    "To enable it, navigate to Settings > Devices & Services > "
                    "aroTHERM & GeniaAir (eBUS) > Configure and enable 'send_hex_command'."
                )

            command_raw = "".join(str(call.data["command"]).split())
            if (
                not command_raw
                or len(command_raw) % 2 != 0
                or len(command_raw) > _MAX_HEX_COMMAND_LEN
                or not all(c in "0123456789abcdefABCDEF" for c in command_raw)
            ):
                raise HomeAssistantError(
                    f"Invalid hexadecimal command '{call.data['command']}'. "
                    f"Must contain an even number of hexadecimal characters (2..{_MAX_HEX_COMMAND_LEN})."
                )

            active_entry = next(
                (
                    e
                    for e in enabled_entries
                    if e.options.get(CONF_ENABLE_EBUSD_TCP, DEFAULT_ENABLE_EBUSD_TCP)
                ),
                enabled_entries[0],
            )
            default_host = (
                str(
                    active_entry.options.get(
                        CONF_EBUSD_TCP_HOST, DEFAULT_EBUSD_TCP_HOST
                    )
                ).strip()
                or DEFAULT_EBUSD_TCP_HOST
            )
            default_port = int(
                active_entry.options.get(CONF_EBUSD_TCP_PORT, DEFAULT_EBUSD_TCP_PORT)
            )

            allowed_endpoints: set[tuple[str, int]] = set()
            for entry in enabled_entries:
                entry_host = (
                    str(
                        entry.options.get(CONF_EBUSD_TCP_HOST, DEFAULT_EBUSD_TCP_HOST)
                    ).strip()
                    or DEFAULT_EBUSD_TCP_HOST
                )
                entry_port = int(
                    entry.options.get(CONF_EBUSD_TCP_PORT, DEFAULT_EBUSD_TCP_PORT)
                )
                allowed_endpoints.add((entry_host.lower(), entry_port))
                if entry_host.lower() in LOOPBACK_HOSTS:
                    for lb in LOOPBACK_HOSTS:
                        allowed_endpoints.add((lb, entry_port))

            requested_host = call.data.get("host")
            requested_port = call.data.get("port")
            host = (
                str(requested_host).strip()
                if requested_host is not None and str(requested_host).strip()
                else default_host
            )
            port = int(requested_port) if requested_port is not None else default_port
            if (requested_host is not None or requested_port is not None) and (
                host.lower(),
                port,
            ) not in allowed_endpoints:
                raise HomeAssistantError(
                    f"Host/port override '{host}:{port}' is not allowed for security reasons. "
                    "Only the configured eBUSd TCP endpoint of an enabled integration entry may be targeted."
                )

            timeout = float(call.data.get("timeout", 5.0))

            reader: asyncio.StreamReader | None = None
            writer: asyncio.StreamWriter | None = None
            try:
                reader, writer, host, port = await async_open_ebusd_tcp_connection(
                    hass, host, port, timeout=timeout
                )
                writer.write(f"hex {command_raw}\n".encode("ascii"))
                await asyncio.wait_for(writer.drain(), timeout=timeout)

                read_coro = reader.readline()
                raw_response = await asyncio.wait_for(read_coro, timeout=timeout)
                response_str = raw_response.decode("ascii", errors="replace").strip()
            except TimeoutError as err:
                raise HomeAssistantError(
                    f"Timeout ({timeout}s) connecting to or reading from eBUSd daemon at {host}:{port}"
                ) from err
            except ValueError as err:
                raise HomeAssistantError(
                    f"Oversized or malformed response from eBUSd TCP daemon at {host}:{port}: {err}"
                ) from err
            except OSError as err:
                raise HomeAssistantError(
                    f"Could not connect to eBUSd TCP daemon at {host}:{port}: {err}. "
                    "Please verify that eBUSd is reachable and that its TCP port (8888) is open."
                ) from err
            finally:
                if writer is not None:
                    writer.close()
                    with contextlib.suppress(OSError, TimeoutError):
                        await asyncio.wait_for(writer.wait_closed(), timeout=2.0)

            is_error = (not response_str) or response_str.lower().startswith("err:")
            return {
                "command": command_raw,
                "response": response_str,
                "success": not is_error,
                "host": host,
                "port": port,
            }

        hass.services.async_register(
            DOMAIN,
            SERVICE_SEND_HEX_COMMAND,
            _async_handle_send_hex_command,
            schema=SEND_HEX_COMMAND_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_READ_PARAMETER):

        async def _async_handle_read_parameter(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.read_parameter service call via MQTT."""
            await _async_require_admin_user(hass, call, SERVICE_READ_PARAMETER)
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")
            coordinator = _select_service_coordinator(
                coordinators, entry_id=call.data.get("entry_id")
            )

            circuit = str(call.data["circuit"]).strip()
            name = str(call.data["name"]).strip()
            force = bool(call.data.get("force", False))
            timeout = float(call.data.get("timeout", 5.0))

            if not circuit or not name:
                raise HomeAssistantError(
                    "Both 'circuit' and 'name' parameters must be non-empty strings."
                )
            circuit = validate_ebus_identifier("circuit", circuit)
            name = validate_ebus_identifier("name", name)

            target_circuit = coordinator.resolve_circuit(circuit)

            # Return immediately from cache if force is False and valid data is already cached
            if not force:
                cached_msg = coordinator.get_message(
                    target_circuit, name
                ) or coordinator.get_message(circuit, name)
                if cached_msg is not None and not coordinator._is_ebusd_err_msg(
                    cached_msg
                ):
                    return {
                        "circuit": circuit,
                        "target_circuit": target_circuit,
                        "name": name,
                        "value": cached_msg,
                        "cached": True,
                    }

            signal_offline = any(
                (coordinator.get_str(CIRCUIT_GLOBAL, m) or "").lower()
                in ("false", "0", "no", "off")
                for m in ("signal", "running")
            )
            if signal_offline or (
                not coordinator.is_ebus_operational
                and coordinator._last_telemetry_time is not None
            ):
                raise HomeAssistantError(
                    "Cannot read parameter: eBUS communication is not operational."
                )

            # Set up notification event for the response
            event = asyncio.Event()

            @callback
            def _on_update() -> None:
                event.set()

            unsub_target = coordinator.async_add_listener(
                target_circuit, name, _on_update
            )
            unsub_circuit = (
                coordinator.async_add_listener(circuit, name, _on_update)
                if circuit.lower() != target_circuit.lower()
                else None
            )

            req_mono = _monotonic_time()
            try:
                try:
                    await coordinator.async_request_get(circuit, name)
                except Exception as err:
                    raise HomeAssistantError(
                        f"Failed to request read parameter on '{target_circuit}/{name}': {err}"
                    ) from err
                try:
                    await asyncio.wait_for(event.wait(), timeout=timeout)
                except TimeoutError as err:
                    raise HomeAssistantError(
                        f"Timeout waiting for eBUSd MQTT response on '{target_circuit}/{name}' after {timeout}s"
                    ) from err
            finally:
                unsub_target()
                if unsub_circuit is not None:
                    unsub_circuit()

            value = coordinator.get_message(
                target_circuit, name
            ) or coordinator.get_message(circuit, name)
            if value is None:
                value = coordinator.get_recent_error(
                    target_circuit, name, since_mono=req_mono
                ) or coordinator.get_recent_error(circuit, name, since_mono=req_mono)
            return {
                "circuit": circuit,
                "target_circuit": target_circuit,
                "name": name,
                "value": value,
                "cached": False,
            }

        hass.services.async_register(
            DOMAIN,
            SERVICE_READ_PARAMETER,
            _async_handle_read_parameter,
            schema=READ_PARAMETER_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_WRITE_PARAMETER):

        async def _async_handle_write_parameter(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.write_parameter service call via MQTT."""
            await _async_require_admin_user(hass, call, SERVICE_WRITE_PARAMETER)
            coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
            if not coordinators:
                raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")
            coordinator = _select_service_coordinator(
                coordinators, entry_id=call.data.get("entry_id")
            )

            circuit = str(call.data["circuit"]).strip()
            name = str(call.data["name"]).strip()
            value = call.data["value"]

            if not circuit or not name:
                raise HomeAssistantError(
                    "Both 'circuit' and 'name' parameters must be non-empty strings."
                )
            circuit = validate_ebus_identifier("circuit", circuit)
            name = validate_ebus_identifier("name", name)
            validated_payload = validate_ebus_write_payload(value)

            target_circuit = coordinator.resolve_circuit(circuit)
            resolved_name = coordinator.resolve_write_message(circuit, name)
            topic = f"{coordinator.mqtt_prefix}/{target_circuit}/{resolved_name}/set"

            try:
                write_ok = await coordinator.async_write_parameter(
                    circuit, resolved_name, value
                )
                if write_ok is False:
                    raise HomeAssistantError(
                        f"eBUSd failed to write '{target_circuit}/{resolved_name}' after retries "
                        "(bus communication error)."
                    )
            except HomeAssistantError:
                raise
            except Exception as err:
                raise HomeAssistantError(
                    f"Failed to publish write parameter to '{topic}': {err}"
                ) from err

            return {
                "status": "success",
                "circuit": circuit,
                "target_circuit": target_circuit,
                "name": resolved_name,
                "value": validated_payload,
                "topic": topic,
            }

        hass.services.async_register(
            DOMAIN,
            SERVICE_WRITE_PARAMETER,
            _async_handle_write_parameter,
            schema=WRITE_PARAMETER_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_READ_TIME_PROGRAM):

        async def _async_handle_read_time_program(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.read_time_program service call."""
            return await async_handle_read_time_program(
                hass,
                str(call.data["program"]),
                entry_id=call.data.get("entry_id"),
            )

        hass.services.async_register(
            DOMAIN,
            SERVICE_READ_TIME_PROGRAM,
            _async_handle_read_time_program,
            schema=READ_TIME_PROGRAM_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_WRITE_TIME_PROGRAM):

        async def _async_handle_write_time_program(
            call: ServiceCall,
        ) -> ServiceResponse:
            """Handle arotherm_genia_ebusd.write_time_program service call."""
            return await async_handle_write_time_program(
                hass,
                str(call.data["program"]),
                list(call.data["days"]),
                list(call.data["slots"]),
                entry_id=call.data.get("entry_id"),
            )

        hass.services.async_register(
            DOMAIN,
            SERVICE_WRITE_TIME_PROGRAM,
            _async_handle_write_time_program,
            schema=WRITE_TIME_PROGRAM_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
