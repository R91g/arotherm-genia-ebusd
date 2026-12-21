"""Switch platform for Saunier Duval MiPro Sense (DHW Boost, Cooling Lock 1, System Config)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CIRCUIT_BASS3,
    DEVICE_CLIMATE_CONTROLLER,
    DOMAIN,
    OPTIONAL_CONTROLLER_SLOW_MESSAGES,
)
from .controller_profiles import (
    get_coordinator_profile,
    parse_controller_date_message,
)
from .coordinator import SaunierGeniaCoordinator, async_write_parameter_or_raise
from .entity import SaunierGeniaEntity


@dataclass(frozen=True, kw_only=True)
class SaunierGeniaSwitchEntityDescription(SwitchEntityDescription):
    """Describe a standard Saunier Duval eBUSd Switch entity."""

    message: str
    circuit: str = CIRCUIT_BASS3
    field: str = "value"
    payload_on: str = "on"
    payload_off: str = "off"
    min_zone: int = 1
    required_capability: str | None = None


def _build_secondary_zone_switches(
    zone: int,
) -> tuple[SaunierGeniaSwitchEntityDescription, ...]:
    """Generate switch entity descriptions for heating zone 2 or 3."""
    return (
        SaunierGeniaSwitchEntityDescription(
            key=f"hc{zone}_dew_point_monitoring",
            translation_key=f"hc{zone}_dew_point_monitoring",
            message=f"Hc{zone}DewPointMonitoring",
            field="value",
            payload_on="on",
            payload_off="off",
            entity_category=EntityCategory.CONFIG,
            min_zone=zone,
        ),
        SaunierGeniaSwitchEntityDescription(
            key=f"hc{zone}_cooling_enabled",
            translation_key=f"hc{zone}_cooling_enabled",
            message=f"Hc{zone}CoolingEnabled",
            field="value",
            payload_on="on",
            payload_off="off",
            entity_category=EntityCategory.CONFIG,
            min_zone=zone,
        ),
    )


STANDARD_SWITCH_DESCRIPTIONS: tuple[SaunierGeniaSwitchEntityDescription, ...] = (
    SaunierGeniaSwitchEntityDescription(
        key="adapt_heat_curve",
        translation_key="adapt_heat_curve",
        message="AdaptHeatCurve",
        field="value",
        payload_on="yes",
        payload_off="no",
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSwitchEntityDescription(
        key="hwc_parallel_loading",
        translation_key="hwc_parallel_loading",
        message="HwcParallelLoading",
        field="value",
        payload_on="on",
        payload_off="off",
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSwitchEntityDescription(
        key="dew_point_monitoring",
        translation_key="dew_point_monitoring",
        message="DewPointMonitoring",
        field="value",
        payload_on="on",
        payload_off="off",
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSwitchEntityDescription(
        key="hc1_cooling_enabled",
        translation_key="hc1_cooling_enabled",
        message="Hc1CoolingEnabled",
        field="value",
        payload_on="on",
        payload_off="off",
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSwitchEntityDescription(
        key="global_system_off",
        translation_key="global_system_off",
        message="GlobalSystemOff",
        field="value",
        payload_on="yes",
        payload_off="no",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
    *_build_secondary_zone_switches(2),
    *_build_secondary_zone_switches(3),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Saunier Duval MiPro Sense Switch entities."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    active_zones = getattr(coordinator, "heating_circuits", 1)
    profile = get_coordinator_profile(coordinator)
    # Entity Factory:
    # 1. DHW Boost switch: orchestrates one-time tank loading with automatic hysteresis bypass.
    # 2. Cooling Season switch (VRC 720): manual control over Lock 1 (calendar start/end dates).
    # 3. Holiday & Ventilation (when supported by controller profile).
    # 4. Standard configuration switches (adaptive curve, parallel loading, global standby, multi-zone cooling).
    entities: list[SwitchEntity] = [SaunierGeniaDhwBoostSwitch(coordinator)]
    if profile.has_cooling_date_lock:
        entities.append(SaunierGeniaCoolingSeasonSwitch(coordinator))
    entities.append(SaunierGeniaHolidayModeSwitch(coordinator))
    if profile.has_ventilation_boost:
        entities.append(SaunierGeniaVentilationBoostSwitch(coordinator))
    entities.extend(
        SaunierGeniaStandardSwitch(coordinator, description)
        for description in STANDARD_SWITCH_DESCRIPTIONS
        if description.min_zone <= active_zones
        and profile.supports_capability(description.required_capability)
    )
    async_add_entities(entities)


class SaunierGeniaDhwBoostSwitch(SaunierGeniaEntity, SwitchEntity):
    """Switch for One-Time DHW Boost (ACS Puntual) with Smart Forced Hysteresis Bypass."""

    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the DHW Boost switch."""
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="dhw_boost_switch",
            subscriptions=[
                (CIRCUIT_BASS3, "HwcSFMode"),
                (CIRCUIT_BASS3, "HwcStatus"),
                (CIRCUIT_BASS3, "HwcStorageTemp"),
                (CIRCUIT_BASS3, "HwcTempDesired"),
            ],
            unique_id_suffix="switch_bass3_hwcsfmode_boost",
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if HwcSFMode is 'load'."""
        sf_mode = self.coordinator.get_str(CIRCUIT_BASS3, "HwcSFMode", "value")
        if sf_mode is None:
            return None
        return sf_mode.lower() == "load"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return boost diagnostic attributes."""
        return {
            "forced_boost_active": self.coordinator.dhw_boost_forced_active,
            "saved_pre_boost_target_temp": self.coordinator.saved_dhw_target_temp,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Activate One-Time DHW Boost using the Smart Forced Boost algorithm."""
        await self.coordinator.async_trigger_dhw_boost()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Cancel One-Time DHW Boost and restore original DHW target temperature."""
        await self.coordinator.async_cancel_dhw_boost()


class SaunierGeniaCoolingSeasonSwitch(SaunierGeniaEntity, SwitchEntity):
    """Switch for Cooling Season Authorization (Lock 1: CoolingStartDate / CoolingEndDate)."""

    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Cooling Season Authorization (Lock 1) switch."""
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="cooling_season_authorization",
            subscriptions=[
                (CIRCUIT_BASS3, "CoolingReleaseStatus"),
                (CIRCUIT_BASS3, "CoolingStartDate"),
                (CIRCUIT_BASS3, "CoolingEndDate"),
                (CIRCUIT_BASS3, "Z1OpModeCooling"),
            ],
            unique_id_suffix="switch_bass3_coolinglock1_season",
        )
        self._cooling_lock = asyncio.Lock()

    @property
    def is_on(self) -> bool | None:
        """Return True if Lock 1 is open (CoolingReleaseStatus='on', year 99, or active window)."""
        release_status = self.coordinator.get_str(
            CIRCUIT_BASS3, "CoolingReleaseStatus", "value"
        )
        end_year = self.coordinator.get_int(CIRCUIT_BASS3, "CoolingEndDate", "year")
        if release_status is None and end_year is None:
            return None
        if release_status is not None and release_status.lower() == "on":
            return True
        if end_year == 99:
            return True
        if end_year == 19:
            return False
        if end_year is not None:
            end_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingEndDate")
            if isinstance(end_msg, dict):
                ed = end_msg.get("day")
                em = end_msg.get("month")
                if isinstance(ed, int) and isinstance(em, int):
                    try:
                        end_dt = date(2000 + end_year, em, ed)
                    except ValueError:
                        return False
                    today = dt_util.now().date()
                    if end_dt < today:
                        return False
                    start_msg = self.coordinator.get_message(
                        CIRCUIT_BASS3, "CoolingStartDate"
                    )
                    if isinstance(start_msg, dict):
                        sy = start_msg.get("year")
                        sm = start_msg.get("month")
                        sd = start_msg.get("day")
                        if (
                            isinstance(sy, int)
                            and isinstance(sm, int)
                            and isinstance(sd, int)
                        ):
                            try:
                                if date(2000 + sy, sm, sd) > today:
                                    return False
                            except ValueError:
                                return False
                    return True
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return start/end dates and release status for Lock 1."""
        start_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingStartDate")
        end_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingEndDate")
        return {
            "cooling_release_status": self.coordinator.get_str(
                CIRCUIT_BASS3, "CoolingReleaseStatus", "value"
            ),
            "cooling_start_date": (
                f"{start_msg.get('day'):02d}/{start_msg.get('month'):02d}/20{start_msg.get('year'):02d}"
                if start_msg
                and all(
                    isinstance(start_msg.get(k), int) for k in ("day", "month", "year")
                )
                else None
            ),
            "cooling_end_date": (
                f"{end_msg.get('day'):02d}/{end_msg.get('month'):02d}/20{end_msg.get('year'):02d}"
                if end_msg
                and all(
                    isinstance(end_msg.get(k), int) for k in ("day", "month", "year")
                )
                else None
            ),
            "cooling_days_remaining": self.coordinator.get_cooling_remaining_days(),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Open Lock 1 (custom period if pre-set or indefinite 01;01;26 to 01;01;99)."""
        async with self._cooling_lock:
            start_date = self.coordinator.custom_cooling_start_date or "01;01;26"
            end_date = self.coordinator.custom_cooling_end_date or "01;01;99"
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, "CoolingStartDate", start_date
            )
            await asyncio.sleep(0.5)
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, "CoolingEndDate", end_date
            )
            if hasattr(self.coordinator, "async_apply_optimistic_cooling_lock"):
                self.coordinator.async_apply_optimistic_cooling_lock(
                    start_date, end_date
                )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Close Lock 1 to epoch 2019 (01;01;19) and set Z1OpModeCooling='off'."""
        async with self._cooling_lock:
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, "CoolingStartDate", "01;01;19"
            )
            await asyncio.sleep(0.5)
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, "CoolingEndDate", "01;01;19"
            )
            if hasattr(self.coordinator, "async_apply_optimistic_cooling_lock"):
                self.coordinator.async_apply_optimistic_cooling_lock(
                    "01;01;19", "01;01;19"
                )
            await asyncio.sleep(0.5)
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, "Z1OpModeCooling", "off"
            )
            for extra_zone in range(
                2, getattr(self.coordinator, "heating_circuits", 1) + 1
            ):
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self.coordinator,
                    CIRCUIT_BASS3,
                    f"Z{extra_zone}OpModeCooling",
                    "off",
                )


class SaunierGeniaHolidayModeSwitch(SaunierGeniaEntity, SwitchEntity):
    """Switch for Away / Holiday Mode."""

    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Holiday Mode switch."""
        profile = get_coordinator_profile(coordinator)
        subscriptions = [
            (CIRCUIT_BASS3, "Z1Status"),
            (CIRCUIT_BASS3, "HwcStatus"),
            (CIRCUIT_BASS3, "HolidayTemp"),
            (CIRCUIT_BASS3, profile.holiday_start_message),
            (CIRCUIT_BASS3, profile.holiday_end_message),
        ]
        if profile.has_holiday_time_registers:
            subscriptions.extend(
                [
                    (CIRCUIT_BASS3, "HolidayStartTime"),
                    (CIRCUIT_BASS3, "HolidayEndTime"),
                ]
            )
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="holiday_mode_switch",
            subscriptions=subscriptions,
            unique_id_suffix="switch_bass3_holiday_mode",
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if controller is in holiday away status or has active holiday dates."""
        profile = get_coordinator_profile(self.coordinator)
        z1_status = self.coordinator.get_str(CIRCUIT_BASS3, "Z1Status", "value")
        hwc_status = self.coordinator.get_str(CIRCUIT_BASS3, "HwcStatus", "value")
        start_parts = parse_controller_date_message(
            self.coordinator.get_message(CIRCUIT_BASS3, profile.holiday_start_message)
        )
        end_parts = parse_controller_date_message(
            self.coordinator.get_message(CIRCUIT_BASS3, profile.holiday_end_message)
        )
        if z1_status is None and hwc_status is None and end_parts is None:
            return None
        if (z1_status is not None and z1_status.lower() == "holidayaway") or (
            hwc_status is not None and hwc_status.lower() == "holidayaway"
        ):
            return True
        if (start_parts is not None and start_parts[2] <= 2015) or (
            end_parts is not None and end_parts[2] <= 2015
        ):
            return False
        if end_parts is not None:
            return bool(
                self.coordinator.get_holiday_remaining_attributes().get("is_active")
            )
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return holiday diagnostic attributes including start/end dates, times, and remaining duration."""
        rem_attrs = self.coordinator.get_holiday_remaining_attributes()
        return {
            "holiday_ongoing": bool(self.is_on),
            "holiday_temp": self.coordinator.get_float(
                CIRCUIT_BASS3, "HolidayTemp", "value"
            ),
            "holiday_remaining_days": self.coordinator.get_holiday_remaining_days(),
            "holiday_remaining_hours": rem_attrs.get("remaining_hours"),
            "holiday_remaining_minutes": rem_attrs.get("remaining_minutes"),
            "holiday_remaining_formatted": rem_attrs.get("remaining_formatted"),
            "holiday_start_date": rem_attrs.get("start_date"),
            "holiday_start_time": rem_attrs.get("start_time"),
            "holiday_end_date": rem_attrs.get("end_date"),
            "holiday_end_time": rem_attrs.get("end_time"),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Activate Holiday / Away Mode."""
        await self.coordinator.async_activate_holiday_mode()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Cancel Holiday / Away Mode."""
        await self.coordinator.async_cancel_holiday_mode()


class SaunierGeniaVentilationBoostSwitch(SaunierGeniaEntity, SwitchEntity):
    """Switch for Intensive Ventilation Boost (30-minute heating pause)."""

    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Intensive Ventilation Boost switch."""
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="ventilation_boost_switch",
            subscriptions=[
                (CIRCUIT_BASS3, "Z1Status"),
                (CIRCUIT_BASS3, "VentilationBoost"),
            ],
            unique_id_suffix="switch_bass3_ventilation_boost",
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if intensive ventilation boost is currently active."""
        z1_status = self.coordinator.get_str(CIRCUIT_BASS3, "Z1Status", "value")
        if z1_status is not None:
            return z1_status.lower() == "ventilation"
        vent_boost = self.coordinator.get_str(
            CIRCUIT_BASS3, "VentilationBoost", "value"
        )
        if vent_boost is None:
            return None
        return vent_boost.lower() in ("on", "1", "true", "yes")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Activate Intensive Ventilation Boost."""
        await self.coordinator.async_activate_ventilation_boost()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Cancel Intensive Ventilation Boost."""
        await self.coordinator.async_cancel_ventilation_boost()


class SaunierGeniaStandardSwitch(SaunierGeniaEntity, SwitchEntity):
    """Standard single-register switch entity for MiPro Sense parameters."""

    entity_description: SaunierGeniaSwitchEntityDescription
    _gate_availability_on_ebus = True

    def __init__(
        self,
        coordinator: SaunierGeniaCoordinator,
        description: SaunierGeniaSwitchEntityDescription,
    ) -> None:
        """Initialize the standard switch."""
        c = description.circuit.lower()
        m = description.message.lower()
        f = description.field.lower()
        unique_id_suffix = f"switch_{c}_{m}_{f}"

        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key=description.translation_key or description.key,
            subscriptions=[(description.circuit, description.message)],
            unique_id_suffix=unique_id_suffix,
        )
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        """Subscribe to updates and register optional slow polling when enabled."""
        await super().async_added_to_hass()
        desc = self.entity_description
        profile = getattr(self.coordinator, "controller_profile", None)
        slow_msgs = (
            profile.optional_controller_slow_messages
            if profile is not None
            else OPTIONAL_CONTROLLER_SLOW_MESSAGES
        )
        if desc.circuit == CIRCUIT_BASS3 and desc.message in slow_msgs:
            self.async_on_remove(
                self.coordinator.async_register_optional_poll(
                    desc.circuit, desc.message
                )
            )

    @property
    def is_on(self) -> bool | None:
        """Return True if the register matches payload_on."""
        val = self.coordinator.get_str(
            self.entity_description.circuit,
            self.entity_description.message,
            self.entity_description.field,
        )
        if val is None:
            return None
        return val.lower() in (
            self.entity_description.payload_on.lower(),
            "1",
            "true",
            "on",
            "yes",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        await async_write_parameter_or_raise(
            self.coordinator,
            self.entity_description.circuit,
            self.entity_description.message,
            self.entity_description.payload_on,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        await async_write_parameter_or_raise(
            self.coordinator,
            self.entity_description.circuit,
            self.entity_description.message,
            self.entity_description.payload_off,
        )
