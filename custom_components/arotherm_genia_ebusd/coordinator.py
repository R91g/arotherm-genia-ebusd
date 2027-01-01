"""MQTT Coordinator, Hydration Queue, DHW Boost Manager, and Thermodynamic Calculator."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ALL_CONTROLLER_CIRCUITS,
    BACKUP_HEATER_AUTO_ENABLE_MIN_POWER_W,
    BIG00_HYDRATION_MESSAGES,
    CALC_CIRCUIT,
    CALC_COOL_EER,
    CALC_DELTA_T,
    CALC_DHW_TOTAL_ENERGY,
    CALC_GLOBAL_EFFICIENCY,
    CALC_HC_COP,
    CALC_HEATING_TOTAL_ENERGY,
    CALC_HWC_COP,
    CALC_LIVE_COP,
    CALC_SYSTEM_TOTAL_ENERGY,
    CALC_THERMAL_POWER,
    CIRCUIT_700,
    CIRCUIT_720,
    CIRCUIT_B7S,
    CIRCUIT_BASS2,
    CIRCUIT_BASS3,
    CIRCUIT_BASV2,
    CIRCUIT_BASV3,
    CIRCUIT_BIG00,
    CIRCUIT_BROADCAST,
    CIRCUIT_CTLS2,
    CIRCUIT_CTLS3,
    CIRCUIT_CTLV2,
    CIRCUIT_CTLV3,
    CIRCUIT_GLOBAL,
    CIRCUIT_HMU,
    CIRCUIT_HMU00,
    CIRCUIT_HMUX0,
    CIRCUIT_NETX3,
    CIRCUIT_NETX3_ALT,
    CIRCUIT_VR70,
    CIRCUIT_VR71,
    CIRCUIT_VWZ,
    CIRCUIT_VWZ00,
    CIRCUIT_VWZIO,
    CONF_AUTO_COOLING_LOCK_BYPASS,
    CONF_EBUSD_TCP_HOST,
    CONF_EBUSD_TCP_PORT,
    CONF_ENABLE_EBUSD_TCP,
    CONF_FALLBACK_POLL_INTERVAL,
    CONF_FORCE_DHW_BOOST,
    CONF_HAS_EBUS_DHW_TANK,
    CONF_HAS_MIGO_LINK,
    CONF_HAS_WIRELESS_ROOM_UNIT,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY,
    CSV_INSTALL_ONE_LINER,
    CSV_REPAIR_ISSUES,
    DAY_SHORT_KEYS,
    DEFAULT_AUTO_COOLING_LOCK_BYPASS,
    DEFAULT_COMFORT_TEMP,
    DEFAULT_COOLING_QUICK_VETO_BOOST_DELTA,
    DEFAULT_COOLING_TEMP,
    DEFAULT_CYLINDER_HYST,
    DEFAULT_DEVICE_VERSIONS,
    DEFAULT_EBUSD_TCP_HOST,
    DEFAULT_EBUSD_TCP_PORT,
    DEFAULT_ENABLE_EBUSD_TCP,
    DEFAULT_FALLBACK_POLL_INTERVAL,
    DEFAULT_FORCE_DHW_BOOST,
    DEFAULT_HAS_EBUS_DHW_TANK,
    DEFAULT_HAS_MIGO_LINK,
    DEFAULT_HAS_WIRELESS_ROOM_UNIT,
    DEFAULT_HOLIDAY_TEMP,
    DEFAULT_INDOOR_MODEL,
    DEFAULT_MANUFACTURER,
    DEFAULT_MAX_TIMER_SLOTS,
    DEFAULT_MQTT_PREFIX,
    DEFAULT_OUTDOOR_MODEL,
    DEFAULT_POLL_OUTDOOR_STATS_WITH_GATEWAY,
    DEFAULT_QUICK_VETO_BOOST_DELTA,
    DEFAULT_QUICK_VETO_DURATION,
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_DHW_TANK,
    DEVICE_OUTDOOR_UNIT,
    DEVICE_WIRELESS_THERMOSTAT,
    DHW_BOOST_HYST_MARGIN,
    DHW_BOOST_MAX_TIMEOUT_SECONDS,
    DOMAIN,
    EBUS_ACTIVE_TX_PROBE_MESSAGES,
    EBUS_HEALTH_DAEMON_OFFLINE,
    EBUS_HEALTH_NO_SIGNAL,
    EBUS_HEALTH_OK,
    EBUS_HEALTH_RX_STALLED,
    EBUS_HEALTH_TX_DEGRADED,
    EBUS_OFFLINE_ALERT_DEBOUNCE_SECONDS,
    EBUS_RX_STALL_THRESHOLD_SECONDS,
    EBUS_TX_R1_STALL_THRESHOLD_SECONDS,
    EBUS_TX_WRITE_ERROR_HOLD_SECONDS,
    EBUSD_NO_CSV_NEEDED_ADDR_IDS,
    EBUSD_NO_CSV_NEEDED_DEVICE_IDS,
    EBUSD_TRAFFIC_TIMEOUT_SECONDS,
    ELECTRIC_POWER_UNAVAILABLE_TIMEOUT_SECONDS,
    ESSENTIAL_HYDRATION_MESSAGES,
    EXTERNAL_SWEEP_CANARY_MESSAGES,
    EXTERNAL_SWEEP_CANARY_THRESHOLD,
    EXTERNAL_SWEEP_CLEAR_SECONDS,
    EXTERNAL_SWEEP_MIN_REPEAT_INTERVAL_SECONDS,
    EXTERNAL_SWEEP_MIN_REPEATS_PER_CANARY,
    EXTERNAL_SWEEP_SELF_GET_GRACE_SECONDS,
    FALLBACK_SLOW_OUTDOOR_COMMON_MESSAGES,
    FALLBACK_SLOW_OUTDOOR_R9_RESCUE_MESSAGES,
    FALLBACK_SLOW_POLL_INTERVAL_SECONDS,
    FALLBACK_SLOW_VWZIO_MESSAGES,
    FAN2_AUTO_ENABLE_MESSAGES,
    FAN2_AUTO_ENABLE_UID_SUFFIXES,
    HEATING_VETO_SFMODE_FRESHNESS_SECONDS,
    HMU_COMPRESSOR_MODE_STATS_MIN_SW,
    HMU_DEFERRED_B516_MESSAGES,
    HMU_EXCLUSIVE_MESSAGES,
    HMU_FLOW_PRESSURE_ALLOWED_SW,
    HMU_FLOW_PRESSURE_MIN_SW,
    HMU_HW5103_HYDRATION_MESSAGES,
    HMU_OUTDOOR_WIRE_MESSAGE_MAP,
    HMUX0_CUSTOM_SIGNATURE_MESSAGES,
    HMUX0_EXCLUSIVE_MESSAGES,
    HMUX0_ONLY_SENSOR_UNIQUE_ID_SUFFIXES,
    HOLIDAY_DEFAULT_END_TIME,
    HOLIDAY_INDEFINITE_END_DATE,
    HOLIDAY_RESET_TIME,
    HYDRATION_STEP_DELAY_SECONDS,
    HYDRAULIC_AUTO_ENABLE_UID_SUFFIXES,
    HYDRAULIC_CIRCUITS,
    INITIAL_HYDRATION_WAIT_SECONDS,
    ISSUE_CONTROLLER_FAMILY_MISMATCH,
    ISSUE_EBUSD_EXTERNAL_SWEEP,
    ISSUE_EBUSD_SLOW_POLLING_SEED,
    ISSUE_MISSING_CUSTOM_CSV,
    ISSUE_MQTTJSON_NOT_ENABLED,
    ISSUE_NO_EBUSD_MQTT_TRAFFIC,
    ISSUE_OUTDATED_CONTROLLER_CSV,
    ISSUE_OUTDATED_HMU_CSV,
    ISSUE_OUTDATED_HMUX0_CSV,
    ISSUE_OUTDATED_VWZIO_CSV,
    LPC_POWER_LIMIT_INACTIVE_SENTINEL,
    MANUFACTURER_VAILLANT,
    MAX_SLOTS_BY_TIMER_PREFIX,
    MESSAGE_ALIASES,
    MIXER_MODULE_VR70,
    MIXER_MODULE_VR71,
    OPTIONAL_ENERGY_POLL_INTERVAL_SECONDS,
    OPTIONAL_HMUX0_EXCLUSIVE_MESSAGES,
    OUTDOOR_B516_ENERGY_MESSAGES,
    OUTDOOR_CIRCUITS,
    PASSIVE_AUTO_ENABLE_UID_SUFFIXES,
    SCAN_ADDRESS_TO_DEVICE_KEY,
    SCAN_TOPIC_CIRCUITS,
    SENTINEL_COOLING_THRESHOLD,
    SET_CONFIRMATION_DELAY_SECONDS,
    SLOW_POLLING_WARNING_THRESHOLD_SECONDS,
    TCP_WRITE_MAX_ATTEMPTS,
    TCP_WRITE_RETRY_DELAYS,
    TCP_WRITE_TIMEOUT_SECONDS,
    TIMER_CIRCUIT_PREFIXES,
    TRANSIENT_EBUS_WRITE_ERRORS,
    UPSTREAM_DEFAULT_CSV_MESSAGES,
    VENTILATION_BOOST_DURATION_MINUTES,
    VR71_HYDRATION_MESSAGES,
    WEEKDAYS_LIST,
    resolve_heating_circuits,
    resolve_mixer_module,
)
from .controller_profiles import (
    VRC720_PROFILE,
    ControllerProfile,
    get_controller_profile_from_data,
    parse_controller_date_message,
)
from .ebusd_tcp import (
    LOOPBACK_HOSTS,
    async_check_hassio_seed_mqtt_cfg,
    async_open_ebusd_tcp_connection,
    async_probe_ebusd_tcp,
)
from .thermodynamics import (
    MIN_CUMULATIVE_ELECTRICAL_ENERGY_WH,
    calculate_combined_efficiency,
    calculate_combined_mode_energy,
    calculate_delta_t,
    calculate_live_cop,
    calculate_period_cop,
    calculate_system_total_energy,
    calculate_thermal_power,
)

_LOGGER = logging.getLogger(__name__)
_DEFERRED_RESTORE_END_ISO = datetime.fromtimestamp(0.0, tz=UTC).isoformat()
_EARLY_CANCEL_LIVE_FRESHNESS_SECONDS = 30.0
_EARLY_CANCEL_MAX_RETRIES = 6
_EARLY_CANCEL_RETRY_DELAY_SECONDS = 30.0

# Delay after eBUSd restart before re-hydrating still-missing entities (allows ~28s bus scan)
EBUSD_RESTART_REHYDRATION_DELAY_SECONDS = 35.0
HYDRATION_RETRY_DELAY_SECONDS = 25.0

# Post-`scan a2` info polling to wait for eBUSd to finish loading vaillant/a2.big00.csv (~5-6s)
BIG00_POST_SCAN_INFO_RETRIES = 5
BIG00_POST_SCAN_INFO_DELAY_SECONDS = 2.0

_HMU_SW902_COMPRESSOR_MESSAGES: frozenset[str] = frozenset(
    {"CompressorHc", "CompressorHwc", "CompressorCool"}
)

_OUTDOOR_B516_ENERGY_MESSAGES_LOWER: frozenset[str] = frozenset(
    m.lower() for m in OUTDOOR_B516_ENERGY_MESSAGES
)
_CUMULATIVE_B516_ENERGY_MESSAGES_LOWER: frozenset[str] = frozenset(
    {*_OUTDOOR_B516_ENERGY_MESSAGES_LOWER, "prenergysolartotal"}
)

_OUTDOOR_THERMO_TRIGGER_NAMES: tuple[str, ...] = (
    "rundataflowtemp",
    "rundatareturntemp",
    "status01",
    "rundataflowrate",
    "rundataelectricpowerconsumption",
    "powerstatus",
    "hmustatuscode",
    "prenergyelectrichc",
    "prenergyelectrichwc",
    "prenergyelectriccool",
    "prenergythermalhc",
    "prenergythermalhwc",
    "prenergythermalcool",
    "prenergyenvyieldhc",
    "prenergyenvyieldhwc",
    "prenergyenvyieldcool",
    "yieldhc",
    "yieldhwc",
    "yieldcooling",
    "cophc",
    "cophwc",
    "copcooling",
    "totalenergyusage",
    "flowpressure",
)

# Inputs in outdoor units (hmux0/hmu), controller (15.*), and vwzio that trigger recalculation of thermodynamic & energy sensors
THERMO_TRIGGER_MESSAGES: frozenset[tuple[str, str]] = frozenset(
    {(c, msg) for c in OUTDOOR_CIRCUITS for msg in _OUTDOOR_THERMO_TRIGGER_NAMES}
    | {
        (c, msg)
        for c in ALL_CONTROLLER_CIRCUITS
        for msg in ("prenergysumhc", "prenergysumhwc")
    }
    | {
        (c, msg)
        for c in HYDRAULIC_CIRCUITS
        for msg in (
            "powerstatus",
            "prenergyelectrichc",
            "prenergyelectrichwc",
            "prenergythermalhc",
            "prenergythermalhwc",
        )
    }
)

ACTIVE_COMPRESSOR_STATUSES: set[str] = {
    "heat_compressor_active",
    "hwc_compressor_active",
    "cool_compressor_active",
}


def parse_ebusd_payload(raw_payload: str) -> dict[str, Any]:
    """Parse an ebusd MQTT payload (with --mqttjson or plain text fallback).

    Rules from specification section 3.2:
    1. Attempt to parse raw_payload as JSON.
    2. If dict, extract v["value"] if isinstance(v, dict) and "value" in v, else v.
    3. If not valid JSON (or scalar JSON), return {"value": ...}.
    """
    stripped = raw_payload.strip()
    if not stripped:
        return {}

    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError):
        return {"value": stripped}

    if isinstance(parsed, dict):
        normalized: dict[str, Any] = {}
        for key, val in parsed.items():
            if isinstance(val, dict) and "value" in val:
                normalized[key] = val["value"]
            else:
                normalized[key] = val
        return normalized

    return {"value": parsed}


async def async_write_parameter_or_raise(
    coordinator: Any,
    circuit: str,
    message: str,
    value: Any,
) -> None:
    """Write a parameter via coordinator and raise HomeAssistantError on bus retry failure.

    Checks strictly against ``False`` (rather than falsiness) so test stubs
    returning ``None`` keep passing while real TCP retry exhaustion fails loudly.
    """
    if await coordinator.async_write_parameter(circuit, message, value) is False:
        raise HomeAssistantError(
            f"Failed to write {circuit}/{message}={value} to eBUS after retries."
        )


# Field layouts of multi-value write payloads ("a;b;c"). They mirror the field order of
# the 'w' lines in 15.bass3.csv and are used to apply the optimistic local update to the
# same named fields that ebusd publishes in its MQTT JSON (e.g. day/month/year).
DATE_WRITE_FIELDS: tuple[str, ...] = ("day", "month", "year")
TIME_WRITE_FIELDS: tuple[str, ...] = ("hours", "minutes", "seconds")
TIMER_WRITE_FIELDS: tuple[str, ...] = (
    "total_slots",
    "from_hour",
    "from_min",
    "to_hour",
    "to_min",
    "temp",
)


def _coerce_scalar(raw: Any) -> Any:
    """Convert a written payload token to int/float when numeric, else keep it as-is."""
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _multi_field_layout(
    message: str,
    current: dict[str, Any],
    *,
    timer_write_fields: tuple[str, ...] = TIMER_WRITE_FIELDS,
) -> tuple[str, ...] | None:
    """Return the ordered field names for a multi-value write of `message`."""
    if message in (
        "CoolingStartDate",
        "CoolingEndDate",
        "HolidayStartDate",
        "HolidayEndDate",
    ):
        return DATE_WRITE_FIELDS
    if message in ("HolidayStartTime", "HolidayEndTime"):
        return TIME_WRITE_FIELDS
    if "Timer_" in message and not message.endswith("_Slots"):
        return timer_write_fields
    # Generic fallback: reuse the field order already published by ebusd
    data_keys = tuple(k for k in current if k != "value")
    return data_keys or None


# Whitelist of writable parameters that have active read priority (r / r9) on eBUS.
# ONLY these parameters query physical bus hardware on confirmation /get.
# For all other writable parameters (passive 'u'), confirmation /get is NEVER sent,
# preventing eBUSd from echoing stale RAM cache over user input.
ACTIVE_READ_CONFIRMATION_MESSAGES: frozenset[tuple[str, str]] = frozenset(
    {
        (CIRCUIT_BASS3.lower(), "AdaptHeatCurve"),
        (CIRCUIT_BASS3.lower(), "AlternativePoint"),
        (CIRCUIT_BASS3.lower(), "BivalencePointHc"),
        (CIRCUIT_BASS3.lower(), "BivalencePointHwc"),
        (CIRCUIT_BASS3.lower(), "BufferChargeOffset"),
        (CIRCUIT_BASS3.lower(), "EmergencyFlowTempDesired"),
        (CIRCUIT_BASS3.lower(), "CoolingFlowTempDesiredMin"),
        (CIRCUIT_BASS3.lower(), "CylinderChargeHyst"),
        (CIRCUIT_BASS3.lower(), "CylinderChargeOffset"),
        (CIRCUIT_BASS3.lower(), "GlobalSystemOff"),
        (CIRCUIT_BASS3.lower(), "Hc1AutoOffMode"),
        (CIRCUIT_BASS3.lower(), "Hc1DewPointOffset"),
        (CIRCUIT_BASS3.lower(), "Hc1ExcessTemp"),
        (CIRCUIT_BASS3.lower(), "Hc1HeatCurve"),
        (CIRCUIT_BASS3.lower(), "Hc1MaxFlowTempDesired"),
        (CIRCUIT_BASS3.lower(), "Hc1MinFlowTempDesired"),
        (CIRCUIT_BASS3.lower(), "Hc1RoomTempSwitchOn"),
        (CIRCUIT_BASS3.lower(), "Hc1Status"),
        (CIRCUIT_BASS3.lower(), "Hc1SummerTempLimit"),
        (CIRCUIT_BASS3.lower(), "HwcLockTime"),
        (CIRCUIT_BASS3.lower(), "HwcMaxFlowTempDesired"),
        (CIRCUIT_BASS3.lower(), "HwcParallelLoading"),
        (CIRCUIT_BASS3.lower(), "MaxCylinderChargeTime"),
        (CIRCUIT_BASS3.lower(), "MaxRoomHumidity"),
        (CIRCUIT_BASS3.lower(), "PumpAdditionalTime"),
        (CIRCUIT_BASS3.lower(), "HolidayTemp"),
        (CIRCUIT_BASS3.lower(), "HolidayStartPeriod"),
        (CIRCUIT_BASS3.lower(), "HolidayEndPeriod"),
        (CIRCUIT_BASS3.lower(), "ManualCooling"),
        (CIRCUIT_BASS3.lower(), "Z1DayTemp"),
        (CIRCUIT_BASS3.lower(), "Z2DayTemp"),
        (CIRCUIT_BASS3.lower(), "Z3DayTemp"),
        (CIRCUIT_BASS3.lower(), "Z1ValveStatus"),
        *{
            (CIRCUIT_BASS3.lower(), f"Hc{z}{suffix}")
            for z in (2, 3)
            for suffix in (
                "AutoOffMode",
                "CoolingFlowTempDesiredMin",
                "DewPointOffset",
                "ExcessTemp",
                "HeatCurve",
                "MaxFlowTempDesired",
                "MinFlowTempDesired",
                "RoomTempSwitchOn",
                "Status",
                "SummerTempLimit",
            )
        },
        (CIRCUIT_BASS3.lower(), "Z2ValveStatus"),
        (CIRCUIT_BASS3.lower(), "Z3ValveStatus"),
    }
)


class SaunierGeniaCoordinator:
    """Central MQTT state manager, hydration scheduler, and COP calculator.

    Architectural design:
    - Physical eBUS runs at a slow 2400 baud (~240 bytes/second) half-duplex with CSMA/CD.
      Therefore, this coordinator strictly avoids aggressive continuous polling and instead
      favors passive listening (`u` broadcast/update messages) whenever possible.
    - Active polling is reserved for high-precision diagnostic and configuration registers.
    - Write commands apply optimistic local cache updates to ensure immediate UI feedback,
      with paced delays between consecutive physical bus operations to avoid collisions.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.hass = hass
        self.entry = entry

        # State storage indexed by (circuit_lower, message_name)
        self._state: dict[tuple[str, str], dict[str, Any]] = {}
        # Timestamps, monotonic live sequences, and provenance indexed by (circuit_lower, message_lower)
        self._message_timestamps: dict[tuple[str, str], float] = {}
        self._live_message_timestamps: dict[tuple[str, str], float] = {}
        self._live_update_counter: int = 0
        self._live_message_sequences: dict[tuple[str, str], int] = {}
        self._message_sources: dict[tuple[str, str], str] = {}
        # Case-insensitive index mapping (circuit_lower, message_lower) -> canonical message_name
        self._canonical_names: dict[tuple[str, str], str] = {}

        # Listeners indexed by (circuit_lower, message_lower)
        self._listeners: dict[tuple[str, str], list[Callable[[], None]]] = {}
        self._global_listeners: list[Callable[[], None]] = []

        # Subscriptions and background tasks cleanup callbacks
        self._mqtt_unsubs: list[CALLBACK_TYPE] = []
        self._hydration_timer_unsub: CALLBACK_TYPE | None = None
        self._hydration_retry_unsub: CALLBACK_TYPE | None = None
        self._ebusd_restart_rehydrate_unsub: CALLBACK_TYPE | None = None
        self._fallback_poll_unsub: CALLBACK_TYPE | None = None
        self._fallback_slow_poll_unsub: CALLBACK_TYPE | None = None
        self._optional_poll_counts: dict[tuple[str, str], int] = {}
        self._optional_energy_poll_unsub: CALLBACK_TYPE | None = None
        self._optional_energy_poll_task: asyncio.Task[None] | None = None
        self._optional_live_poll_counts: dict[tuple[str, str], int] = {}
        self._optional_live_poll_unsub: CALLBACK_TYPE | None = None
        self._optional_live_poll_task: asyncio.Task[None] | None = None
        self._auto_enabled_solar_messages: set[str] = set()
        self._auto_enabled_hydraulic_messages: set[str] = set()
        self._auto_enabled_fan2: bool = False
        self._ebusd_tcp_poll_unsub: CALLBACK_TYPE | None = None
        self._tcp_autodiscover_task: asyncio.Task[None] | None = None
        self._seed_check_task: asyncio.Task[None] | None = None
        self._resolved_tcp_host: str | None = None
        self._resolved_tcp_port: int | None = None
        self._tcp_autodiscover_attempted: bool = False
        self._last_ebusd_tcp_info_lines: list[str] = []
        self._last_big00_scan_mono: float = 0.0
        self._big00_was_scanned: bool = False
        self._big00_scan_failures: int = 0
        self._external_sweep_canaries: dict[tuple[str, str], list[float]] = {}
        self._self_requested_canaries: dict[tuple[str, str], float] = {}
        self._hassio_seed_mqtt_enabled: bool | None = None
        self._last_seed_check_mono: float = 0.0
        self._unloaded: bool = False
        self._hydration_task: asyncio.Task[None] | None = None
        self._pending_get_unsubs: dict[tuple[str, str], CALLBACK_TYPE] = {}

        # eBUS bus health & adapter telemetry diagnostics (RX/TX watchdog + TCP metrics)
        self._ebus_last_rx_live_mono: float | None = None
        self._ebus_r1_first_live_mono: float | None = None
        self._ebus_last_tx_r1_live_mono: float | None = None
        self._ebus_r1_seen_live: bool = False
        self._ebus_tx_error_count: int = 0
        self._ebus_consecutive_tx_write_failures: int = 0
        self._ebus_last_tx_error: str | None = None
        self._ebus_last_tx_error_mono: float | None = None
        self._ebus_last_tx_error_time: str | None = None
        self._ebus_max_arbitration_us: int | None = None
        self._ebus_max_symbol_latency_ms: int | None = None
        self._ebus_poll_count: int | None = None
        self._last_emitted_ebus_health: str | None = None

        # Thermodynamic calculation state
        self.last_active_cop: float | None = None

        # Smart Forced DHW Boost state
        self._saved_dhw_target_temp: float | None = None
        self._dhw_boost_goal_temp: float | None = None
        self._dhw_boost_active: bool = False
        self._dhw_boost_started_at: float = 0.0
        self._dhw_boost_started_ts: float | None = None
        self._dhw_boost_end_time: datetime | None = None
        self._dhw_boost_seen_load: bool = False
        self._dhw_boost_timeout_unsub: CALLBACK_TYPE | None = None
        self._dhw_boost_restore_unsub: CALLBACK_TYPE | None = None
        self._pending_dhw_boost_restore: bool = False
        self._dhw_boost_lock: asyncio.Lock = asyncio.Lock()
        self._dhw_boost_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}_{entry.entry_id}_dhw_boost"
        )

        # Custom cooling season window state
        self._custom_cooling_start_date: str | None = None
        self._custom_cooling_end_date: str | None = None

        # Preselected / pending holiday mode parameters
        self._preselected_holiday_start_datetime: datetime | None = None
        self._preselected_holiday_end_datetime: datetime | None = None

        # Pre-veto operating mode memory (to restore 'off' when heating veto ends)
        self._pre_veto_opmode: str | None = None
        self._heating_veto_end_time: datetime | None = None
        self._heating_veto_unsub: CALLBACK_TYPE | None = None
        self._heating_veto_restore_unsub: CALLBACK_TYPE | None = None
        self._pending_heating_veto_restore: bool = False
        self._heating_veto_activating: bool = False
        self._heating_veto_started_mono: float = 0.0
        self._last_heating_veto_duration: float | None = None
        self._last_z1_sfmode_sync_time: float = -30.0
        self._heating_veto_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}_{entry.entry_id}_heating_veto"
        )
        self._z_pre_veto_opmode: dict[int, str | None] = {2: None, 3: None}
        self._z_heating_veto_end_time: dict[int, datetime | None] = {2: None, 3: None}
        self._z_heating_veto_unsub: dict[int, CALLBACK_TYPE | None] = {2: None, 3: None}
        self._z_heating_veto_restore_unsub: dict[int, CALLBACK_TYPE | None] = {
            2: None,
            3: None,
        }
        self._z_pending_heating_veto_restore: dict[int, bool] = {2: False, 3: False}
        self._z_heating_veto_activating: dict[int, bool] = {2: False, 3: False}
        self._z_heating_veto_started_mono: dict[int, float] = {2: 0.0, 3: 0.0}
        self._z_last_heating_veto_duration: dict[int, float | None] = {2: None, 3: None}
        self._hv_ha_early_cancel: dict[int, bool] = {1: False, 2: False, 3: False}
        self._hv_ha_target_temp: dict[int, float | None] = {1: None, 2: None, 3: None}
        self._hv_ha_early_cancel_attempts: dict[int, int] = {1: 0, 2: 0, 3: 0}
        self._hv_ha_seen_live_veto: dict[int, bool] = {1: False, 2: False, 3: False}
        self._hv_ha_early_cancel_running: dict[int, bool] = {
            1: False,
            2: False,
            3: False,
        }
        self._z_last_sfmode_sync_time: dict[int, float] = {2: -30.0, 3: -30.0}
        self._z_heating_veto_stores: dict[int, Store[dict[str, Any]]] = {
            z: Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_heating_veto_z{z}")
            for z in (2, 3)
        }

        # Intensive ventilation boost countdown state (30-minute fixed timer)
        self._ventilation_end_time: datetime | None = None
        self._ventilation_ha_activated_mono: float = 0.0
        self._ventilation_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}_{entry.entry_id}_ventilation"
        )

        # Configured heating boost delta in °C (default +3.0 °C)
        self._quick_veto_boost_delta: float = DEFAULT_QUICK_VETO_BOOST_DELTA

        # Configured cooling boost delta in °C (default 2.0 °C) and cooling veto state
        self._cooling_quick_veto_boost_delta: float = (
            DEFAULT_COOLING_QUICK_VETO_BOOST_DELTA
        )
        self._cooling_veto_unsub: CALLBACK_TYPE | None = None
        self._cooling_veto_get_unsub: CALLBACK_TYPE | None = None
        self._cooling_veto_restore_unsub: CALLBACK_TYPE | None = None
        self._pre_cooling_veto_opmode: str | None = None
        self._pre_cooling_veto_temp: float | None = None
        self._cooling_veto_active_temp: float | None = None
        self._cooling_veto_end_time: datetime | None = None
        self._pending_cooling_veto_restore: bool = False
        self._cooling_veto_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}_{entry.entry_id}_cooling_veto"
        )
        self._z_cooling_veto_unsub: dict[int, CALLBACK_TYPE | None] = {2: None, 3: None}
        self._z_cooling_veto_get_unsub: dict[int, CALLBACK_TYPE | None] = {
            2: None,
            3: None,
        }
        self._z_cooling_veto_restore_unsub: dict[int, CALLBACK_TYPE | None] = {
            2: None,
            3: None,
        }
        self._z_pre_cooling_veto_opmode: dict[int, str | None] = {2: None, 3: None}
        self._z_pre_cooling_veto_temp: dict[int, float | None] = {2: None, 3: None}
        self._z_cooling_veto_active_temp: dict[int, float | None] = {2: None, 3: None}
        self._z_cooling_veto_end_time: dict[int, datetime | None] = {2: None, 3: None}
        self._z_pending_cooling_veto_restore: dict[int, bool] = {2: False, 3: False}
        self._z_cooling_veto_stores: dict[int, Store[dict[str, Any]]] = {
            z: Store(hass, 1, f"{DOMAIN}_{entry.entry_id}_cooling_veto_z{z}")
            for z in (2, 3)
        }

        # Controller family profile (strictly isolated VRC 720 vs VRC 700)
        self._controller_profile: ControllerProfile = get_controller_profile_from_data(
            entry.data
        )

        # Passive hardware and software version detection from ebusd scan.*
        self._device_versions: dict[str, dict[str, str | None]] = {
            k: dict(v) for k, v in DEFAULT_DEVICE_VERSIONS.items()
        }
        if self._controller_profile.is_vrc700:
            # Never inherit VRC 720 placeholder SW/HW (0708/4304) on VRC 700 entries
            self._device_versions[DEVICE_CLIMATE_CONTROLLER] = {
                "sw": None,
                "hw": None,
            }
        # Confirmed outdoor unit SW version from scan.08 or TCP info (excludes default placeholder)
        self._detected_outdoor_sw: str | None = None
        # Addresses already queried with TCP `read -c scan.<addr> id` in this session
        self._tcp_scan_id_attempted_addrs: set[str] = set()

        # Root outdoor device registry ID for child device topology (via_device_id)
        self._outdoor_device_id: str | None = None

        # Active controller circuit name ('700' on VRC 700; 'basv3'/'bass3' on VRC 720)
        if self._controller_profile.is_vrc700:
            self._active_controller_circuit: str = CIRCUIT_700
        else:
            self._active_controller_circuit = (
                CIRCUIT_BASV3
                if self.manufacturer == MANUFACTURER_VAILLANT
                else CIRCUIT_BASS3
            )
        self._live_controller_circuit_seen: bool = False
        self._vrc700_cooling_season_latched: bool = False
        self._last_ebusd_uptime: float | None = None
        self._last_ebusd_running: bool | None = None

        # Active outdoor unit circuit name ('hmux0' or 'hmu')
        self._active_outdoor_circuit: str = CIRCUIT_HMUX0

        # Direct (non-mirrored) controller messages observed per physical circuit
        self._direct_controller_messages: dict[str, set[str]] = {}

        # Active hydraulic interface circuit name ('vwzio', 'vwz', or 'vwz00')
        self._active_hydraulic_circuit: str = CIRCUIT_VWZIO

        # Initial hydration state tracking
        self._initial_hydration_started: bool = False

        # Pending hydration queue for dynamic re-evaluation on circuit change
        self._pending_hydration: list[tuple[str, str]] = []

        # Active Home Assistant Repair issues (issue_registry)
        self._active_repair_issues: set[str] = set()
        self._cleared_repair_issues: set[str] = set()
        self._missing_controller_registers: set[str] = set()
        self._missing_outdoor_silent_circuits: set[str] = set()
        self._active_poll_legacy_outdoor_circuits: set[str] = set()
        self._missing_hmux0_registers: set[str] = set()
        self._missing_hmu_registers: set[str] = set()
        self._missing_vwzio_registers: set[str] = set()
        self._outdoor_b516_energy_detected: bool = False
        self._outdoor_b516_energy_unsupported: bool = False
        self._outdoor_b516_probe_pending: bool = False
        self._outdoor_b516_probe_transient_failure: bool = False
        self._outdoor_b516_probe_retries: int = 0
        self._legacy_hmu_field_circuits: set[str] = set()
        self._legacy_vwzio_active_poll: bool = False
        self._last_err_responses: dict[
            tuple[str, str], tuple[float, dict[str, Any]]
        ] = {}
        # Deterministic firmware-unsupported registers (ERR: invalid position)
        # skipped on periodic fallback polls to prevent log spam and wasted bus traffic.
        self._unsupported_bus_messages: set[tuple[str, str]] = set()
        self._entry_data_snapshot: dict[str, Any] = dict(entry.data)

        # Silence watchdog and last telemetry timestamp
        self._last_telemetry_time: float | None = None
        self._last_ebus_operational: bool = False
        self._ebus_offline_since: float | None = None
        self._ebus_offline_alert_unsub: CALLBACK_TYPE | None = None
        self._watchdog_unsub: CALLBACK_TYPE | None = None
        self._last_watchdog_elec_power: float | None = None
        self._last_watchdog_date: date = dt_util.now().date()
        self._last_power_consumption_receive_time: float | None = None

        # Lock to serialize multi-slot weekly timer operations and prevent bus collisions
        self.timer_write_lock: asyncio.Lock = asyncio.Lock()

        # Confirmed eBUSd TCP socket availability for acknowledged write-with-retry
        self._tcp_write_available: bool = False

    # -------------------------------------------------------------------------
    # Configuration & Options Properties
    # -------------------------------------------------------------------------

    @property
    def mqtt_prefix(self) -> str:
        """Return configured MQTT topic prefix without trailing slash."""
        prefix = self.entry.data.get(CONF_MQTT_PREFIX, DEFAULT_MQTT_PREFIX)
        return str(prefix).strip().rstrip("/") or DEFAULT_MQTT_PREFIX

    @property
    def manufacturer(self) -> str:
        """Return configured manufacturer (Saunier Duval or Vaillant)."""
        return str(self.entry.data.get(CONF_MANUFACTURER, DEFAULT_MANUFACTURER))

    @property
    def outdoor_model(self) -> str:
        """Return configured outdoor heat pump model."""
        return str(self.entry.data.get(CONF_OUTDOOR_MODEL, DEFAULT_OUTDOOR_MODEL))

    @property
    def indoor_model(self) -> str:
        """Return configured indoor hydraulic interface model."""
        return str(self.entry.data.get(CONF_INDOOR_MODEL, DEFAULT_INDOOR_MODEL))

    @property
    def controller_profile(self) -> ControllerProfile:
        """Return the immutable ControllerProfile for this entry."""
        return self._controller_profile

    @property
    def controller_circuits(self) -> tuple[str, ...]:
        """Return the isolated tuple of physical eBUS circuits owned by this controller profile."""
        return self._controller_profile.controller_circuits

    @property
    def _controller_state_targets(self) -> tuple[str, ...]:
        """Return circuits mirrored in _state/listeners for controller telemetry and optimistic writes."""
        if CIRCUIT_BASS3 in self.controller_circuits:
            return self.controller_circuits
        return (*self.controller_circuits, CIRCUIT_BASS3)

    @property
    def active_controller_circuit(self) -> str:
        """Return active eBUS circuit name for the system controller."""
        return self._active_controller_circuit

    @property
    def active_outdoor_circuit(self) -> str:
        """Return active eBUS circuit name for the outdoor heat pump ('hmux0' or 'hmu')."""
        return self._active_outdoor_circuit

    @property
    def active_hydraulic_circuit(self) -> str:
        """Return active eBUS circuit name for the hydraulic interface ('vwzio', 'vwz', or 'vwz00')."""
        return self._active_hydraulic_circuit

    @property
    def has_wireless_room_unit(self) -> bool:
        """Return True if wireless room thermostat (04.netx3) is enabled."""
        return bool(
            self.entry.data.get(
                CONF_HAS_WIRELESS_ROOM_UNIT, DEFAULT_HAS_WIRELESS_ROOM_UNIT
            )
        )

    @property
    def has_migo_link(self) -> bool:
        """Return True if MiGo Link (f1) gateway is active on the eBUS."""
        return bool(self.entry.data.get(CONF_HAS_MIGO_LINK, DEFAULT_HAS_MIGO_LINK))

    @property
    def mixer_module(self) -> str:
        """Return configured mixer / expansion module ('none', 'vr_70', 'vr_71')."""
        return resolve_mixer_module(self.entry.data)

    @property
    def has_vr70(self) -> bool:
        """Return True if a VR 70 mixer / expansion module (52.vr_70) is enabled."""
        return self.mixer_module == MIXER_MODULE_VR70

    @property
    def has_vr71(self) -> bool:
        """Return True if a VR 71 mixer / expansion module (26.vr_71) is enabled."""
        return self.mixer_module == MIXER_MODULE_VR71

    @property
    def has_mixer_module(self) -> bool:
        """Return True if either a VR 70 or VR 71 mixer module is enabled."""
        return self.has_vr70 or self.has_vr71

    @property
    def has_ebus_dhw_tank(self) -> bool:
        """Return True if an optional eBUS DHW cylinder (a2.big00) is enabled."""
        return bool(
            self.entry.data.get(CONF_HAS_EBUS_DHW_TANK, DEFAULT_HAS_EBUS_DHW_TANK)
        )

    @property
    def heating_circuits(self) -> int:
        """Return the configured number of active heating circuits / zones (1..3)."""
        return resolve_heating_circuits(self.entry.data)

    def has_zone(self, zone: int) -> bool:
        """Return True if the specified heating zone (1..3) is enabled."""
        return 1 <= zone <= self.heating_circuits

    @property
    def force_dhw_boost(self) -> bool:
        """Return True if Smart Forced DHW Boost algorithm is enabled."""
        return bool(
            self.entry.options.get(CONF_FORCE_DHW_BOOST, DEFAULT_FORCE_DHW_BOOST)
        )

    @property
    def auto_cooling_lock_bypass(self) -> bool:
        """Return True if Lock 1 (CoolingEndDate=01;01;99) opens automatically on COOL."""
        return bool(
            self.entry.options.get(
                CONF_AUTO_COOLING_LOCK_BYPASS, DEFAULT_AUTO_COOLING_LOCK_BYPASS
            )
        )

    @property
    def is_defrost_active(self) -> bool | None:
        """Return True if outdoor unit defrost/deicing is active, False if not, None if unhydrated.

        Combines four independent signals so simultaneous lower-numbered HMUStatusCode entries
        (e.g. S.272 pushing S.516 '04 02' into slot 2 of b5 03 00 03) never mask an active defrost:
        1. HMUStatusCode slot 1 ('deicing', 'deicing_active', '516')
        2. HMUStatusCode slots 2..5 hex payload containing little-endian UIN 516 ('0402')
        3. PowerStatus (b5 16 /14) mode 'defrost' / '4'
        4. StateCompressor (b5 11 00) mode_flags == 110 (0x6e)
        """
        status = self.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status")
        if status is not None and status.strip().lower() in (
            "deicing",
            "deicing_active",
            "516",
        ):
            return True

        raw_slots = self.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "data")
        if raw_slots:
            compact = "".join(raw_slots.split()).lower()
            if len(compact) >= 4:
                for idx in range(0, len(compact) - 3, 4):
                    if compact[idx : idx + 4] == "0402":
                        return True

        power_status = self.get_str(CIRCUIT_HMUX0, "PowerStatus", "status")
        if power_status is not None and power_status.strip().lower() in (
            "defrost",
            "4",
        ):
            return True

        comp_mode = self.get_int(CIRCUIT_HMUX0, "StateCompressor", "mode_flags")
        if comp_mode == 110:
            return True

        if status is not None or power_status is not None or comp_mode is not None:
            return False
        return None

    @property
    def is_ebus_operational(self) -> bool:
        """Return True if eBUS communication is operational.

        1. If ebusd publishes 'global/signal' or 'global/running' and it is explicitly false/0/off/no, return False.
        2. If no telemetry has been received yet (_state is empty), return False.
        3. If communication silence timeout (EBUSD_TRAFFIC_TIMEOUT_SECONDS) is exceeded, return False.
        4. If state contains no telemetry from actual heating/heat pump circuits (only metadata like version), return False.
        5. Otherwise, return True.
        """
        for circuit_msg in ("signal", "running"):
            val = self.get_str(CIRCUIT_GLOBAL, circuit_msg)
            if val is not None and val.lower() in ("false", "0", "no", "off"):
                return False

        if not self._state:
            return False

        if (
            self._last_telemetry_time is not None
            and (time.monotonic() - self._last_telemetry_time)
            > EBUSD_TRAFFIC_TIMEOUT_SECONDS
        ):
            return False

        # Require actual equipment telemetry or explicit positive signal from ebusd
        has_equipment_telemetry = any(
            c in OUTDOOR_CIRCUITS
            or c in self.controller_circuits
            or c
            in (
                *HYDRAULIC_CIRCUITS,
                CIRCUIT_VR70,
                CIRCUIT_VR71,
                CIRCUIT_BIG00,
                CIRCUIT_NETX3,
                CIRCUIT_NETX3_ALT,
                CIRCUIT_BROADCAST,
            )
            for c, _ in self._state
        )
        if not has_equipment_telemetry:
            running_val = self.get_str(CIRCUIT_GLOBAL, "running")
            signal_val = self.get_str(CIRCUIT_GLOBAL, "signal")
            has_positive_daemon = (
                running_val is not None
                and running_val.lower() in ("true", "1", "yes", "on")
            ) or (
                signal_val is not None
                and signal_val.lower() in ("true", "1", "yes", "on")
            )
            if not has_positive_daemon:
                return False

        return True

    @property
    def fallback_poll_interval(self) -> int:
        """Return fallback poll interval in seconds when fallback/supplementary polling is active."""
        return int(
            self.entry.options.get(
                CONF_FALLBACK_POLL_INTERVAL, DEFAULT_FALLBACK_POLL_INTERVAL
            )
        )

    @property
    def poll_outdoor_stats_with_gateway(self) -> bool:
        """Return True when opt-in supplementary outdoor/hydraulic polling is enabled alongside a cloud gateway."""
        return bool(
            self.entry.options.get(
                CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY,
                DEFAULT_POLL_OUTDOOR_STATS_WITH_GATEWAY,
            )
        )

    @property
    def is_ebusd_tcp_enabled(self) -> bool:
        """Return True if advanced eBUSd TCP connection is enabled."""
        if self._resolved_tcp_host is not None and not self._is_tcp_option_configured():
            return True
        return bool(
            self.entry.options.get(CONF_ENABLE_EBUSD_TCP, DEFAULT_ENABLE_EBUSD_TCP)
        )

    @property
    def ebusd_tcp_host(self) -> str:
        """Return configured or auto-discovered eBUSd TCP host."""
        configured = str(
            self.entry.options.get(CONF_EBUSD_TCP_HOST, DEFAULT_EBUSD_TCP_HOST)
        ).strip()
        if self._resolved_tcp_host and configured in ("", *LOOPBACK_HOSTS):
            return self._resolved_tcp_host
        return configured

    @property
    def ebusd_tcp_port(self) -> int:
        """Return configured or auto-discovered eBUSd TCP port."""
        configured = int(
            self.entry.options.get(CONF_EBUSD_TCP_PORT, DEFAULT_EBUSD_TCP_PORT)
        )
        if (
            self._resolved_tcp_port is not None
            and self._resolved_tcp_host is not None
            and str(
                self.entry.options.get(CONF_EBUSD_TCP_HOST, DEFAULT_EBUSD_TCP_HOST)
            ).strip()
            in ("", *LOOPBACK_HOSTS)
        ):
            return self._resolved_tcp_port
        return configured

    def _is_tcp_option_configured(self) -> bool:
        """Return True if CONF_ENABLE_EBUSD_TCP was explicitly saved in entry options."""
        return CONF_ENABLE_EBUSD_TCP in self.entry.options

    def _get_device_registry_entry(self, dev_reg: Any, device_key: str) -> Any:
        """Look up a DeviceEntry for device_key scoped to this config entry."""
        entry_id = self.entry.entry_id
        identifier = (DOMAIN, f"{entry_id}_{device_key}")
        if hasattr(dev_reg, "async_get_device_by_identifier"):
            return dev_reg.async_get_device_by_identifier(identifier, entry_id)
        return dev_reg.async_get_device(identifiers={identifier})

    @property
    def outdoor_device_id(self) -> str | None:
        """Return the internal Home Assistant Device Registry ID for the outdoor unit."""
        if self._outdoor_device_id:
            return self._outdoor_device_id
        if not self.hass:
            return None
        from homeassistant.helpers import device_registry as dr

        dev_reg = dr.async_get(self.hass)
        device = self._get_device_registry_entry(dev_reg, DEVICE_OUTDOOR_UNIT)
        if device:
            self._outdoor_device_id = device.id
            return device.id
        return None

    def set_outdoor_device_id(self, device_id: str | None) -> None:
        """Set the internal Device Registry ID for the outdoor unit."""
        self._outdoor_device_id = device_id

    @property
    def saved_dhw_target_temp(self) -> float | None:
        """Return original DHW target temperature saved before a forced boost."""
        return self._saved_dhw_target_temp

    @property
    def dhw_boost_forced_active(self) -> bool:
        """Return True if a forced DHW boost setpoint elevation is currently active."""
        return self._dhw_boost_active

    @property
    def pending_dhw_boost_restore(self) -> bool:
        """Return True if an expired forced DHW boost is awaiting bus restoration."""
        return self._pending_dhw_boost_restore

    @property
    def pending_heating_veto_restore(self) -> bool:
        """Return True if an expired heating quick veto from 'off' is awaiting restoration."""
        return self._pending_heating_veto_restore

    @property
    def pending_cooling_veto_restore(self) -> bool:
        """Return True if an expired cooling quick veto is awaiting bus restoration."""
        return self._pending_cooling_veto_restore

    def is_pending_heating_veto_restore(self, zone: int = 1) -> bool:
        """Return True if an expired heating quick veto from 'off' is awaiting restoration on zone."""
        return self._get_hv_pending_restore(zone)

    def is_pending_cooling_veto_restore(self, zone: int = 1) -> bool:
        """Return True if an expired cooling quick veto is awaiting bus restoration on zone."""
        return self._get_cv_pending_restore(zone)

    def is_heating_veto_tracked(self, zone: int = 1) -> bool:
        """Return True if coordinator has an active heating quick veto software deadline for zone."""
        return self._get_hv_end_time(zone) is not None

    def _get_hv_pre_opmode(self, zone: int) -> str | None:
        return self._pre_veto_opmode if zone == 1 else self._z_pre_veto_opmode.get(zone)

    def _set_hv_pre_opmode(self, zone: int, val: str | None) -> None:
        if zone == 1:
            self._pre_veto_opmode = val
        else:
            self._z_pre_veto_opmode[zone] = val

    def _get_hv_end_time(self, zone: int) -> datetime | None:
        return (
            self._heating_veto_end_time
            if zone == 1
            else self._z_heating_veto_end_time.get(zone)
        )

    def _set_hv_end_time(self, zone: int, val: datetime | None) -> None:
        if zone == 1:
            self._heating_veto_end_time = val
        else:
            self._z_heating_veto_end_time[zone] = val

    def _get_hv_unsub(self, zone: int) -> CALLBACK_TYPE | None:
        return (
            self._heating_veto_unsub
            if zone == 1
            else self._z_heating_veto_unsub.get(zone)
        )

    def _set_hv_unsub(self, zone: int, val: CALLBACK_TYPE | None) -> None:
        if zone == 1:
            self._heating_veto_unsub = val
        else:
            self._z_heating_veto_unsub[zone] = val

    def _get_hv_restore_unsub(self, zone: int) -> CALLBACK_TYPE | None:
        return (
            self._heating_veto_restore_unsub
            if zone == 1
            else self._z_heating_veto_restore_unsub.get(zone)
        )

    def _set_hv_restore_unsub(self, zone: int, val: CALLBACK_TYPE | None) -> None:
        if zone == 1:
            self._heating_veto_restore_unsub = val
        else:
            self._z_heating_veto_restore_unsub[zone] = val

    def _get_hv_pending_restore(self, zone: int) -> bool:
        return (
            self._pending_heating_veto_restore
            if zone == 1
            else bool(self._z_pending_heating_veto_restore.get(zone, False))
        )

    def _set_hv_pending_restore(self, zone: int, val: bool) -> None:
        if zone == 1:
            self._pending_heating_veto_restore = val
        else:
            self._z_pending_heating_veto_restore[zone] = val

    def _get_hv_activating(self, zone: int) -> bool:
        return (
            self._heating_veto_activating
            if zone == 1
            else bool(self._z_heating_veto_activating.get(zone, False))
        )

    def _set_hv_activating(self, zone: int, val: bool) -> None:
        if zone == 1:
            self._heating_veto_activating = val
        else:
            self._z_heating_veto_activating[zone] = val

    def _get_hv_started_mono(self, zone: int) -> float:
        return (
            self._heating_veto_started_mono
            if zone == 1
            else self._z_heating_veto_started_mono.get(zone, 0.0)
        )

    def _set_hv_started_mono(self, zone: int, val: float) -> None:
        if zone == 1:
            self._heating_veto_started_mono = val
        else:
            self._z_heating_veto_started_mono[zone] = val

    def _get_hv_last_duration(self, zone: int) -> float | None:
        return (
            self._last_heating_veto_duration
            if zone == 1
            else self._z_last_heating_veto_duration.get(zone)
        )

    def _set_hv_last_duration(self, zone: int, val: float | None) -> None:
        if zone == 1:
            self._last_heating_veto_duration = val
        else:
            self._z_last_heating_veto_duration[zone] = val

    def _get_hv_ha_early_cancel(self, zone: int) -> bool:
        return bool(self._hv_ha_early_cancel.get(zone, False))

    def _set_hv_ha_early_cancel(self, zone: int, val: bool) -> None:
        self._hv_ha_early_cancel[zone] = bool(val)

    def _get_hv_ha_target_temp(self, zone: int) -> float | None:
        return self._hv_ha_target_temp.get(zone)

    def _set_hv_ha_target_temp(self, zone: int, val: float | None) -> None:
        self._hv_ha_target_temp[zone] = val

    def _get_hv_ha_early_cancel_attempts(self, zone: int) -> int:
        return int(self._hv_ha_early_cancel_attempts.get(zone, 0))

    def _set_hv_ha_early_cancel_attempts(self, zone: int, val: int) -> None:
        self._hv_ha_early_cancel_attempts[zone] = max(0, int(val))

    def _get_hv_ha_seen_live_veto(self, zone: int) -> bool:
        return bool(self._hv_ha_seen_live_veto.get(zone, False))

    def _set_hv_ha_seen_live_veto(self, zone: int, val: bool) -> None:
        self._hv_ha_seen_live_veto[zone] = bool(val)

    @callback
    def _disarm_ha_early_cancel(
        self,
        zone: int,
        *,
        clear_end_time: bool = True,
        persist_clear: bool = True,
    ) -> None:
        """Disarm HA early software cancellation and cancel any active/retry timers."""
        self._set_hv_ha_early_cancel(zone, False)
        self._set_hv_ha_target_temp(zone, None)
        self._set_hv_ha_early_cancel_attempts(zone, 0)
        self._set_hv_ha_seen_live_veto(zone, False)
        hv_unsub = self._get_hv_unsub(zone)
        if hv_unsub is not None:
            hv_unsub()
            self._set_hv_unsub(zone, None)
        restore_unsub = self._get_hv_restore_unsub(zone)
        if restore_unsub is not None:
            restore_unsub()
            self._set_hv_restore_unsub(zone, None)
        if clear_end_time:
            self._set_hv_end_time(zone, None)
            self._set_hv_last_duration(zone, None)
            self._set_hv_pending_restore(zone, False)
        if persist_clear:
            self.hass.async_create_task(self._async_save_heating_veto_state(zone=zone))
        self._notify_zone_veto_remaining(zone)

    def set_ha_quick_veto_target_temp_for_write(
        self, zone: int, temp_val: float
    ) -> float | None:
        """Pre-update expected HA early-cancel target temp before writing Z{n}QuickVetoTemp."""
        if not self._get_hv_ha_early_cancel(zone):
            return None
        prev = self._get_hv_ha_target_temp(zone)
        self._set_hv_ha_target_temp(zone, round(float(temp_val), 1))
        return prev

    def restore_ha_quick_veto_target_temp(
        self, zone: int, prev_temp: float | None
    ) -> None:
        """Restore previous HA early-cancel target temp after a failed write."""
        if self._get_hv_ha_early_cancel(zone) and prev_temp is not None:
            self._set_hv_ha_target_temp(zone, prev_temp)

    async def async_persist_ha_quick_veto_target_temp(
        self, zone: int, temp_val: float
    ) -> None:
        """Update and persist HA early-cancel target temp after a successful write."""
        if self._get_hv_ha_early_cancel(zone):
            self._set_hv_ha_target_temp(zone, round(float(temp_val), 1))
            await self._async_save_heating_veto_state(zone=zone)

    def update_ha_quick_veto_target_temp(self, zone: int, temp_val: float) -> None:
        """Keep HA early-cancel target temperature aligned when HA updates an active boost."""
        if self._get_hv_ha_early_cancel(zone):
            self._set_hv_ha_target_temp(zone, round(float(temp_val), 1))
            if hasattr(self, "hass") and self.hass is not None:
                self.hass.async_create_task(
                    self._async_save_heating_veto_state(zone=zone)
                )

    def _get_last_sfmode_sync_time(self, zone: int) -> float:
        return (
            self._last_z1_sfmode_sync_time
            if zone == 1
            else self._z_last_sfmode_sync_time.get(zone, -30.0)
        )

    def _set_last_sfmode_sync_time(self, zone: int, val: float) -> None:
        if zone == 1:
            self._last_z1_sfmode_sync_time = val
        else:
            self._z_last_sfmode_sync_time[zone] = val

    def _get_hv_store(self, zone: int) -> Store[dict[str, Any]]:
        return (
            self._heating_veto_store if zone == 1 else self._z_heating_veto_stores[zone]
        )

    def _get_cv_unsub(self, zone: int) -> CALLBACK_TYPE | None:
        return (
            self._cooling_veto_unsub
            if zone == 1
            else self._z_cooling_veto_unsub.get(zone)
        )

    def _set_cv_unsub(self, zone: int, val: CALLBACK_TYPE | None) -> None:
        if zone == 1:
            self._cooling_veto_unsub = val
        else:
            self._z_cooling_veto_unsub[zone] = val

    def _get_cv_get_unsub(self, zone: int) -> CALLBACK_TYPE | None:
        return (
            self._cooling_veto_get_unsub
            if zone == 1
            else self._z_cooling_veto_get_unsub.get(zone)
        )

    def _set_cv_get_unsub(self, zone: int, val: CALLBACK_TYPE | None) -> None:
        if zone == 1:
            self._cooling_veto_get_unsub = val
        else:
            self._z_cooling_veto_get_unsub[zone] = val

    def _get_cv_restore_unsub(self, zone: int) -> CALLBACK_TYPE | None:
        return (
            self._cooling_veto_restore_unsub
            if zone == 1
            else self._z_cooling_veto_restore_unsub.get(zone)
        )

    def _set_cv_restore_unsub(self, zone: int, val: CALLBACK_TYPE | None) -> None:
        if zone == 1:
            self._cooling_veto_restore_unsub = val
        else:
            self._z_cooling_veto_restore_unsub[zone] = val

    def _get_cv_pre_opmode(self, zone: int) -> str | None:
        return (
            self._pre_cooling_veto_opmode
            if zone == 1
            else self._z_pre_cooling_veto_opmode.get(zone)
        )

    def _set_cv_pre_opmode(self, zone: int, val: str | None) -> None:
        if zone == 1:
            self._pre_cooling_veto_opmode = val
        else:
            self._z_pre_cooling_veto_opmode[zone] = val

    def _get_cv_pre_temp(self, zone: int) -> float | None:
        return (
            self._pre_cooling_veto_temp
            if zone == 1
            else self._z_pre_cooling_veto_temp.get(zone)
        )

    def _set_cv_pre_temp(self, zone: int, val: float | None) -> None:
        if zone == 1:
            self._pre_cooling_veto_temp = val
        else:
            self._z_pre_cooling_veto_temp[zone] = val

    def _get_cv_active_temp(self, zone: int) -> float | None:
        return (
            self._cooling_veto_active_temp
            if zone == 1
            else self._z_cooling_veto_active_temp.get(zone)
        )

    def _set_cv_active_temp(self, zone: int, val: float | None) -> None:
        if zone == 1:
            self._cooling_veto_active_temp = val
        else:
            self._z_cooling_veto_active_temp[zone] = val

    def _get_cv_end_time(self, zone: int) -> datetime | None:
        return (
            self._cooling_veto_end_time
            if zone == 1
            else self._z_cooling_veto_end_time.get(zone)
        )

    def _set_cv_end_time(self, zone: int, val: datetime | None) -> None:
        if zone == 1:
            self._cooling_veto_end_time = val
        else:
            self._z_cooling_veto_end_time[zone] = val

    def _get_cv_pending_restore(self, zone: int) -> bool:
        return (
            self._pending_cooling_veto_restore
            if zone == 1
            else bool(self._z_pending_cooling_veto_restore.get(zone, False))
        )

    def _set_cv_pending_restore(self, zone: int, val: bool) -> None:
        if zone == 1:
            self._pending_cooling_veto_restore = val
        else:
            self._z_pending_cooling_veto_restore[zone] = val

    def _get_cv_store(self, zone: int) -> Store[dict[str, Any]]:
        return (
            self._cooling_veto_store if zone == 1 else self._z_cooling_veto_stores[zone]
        )

    def _notify_zone_veto_remaining(self, zone: int = 1) -> None:
        """Notify Quick Veto remaining time listeners for the target zone."""
        if zone == 1:
            self._async_notify_message_listeners(CALC_CIRCUIT, "QuickVetoRemaining")
        else:
            self._async_notify_message_listeners(
                CALC_CIRCUIT, f"Z{zone}QuickVetoRemaining"
            )
            self._async_notify_message_listeners(
                CIRCUIT_BASS3, f"Z{zone}QuickVetoEndTime"
            )

    async def async_discard_pending_heating_restore(self, zone: int = 1) -> None:
        """Cancel any deferred heating quick veto 'off' restore without writing Z<n>OpMode."""
        restore_unsub = self._get_hv_restore_unsub(zone)
        if restore_unsub is not None:
            restore_unsub()
            self._set_hv_restore_unsub(zone, None)
        if not self._get_hv_pending_restore(zone):
            return
        self._set_hv_pending_restore(zone, False)
        self._set_hv_pre_opmode(zone, None)
        self._set_hv_last_duration(zone, None)
        self._set_hv_started_mono(zone, 0.0)
        self._set_hv_ha_early_cancel(zone, False)
        self._set_hv_ha_target_temp(zone, None)
        self._set_hv_ha_early_cancel_attempts(zone, 0)
        self._set_hv_ha_seen_live_veto(zone, False)
        label = "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        await self._async_clear_store(self._get_hv_store(zone), label)
        self._notify_zone_veto_remaining(zone)

    @property
    def custom_cooling_start_date(self) -> str | None:
        """Return custom cooling start date if configured."""
        return self._custom_cooling_start_date

    def set_custom_cooling_start_date(self, val: str | None) -> None:
        """Set custom cooling start date."""
        self._custom_cooling_start_date = val

    @property
    def custom_cooling_end_date(self) -> str | None:
        """Return custom cooling end date if configured."""
        return self._custom_cooling_end_date

    def set_custom_cooling_end_date(self, val: str | None) -> None:
        """Set custom cooling end date."""
        self._custom_cooling_end_date = val

    @property
    def has_custom_cooling_dates(self) -> bool:
        """Return True if user pre-set custom cooling start or end date."""
        return bool(self._custom_cooling_start_date or self._custom_cooling_end_date)

    @property
    def preselected_holiday_start_datetime(self) -> datetime | None:
        """Return preselected holiday start datetime."""
        return self._preselected_holiday_start_datetime

    @preselected_holiday_start_datetime.setter
    def preselected_holiday_start_datetime(self, val: datetime | None) -> None:
        self._preselected_holiday_start_datetime = val

    @property
    def preselected_holiday_end_datetime(self) -> datetime | None:
        """Return preselected holiday end datetime."""
        return self._preselected_holiday_end_datetime

    @preselected_holiday_end_datetime.setter
    def preselected_holiday_end_datetime(self, val: datetime | None) -> None:
        self._preselected_holiday_end_datetime = val

    @property
    def pre_veto_opmode(self) -> str | None:
        """Return operating mode before veto was triggered, if any."""
        return self._pre_veto_opmode

    @pre_veto_opmode.setter
    def pre_veto_opmode(self, val: str | None) -> None:
        self._pre_veto_opmode = val

    @property
    def quick_veto_boost_delta(self) -> float:
        """Return configured temperature elevation for quick veto boost."""
        return self._quick_veto_boost_delta

    @quick_veto_boost_delta.setter
    def quick_veto_boost_delta(self, val: float) -> None:
        self._quick_veto_boost_delta = max(0.5, min(10.0, round(float(val), 1)))

    @property
    def cooling_quick_veto_boost_delta(self) -> float:
        """Return configured temperature reduction for cooling quick veto boost."""
        return self._cooling_quick_veto_boost_delta

    @cooling_quick_veto_boost_delta.setter
    def cooling_quick_veto_boost_delta(self, val: float) -> None:
        self._cooling_quick_veto_boost_delta = max(0.5, min(5.0, round(float(val), 1)))

    @staticmethod
    def _utc_deadline(delta: timedelta) -> datetime:
        """Return a local timezone-aware deadline offset from UTC now by delta."""
        return dt_util.as_local(dt_util.utcnow() + delta)

    @staticmethod
    def _seconds_until(target_dt: datetime) -> float:
        """Return seconds remaining until target_dt using unambiguous UTC timestamps."""
        return target_dt.timestamp() - dt_util.utcnow().timestamp()

    def is_cooling_quick_veto_active(self, zone: int = 1) -> bool:
        """Return True if cooling quick veto is currently active on the specified zone."""
        end_dt = self._get_cv_end_time(zone)
        if end_dt is None:
            return False
        return self._seconds_until(end_dt) > 0

    def get_cooling_quick_veto_target_temp(self, zone: int = 1) -> float | None:
        """Return active target temperature of cooling quick veto on the specified zone."""
        return self._get_cv_active_temp(zone)

    def get_pre_cooling_veto_temp(self, zone: int = 1) -> float | None:
        """Return target temperature before cooling veto was triggered on the specified zone."""
        return self._get_cv_pre_temp(zone)

    @property
    def cooling_quick_veto_active(self) -> bool:
        """Return True if cooling quick veto is currently active on Zone 1."""
        return self.is_cooling_quick_veto_active(1)

    @property
    def cooling_quick_veto_remaining_minutes(self) -> int | None:
        """Return remaining minutes of active cooling quick veto on Zone 1."""
        if not self.cooling_quick_veto_active or self._cooling_veto_end_time is None:
            return None
        diff = self._seconds_until(self._cooling_veto_end_time)
        if diff <= 0:
            return None
        return max(1, math.ceil(diff / 60.0))

    @property
    def cooling_quick_veto_target_temp(self) -> float | None:
        """Return active target temperature of cooling quick veto on Zone 1."""
        return self._cooling_veto_active_temp

    @staticmethod
    def _format_remaining_duration(total_minutes: int) -> str:
        """Format remaining minutes with days, hours, and minutes (e.g. '2d 4h 15min', '2h 30min', '45 min')."""
        if total_minutes <= 0:
            return "0 min"
        days, rem = divmod(total_minutes, 1440)
        hours, mins = divmod(rem, 60)
        if days == 0 and hours == 0:
            return f"{mins} min"
        parts: list[str] = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0:
            parts.append(f"{hours}h")
        if mins > 0:
            parts.append(f"{mins}min")
        return " ".join(parts)

    def _get_hardware_quick_veto_end_datetime(self, zone: int = 1) -> datetime | None:
        """Build local end datetime from BASS3 Z<n>QuickVetoEndDate (HDA:3) and Z<n>QuickVetoEndTime (HTI)."""
        z_prefix = f"Z{zone}"
        date_str = self.get_str(CIRCUIT_BASS3, f"{z_prefix}QuickVetoEndDate", "value")
        time_str = self.get_str(CIRCUIT_BASS3, f"{z_prefix}QuickVetoEndTime", "value")
        if not date_str or not time_str:
            return None
        date_clean = date_str.strip()
        time_clean = time_str.strip()
        if date_clean in ("-", "null", "none") or time_clean in ("-", "null", "none"):
            return None
        date_parts = date_clean.replace(";", ".").split(".")
        time_parts = time_clean.replace(";", ":").split(":")
        if len(date_parts) != 3 or len(time_parts) not in (2, 3):
            return None
        try:
            day = int(date_parts[0])
            month = int(date_parts[1])
            year = int(date_parts[2])
            if year < 100:
                year += 2000
            if year <= 2019 or year >= 2099:
                return None
            hour = int(time_parts[0])
            minute = int(time_parts[1])
            second = int(time_parts[2]) if len(time_parts) == 3 else 0
            return datetime(
                year,
                month,
                day,
                hour,
                minute,
                second,
                tzinfo=dt_util.get_default_time_zone(),
            )
        except (ValueError, TypeError, OverflowError):
            return None

    def _get_quick_veto_status(
        self,
        zone: int = 1,
    ) -> tuple[int | None, dict[str, Any]]:
        """Compute unified quick veto remaining minutes and attributes for a zone."""
        cv_end = self._get_cv_end_time(zone)
        if self.is_cooling_quick_veto_active(zone) and cv_end is not None:
            diff = self._seconds_until(cv_end)
            rem = max(1, math.ceil(diff / 60.0)) if diff > 0 else 0
            return rem, {
                "is_active": True,
                "veto_type": "cooling",
                "end_time": cv_end.isoformat(),
                "target_temperature": self._get_cv_active_temp(zone),
                "remaining_minutes": rem,
                "remaining_formatted": (
                    self._format_remaining_duration(rem) if rem > 0 else "0 min"
                ),
            }

        z_prefix = f"Z{zone}"
        sf_mode = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
        ).lower()
        z_status = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or ""
        ).lower()
        target_temp = self.get_float(CIRCUIT_BASS3, f"{z_prefix}QuickVetoTemp", "value")
        hv_end = self._get_hv_end_time(zone)

        if hv_end is not None:
            diff = self._seconds_until(hv_end)
            if diff > 0:
                rem = max(1, math.ceil(diff / 60.0))
                return rem, {
                    "is_active": True,
                    "veto_type": "heating",
                    "end_time": hv_end.isoformat(),
                    "target_temperature": target_temp,
                    "remaining_minutes": rem,
                    "remaining_formatted": self._format_remaining_duration(rem),
                }

        if sf_mode == "veto" or (zone != 1 and z_status == "veto"):
            effective_end = hv_end or self._get_hardware_quick_veto_end_datetime(
                zone=zone
            )
            if effective_end is not None:
                diff = self._seconds_until(effective_end)
                rem = max(1, math.ceil(diff / 60.0)) if diff > 0 else 0
                return rem, {
                    "is_active": True,
                    "veto_type": "heating",
                    "end_time": effective_end.isoformat(),
                    "target_temperature": target_temp,
                    "remaining_minutes": rem,
                    "remaining_formatted": (
                        self._format_remaining_duration(rem) if rem > 0 else "0 min"
                    ),
                }
            return None, {
                "is_active": True,
                "veto_type": "heating",
                "end_time": None,
                "target_temperature": target_temp,
                "remaining_minutes": None,
                "remaining_formatted": None,
            }

        return 0, {
            "is_active": False,
            "veto_type": None,
            "end_time": None,
            "target_temperature": None,
            "remaining_minutes": 0,
            "remaining_formatted": None,
        }

    def get_quick_veto_remaining_minutes(self) -> int | None:
        """Return remaining minutes for active heating or cooling quick veto, 0 if inactive, or None if unknown."""
        remaining, _ = self._get_quick_veto_status()
        return remaining

    def get_quick_veto_remaining_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes for the unified quick veto countdown sensor."""
        _, attrs = self._get_quick_veto_status()
        return attrs

    def _get_ventilation_status(self) -> tuple[int | None, dict[str, Any]]:
        """Compute intensive ventilation boost remaining minutes and attributes."""
        z1_status = (self.get_str(CIRCUIT_BASS3, "Z1Status", "value") or "").lower()
        sf_mode = (self.get_str(CIRCUIT_BASS3, "Z1SFMode", "value") or "").lower()
        is_active = z1_status == "ventilation" or sf_mode == "ventilation"
        if not is_active:
            return 0, {
                "is_active": False,
                "duration_minutes": VENTILATION_BOOST_DURATION_MINUTES,
                "end_time": None,
                "remaining_minutes": 0,
                "remaining_formatted": None,
            }

        if self._ventilation_end_time is None:
            return None, {
                "is_active": True,
                "duration_minutes": VENTILATION_BOOST_DURATION_MINUTES,
                "end_time": None,
                "remaining_minutes": None,
                "remaining_formatted": None,
            }

        diff = self._seconds_until(self._ventilation_end_time)
        rem = max(1, math.ceil(diff / 60.0)) if diff > 0 else 0
        return rem, {
            "is_active": True,
            "duration_minutes": VENTILATION_BOOST_DURATION_MINUTES,
            "end_time": self._ventilation_end_time.isoformat(),
            "remaining_minutes": rem,
            "remaining_formatted": (
                self._format_remaining_duration(rem) if rem > 0 else "0 min"
            ),
        }

    def get_ventilation_remaining_minutes(self) -> int | None:
        """Return remaining minutes for active ventilation boost, 0 if inactive, or None if unknown."""
        remaining, _ = self._get_ventilation_status()
        return remaining

    def get_ventilation_remaining_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes for the intensive ventilation countdown sensor."""
        _, attrs = self._get_ventilation_status()
        return attrs

    @property
    def pre_cooling_veto_opmode(self) -> str | None:
        """Return operating mode before cooling veto was triggered."""
        return self._pre_cooling_veto_opmode

    @property
    def pre_cooling_veto_temp(self) -> float | None:
        """Return target temperature before cooling veto was triggered."""
        return self._pre_cooling_veto_temp

    # -------------------------------------------------------------------------
    # Lifecycle Setup & Unload
    # -------------------------------------------------------------------------

    async def async_setup(self) -> None:
        """Subscribe to ebusd MQTT topics, load persisted state, and schedule initial hydration."""
        await self._async_restore_persisted_cooling_veto()
        await self._async_restore_persisted_heating_veto()
        for z in range(2, self.heating_circuits + 1):
            await self._async_restore_persisted_cooling_veto(zone=z)
            await self._async_restore_persisted_heating_veto(zone=z)
        await self._async_restore_persisted_ventilation()
        await self._async_restore_persisted_dhw_boost()

        prefix = self.mqtt_prefix
        circuits_to_subscribe = [
            *self.controller_circuits,
            *OUTDOOR_CIRCUITS,
            *HYDRAULIC_CIRCUITS,
            CIRCUIT_VR70,
            CIRCUIT_VR71,
            CIRCUIT_BIG00,
            CIRCUIT_NETX3,
            CIRCUIT_NETX3_ALT,
            "Broadcast",
            CIRCUIT_BROADCAST,
            CIRCUIT_GLOBAL,
        ]

        for circuit in circuits_to_subscribe:
            topic = f"{prefix}/{circuit}/#"
            unsub = await mqtt.async_subscribe(
                self.hass, topic, self._async_on_mqtt_message, qos=0
            )
            self._mqtt_unsubs.append(unsub)

        # Passive scan topics subscription for SW/HW and serial detection (/# matches root and subtopics)
        for scan_circuit in SCAN_TOPIC_CIRCUITS:
            unsub = await mqtt.async_subscribe(
                self.hass,
                f"{prefix}/{scan_circuit}/#",
                self._async_on_mqtt_message,
                qos=0,
            )
            self._mqtt_unsubs.append(unsub)

        _LOGGER.debug(
            "Subscribed to ebusd MQTT topics under prefix '%s'; scheduling initial hydration in %.1fs",
            prefix,
            INITIAL_HYDRATION_WAIT_SECONDS,
        )

        # Schedule initial staggered hydration after 5.0 seconds
        self._hydration_timer_unsub = async_call_later(
            self.hass,
            INITIAL_HYDRATION_WAIT_SECONDS,
            self._async_start_initial_hydration,
        )

        # Configure fallback polling timer ONLY if has_migo_link is False
        self.async_update_options()

        # Periodic watchdog to detect communication silence / ebusd disconnect
        self._watchdog_unsub = async_track_time_interval(
            self.hass,
            self._async_check_watchdog,
            timedelta(seconds=60),
        )

        # Optional Supervisor check for seed_mqtt_cfg: true on HA OS / Supervised
        self._seed_check_task = self._schedule_background_task(
            self._async_check_seed_mqtt_cfg(),
            name=f"{DOMAIN}_seed_check_{self.entry.entry_id}",
        )

    @property
    def is_ebus_offline_alert_active(self) -> bool:
        """Return True when eBUS has been offline long enough to raise a health alert.

        Filters transient eBUSd signal micro-drops (e.g. ~16s Wi-Fi adapter hiccups
        or brief add-on restarts) via EBUS_OFFLINE_ALERT_DEBOUNCE_SECONDS while
        alerting immediately if the 600s total-silence timeout has already elapsed.
        """
        if self.is_ebus_operational:
            if self._ebus_offline_since is not None:
                self._async_cancel_ebus_offline_debounce()
            return False

        # Total communication silence already waited EBUSD_TRAFFIC_TIMEOUT_SECONDS (600s)
        if (
            self._last_telemetry_time is not None
            and (time.monotonic() - self._last_telemetry_time)
            > EBUSD_TRAFFIC_TIMEOUT_SECONDS
        ):
            return True

        if self._ebus_offline_since is None:
            self._ebus_offline_since = time.monotonic()
            return False

        return (
            time.monotonic() - self._ebus_offline_since
        ) >= EBUS_OFFLINE_ALERT_DEBOUNCE_SECONDS

    @callback
    def _async_cancel_ebus_offline_debounce(self) -> None:
        """Clear pending eBUS offline alert debounce timer and timestamp."""
        self._ebus_offline_since = None
        if self._ebus_offline_alert_unsub is not None:
            self._ebus_offline_alert_unsub()
            self._ebus_offline_alert_unsub = None

    @callback
    def _async_on_ebus_offline_alert_timeout(self, _now: datetime) -> None:
        """Re-evaluate system_health_alert once eBUS offline debounce expires."""
        self._ebus_offline_alert_unsub = None
        if self._unloaded:
            return
        self._async_notify_message_listeners(CALC_CIRCUIT, "SystemHealthAlert")

    @callback
    def _async_update_ebus_offline_debounce(self) -> None:
        """Arm or clear the ebus_offline health-alert debounce timer."""
        if self.is_ebus_operational:
            self._async_cancel_ebus_offline_debounce()
            return

        if self._ebus_offline_since is None:
            self._ebus_offline_since = time.monotonic()

        if self._ebus_offline_alert_unsub is None and not self._unloaded:
            remaining = max(
                0.5,
                float(EBUS_OFFLINE_ALERT_DEBOUNCE_SECONDS)
                - (time.monotonic() - self._ebus_offline_since)
                + 0.5,
            )
            self._ebus_offline_alert_unsub = async_call_later(
                self.hass,
                remaining,
                self._async_on_ebus_offline_alert_timeout,
            )

    @callback
    def _async_sync_ebus_operational_listeners(self) -> None:
        """Notify availability-gated entities whenever is_ebus_operational transitions."""
        curr_op = self.is_ebus_operational
        self._async_update_ebus_offline_debounce()
        if curr_op != self._last_ebus_operational:
            self._last_ebus_operational = curr_op
            self._async_notify_message_listeners(CIRCUIT_GLOBAL, "running")
            self._async_notify_message_listeners(CIRCUIT_GLOBAL, "signal")

    @callback
    def _async_check_watchdog(self, _now: datetime) -> None:
        """Periodic watchdog checking for communication silence and stale electric power."""
        if self._last_telemetry_time is not None:
            elapsed = time.monotonic() - self._last_telemetry_time
            if elapsed > EBUSD_TRAFFIC_TIMEOUT_SECONDS:
                self._last_ebus_operational = False
                self._async_notify_message_listeners(CIRCUIT_GLOBAL, "running")
                self._async_notify_message_listeners(CIRCUIT_GLOBAL, "signal")
        self._async_sync_ebus_operational_listeners()
        if self._ebus_offline_since is not None and self.is_ebus_offline_alert_active:
            self._async_notify_message_listeners(CALC_CIRCUIT, "SystemHealthAlert")

        # Re-evaluate stale electric power / Live COP every 60s so expired power metrics update cleanly
        curr_elec = self.get_instantaneous_electric_power()
        if curr_elec != self._last_watchdog_elec_power:
            self._last_watchdog_elec_power = curr_elec
            for circuit in dict.fromkeys(
                (self._active_outdoor_circuit, CIRCUIT_HMUX0, CIRCUIT_HMU)
            ):
                self._async_notify_message_listeners(
                    circuit, "RunDataElectricPowerConsumption"
                )
                self._async_notify_message_listeners(circuit, "PowerStatus")
            self._async_recalculate_thermodynamics()

        # Refresh unified Quick Veto and Ventilation countdown sensors every 60s while active
        if (
            self._heating_veto_end_time is not None
            or self._cooling_veto_end_time is not None
        ):
            self._async_notify_message_listeners(CALC_CIRCUIT, "QuickVetoRemaining")
        for z in range(2, self.heating_circuits + 1):
            z_sf = (self.get_str(CIRCUIT_BASS3, f"Z{z}SFMode", "value") or "").lower()
            z_st = (self.get_str(CIRCUIT_BASS3, f"Z{z}Status", "value") or "").lower()
            if (
                self._get_hv_end_time(z) is not None
                or self._get_cv_end_time(z) is not None
                or z_sf == "veto"
                or z_st == "veto"
            ):
                self._notify_zone_veto_remaining(z)

        if self._ventilation_end_time is not None:
            self._async_notify_message_listeners(
                CALC_CIRCUIT, "VentilationBoostRemaining"
            )
            if (
                self._seconds_until(self._ventilation_end_time) <= 0
                and self.is_ebus_operational
                and (self.get_str(CIRCUIT_BASS3, "Z1Status", "value") or "").lower()
                == "ventilation"
            ):
                self._schedule_task(self.async_request_get(CIRCUIT_BASS3, "Z1Status"))

        if (
            self.get_str(CIRCUIT_BASS3, "Z1Status", "value") or ""
        ).lower() == "holidayaway":
            self._async_notify_message_listeners(CALC_CIRCUIT, "HolidayRemaining")

        today_date = dt_util.now().date()
        if today_date != self._last_watchdog_date:
            self._last_watchdog_date = today_date
            self._async_notify_message_listeners(CIRCUIT_BASS3, "CoolingEndDate")
            self._async_notify_message_listeners(CIRCUIT_BASS3, "HolidayEndDate")
            self._async_notify_message_listeners(CALC_CIRCUIT, "HolidayRemaining")
            for (
                rollover_circuit,
                rollover_msg,
            ) in self._controller_profile.timer_midnight_rollover_messages(
                self.heating_circuits
            ):
                self._async_notify_message_listeners(rollover_circuit, rollover_msg)

        # Check for slow power telemetry / seed_mqtt_cfg issue:
        # If RunDataElectricPowerConsumption has been seen at least once, but its age exceeds threshold
        # while general bus traffic is actively arriving (telemetry within last 60s and operational bus)
        if (
            self._last_power_consumption_receive_time is not None
            and self.is_ebus_operational
        ):
            power_age = time.monotonic() - self._last_power_consumption_receive_time
            slow_thresh = (
                SLOW_POLLING_WARNING_THRESHOLD_SECONDS
                if self.has_migo_link
                else max(
                    SLOW_POLLING_WARNING_THRESHOLD_SECONDS,
                    float(self.fallback_poll_interval) * 1.5,
                )
            )
            if power_age >= slow_thresh:
                bus_active = (
                    self._last_telemetry_time is not None
                    and (time.monotonic() - self._last_telemetry_time) <= 60.0
                )
                if bus_active:
                    minutes_str = f"{round(power_age / 60.0, 1)}"
                    self._async_set_repair_issue(
                        ISSUE_EBUSD_SLOW_POLLING_SEED,
                        active=True,
                        placeholders={"interval": minutes_str},
                    )

        # Prune aged external-sweep canary observations and auto-clear if sweeps stopped
        if (
            ISSUE_EBUSD_EXTERNAL_SWEEP in self._active_repair_issues
            or self._external_sweep_canaries
        ):
            now_mono = time.monotonic()
            if (
                self._hassio_seed_mqtt_enabled is True
                and (now_mono - self._last_seed_check_mono) >= 300.0
                and self.hass
                and not self._unloaded
                and (self._seed_check_task is None or self._seed_check_task.done())
            ):
                self._seed_check_task = self._schedule_background_task(
                    self._async_check_seed_mqtt_cfg(),
                    name=f"{DOMAIN}_seed_recheck_{self.entry.entry_id}",
                )
            self._async_evaluate_external_sweep_issue(now_mono)

        self._async_refresh_ebus_health(notify_if_degraded=True)

    def _record_ebus_tx_error(
        self, error_detail: str, *, write_failure: bool = False
    ) -> None:
        """Record a transient eBUS TX/bus communication error and refresh bus health."""
        self._ebus_tx_error_count += 1
        self._ebus_last_tx_error = error_detail
        self._ebus_last_tx_error_mono = time.monotonic()
        self._ebus_last_tx_error_time = dt_util.now().isoformat()
        if write_failure:
            self._ebus_consecutive_tx_write_failures += 1
        self._async_refresh_ebus_health(notify_if_degraded=True)

    def _record_ebus_tx_success(self) -> None:
        """Clear consecutive TX write failure state on a confirmed eBUS TCP write."""
        had_failures = self._ebus_consecutive_tx_write_failures > 0
        self._ebus_consecutive_tx_write_failures = 0
        if had_failures:
            self._async_refresh_ebus_health(notify_if_degraded=False)

    def get_ebus_bus_health(self) -> tuple[str, dict[str, Any]]:
        """Evaluate eBUS RX/TX communication health without generating bus traffic.

        Returns `(state, attributes)` where `state` is one of `EBUS_HEALTH_OPTIONS`.
        """
        now_mono = time.monotonic()
        running_raw = self.get_str(CIRCUIT_GLOBAL, "running", "value")
        signal_raw = self.get_str(CIRCUIT_GLOBAL, "signal", "value")

        running_off = running_raw is not None and running_raw.lower() in (
            "false",
            "0",
            "off",
            "no",
        )
        signal_off = signal_raw is not None and signal_raw.lower() in (
            "false",
            "0",
            "off",
            "no",
        )

        rx_age = (
            round(max(0.0, now_mono - self._ebus_last_rx_live_mono), 1)
            if self._ebus_last_rx_live_mono is not None
            else None
        )
        tx_r1_age = (
            round(max(0.0, now_mono - self._ebus_last_tx_r1_live_mono), 1)
            if self._ebus_last_tx_r1_live_mono is not None
            else None
        )

        r1_polling_active = self._ebus_r1_seen_live and self._ebus_poll_count != 0

        if running_off:
            status = EBUS_HEALTH_DAEMON_OFFLINE
        elif signal_off:
            status = EBUS_HEALTH_NO_SIGNAL
        elif rx_age is not None and rx_age >= EBUS_RX_STALL_THRESHOLD_SECONDS:
            status = EBUS_HEALTH_RX_STALLED
        elif (
            self._ebus_consecutive_tx_write_failures > 0
            and self._ebus_last_tx_error_mono is not None
            and (now_mono - self._ebus_last_tx_error_mono)
            < EBUS_TX_WRITE_ERROR_HOLD_SECONDS
        ) or (
            r1_polling_active
            and rx_age is not None
            and rx_age < EBUS_RX_STALL_THRESHOLD_SECONDS
            and tx_r1_age is not None
            and tx_r1_age >= EBUS_TX_R1_STALL_THRESHOLD_SECONDS
        ):
            status = EBUS_HEALTH_TX_DEGRADED
        else:
            status = EBUS_HEALTH_OK

        attrs: dict[str, Any] = {
            "tx_error_count": self._ebus_tx_error_count,
            "consecutive_tx_write_failures": self._ebus_consecutive_tx_write_failures,
            "last_tx_error": self._ebus_last_tx_error,
            "last_tx_error_time": self._ebus_last_tx_error_time,
            "last_rx_age_s": rx_age,
            "last_tx_r1_age_s": tx_r1_age,
            "r1_polling_observed": r1_polling_active,
            "max_symbol_latency_ms": self._ebus_max_symbol_latency_ms,
            "max_arbitration_us": self._ebus_max_arbitration_us,
        }
        return status, attrs

    @callback
    def _async_refresh_ebus_health(self, *, notify_if_degraded: bool = False) -> None:
        """Notify bus health diagnostic entities when state transitions (or while degraded)."""
        status, _attrs = self.get_ebus_bus_health()
        changed = status != self._last_emitted_ebus_health
        if changed or (notify_if_degraded and status != EBUS_HEALTH_OK):
            self._last_emitted_ebus_health = status
            self._async_notify_message_listeners(CIRCUIT_GLOBAL, "ebus_bus_health")

    @callback
    def async_update_options(self) -> None:
        """Reconfigure runtime timers when OptionsFlow is updated."""
        if self._fallback_poll_unsub is not None:
            self._fallback_poll_unsub()
            self._fallback_poll_unsub = None

        if self._fallback_slow_poll_unsub is not None:
            self._fallback_slow_poll_unsub()
            self._fallback_slow_poll_unsub = None

        if (
            not self.has_migo_link
            or self.poll_outdoor_stats_with_gateway
            or self.has_ebus_dhw_tank
        ):
            interval = max(60, self.fallback_poll_interval)
            if not self.has_migo_link:
                _LOGGER.info(
                    "MiGo Link (f1) disabled; enabling fast fallback MQTT /get polling every %ds and hourly slow sync (%ds)",
                    interval,
                    FALLBACK_SLOW_POLL_INTERVAL_SECONDS,
                )
            elif self.poll_outdoor_stats_with_gateway:
                _LOGGER.info(
                    "Cloud gateway active with opt-in outdoor/hydraulic polling; polling missing outdoor/hydraulic registers every %ds and slow stats hourly (%ds)",
                    interval,
                    FALLBACK_SLOW_POLL_INTERVAL_SECONDS,
                )
            else:
                _LOGGER.info(
                    "eBUS DHW cylinder (big00) enabled with gateway; polling StorageTemps/EnergyLevel every %ds",
                    interval,
                )
            self._fallback_poll_unsub = async_track_time_interval(
                self.hass,
                self._async_run_fallback_poll,
                timedelta(seconds=interval),
            )
            if not self.has_migo_link or self.poll_outdoor_stats_with_gateway:
                self._fallback_slow_poll_unsub = async_track_time_interval(
                    self.hass,
                    self._async_run_fallback_slow_poll,
                    timedelta(seconds=FALLBACK_SLOW_POLL_INTERVAL_SECONDS),
                )

        self._resolved_tcp_host_reset_if_overridden()
        self._async_setup_ebusd_tcp_polling()

    def _resolved_tcp_host_reset_if_overridden(self) -> None:
        """Clear runtime resolved host cache if user saved an explicit host or disabled TCP."""
        configured = str(
            self.entry.options.get(CONF_EBUSD_TCP_HOST, DEFAULT_EBUSD_TCP_HOST)
        ).strip()
        if (
            self._is_tcp_option_configured()
            and not bool(self.entry.options.get(CONF_ENABLE_EBUSD_TCP))
        ) or (
            configured not in ("", *LOOPBACK_HOSTS)
            and configured != self._resolved_tcp_host
        ):
            self._resolved_tcp_host = None
            self._resolved_tcp_port = None

    async def async_unload(self) -> None:
        """Unsubscribe from MQTT and cancel all background tasks and timers."""
        self._unloaded = True
        for unsub in self._mqtt_unsubs:
            unsub()
        self._mqtt_unsubs.clear()

        if self._hydration_timer_unsub is not None:
            self._hydration_timer_unsub()
            self._hydration_timer_unsub = None

        if self._hydration_retry_unsub is not None:
            self._hydration_retry_unsub()
            self._hydration_retry_unsub = None

        if self._ebusd_restart_rehydrate_unsub is not None:
            self._ebusd_restart_rehydrate_unsub()
            self._ebusd_restart_rehydrate_unsub = None

        if self._fallback_poll_unsub is not None:
            self._fallback_poll_unsub()
            self._fallback_poll_unsub = None

        if self._fallback_slow_poll_unsub is not None:
            self._fallback_slow_poll_unsub()
            self._fallback_slow_poll_unsub = None

        if self._optional_energy_poll_unsub is not None:
            self._optional_energy_poll_unsub()
            self._optional_energy_poll_unsub = None
        self._optional_poll_counts.clear()

        if self._optional_live_poll_unsub is not None:
            self._optional_live_poll_unsub()
            self._optional_live_poll_unsub = None
        self._optional_live_poll_counts.clear()

        if self._ebusd_tcp_poll_unsub is not None:
            self._ebusd_tcp_poll_unsub()
            self._ebusd_tcp_poll_unsub = None

        if self._dhw_boost_timeout_unsub is not None:
            self._dhw_boost_timeout_unsub()
            self._dhw_boost_timeout_unsub = None

        if self._dhw_boost_restore_unsub is not None:
            self._dhw_boost_restore_unsub()
            self._dhw_boost_restore_unsub = None

        if self._heating_veto_unsub is not None:
            self._heating_veto_unsub()
            self._heating_veto_unsub = None

        if self._heating_veto_restore_unsub is not None:
            self._heating_veto_restore_unsub()
            self._heating_veto_restore_unsub = None

        if self._cooling_veto_unsub is not None:
            self._cooling_veto_unsub()
            self._cooling_veto_unsub = None

        if self._cooling_veto_get_unsub is not None:
            self._cooling_veto_get_unsub()
            self._cooling_veto_get_unsub = None

        if self._cooling_veto_restore_unsub is not None:
            self._cooling_veto_restore_unsub()
            self._cooling_veto_restore_unsub = None

        for z in (2, 3):
            for unsub_map in (
                self._z_heating_veto_unsub,
                self._z_heating_veto_restore_unsub,
                self._z_cooling_veto_unsub,
                self._z_cooling_veto_get_unsub,
                self._z_cooling_veto_restore_unsub,
            ):
                cb = unsub_map.get(z)
                if cb is not None:
                    cb()
                    unsub_map[z] = None

        if self._watchdog_unsub is not None:
            self._watchdog_unsub()
            self._watchdog_unsub = None

        self._async_cancel_ebus_offline_debounce()

        for unsub in self._pending_get_unsubs.values():
            unsub()
        self._pending_get_unsubs.clear()

        if self._hydration_task is not None and not self._hydration_task.done():
            self._hydration_task.cancel()
            self._hydration_task = None

        if (
            self._optional_energy_poll_task is not None
            and not self._optional_energy_poll_task.done()
        ):
            self._optional_energy_poll_task.cancel()
            self._optional_energy_poll_task = None

        if (
            self._optional_live_poll_task is not None
            and not self._optional_live_poll_task.done()
        ):
            self._optional_live_poll_task.cancel()
            self._optional_live_poll_task = None

        if (
            self._tcp_autodiscover_task is not None
            and not self._tcp_autodiscover_task.done()
        ):
            self._tcp_autodiscover_task.cancel()
            self._tcp_autodiscover_task = None

        if self._seed_check_task is not None and not self._seed_check_task.done():
            self._seed_check_task.cancel()
            self._seed_check_task = None

    # -------------------------------------------------------------------------
    # MQTT Reception & Normalization
    # -------------------------------------------------------------------------

    @callback
    def _async_on_mqtt_message(self, msg: mqtt.ReceiveMessage) -> None:
        """Handle incoming MQTT messages from ebusd."""
        topic = msg.topic
        if topic.endswith(("/get", "/set")):
            return

        prefix_with_slash = f"{self.mqtt_prefix}/"
        if not topic.startswith(prefix_with_slash):
            return

        self._last_telemetry_time = time.monotonic()

        rel_topic = topic[len(prefix_with_slash) :]
        parts = rel_topic.split("/")
        if not parts or not parts[0]:
            return

        circuit_raw = parts[0]
        circuit_lower = circuit_raw.lower()

        # Intercept scan messages for passive SW/HW and serial number detection
        if circuit_lower.startswith("scan."):
            self._async_set_repair_issue(ISSUE_NO_EBUSD_MQTT_TRAFFIC, active=False)
            is_retained = getattr(msg, "retain", False) is True
            self._async_handle_scan_message(parts, msg.payload, is_retained=is_retained)
            self._async_sync_ebus_operational_listeners()
            return

        if len(parts) < 2:
            return

        message_name = parts[1]

        # Ignore command suffixes if nested
        if message_name in ("get", "set") or parts[-1] in ("get", "set"):
            return

        raw_payload = (
            msg.payload.decode("utf-8", errors="replace")
            if isinstance(msg.payload, (bytes, bytearray))
            else str(msg.payload)
        )

        parsed = parse_ebusd_payload(raw_payload)
        if not parsed:
            return

        circuit_key = circuit_raw.lower()
        msg_lower = message_name.lower()
        is_retained = getattr(msg, "retain", False) is True

        is_err_payload = raw_payload.strip().startswith(
            "ERR:"
        ) or self._is_ebusd_err_msg(parsed)
        if is_err_payload:
            # Record transient error for explicit read_parameter diagnostics and run CSV
            # Repair checks, but NEVER poison coordinator._state, timestamps, hydration,
            # or active overrides (e.g. ventilation countdown / quick veto tracking).
            now_mono = time.monotonic()
            self._last_err_responses[(circuit_key, msg_lower)] = (now_mono, parsed)
            canonical_alias = self._controller_profile.resolve_scoped_alias(
                circuit_key, msg_lower
            ) or MESSAGE_ALIASES.get(msg_lower)
            if canonical_alias and canonical_alias != message_name:
                self._last_err_responses[(circuit_key, canonical_alias.lower())] = (
                    now_mono,
                    parsed,
                )
            self._async_check_csv_compatibility_on_message(
                circuit_key, msg_lower, parsed, raw_payload, is_retained=is_retained
            )
            if not is_retained and self._is_transient_ebus_write_error(raw_payload):
                self._record_ebus_tx_error(
                    f"{circuit_key}/{message_name}: {raw_payload.strip()}",
                    write_failure=False,
                )
            if not is_retained and (
                self._is_invalid_position_err(parsed, raw_payload)
                or (
                    circuit_key in (CIRCUIT_HMU, CIRCUIT_HMU00)
                    and message_name
                    in ("FlowPressure", *_HMU_SW902_COMPRESSOR_MESSAGES)
                    and self._is_missing_element_err(raw_payload)
                )
            ):
                unsup_key = self._unsupported_msg_key(circuit_key, message_name)
                if unsup_key not in self._unsupported_bus_messages:
                    self._unsupported_bus_messages.add(unsup_key)
                    _LOGGER.debug(
                        "Suppressing periodic fallback polling for unsupported register %s/%s",
                        circuit_key,
                        message_name,
                    )
            if (
                circuit_key in (CIRCUIT_HMU, CIRCUIT_HMU00)
                and msg_lower == "prenergyelectrichc"
            ):
                if self._is_transient_b516_probe_err(parsed, raw_payload):
                    if not self._outdoor_b516_energy_detected:
                        self._outdoor_b516_probe_transient_failure = True
                        if (
                            self._outdoor_b516_probe_retries < 2
                            and self._hydration_task is not None
                            and not self._hydration_task.done()
                        ):
                            self._outdoor_b516_probe_retries += 1
                            if (
                                CIRCUIT_HMU,
                                "PrEnergyElectricHc",
                            ) not in self._pending_hydration:
                                self._pending_hydration.append(
                                    (CIRCUIT_HMU, "PrEnergyElectricHc")
                                )
                        else:
                            self._outdoor_b516_probe_pending = False
                else:
                    self._outdoor_b516_probe_pending = False
                    self._outdoor_b516_probe_transient_failure = False
                    if not self._outdoor_b516_energy_detected:
                        self._outdoor_b516_energy_unsupported = True
                        if self._is_definite_b516_unsupported_err(parsed, raw_payload):
                            self._async_sync_hmux0_only_entities(is_split_hmu=True)
                        self._async_recalculate_thermodynamics()
                        self._async_notify_outdoor_b516_energy_listeners()
            for listener_msg in dict.fromkeys(
                [msg_lower] + ([canonical_alias.lower()] if canonical_alias else [])
            ):
                for cb in list(self._listeners.get((circuit_key, listener_msg), [])):
                    cb()
            return

        self._last_err_responses.pop((circuit_key, msg_lower), None)
        self._unsupported_bus_messages.discard(
            self._unsupported_msg_key(circuit_key, message_name)
        )

        # If ebusd published a subfield topic <prefix>/<circuit>/<message>/<field>
        if len(parts) == 3:
            subfield = parts[2]
            sub_val = parsed.get("value", next(iter(parsed.values())))
            existing = dict(self._state.get((circuit_key, message_name), {}))
            existing[subfield] = sub_val
            parsed = existing

        # Guard cumulative b5 16 Wh EEPROM counters against transient null/non-finite/
        # negative payloads or spurious 0.0 drops once a positive total has been recorded.
        if (
            circuit_key in OUTDOOR_CIRCUITS or circuit_key in HYDRAULIC_CIRCUITS
        ) and msg_lower in _CUMULATIVE_B516_ENERGY_MESSAGES_LOWER:
            raw_energy = parsed.get("energy", parsed.get("value"))
            new_energy = _finite_float(raw_energy)
            prev_energy = self.get_float(circuit_key, message_name, "energy")
            if new_energy is None or new_energy < 0.0:
                _LOGGER.debug(
                    "Ignoring invalid/null cumulative energy payload on %s/%s: %s",
                    circuit_key,
                    message_name,
                    raw_payload.strip(),
                )
                return
            if new_energy == 0.0 and prev_energy is not None and prev_energy > 0.0:
                _LOGGER.debug(
                    "Ignoring transient zero cumulative energy drop on %s/%s (prev=%.1f Wh)",
                    circuit_key,
                    message_name,
                    prev_energy,
                )
                return

        prev_z_sf_mode: str | None = None
        prev_z_sf_source: str | None = None
        prev_z_status: str | None = None
        prev_veto_dur: float | None = None
        msg_zone: int | None = None
        msg_zone_suffix: str = ""
        if (
            circuit_key in self.controller_circuits
            and len(msg_lower) > 2
            and msg_lower[0] == "z"
            and msg_lower[1] in ("1", "2", "3")
        ):
            msg_zone = int(msg_lower[1])
            msg_zone_suffix = msg_lower[2:]
            if msg_zone_suffix == "sfmode":
                prev_z_sf_mode = self.get_str(
                    CIRCUIT_BASS3, f"Z{msg_zone}SFMode", "value"
                )
                prev_z_sf_source = self.get_message_source(
                    CIRCUIT_BASS3, f"Z{msg_zone}SFMode"
                )
            elif msg_zone_suffix == "status":
                prev_z_status = self.get_str(
                    CIRCUIT_BASS3, f"Z{msg_zone}Status", "value"
                )
            elif msg_zone_suffix == "quickvetoduration":
                prev_veto_dur = self.get_float(
                    CIRCUIT_BASS3, f"Z{msg_zone}QuickVetoDuration", "value"
                )

        now = time.time()
        msg_source = "retained" if is_retained else "live"
        live_seq: int | None = None
        self._canonical_names[(circuit_key, msg_lower)] = message_name
        self._state[(circuit_key, message_name)] = parsed
        self._message_timestamps[(circuit_key, msg_lower)] = now
        self._message_sources[(circuit_key, msg_lower)] = msg_source
        if not is_retained:
            self._live_update_counter += 1
            live_seq = self._live_update_counter
            self._live_message_timestamps[(circuit_key, msg_lower)] = now
            self._live_message_sequences[(circuit_key, msg_lower)] = live_seq
            if (
                circuit_key in self.controller_circuits
                and msg_lower == "systemoperatingstate"
            ):
                sys_state = str(parsed.get("value", "")).strip().lower()
                if sys_state == "cooling":
                    self._vrc700_cooling_season_latched = True
                elif sys_state == "heating":
                    self._vrc700_cooling_season_latched = False
            elif circuit_key == CIRCUIT_BROADCAST and msg_lower == "coolingstatus":
                bc_cool = str(parsed.get("status", "")).strip().lower()
                if bc_cool in ("on", "1", "true"):
                    self._vrc700_cooling_season_latched = True
            now_mono = time.monotonic()
            if circuit_key == CIRCUIT_GLOBAL and msg_lower in ("running", "signal"):
                self._async_refresh_ebus_health(notify_if_degraded=False)
            elif circuit_key != CIRCUIT_GLOBAL:
                self._ebus_last_rx_live_mono = now_mono
                if msg_lower in EBUS_ACTIVE_TX_PROBE_MESSAGES:
                    self._ebus_last_tx_r1_live_mono = now_mono
                    if self._ebus_poll_count is not None and self._ebus_poll_count > 0:
                        self._ebus_r1_seen_live = True
                    elif self._ebus_r1_first_live_mono is None:
                        self._ebus_r1_first_live_mono = now_mono
                    elif (now_mono - self._ebus_r1_first_live_mono) >= 10.0:
                        self._ebus_r1_seen_live = True
                    self._ebus_consecutive_tx_write_failures = 0
                self._async_refresh_ebus_health(notify_if_degraded=False)

        # Notify subscribers for this (circuit, message)
        self._async_notify_message_listeners(circuit_key, message_name)

        # Track non-retained external sweep canary messages (never emitted passively or by us)
        if not is_retained:
            self._async_record_external_sweep_canary(circuit_key, msg_lower)

        # Check if this message name has a canonical alias (e.g. flowtemp -> RunDataFlowTemp).
        # Skip aliasing stale retained upstream-only topics so broker leftovers after upgrading
        # to custom CSVs never overwrite fresh modern telemetry or spoof custom signature checks.
        canonical_alias = self._controller_profile.resolve_scoped_alias(
            circuit_key, msg_lower
        ) or MESSAGE_ALIASES.get(msg_lower)
        alias_parsed: dict[str, Any] | None = None
        if (
            canonical_alias
            and canonical_alias != message_name
            and not (is_retained and msg_lower in UPSTREAM_DEFAULT_CSV_MESSAGES)
        ):
            alias_parsed = dict(parsed)
            if msg_lower == "powerconsumptionhmu":
                val = parsed.get("value", next(iter(parsed.values()), None))
                if val is not None:
                    try:
                        alias_parsed["power"] = float(val) * 1000.0
                    except (ValueError, TypeError):
                        pass
            self._canonical_names[(circuit_key, canonical_alias.lower())] = (
                canonical_alias
            )
            self._state[(circuit_key, canonical_alias)] = alias_parsed
            self._message_timestamps[(circuit_key, canonical_alias.lower())] = now
            self._message_sources[(circuit_key, canonical_alias.lower())] = msg_source
            if not is_retained and live_seq is not None:
                self._live_message_timestamps[
                    (circuit_key, canonical_alias.lower())
                ] = now
                self._live_message_sequences[(circuit_key, canonical_alias.lower())] = (
                    live_seq
                )
            self._async_notify_message_listeners(circuit_key, canonical_alias)

            # If passive schedule update carried total_slots, keep active slots in sync
            if "total_slots" in parsed and "_" in canonical_alias:
                try:
                    parts_msg = canonical_alias.split("_")
                    t_prefix = parts_msg[0]
                    t_day = parts_msg[1]
                    if t_day in DAY_SHORT_KEYS:
                        t_count = int(parsed["total_slots"])
                        self.async_set_optimistic_active_slots(t_prefix, t_day, t_count)
                except (ValueError, TypeError, IndexError):
                    pass

        # Dynamic aliasing for outdoor unit circuits (hmux0 <-> hmu)
        if circuit_key in OUTDOOR_CIRCUITS:
            if not is_retained:
                old_outdoor = self._active_outdoor_circuit
                self._active_outdoor_circuit = circuit_key
                if (
                    circuit_key in (CIRCUIT_HMU, CIRCUIT_HMU00)
                    and msg_lower in _OUTDOOR_B516_ENERGY_MESSAGES_LOWER
                ):
                    if msg_lower == "prenergyelectrichc":
                        self._outdoor_b516_probe_pending = False
                    if self._is_ebusd_err_msg(parsed):
                        if (
                            msg_lower == "prenergyelectrichc"
                            and not self._outdoor_b516_energy_detected
                        ):
                            if self._is_transient_b516_probe_err(parsed, raw_payload):
                                self._outdoor_b516_probe_transient_failure = True
                            else:
                                self._outdoor_b516_probe_transient_failure = False
                                self._outdoor_b516_energy_unsupported = True
                                if self._is_definite_b516_unsupported_err(
                                    parsed, raw_payload
                                ):
                                    self._async_sync_hmux0_only_entities(
                                        is_split_hmu=True
                                    )
                                self._async_recalculate_thermodynamics()
                                self._async_notify_outdoor_b516_energy_listeners()
                    elif _finite_float(parsed.get("energy")) is not None:
                        self._outdoor_b516_probe_pending = False
                        self._outdoor_b516_probe_transient_failure = False
                        self._outdoor_b516_energy_unsupported = False
                        if not self._outdoor_b516_energy_detected:
                            self._outdoor_b516_energy_detected = True
                            self._async_sync_hmux0_only_entities(is_split_hmu=False)
                            self._async_enqueue_missing_hmu_b516_hydration()
                if old_outdoor != circuit_key:
                    self._async_on_outdoor_circuit_changed(circuit_key)
                if not self._is_ebusd_err_msg(parsed):
                    if msg_lower in FAN2_AUTO_ENABLE_MESSAGES:
                        self._async_maybe_auto_enable_fan2_entities(msg_lower, parsed)
                    elif msg_lower == "lpcpowerlimit":
                        self._async_maybe_auto_enable_hydraulic_entity(
                            msg_lower, parsed
                        )
            is_inactive_outdoor_retained = (
                is_retained and circuit_key != self._active_outdoor_circuit
            )
            for alt_circuit in OUTDOOR_CIRCUITS:
                if alt_circuit != circuit_key:
                    if not (
                        is_inactive_outdoor_retained
                        and self._message_sources.get((alt_circuit, msg_lower))
                        == "live"
                    ):
                        self._canonical_names[(alt_circuit, msg_lower)] = message_name
                        self._state[(alt_circuit, message_name)] = parsed
                        self._message_timestamps[(alt_circuit, msg_lower)] = now
                        self._message_sources[(alt_circuit, msg_lower)] = msg_source
                        if not is_retained and live_seq is not None:
                            self._live_message_timestamps[(alt_circuit, msg_lower)] = (
                                now
                            )
                            self._live_message_sequences[(alt_circuit, msg_lower)] = (
                                live_seq
                            )
                        self._async_notify_message_listeners(alt_circuit, message_name)
                    if (
                        canonical_alias
                        and canonical_alias != message_name
                        and alias_parsed
                        and not (
                            is_inactive_outdoor_retained
                            and self._message_sources.get(
                                (alt_circuit, canonical_alias.lower())
                            )
                            == "live"
                        )
                    ):
                        self._canonical_names[
                            (alt_circuit, canonical_alias.lower())
                        ] = canonical_alias
                        self._state[(alt_circuit, canonical_alias)] = alias_parsed
                        self._message_timestamps[
                            (alt_circuit, canonical_alias.lower())
                        ] = now
                        self._message_sources[
                            (alt_circuit, canonical_alias.lower())
                        ] = msg_source
                        if not is_retained and live_seq is not None:
                            self._live_message_timestamps[
                                (alt_circuit, canonical_alias.lower())
                            ] = now
                            self._live_message_sequences[
                                (alt_circuit, canonical_alias.lower())
                            ] = live_seq
                        self._async_notify_message_listeners(
                            alt_circuit, canonical_alias
                        )

        # Dynamic aliasing for hydraulic interface circuits (vwzio <-> vwz <-> vwz00)
        if circuit_key in HYDRAULIC_CIRCUITS:
            old_hydraulic = self._active_hydraulic_circuit
            if not is_retained:
                self._active_hydraulic_circuit = circuit_key
                if (
                    msg_lower in HYDRAULIC_AUTO_ENABLE_UID_SUFFIXES
                    and not self._is_ebusd_err_msg(parsed)
                ):
                    self._async_maybe_auto_enable_hydraulic_entity(msg_lower, parsed)
            is_inactive_hydraulic_retained = (
                is_retained and circuit_key != self._active_hydraulic_circuit
            )
            for alt_circuit in HYDRAULIC_CIRCUITS:
                if alt_circuit != circuit_key:
                    if not (
                        is_inactive_hydraulic_retained
                        and self._message_sources.get((alt_circuit, msg_lower))
                        == "live"
                    ):
                        self._canonical_names[(alt_circuit, msg_lower)] = message_name
                        self._state[(alt_circuit, message_name)] = parsed
                        self._message_timestamps[(alt_circuit, msg_lower)] = now
                        self._message_sources[(alt_circuit, msg_lower)] = msg_source
                        if not is_retained and live_seq is not None:
                            self._live_message_timestamps[(alt_circuit, msg_lower)] = (
                                now
                            )
                            self._live_message_sequences[(alt_circuit, msg_lower)] = (
                                live_seq
                            )
                        self._async_notify_message_listeners(alt_circuit, message_name)
                    if (
                        canonical_alias
                        and canonical_alias != message_name
                        and alias_parsed
                        and not (
                            is_inactive_hydraulic_retained
                            and self._message_sources.get(
                                (alt_circuit, canonical_alias.lower())
                            )
                            == "live"
                        )
                    ):
                        self._canonical_names[
                            (alt_circuit, canonical_alias.lower())
                        ] = canonical_alias
                        self._state[(alt_circuit, canonical_alias)] = alias_parsed
                        self._message_timestamps[
                            (alt_circuit, canonical_alias.lower())
                        ] = now
                        self._message_sources[
                            (alt_circuit, canonical_alias.lower())
                        ] = msg_source
                        if not is_retained and live_seq is not None:
                            self._live_message_timestamps[
                                (alt_circuit, canonical_alias.lower())
                            ] = now
                            self._live_message_sequences[
                                (alt_circuit, canonical_alias.lower())
                            ] = live_seq
                        self._async_notify_message_listeners(
                            alt_circuit, canonical_alias
                        )
            if not is_retained and old_hydraulic != circuit_key:
                self._async_on_hydraulic_circuit_changed(circuit_key)

        # Dynamic aliasing for climate controller circuits (profile-isolated)
        if circuit_key in self.controller_circuits:
            if not self._is_ebusd_err_msg(parsed):
                self._direct_controller_messages.setdefault(circuit_key, set()).add(
                    msg_lower
                )
            if not is_retained and not self._is_ebusd_err_msg(parsed):
                self._live_controller_circuit_seen = True
                prev_ctrl_circuit = self._active_controller_circuit
                self._active_controller_circuit = circuit_key
                if prev_ctrl_circuit != circuit_key:
                    self._async_update_device_registry(
                        DEVICE_CLIMATE_CONTROLLER, model_only=True
                    )
                    self._async_on_controller_circuit_changed(circuit_key)
            elif not self._live_controller_circuit_seen and not self._is_ebusd_err_msg(
                parsed
            ):
                prev_ctrl_circuit = self._active_controller_circuit
                self._active_controller_circuit = circuit_key
                if prev_ctrl_circuit != circuit_key:
                    self._async_update_device_registry(
                        DEVICE_CLIMATE_CONTROLLER, model_only=True
                    )
                    self._async_on_controller_circuit_changed(circuit_key)
            if (
                not is_retained
                and msg_lower in PASSIVE_AUTO_ENABLE_UID_SUFFIXES
                and not self._is_ebusd_err_msg(parsed)
            ):
                self._async_maybe_auto_enable_solar_entity(msg_lower, parsed)
            is_inactive_ctrl_retained = (
                is_retained and circuit_key != self._active_controller_circuit
            )
            for alt_circuit in self._controller_state_targets:
                if alt_circuit != circuit_key:
                    skip_primary_mirror = is_inactive_ctrl_retained and (
                        self._live_controller_circuit_seen
                        or self._message_sources.get((alt_circuit, msg_lower)) == "live"
                    )
                    if not skip_primary_mirror:
                        self._canonical_names[(alt_circuit, msg_lower)] = message_name
                        self._state[(alt_circuit, message_name)] = parsed
                        self._message_timestamps[(alt_circuit, msg_lower)] = now
                        self._message_sources[(alt_circuit, msg_lower)] = msg_source
                        if not is_retained and live_seq is not None:
                            self._live_message_timestamps[(alt_circuit, msg_lower)] = (
                                now
                            )
                            self._live_message_sequences[(alt_circuit, msg_lower)] = (
                                live_seq
                            )
                        self._async_notify_message_listeners(alt_circuit, message_name)
                    if (
                        canonical_alias
                        and canonical_alias != message_name
                        and alias_parsed
                        and not (
                            is_inactive_ctrl_retained
                            and (
                                self._live_controller_circuit_seen
                                or self._message_sources.get(
                                    (alt_circuit, canonical_alias.lower())
                                )
                                == "live"
                            )
                        )
                    ):
                        self._canonical_names[
                            (alt_circuit, canonical_alias.lower())
                        ] = canonical_alias
                        self._state[(alt_circuit, canonical_alias)] = alias_parsed
                        self._message_timestamps[
                            (alt_circuit, canonical_alias.lower())
                        ] = now
                        self._message_sources[
                            (alt_circuit, canonical_alias.lower())
                        ] = msg_source
                        if not is_retained and live_seq is not None:
                            self._live_message_timestamps[
                                (alt_circuit, canonical_alias.lower())
                            ] = now
                            self._live_message_sequences[
                                (alt_circuit, canonical_alias.lower())
                            ] = live_seq
                        self._async_notify_message_listeners(
                            alt_circuit, canonical_alias
                        )

        # Trigger thermodynamic calculations if relevant outdoor unit or hydraulic module telemetry changed
        canonical_msg_lower = canonical_alias.lower() if canonical_alias else msg_lower
        if (circuit_key, msg_lower) in THERMO_TRIGGER_MESSAGES or (
            circuit_key,
            canonical_msg_lower,
        ) in THERMO_TRIGGER_MESSAGES:
            self._async_recalculate_thermodynamics()

        # Monitor high-priority electrical power update interval to detect slow polling / seed_mqtt_cfg
        if (
            circuit_key in OUTDOOR_CIRCUITS
            and msg_lower == "rundataelectricpowerconsumption"
        ):
            now_mono = time.monotonic()
            if self._last_power_consumption_receive_time is not None:
                interval = now_mono - self._last_power_consumption_receive_time
                slow_thresh = (
                    SLOW_POLLING_WARNING_THRESHOLD_SECONDS
                    if self.has_migo_link
                    else max(
                        SLOW_POLLING_WARNING_THRESHOLD_SECONDS,
                        float(self.fallback_poll_interval) * 1.5,
                    )
                )
                clear_thresh = (
                    60.0
                    if self.has_migo_link
                    else max(60.0, float(self.fallback_poll_interval) * 1.1)
                )
                if interval <= clear_thresh:
                    self._async_set_repair_issue(
                        ISSUE_EBUSD_SLOW_POLLING_SEED, active=False
                    )
                elif interval >= slow_thresh and self.is_ebus_operational:
                    minutes_str = f"{round(interval / 60.0, 1)}"
                    self._async_set_repair_issue(
                        ISSUE_EBUSD_SLOW_POLLING_SEED,
                        active=True,
                        placeholders={"interval": minutes_str},
                    )
            self._last_power_consumption_receive_time = now_mono

        # Check DHW boost restoration conditions on live controller updates only (never stale retained)
        if (
            not is_retained
            and circuit_key in self.controller_circuits
            and msg_lower
            in (
                "hwcsfmode",
                "hwcstoragetemp",
                "hwcstatus",
            )
        ):
            self._async_check_dhw_boost_restoration()

        # Check Quick Veto / Ventilation / Holidayaway side effects on live configured-zone updates only
        if (
            not is_retained
            and circuit_key in self.controller_circuits
            and msg_zone is not None
            and self.has_zone(msg_zone)
            and msg_zone_suffix
            in (
                "sfmode",
                "status",
                "quickvetotemp",
                "quickvetoduration",
                "quickvetoendtime",
                "quickvetoenddate",
            )
        ):
            z_prefix = f"Z{msg_zone}"
            if msg_zone_suffix == "quickvetotemp":
                if not self._get_hv_activating(
                    msg_zone
                ) and self._get_hv_ha_early_cancel(msg_zone):
                    expected_temp = self._get_hv_ha_target_temp(msg_zone)
                    live_temp = self.get_float(
                        CIRCUIT_BASS3, f"{z_prefix}QuickVetoTemp", "value"
                    )
                    if (
                        expected_temp is not None
                        and live_temp is not None
                        and abs(live_temp - expected_temp) >= 0.2
                    ):
                        _LOGGER.info(
                            "Detected external %sQuickVetoTemp change (%.1f°C -> %.1f°C); "
                            "disabling HA early software cancellation",
                            z_prefix,
                            expected_temp,
                            live_temp,
                        )
                        self._disarm_ha_early_cancel(
                            msg_zone, clear_end_time=True, persist_clear=True
                        )
            elif msg_zone_suffix in ("quickvetoendtime", "quickvetoenddate"):
                sf_now = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
                ).lower()
                st_now = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or ""
                ).lower()
                if sf_now == "veto" or st_now == "veto":
                    hw_end = self._get_hardware_quick_veto_end_datetime(zone=msg_zone)
                    if hw_end is not None:
                        rem_secs = self._seconds_until(hw_end)
                        curr_hv_end = self._get_hv_end_time(msg_zone)
                        if 0 < rem_secs <= 24 * 3600 and (
                            curr_hv_end is None
                            or abs((hw_end - curr_hv_end).total_seconds()) >= 90.0
                        ):
                            self._set_hv_end_time(msg_zone, hw_end)
                            if msg_zone == 1:
                                self._arm_heating_veto_timer(rem_secs)
                            else:
                                self._arm_heating_veto_timer(rem_secs, zone=msg_zone)
                            self.hass.async_create_task(
                                self._async_save_heating_veto_state(zone=msg_zone)
                            )
                            self._notify_zone_veto_remaining(msg_zone)
            else:
                self._async_check_quick_veto_restoration(
                    trigger_msg=msg_lower, zone=msg_zone
                )
            if msg_zone_suffix == "sfmode" and not self._get_hv_activating(msg_zone):
                new_sf_mode = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
                ).lower()
                if new_sf_mode == "veto":
                    if self._get_hv_ha_early_cancel(msg_zone):
                        if (
                            self._get_hv_ha_seen_live_veto(msg_zone)
                            and prev_z_sf_mode is not None
                            and prev_z_sf_mode.lower() != "veto"
                        ):
                            _LOGGER.info(
                                "Detected live %sSFMode re-entry into 'veto' (%s -> veto); "
                                "disabling HA early software cancellation",
                                z_prefix,
                                prev_z_sf_mode,
                            )
                            self._disarm_ha_early_cancel(
                                msg_zone, clear_end_time=True, persist_clear=True
                            )
                        else:
                            self._set_hv_ha_seen_live_veto(msg_zone, True)
                    if (
                        prev_z_sf_mode is not None
                        and prev_z_sf_mode.lower() != "veto"
                        and prev_z_sf_source != "retained"
                        and self._get_hv_end_time(msg_zone) is None
                        and not self._get_hv_ha_early_cancel(msg_zone)
                    ):
                        if msg_zone == 1:
                            self._async_start_external_heating_veto_tracking()
                        else:
                            self._async_start_external_heating_veto_tracking(
                                zone=msg_zone
                            )
            if msg_zone_suffix == "quickvetoduration":
                new_dur = self.get_float(
                    CIRCUIT_BASS3, f"{z_prefix}QuickVetoDuration", "value"
                )
                sf_mode_now = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
                ).lower()
                z_status_now = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or ""
                ).lower()
                last_hv_dur = self._get_hv_last_duration(msg_zone)
                baseline_dur = (
                    prev_veto_dur if prev_veto_dur is not None else last_hv_dur
                )
                curr_hv_end = self._get_hv_end_time(msg_zone)
                if (
                    sf_mode_now == "veto"
                    and z_status_now in ("", "veto")
                    and curr_hv_end is not None
                    and self._seconds_until(curr_hv_end) > 0
                    and new_dur is not None
                    and new_dur >= 0.5
                    # Controller polls read back the static 3.0h default even during an
                    # app-adjusted veto (e.g. 0.5h), so never let a passive 3.0h readback
                    # clobber a different active duration.
                    and abs(new_dur - DEFAULT_QUICK_VETO_DURATION) >= 0.05
                    and baseline_dur is not None
                    and abs(new_dur - baseline_dur) >= 0.05
                    and (last_hv_dur is None or abs(new_dur - last_hv_dur) >= 0.05)
                ):
                    if msg_zone == 1:
                        self.hass.async_create_task(
                            self.async_refresh_heating_veto_duration(new_dur)
                        )
                    else:
                        self.hass.async_create_task(
                            self.async_refresh_heating_veto_duration(
                                new_dur, zone=msg_zone
                            )
                        )
            if msg_zone_suffix == "status":
                prev_status_low = (prev_z_status or "").lower()
                z_status_val = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or ""
                ).lower()
                if msg_zone == 1:
                    ha_just_activated_vent = (
                        self._ventilation_ha_activated_mono > 0.0
                        and (time.monotonic() - self._ventilation_ha_activated_mono)
                        < 15.0
                    )
                    if z_status_val == "ventilation":
                        self._ventilation_ha_activated_mono = 0.0
                        if self._ventilation_end_time is None:
                            self._start_ventilation_countdown()
                        if (
                            prev_status_low
                            and prev_status_low != "ventilation"
                            and self.is_ebus_operational
                        ):
                            self._schedule_confirmation_get(
                                CIRCUIT_BASS3,
                                "Z1ActualRoomTempDesired",
                                key_circuit=CIRCUIT_BASS3.lower(),
                            )
                    elif self._ventilation_end_time is not None or (
                        prev_status_low == "ventilation"
                    ):
                        if (
                            ha_just_activated_vent
                            and self._ventilation_end_time is not None
                        ):
                            for ctrl_circuit in self._controller_state_targets:
                                self._apply_optimistic_update(
                                    ctrl_circuit, "Z1Status", "ventilation"
                                )
                                self._async_notify_message_listeners(
                                    ctrl_circuit, "Z1Status"
                                )
                            if self.is_ebus_operational:
                                self._schedule_confirmation_get(
                                    CIRCUIT_BASS3,
                                    "Z1Status",
                                    key_circuit=CIRCUIT_BASS3.lower(),
                                )
                        else:
                            self._clear_ventilation_countdown()
                            if (
                                prev_status_low == "ventilation"
                                and self.is_ebus_operational
                            ):
                                self._schedule_confirmation_get(
                                    CIRCUIT_BASS3,
                                    "Z1ActualRoomTempDesired",
                                    key_circuit=CIRCUIT_BASS3.lower(),
                                )
                if z_status_val == "holidayaway" and self.is_cooling_quick_veto_active(
                    msg_zone
                ):
                    target_zone = msg_zone

                    async def _cancel_cooling_veto_task() -> None:
                        try:
                            if target_zone == 1:
                                await self.async_cancel_cooling_quick_veto(restore=True)
                            else:
                                await self.async_cancel_cooling_quick_veto(
                                    restore=True, zone=target_zone
                                )
                        except HomeAssistantError as err:
                            _LOGGER.debug(
                                "Holiday away cooling veto cancel failed (zone %s): %s",
                                target_zone,
                                err,
                            )

                    self.hass.async_create_task(_cancel_cooling_veto_task())
                sf_mode_now = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
                ).lower()
                now_mono = time.monotonic()
                started_mono = self._get_hv_started_mono(msg_zone)
                last_sync = self._get_last_sfmode_sync_time(msg_zone)
                if (
                    sf_mode_now == "veto"
                    and z_status_val not in ("", "veto")
                    and self.is_ebus_operational
                ):
                    just_activated = (
                        started_mono > 0.0 and (now_mono - started_mono) < 30.0
                    )
                    if prev_status_low == "veto" or (
                        not just_activated and (now_mono - last_sync) >= 30.0
                    ):
                        self._set_last_sfmode_sync_time(msg_zone, now_mono)
                        self._schedule_task(
                            self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}SFMode")
                        )
                elif (
                    z_status_val == "veto"
                    and sf_mode_now != "veto"
                    and self.is_ebus_operational
                    and (now_mono - last_sync) >= 30.0
                ):
                    self._set_last_sfmode_sync_time(msg_zone, now_mono)
                    self._schedule_task(
                        self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}SFMode")
                    )

        # If any persisted transient override expired while HA/eBUS was offline, restore once live operational traffic arrives
        if (
            not is_retained
            and self.is_ebus_operational
            and (
                circuit_key in self.controller_circuits
                or circuit_key in OUTDOOR_CIRCUITS
            )
        ):
            self._async_schedule_pending_restores()

        # Verify eBUSd CSV compatibility and manage Home Assistant Repair issues
        self._async_check_csv_compatibility_on_message(
            circuit_key, msg_lower, parsed, raw_payload, is_retained=is_retained
        )

        # Wake up availability-gated entities (e.g. subscriptions=[]) on offline -> online transitions
        if circuit_key == CIRCUIT_GLOBAL and msg_lower in ("running", "signal"):
            self._last_ebus_operational = self.is_ebus_operational
            self._async_update_ebus_offline_debounce()
        else:
            self._async_sync_ebus_operational_listeners()

    # -------------------------------------------------------------------------
    # Home Assistant Repairs (eBUSd CSV & MQTT Configuration Verification)
    # -------------------------------------------------------------------------

    @callback
    def _async_set_repair_issue(
        self,
        issue_id: str,
        active: bool,
        placeholders: dict[str, str] | None = None,
    ) -> None:
        """Create or delete a Home Assistant Repair issue in the Issue Registry."""
        from homeassistant.helpers import issue_registry as ir

        if active:
            self._cleared_repair_issues.discard(issue_id)
            if issue_id in self._active_repair_issues:
                return
            self._active_repair_issues.add(issue_id)
            effective_placeholders = placeholders
            if issue_id in CSV_REPAIR_ISSUES:
                effective_placeholders = {
                    "install_cmd": CSV_INSTALL_ONE_LINER,
                    **(placeholders or {}),
                }
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=issue_id,
                translation_placeholders=effective_placeholders,
                learn_more_url="https://github.com/R91g/arotherm-genia-ebusd/blob/main/docs/installation.md#2-deploy-the-ebusd-csv-configuration",
            )
        else:
            if (
                issue_id in self._active_repair_issues
                or issue_id not in self._cleared_repair_issues
            ):
                self._active_repair_issues.discard(issue_id)
                self._cleared_repair_issues.add(issue_id)
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _schedule_task(
        self, coro: Coroutine[Any, Any, None]
    ) -> asyncio.Task[None] | None:
        """Schedule a task on hass and close unused coroutines in offline mocks."""
        if not self.hass or self._unloaded:
            coro.close()
            return None
        task = self.hass.async_create_task(coro)
        if isinstance(task, asyncio.Future):
            return task  # type: ignore[return-value]
        coro.close()
        return None

    def _schedule_background_task(
        self, coro: Coroutine[Any, Any, None], name: str
    ) -> asyncio.Task[None] | None:
        """Schedule a background task on hass and close unused coroutines in offline mocks."""
        if not self.hass or self._unloaded:
            coro.close()
            return None
        task = self.hass.async_create_background_task(coro, name=name)
        if isinstance(task, asyncio.Task):
            return task
        coro.close()
        return None

    async def _async_check_seed_mqtt_cfg(self) -> None:
        """Optionally check Supervisor add-on options for seed_mqtt_cfg: true."""
        if self._unloaded:
            return
        self._last_seed_check_mono = time.monotonic()
        self._hassio_seed_mqtt_enabled = await async_check_hassio_seed_mqtt_cfg(
            self.hass
        )
        if not self._unloaded:
            self._async_evaluate_external_sweep_issue(time.monotonic())

    @callback
    def _async_record_external_sweep_canary(
        self, circuit_key: str, msg_lower: str
    ) -> None:
        """Record an incoming non-retained canary message if not requested by us."""
        if msg_lower not in EXTERNAL_SWEEP_CANARY_MESSAGES:
            return

        now_mono = time.monotonic()
        self_get_ts = self._self_requested_canaries.get((circuit_key, msg_lower))
        if (
            self_get_ts is not None
            and (now_mono - self_get_ts) <= EXTERNAL_SWEEP_SELF_GET_GRACE_SECONDS
        ):
            return

        key = (circuit_key, msg_lower)
        timestamps = self._external_sweep_canaries.setdefault(key, [])
        if (
            not timestamps
            or (now_mono - timestamps[-1]) >= EXTERNAL_SWEEP_MIN_REPEAT_INTERVAL_SECONDS
        ):
            timestamps.append(now_mono)
        self._async_evaluate_external_sweep_issue(now_mono)

    @callback
    def _async_evaluate_external_sweep_issue(self, now_mono: float) -> None:
        """Activate or clear the external sweep repair based on seed_mqtt_cfg and repeated canaries."""
        for key in list(self._external_sweep_canaries):
            fresh = [
                ts
                for ts in self._external_sweep_canaries[key]
                if (now_mono - ts) <= EXTERNAL_SWEEP_CLEAR_SECONDS
            ]
            if fresh:
                self._external_sweep_canaries[key] = fresh
            else:
                self._external_sweep_canaries.pop(key, None)

        repeated_canaries = sorted(
            key
            for key, timestamps in self._external_sweep_canaries.items()
            if len(timestamps) >= EXTERNAL_SWEEP_MIN_REPEATS_PER_CANARY
        )
        has_canary_sweep = len(repeated_canaries) >= EXTERNAL_SWEEP_CANARY_THRESHOLD
        if self._hassio_seed_mqtt_enabled is True:
            canary_list = ", ".join(
                f"{circ}/{msg}" for circ, msg in sorted(self._external_sweep_canaries)
            )
            registers_desc = canary_list if canary_list else "seed_mqtt_cfg: true"
            self._async_set_repair_issue(
                ISSUE_EBUSD_EXTERNAL_SWEEP,
                active=True,
                placeholders={
                    "source": "seed_mqtt_cfg (Home Assistant eBUSd Add-on)",
                    "registers": registers_desc,
                },
            )
            return

        if has_canary_sweep:
            sample = [f"{circ}/{msg}" for circ, msg in repeated_canaries[:5]]
            suffix = (
                f" (+{len(repeated_canaries) - 5})"
                if len(repeated_canaries) > 5
                else ""
            )
            self._async_set_repair_issue(
                ISSUE_EBUSD_EXTERNAL_SWEEP,
                active=True,
                placeholders={
                    "source": "MQTT /get / filter-seen sweep",
                    "registers": ", ".join(sample) + suffix,
                },
            )
            return

        if (
            ISSUE_EBUSD_EXTERNAL_SWEEP in self._active_repair_issues
            and self._hassio_seed_mqtt_enabled is not True
        ):
            self._async_set_repair_issue(ISSUE_EBUSD_EXTERNAL_SWEEP, active=False)

    @staticmethod
    def _is_ebusd_err_msg(msg: dict[str, Any] | str | None) -> bool:
        """Return True if a cached eBUSd message represents an ERR: failure."""
        if isinstance(msg, str):
            return msg.strip().startswith("ERR:")
        if isinstance(msg, dict):
            return any(
                isinstance(val, str) and val.strip().startswith("ERR:")
                for val in msg.values()
            )
        return False

    @staticmethod
    def _is_missing_element_err(msg: dict[str, Any] | str | None) -> bool:
        """Return True ONLY when eBUSd reports a missing CSV definition ('ERR: element not found').

        Transient bus errors ('ERR: read timeout', 'ERR: arbitration lost', 'ERR: SYN received',
        etc.) occur on up-to-date CSVs and must never trigger outdated-CSV Repair issues.
        """
        if isinstance(msg, str):
            stripped = msg.strip().lower()
            return stripped.startswith("err:") and "element not found" in stripped
        if isinstance(msg, dict):
            return any(
                isinstance(val, str)
                and val.strip().lower().startswith("err:")
                and "element not found" in val.strip().lower()
                for val in msg.values()
            )
        return False

    def _has_hmux0_csv_incompatibility(self) -> bool:
        """Return True if any cached 08.hmux0 register indicates an outdated CSV."""
        sc_msg = self.get_message(CIRCUIT_HMUX0, "StateCompressor") or {}
        has_legacy_sc = (
            isinstance(sc_msg, dict)
            and "comp_speed" in sc_msg
            and "flow_temp" not in sc_msg
        )
        is_silent_err = (
            CIRCUIT_HMUX0 in self._missing_outdoor_silent_circuits
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_HMUX0, "CompressorSilentOperationLevel")
            )
        )
        has_missing_hmux0_regs = (
            bool(self._missing_hmux0_registers)
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_HMUX0, "RunStatsAuxHeaterSwitches")
            )
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_HMUX0, "RunStatsCondensateTrayHeaterHours")
            )
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_HMUX0, "RunStatsHwcValveSwitches")
            )
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_HMUX0, "HwcOperatingMode")
            )
        )
        has_active_diag_legacy = (
            CIRCUIT_HMUX0 in self._active_poll_legacy_outdoor_circuits
        )
        return (
            has_legacy_sc
            or is_silent_err
            or has_missing_hmux0_regs
            or has_active_diag_legacy
        )

    def _has_hmu_csv_incompatibility(self, circuit_key: str) -> bool:
        """Return True if any cached 08.hmu/hmu00 register indicates an outdated CSV."""
        status_msg = self.get_message(circuit_key, "Status01") or {}
        has_legacy_status = (
            isinstance(status_msg, dict)
            and "temp_1" in status_msg
            and "flow_temp" not in status_msg
        )
        is_silent_err = (
            circuit_key in self._missing_outdoor_silent_circuits
            or self._is_missing_element_err(
                self.get_message(circuit_key, "CompressorSilentOperationLevel")
            )
        )
        has_missing_hmu_regs = (
            bool(self._missing_hmu_registers)
            or self._is_missing_element_err(
                self.get_message(circuit_key, "RunStatsCondensateTrayHeaterHours")
            )
            or self._is_missing_element_err(
                self.get_message(circuit_key, "PrEnergyElectricHc")
            )
            or self._is_missing_element_err(
                self.get_message(circuit_key, "SubcoolingTemp")
            )
            or self._is_missing_element_err(
                self.get_message(circuit_key, "HwcOperatingMode")
            )
        )
        has_active_diag_legacy = (
            circuit_key in self._active_poll_legacy_outdoor_circuits
        )
        has_legacy_fields = circuit_key in self._legacy_hmu_field_circuits
        return (
            has_legacy_status
            or is_silent_err
            or has_missing_hmu_regs
            or has_active_diag_legacy
            or has_legacy_fields
        )

    def _has_vwzio_csv_incompatibility(self) -> bool:
        """Return True if any cached 76.vwzio check indicates an outdated CSV."""
        return (
            self._legacy_vwzio_active_poll
            or bool(self._missing_vwzio_registers)
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_VWZIO, "RunStatsAuxHeaterSwitches")
            )
            or self._is_missing_element_err(
                self.get_message(CIRCUIT_VWZIO, "RunStatsHwcValveSwitches")
            )
        )

    @callback
    def _async_check_csv_compatibility_on_message(
        self,
        circuit_key: str,
        msg_lower: str,
        parsed: dict[str, Any],
        raw_payload: str = "",
        *,
        is_retained: bool = False,
    ) -> None:
        """Inspect incoming MQTT payloads to detect MQTT/CSV configuration issues."""
        # 0. Any message on <mqtt_prefix>/# proves the MQTT prefix is receiving traffic
        self._async_set_repair_issue(ISSUE_NO_EBUSD_MQTT_TRAFFIC, active=False)

        # 1. Detect missing --mqttjson flag when multi-field telemetry arrives as semicolon plain text
        if (
            circuit_key
            in (*OUTDOOR_CIRCUITS, *self.controller_circuits, *HYDRAULIC_CIRCUITS)
            and raw_payload
        ):
            stripped = raw_payload.strip()
            if stripped.startswith("{"):
                self._async_set_repair_issue(ISSUE_MQTTJSON_NOT_ENABLED, active=False)
            elif not is_retained and ";" in stripped:
                self._async_set_repair_issue(ISSUE_MQTTJSON_NOT_ENABLED, active=True)

        is_any_err = raw_payload.strip().startswith("ERR:") or self._is_ebusd_err_msg(
            parsed
        )
        # Only live (non-retained) ERR: element not found replies prove a missing register;
        # stale retained broker topics left over from previous CSV versions must not trigger repairs.
        is_missing_err = (not is_retained) and (
            self._is_missing_element_err(raw_payload)
            or self._is_missing_element_err(parsed)
        )

        # 2. Detect legacy vs modern 08.hmux0.csv via StateCompressor, RunDataFlowRate & CompressorSilentOperationLevel
        # 1a. MQTT-only ebusd restart detection clears stale S.285 legacy markers
        #     so users who update outdoor CSVs and restart ebusd don't have to wait
        #     for a rare S.285 fault to recur before the Repair clears.
        #     Also seed _last_ebusd_running = False from retained running=false so
        #     when HA boots while ebusd is down, the first live running=true still
        #     triggers post-restart re-hydration.
        if (
            circuit_key == CIRCUIT_GLOBAL
            and is_retained
            and not is_any_err
            and msg_lower == "running"
            and self._last_ebusd_running is None
        ):
            running_retained = (
                str(parsed.get("value", "")).strip().lower()
                if isinstance(parsed, dict)
                else ""
            )
            if running_retained in ("false", "0", "no", "off"):
                self._last_ebusd_running = False

        if circuit_key == CIRCUIT_GLOBAL and not is_retained and not is_any_err:
            ebusd_restarted = False
            if msg_lower == "uptime":
                uptime_val = _finite_float(
                    parsed.get("value") if isinstance(parsed, dict) else None
                )
                if uptime_val is not None:
                    if (
                        self._last_ebusd_uptime is not None
                        and uptime_val < self._last_ebusd_uptime
                    ):
                        ebusd_restarted = True
                    self._last_ebusd_uptime = uptime_val
            elif msg_lower == "running":
                running_raw = (
                    str(parsed.get("value", "")).strip().lower()
                    if isinstance(parsed, dict)
                    else ""
                )
                if running_raw in ("true", "1", "yes", "on"):
                    if self._last_ebusd_running is False:
                        ebusd_restarted = True
                    self._last_ebusd_running = True
                elif running_raw in ("false", "0", "no", "off"):
                    self._last_ebusd_running = False
            if ebusd_restarted:
                if "hmustatuscode_s285" in self._missing_hmux0_registers:
                    self._missing_hmux0_registers.discard("hmustatuscode_s285")
                    if not self._has_hmux0_csv_incompatibility():
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMUX0_CSV, active=False
                        )
                if "hmustatuscode_s285" in self._missing_hmu_registers:
                    self._missing_hmu_registers.discard("hmustatuscode_s285")
                    if not self._has_hmu_csv_incompatibility(CIRCUIT_HMU):
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMU_CSV, active=False
                        )
                if not is_retained:
                    self._async_schedule_ebusd_restart_rehydration()

        _s285_clear_status_codes = (
            "compressor_outlet_temp_too_low",
            "utility_supply_lockout",
            "external_power_limitation_active",
            "actuator_test_active",
            "system_controller_connection_lost",
            "building_circuit_flow_temp_too_low",
            "building_circuit_lockout_contact_open",
            "building_circuit_flow_temp_too_high",
            "service_message_demo_mode",
            "current_limit_active",
            "compressor_start_delay_active",
        )
        _s285_clear_registers = (
            "rundatalowpressure",
            "rundatasuperheattarget",
            "subcoolingtargettemp",
            "rundatasubcoolingtarget",
            "rundatainvertercurrentlimit",
            "runstatscompressorsafetyrelayhours",
            "runstatscompressorsafetyrelayswitches",
            "rundatahwcoperationmode",
            "rundatabackupheaterflowsetpoint",
            "maxresidualheadsetting",
        )

        if circuit_key == CIRCUIT_HMUX0:
            if msg_lower == "statecompressor":
                if (
                    isinstance(parsed, dict)
                    and "comp_speed" in parsed
                    and "flow_temp" not in parsed
                ):
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMUX0_CSV, active=True)
                elif (
                    isinstance(parsed, dict)
                    and "flow_temp" in parsed
                    and not self._has_hmux0_csv_incompatibility()
                ):
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMUX0_CSV, active=False)

            elif msg_lower in (
                "rundataflowrate",
                "rundatamaxresidualhead",
                "rundatanominalflowrate",
            ):
                if not is_any_err and not self._has_hmux0_csv_incompatibility():
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMUX0_CSV, active=False)

            elif msg_lower == "compressorsilentoperationlevel":
                if is_missing_err:
                    self._missing_outdoor_silent_circuits.add(circuit_key)
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMUX0_CSV, active=True)
                elif not is_any_err:
                    self._missing_outdoor_silent_circuits.discard(circuit_key)
                    if not self._has_hmux0_csv_incompatibility():
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMUX0_CSV, active=False
                        )

            elif msg_lower == "hmustatuscode" and not is_any_err:
                status_val = (
                    str(parsed.get("status", "")).strip().lower()
                    if isinstance(parsed, dict)
                    else ""
                )
                if not is_retained and status_val == "compressor_outlet_temp_too_high":
                    self._missing_hmux0_registers.add("hmustatuscode_s285")
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMUX0_CSV, active=True)
                elif not is_retained and status_val in _s285_clear_status_codes:
                    self._missing_hmux0_registers.discard("hmustatuscode_s285")
                    if not self._has_hmux0_csv_incompatibility():
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMUX0_CSV, active=False
                        )

            elif msg_lower in (
                "runstatsauxheaterswitches",
                "runstatscondensatetrayheaterhours",
                "runstatshwcvalveswitches",
                "runstatscoolinghours",
                "rundatafourwayvalve",
                "rundatahighpressureswitch",
                "rundatalowpressure",
                "rundatasuperheattarget",
                "subcoolingtargettemp",
                "rundatainvertercurrentlimit",
                "runstatscrankcaseheaterhours",
                "runstatscrankcaseheaterswitches",
                "runstatscompressorsafetyrelayhours",
                "runstatscompressorsafetyrelayswitches",
                "rundatascophcmonth",
                "rundatascophctotal",
                "rundatascophwcmonth",
                "rundatascophwctotal",
                "hwcoperatingmode",
                "buildingpumpmodulation",
                "lpcpowerlimit",
                "lpcnominalpowerrange",
            ):
                if is_missing_err:
                    self._missing_hmux0_registers.add(msg_lower)
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMUX0_CSV, active=True)
                elif not is_any_err:
                    self._missing_hmux0_registers.discard(msg_lower)
                    if not is_retained and msg_lower in _s285_clear_registers:
                        self._missing_hmux0_registers.discard("hmustatuscode_s285")
                    if not self._has_hmux0_csv_incompatibility():
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMUX0_CSV, active=False
                        )

        # 2a. Detect legacy/upstream vs custom 08.hmu.csv / 08.hmu.HW5103.csv
        if circuit_key in (CIRCUIT_HMU, CIRCUIT_HMU00):
            if msg_lower == "status01":
                if (
                    isinstance(parsed, dict)
                    and "temp_1" in parsed
                    and "flow_temp" not in parsed
                ):
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMU_CSV, active=True)
                elif (
                    isinstance(parsed, dict)
                    and "flow_temp" in parsed
                    and not self._has_hmu_csv_incompatibility(circuit_key)
                ):
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMU_CSV, active=False)

            elif not is_retained and msg_lower in UPSTREAM_DEFAULT_CSV_MESSAGES:
                self._async_set_repair_issue(ISSUE_OUTDATED_HMU_CSV, active=True)

            elif msg_lower == "compressorsilentoperationlevel":
                if is_missing_err:
                    self._missing_outdoor_silent_circuits.add(circuit_key)
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMU_CSV, active=True)
                elif not is_any_err:
                    self._missing_outdoor_silent_circuits.discard(circuit_key)
                    if not self._has_hmu_csv_incompatibility(circuit_key):
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMU_CSV, active=False
                        )

            elif msg_lower == "hmustatuscode" and not is_any_err:
                status_val = (
                    str(parsed.get("status", "")).strip().lower()
                    if isinstance(parsed, dict)
                    else ""
                )
                if not is_retained and status_val == "compressor_outlet_temp_too_high":
                    self._missing_hmu_registers.add("hmustatuscode_s285")
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMU_CSV, active=True)
                elif not is_retained and status_val in _s285_clear_status_codes:
                    self._missing_hmu_registers.discard("hmustatuscode_s285")
                    if not self._has_hmu_csv_incompatibility(circuit_key):
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMU_CSV, active=False
                        )

            elif msg_lower in (
                "runstatscondensatetrayheaterhours",
                "runstatscoolinghours",
                "rundatafourwayvalve",
                "rundatahighpressureswitch",
                "rundatalowpressure",
                "rundatasuperheattarget",
                "rundatasubcoolingtarget",
                "rundatainvertercurrentlimit",
                "runstatscrankcaseheaterhours",
                "runstatscrankcaseheaterswitches",
                "runstatscompressorsafetyrelayhours",
                "runstatscompressorsafetyrelayswitches",
                "rundatahwcoperationmode",
                "rundatabackupheaterflowsetpoint",
                "maxresidualheadsetting",
                "prenergyelectrichc",
                "subcoolingtemp",
                "hwcoperatingmode",
                "lpcpowerlimit",
                "lpcnominalpowerrange",
            ):
                if is_missing_err:
                    self._missing_hmu_registers.add(msg_lower)
                    self._async_set_repair_issue(ISSUE_OUTDATED_HMU_CSV, active=True)
                elif not is_any_err:
                    self._missing_hmu_registers.discard(msg_lower)
                    if not is_retained and msg_lower in _s285_clear_registers:
                        self._missing_hmu_registers.discard("hmustatuscode_s285")
                    if not self._has_hmu_csv_incompatibility(circuit_key):
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_HMU_CSV, active=False
                        )

        # 2b. Detect legacy vs modern controller CSVs (profile-isolated)
        if circuit_key in self.controller_circuits:
            if self._controller_profile.z1_day_temp_is_legacy_probe:
                base_probe_registers = [
                    "hwclegionelladay",
                    "silenttimer_slots",
                    "z1coolingmanualtemp",
                    "ventilationboost",
                    "z1quickvetoendtime",
                    "z1timeslotactive",
                    "hc1coolingenabled",
                    "prenergysumtotal",
                    "solarpump",
                    "z1timer_monday_slot12",
                    "gatewaylpcsignal",
                    "hc2circuittype",
                    "hc3circuittype",
                ]
                if self.heating_circuits >= 2:
                    base_probe_registers.extend(
                        (
                            "z2opmode",
                            "z2status",
                            "z2timer_slots",
                            "z2coolingtimer_slots",
                            "hc2coolingenabled",
                        )
                    )
                if self.heating_circuits >= 3:
                    base_probe_registers.extend(
                        (
                            "z3opmode",
                            "z3status",
                            "z3timer_slots",
                            "z3coolingtimer_slots",
                            "hc3coolingenabled",
                        )
                    )
                probe_registers = tuple(base_probe_registers)
                if (
                    not is_retained
                    and not is_any_err
                    and msg_lower in ("z1holidaytemp", "z1daytemp")
                ):
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif is_missing_err and msg_lower in probe_registers:
                    self._missing_controller_registers.add(msg_lower)
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif not is_any_err:
                    if msg_lower in probe_registers:
                        self._missing_controller_registers.discard(msg_lower)
                    if msg_lower in (
                        "holidaytemp",
                        *probe_registers,
                    ) or (
                        msg_lower == "holidaystartdate"
                        and isinstance(parsed, dict)
                        and "year" in parsed
                    ):
                        for c in self.controller_circuits:
                            self._state.pop((c, "Z1HolidayTemp"), None)
                            self._state.pop((c, "z1holidaytemp"), None)
                            self._state.pop((c, "Z1DayTemp"), None)
                            self._state.pop((c, "z1daytemp"), None)
                            self._canonical_names.pop((c, "z1holidaytemp"), None)
                            self._canonical_names.pop((c, "z1daytemp"), None)
                        if not self._missing_controller_registers:
                            self._async_set_repair_issue(
                                ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                            )
            else:
                vrc700_probes = set(
                    self._controller_profile.mqtt_missing_register_markers
                )
                if self.heating_circuits >= 2:
                    vrc700_probes.update(
                        {"z2status", "z2coolingtempdesired", "hc2coolingenabled"}
                    )
                if self.heating_circuits >= 3:
                    vrc700_probes.update(
                        {"z3status", "z3coolingtempdesired", "hc3coolingenabled"}
                    )
                if is_missing_err and msg_lower in vrc700_probes:
                    self._missing_controller_registers.add(msg_lower)
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif not is_retained and not is_any_err and msg_lower in vrc700_probes:
                    self._missing_controller_registers.discard(msg_lower)
                    if not self._missing_controller_registers:
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                        )

        # 2b-vr71. Detect missing or outdated 26.vr_71.csv over MQTT when VR 71 is enabled
        if (
            circuit_key == CIRCUIT_VR71
            and self.has_vr71
            and msg_lower in ("sensordata1", "sensordata2", "currenterror")
        ):
            vr71_marker = f"vr_71_{msg_lower}"
            if is_missing_err:
                self._missing_controller_registers.add(vr71_marker)
                self._async_set_repair_issue(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)
            elif not is_any_err:
                self._missing_controller_registers.discard(vr71_marker)
                self._missing_controller_registers.discard("vr_71_sensordata1")
                if not self._missing_controller_registers:
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                    )

        # 2b-big00. Detect missing/outdated a2.big00.csv over MQTT-only once scan.a2 is known
        if (
            circuit_key == CIRCUIT_BIG00
            and self.has_ebus_dhw_tank
            and not is_retained
            and msg_lower in ("storagetemps", "energylevel")
        ):
            big00_marker = f"big00_{msg_lower}"
            if (
                is_missing_err
                and not self.is_ebusd_tcp_enabled
                and self.get_device_detected_id(DEVICE_DHW_TANK) is not None
            ):
                self._missing_controller_registers.add(big00_marker)
                self._async_set_repair_issue(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)
            elif not is_any_err:
                self._missing_controller_registers.discard(big00_marker)
                if not self._missing_controller_registers:
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                    )

        # 2c. Detect pre-v1.5.0 76.vwzio.csv / 76.vwz.csv via LPC/RunStats* ERR or legacy HEX:7 SecondaryCircuitStatus over MQTT
        if circuit_key in HYDRAULIC_CIRCUITS and msg_lower in (
            "runstatsauxheaterswitches",
            "runstatshwcvalveswitches",
            "rundatabackupheaterpower",
            "lpcpowerlimit",
            "lpcnominalpowerrange",
        ):
            if is_missing_err:
                self._missing_vwzio_registers.add(msg_lower)
                self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=True)
            elif not is_any_err:
                self._missing_vwzio_registers.discard(msg_lower)
                if not self._has_vwzio_csv_incompatibility():
                    self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=False)
        elif (
            circuit_key in HYDRAULIC_CIRCUITS
            and msg_lower == "secondarycircuitstatus"
            and not is_any_err
            and isinstance(parsed, dict)
        ):
            if (
                not is_retained
                and "status" in parsed
                and "sg_ready_status" not in parsed
            ):
                self._missing_vwzio_registers.add("sg_ready_status")
                self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=True)
            elif "sg_ready_status" in parsed or "secondary_pump_status" in parsed:
                self._missing_vwzio_registers.discard("sg_ready_status")
                if not self._has_vwzio_csv_incompatibility():
                    self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=False)

        # 3. Clear 'missing_custom_csv' once all required custom CSV circuits report telemetry
        if (
            circuit_key
            in (*OUTDOOR_CIRCUITS, *self.controller_circuits, *HYDRAULIC_CIRCUITS)
            and self._has_all_required_csv_circuits()
        ):
            self._async_set_repair_issue(ISSUE_MISSING_CUSTOM_CSV, active=False)

        # 4. Detect default upstream ebusd.eu hmu.inc messages (when custom CSV is not loaded)
        if (
            not is_retained
            and circuit_key in OUTDOOR_CIRCUITS
            and msg_lower in UPSTREAM_DEFAULT_CSV_MESSAGES
            and not any(
                self.has_message(circuit_key, m)
                for m in HMUX0_CUSTOM_SIGNATURE_MESSAGES
            )
        ):
            self._async_set_repair_issue(ISSUE_MISSING_CUSTOM_CSV, active=True)

    def _has_all_required_csv_circuits(self) -> bool:
        """Return True if outdoor unit, controller, and vwzio have all reported telemetry."""
        has_custom_outdoor = any(
            self.has_message(c, m)
            for c in OUTDOOR_CIRCUITS
            for m in HMUX0_CUSTOM_SIGNATURE_MESSAGES
        )
        has_controller = any(
            c in self.controller_circuits and not self._is_ebusd_err_msg(v)
            for (c, _), v in self._state.items()
        )
        has_vwzio = any(
            c in HYDRAULIC_CIRCUITS and not self._is_ebusd_err_msg(v)
            for (c, _), v in self._state.items()
        )
        return has_custom_outdoor and has_controller and has_vwzio

    @callback
    def _async_verify_custom_csv_after_hydration(self) -> None:
        """Check after initial hydration whether eBUSd MQTT traffic and all custom CSVs are active."""
        if not self._state:
            self._async_set_repair_issue(
                ISSUE_NO_EBUSD_MQTT_TRAFFIC,
                active=True,
                placeholders={"mqtt_prefix": self.mqtt_prefix},
            )
            return

        self._async_set_repair_issue(ISSUE_NO_EBUSD_MQTT_TRAFFIC, active=False)

        signal_raw = (self.get_str(CIRCUIT_GLOBAL, "signal") or "").lower()
        has_bus_traffic = signal_raw in ("1", "true", "yes", "on") or any(
            (
                c in OUTDOOR_CIRCUITS
                or c in self.controller_circuits
                or c in HYDRAULIC_CIRCUITS
            )
            and not self._is_ebusd_err_msg(v)
            for (c, _), v in self._state.items()
        )
        if not has_bus_traffic:
            return

        self._async_set_repair_issue(
            ISSUE_MISSING_CUSTOM_CSV,
            active=not self._has_all_required_csv_circuits(),
        )

    # -------------------------------------------------------------------------
    # Listener Subscription & Notification
    # -------------------------------------------------------------------------

    @callback
    def async_add_listener(
        self,
        circuit: str,
        message: str,
        update_callback: Callable[[], None],
    ) -> CALLBACK_TYPE:
        """Subscribe an entity callback to a specific (circuit, message) pair."""
        key = (circuit.lower(), message.lower())
        if key not in self._listeners:
            self._listeners[key] = []
        self._listeners[key].append(update_callback)

        @callback
        def _remove() -> None:
            if key in self._listeners and update_callback in self._listeners[key]:
                self._listeners[key].remove(update_callback)

        return _remove

    @callback
    def _async_notify_message_listeners(self, circuit_key: str, message: str) -> None:
        """Notify all callbacks registered for (circuit_key, message)."""
        key = (circuit_key.lower(), message.lower())
        for cb in list(self._listeners.get(key, [])):
            cb()
        for cb in list(self._global_listeners):
            cb()

    # -------------------------------------------------------------------------
    # State Getters (Compatible with CSV field names & Blueprint aliases)
    # -------------------------------------------------------------------------

    def has_message(self, circuit: str, message: str) -> bool:
        """Return True if we have received valid non-error data for (circuit, message)."""
        c_key = circuit.lower()
        m_lower = message.lower()
        circuits_to_check = [c_key]
        if c_key == CIRCUIT_BASS3:
            resolved = self.resolve_circuit(circuit).lower()
            if resolved != c_key:
                circuits_to_check.append(resolved)
        for check_c in circuits_to_check:
            canonical = self._canonical_names.get((check_c, m_lower), message)
            for key in ((check_c, canonical), (check_c, m_lower)):
                if key in self._state and not self._is_ebusd_err_msg(self._state[key]):
                    return True
        return False

    def get_recent_error(
        self, circuit: str, message: str, *, since_mono: float = 0.0
    ) -> dict[str, Any] | None:
        """Return recent ERR: payload recorded for (circuit, message) since since_mono."""
        c_key = circuit.lower()
        m_lower = message.lower()
        entry = self._last_err_responses.get((c_key, m_lower))
        if entry is None:
            resolved = self.resolve_circuit(circuit).lower()
            if resolved != c_key:
                entry = self._last_err_responses.get((resolved, m_lower))
        if entry is not None and entry[0] >= since_mono:
            return entry[1]
        return None

    def get_message(self, circuit: str, message: str) -> dict[str, Any] | None:
        """Return the full normalized dict for (circuit, message), or None."""
        c_key = self.resolve_circuit(circuit).lower()
        m_lower = message.lower()
        canonical = self._canonical_names.get((c_key, m_lower), message)
        res = self._state.get((c_key, canonical))
        if res is not None:
            return res
        if canonical != m_lower:
            res = self._state.get((c_key, m_lower))
            if res is not None:
                return res
        # Fallback to literal circuit if resolve_circuit changed it but data was keyed by literal
        lit_key = circuit.lower()
        if lit_key != c_key:
            canonical_lit = self._canonical_names.get((lit_key, m_lower), message)
            res = self._state.get((lit_key, canonical_lit))
            if res is not None:
                return res
            if canonical_lit != m_lower:
                res = self._state.get((lit_key, m_lower))
                if res is not None:
                    return res
        return None

    @staticmethod
    def _sanitize_field_value(val: Any, default: Any) -> Any:
        """Never propagate raw eBUSd 'ERR: ...' strings to callers."""
        if isinstance(val, str) and val.strip().startswith("ERR:"):
            return default
        return val

    def get_field(
        self,
        circuit: str,
        message: str,
        field: str = "value",
        default: Any = None,
    ) -> Any:
        """Retrieve a field value from (circuit, message) with smart CSV fallbacks."""
        msg_data = self.get_message(circuit, message)
        if not msg_data:
            return default

        # 1. Exact field match
        if field in msg_data and msg_data[field] is not None:
            return self._sanitize_field_value(msg_data[field], default)

        # 2. Fallback to 'value' or 'flow_rate' (standard single-field names in 15.bass3.csv & 08.hmux0.csv)
        for single_alias in ("value", "flow_rate"):
            if single_alias in msg_data and msg_data[single_alias] is not None:
                return self._sanitize_field_value(msg_data[single_alias], default)

        # 3. Specific multi-field alias mappings between specification and CSVs
        if field in ("temp1", "flow_temp", "temp"):
            for alias in ("temp", "flow_temp", "temp1"):
                if alias in msg_data and msg_data[alias] is not None:
                    return self._sanitize_field_value(msg_data[alias], default)
        elif field in ("return_temp", "temp_1"):
            for alias in ("temp_1", "return_temp"):
                if alias in msg_data and msg_data[alias] is not None:
                    return self._sanitize_field_value(msg_data[alias], default)
        elif field in ("cooling_temp", "temp") and "cooling_temp" in msg_data:
            return self._sanitize_field_value(msg_data["cooling_temp"], default)
        elif field in ("pumpstate", "status"):
            for alias in ("pumpstate", "status", "value"):
                if alias in msg_data and msg_data[alias] is not None:
                    return self._sanitize_field_value(msg_data[alias], default)

        # 4. If the message has only 1 field in the JSON dict, return its value
        if len(msg_data) == 1:
            only_val = next(iter(msg_data.values()))
            if only_val is not None:
                return self._sanitize_field_value(only_val, default)

        return default

    def get_float(
        self,
        circuit: str,
        message: str,
        field: str = "value",
        default: float | None = None,
    ) -> float | None:
        """Retrieve a field value converted to a finite float, or default if invalid/missing."""
        val = self.get_field(circuit, message, field)
        parsed = _finite_float(val)
        return default if parsed is None else parsed

    def get_int(
        self,
        circuit: str,
        message: str,
        field: str = "value",
        default: int | None = None,
    ) -> int | None:
        """Retrieve a field value converted to int, or default if invalid/missing/non-finite."""
        val = self.get_field(circuit, message, field)
        parsed = _finite_float(val)
        if parsed is None:
            return default
        try:
            return int(parsed)
        except (ValueError, TypeError, OverflowError):
            return default

    def get_str(
        self,
        circuit: str,
        message: str,
        field: str = "value",
        default: str | None = None,
    ) -> str | None:
        """Retrieve a field value converted to string, or default if missing."""
        val = self.get_field(circuit, message, field)
        if val is None:
            return default
        return str(val).strip()

    def _lookup_message_meta(
        self,
        store: dict[tuple[str, str], Any],
        circuit: str,
        message: str,
    ) -> Any:
        """Resolve (circuit, message) against a metadata dictionary with alias fallback."""
        c_key = self.resolve_circuit(circuit).lower()
        m_lower = message.lower()
        val = store.get((c_key, m_lower))
        if val is not None:
            return val
        canonical = self._controller_profile.resolve_scoped_alias(
            c_key, m_lower
        ) or MESSAGE_ALIASES.get(m_lower)
        if canonical:
            val = store.get((c_key, canonical.lower()))
            if val is not None:
                return val
        lit_key = circuit.lower()
        if lit_key != c_key:
            val = store.get((lit_key, m_lower))
            if val is not None:
                return val
            if canonical:
                val = store.get((lit_key, canonical.lower()))
                if val is not None:
                    return val
        return None

    def get_message_timestamp(self, circuit: str, message: str) -> float | None:
        """Return the Unix timestamp when (circuit, message) was last cached (retained or live), or None."""
        val = self._lookup_message_meta(self._message_timestamps, circuit, message)
        return float(val) if isinstance(val, (int, float)) else None

    def get_live_message_timestamp(self, circuit: str, message: str) -> float | None:
        """Return the Unix timestamp when (circuit, message) last received live (non-retained) telemetry."""
        val = self._lookup_message_meta(self._live_message_timestamps, circuit, message)
        return float(val) if isinstance(val, (int, float)) else None

    def get_live_message_sequence(self, circuit: str, message: str) -> int:
        """Return monotonic live-delivery sequence number for (circuit, message), or 0."""
        val = self._lookup_message_meta(self._live_message_sequences, circuit, message)
        return int(val) if isinstance(val, int) else 0

    def get_message_source(self, circuit: str, message: str) -> str | None:
        """Return provenance of the current cached value ('live', 'retained', or 'optimistic')."""
        val = self._lookup_message_meta(self._message_sources, circuit, message)
        return val if isinstance(val, str) else None

    def get_message_age(
        self, circuit: str, message: str, now: float | None = None
    ) -> float | None:
        """Return elapsed seconds since (circuit, message) was last updated, or None if never received."""
        ts = self.get_message_timestamp(circuit, message)
        if ts is None:
            return None
        current_time = now if now is not None else time.time()
        return max(0.0, current_time - ts)

    def get_instantaneous_electric_power(
        self, now: float | None = None
    ) -> float | None:
        """Return instantaneous electrical power consumption (W) from the freshest source.

        Both RunDataElectricPowerConsumption (active r1 poll) and PowerStatus (passive 60s
        MiGo Link poll) report the same inverter electrical power in Watts. Always selects
        whichever reading has the newer timestamp (preferring RunDataElectricPowerConsumption
        on ties or missing timestamps), so passive PowerStatus frames bridge eBUSd r9 poll
        bursts immediately. If all available sources exceed 600s (or 2x fallback poll
        interval) without updates, returns None so power and Live COP show unavailable.
        """
        circuits = tuple(
            dict.fromkeys([self._active_outdoor_circuit, CIRCUIT_HMUX0, CIRCUIT_HMU])
        )

        run_val: float | None = None
        run_age: float | None = None
        run_ts: float | None = None
        for circuit in circuits:
            val = self.get_float(circuit, "RunDataElectricPowerConsumption", "power")
            if val is not None:
                run_val = val
                run_age = self.get_message_age(
                    circuit, "RunDataElectricPowerConsumption", now=now
                )
                run_ts = self.get_message_timestamp(
                    circuit, "RunDataElectricPowerConsumption"
                )
                break

        ps_val: float | None = None
        ps_age: float | None = None
        ps_ts: float | None = None
        for circuit in circuits:
            val = self.get_float(circuit, "PowerStatus", "power")
            if val is not None:
                ps_val = val
                ps_age = self.get_message_age(circuit, "PowerStatus", now=now)
                ps_ts = self.get_message_timestamp(circuit, "PowerStatus")
                break

        unavailable_timeout = ELECTRIC_POWER_UNAVAILABLE_TIMEOUT_SECONDS
        if not self.has_migo_link:
            unavailable_timeout = max(
                unavailable_timeout, float(self.fallback_poll_interval) * 2.0
            )

        if run_val is None and ps_val is None:
            return None

        if run_val is None:
            if ps_age is not None and ps_age > unavailable_timeout:
                return None
            return ps_val

        if ps_val is None:
            if run_age is not None and run_age > unavailable_timeout:
                return None
            return run_val

        # Both are present: always prefer whichever reading is fresher (preferring
        # RunDataElectricPowerConsumption on ties or missing timestamps) so passive
        # 60s PowerStatus frames seamlessly fill gaps during eBUSd r9 poll bursts.
        if ps_ts is not None and run_ts is not None:
            ps_is_newer = ps_ts > run_ts
        elif ps_age is not None and run_age is not None:
            ps_is_newer = ps_age < run_age
        else:
            ps_is_newer = False
        candidate_val = ps_val if ps_is_newer else run_val
        candidate_age = ps_age if ps_is_newer else run_age
        if candidate_age is not None and candidate_age > unavailable_timeout:
            return None
        return candidate_val

    # -------------------------------------------------------------------------
    # MQTT Publishing (/set and /get) & Hydration Queue
    # -------------------------------------------------------------------------

    def resolve_circuit(self, circuit: str) -> str:
        """Resolve a logical circuit name or alias to the active physical eBUS circuit."""
        circuit_lower = circuit.lower()
        if (
            circuit_lower in self.controller_circuits
            or circuit_lower == CIRCUIT_BASS3
            or circuit_lower in ("15", "controller")
            or circuit_lower.startswith("15.")
        ):
            return self._active_controller_circuit
        if (
            circuit_lower in OUTDOOR_CIRCUITS
            or circuit_lower in ("08", "outdoor", "heatpump")
            or circuit_lower.startswith("08.")
        ):
            return self._active_outdoor_circuit
        if (
            circuit_lower in HYDRAULIC_CIRCUITS
            or circuit_lower in ("76", "hydraulic")
            or circuit_lower.startswith("76.")
        ):
            return self._active_hydraulic_circuit
        return circuit

    async def async_request_get(self, circuit: str, message: str) -> None:
        """Publish an empty payload to <mqtt_prefix>/<circuit>/<message>/get."""
        circuit = validate_ebus_identifier("circuit", circuit)
        message = validate_ebus_identifier("message", message)
        target_circuit = validate_ebus_identifier(
            "circuit", self.resolve_circuit(circuit)
        )
        if target_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00):
            message = HMU_OUTDOOR_WIRE_MESSAGE_MAP.get(message, message)
        msg_lower = message.lower()
        if msg_lower in EXTERNAL_SWEEP_CANARY_MESSAGES:
            now_mono = time.monotonic()
            self._self_requested_canaries[(circuit.lower(), msg_lower)] = now_mono
            self._self_requested_canaries[(target_circuit.lower(), msg_lower)] = (
                now_mono
            )
        topic = f"{self.mqtt_prefix}/{target_circuit}/{message}/get"
        await mqtt.async_publish(self.hass, topic, "", qos=0, retain=False)

    @staticmethod
    def _is_transient_ebus_write_error(response: str) -> bool:
        """Return True if an eBUSd TCP write error is a transient bus error worth retrying."""
        lower = response.lower()
        return any(token in lower for token in TRANSIENT_EBUS_WRITE_ERRORS)

    async def _async_write_via_tcp(
        self,
        target_circuit: str,
        message: str,
        payload: str,
    ) -> bool | None:
        """Execute a synchronous eBUSd TCP write with automatic retries on transient bus errors.

        Returns:
            True  - Write acknowledged by the bus (e.g. 'done' or non-ERR response).
            False - Write explicitly rejected by eBUSd with a non-transient ERR, or all retry
                    attempts failed due to transient eBUS errors (do not fall back to blind MQTT).
            None  - TCP unavailable, socket error, or unsafe payload (fall back to MQTT).
        """
        if not self.is_ebusd_tcp_enabled or not self._tcp_write_available:
            return None

        # Guard against control characters, empty payloads, or whitespace requiring quoting in eBUSd CLI
        if (
            not payload
            or any(c in payload for c in ("\r", "\n", " ", "\t", '"', "'"))
            or any(c in target_circuit for c in ("\r", "\n", " ", "\t"))
            or any(c in message for c in ("\r", "\n", " ", "\t"))
        ):
            return None

        host = self.ebusd_tcp_host
        port = self.ebusd_tcp_port
        cmd = f"write -c {target_circuit} {message} {payload}\n"
        last_err = ""

        for attempt in range(1, TCP_WRITE_MAX_ATTEMPTS + 1):
            writer: asyncio.StreamWriter | None = None
            try:
                reader, writer = await self._async_open_tcp_connection(
                    host, port, timeout=3.0
                )
                writer.write(cmd.encode("ascii"))
                await asyncio.wait_for(writer.drain(), timeout=3.0)
                lines = await self._async_read_tcp_block(
                    reader, timeout=TCP_WRITE_TIMEOUT_SECONDS
                )
                with contextlib.suppress(TimeoutError, OSError):
                    writer.write(b"quit\n")
                    await writer.drain()
            except (TimeoutError, OSError) as err:
                _LOGGER.debug(
                    "eBUSd TCP write socket unavailable at %s:%s for %s/%s (%s); falling back to MQTT",
                    host,
                    port,
                    target_circuit,
                    message,
                    err,
                )
                self._tcp_write_available = False
                return None
            finally:
                if writer is not None:
                    writer.close()
                    with contextlib.suppress(OSError):
                        await writer.wait_closed()

            resp = lines[0] if lines else ""
            if resp and not resp.upper().startswith("ERR:"):
                if attempt > 1:
                    _LOGGER.info(
                        "eBUSd TCP write succeeded on attempt %d/%d: %s/%s -> '%s' (%s)",
                        attempt,
                        TCP_WRITE_MAX_ATTEMPTS,
                        target_circuit,
                        message,
                        payload,
                        resp,
                    )
                else:
                    _LOGGER.debug(
                        "eBUSd TCP write confirmed: %s/%s -> '%s' (%s)",
                        target_circuit,
                        message,
                        payload,
                        resp,
                    )
                self._record_ebus_tx_success()
                return True

            last_err = resp or "ERR: empty response"
            if resp and not self._is_transient_ebus_write_error(resp):
                _LOGGER.warning(
                    "Non-transient eBUSd TCP write rejection for %s/%s -> '%s' (%s); aborting write without MQTT fallback",
                    target_circuit,
                    message,
                    payload,
                    resp,
                )
                return False

            if attempt < TCP_WRITE_MAX_ATTEMPTS:
                delay = TCP_WRITE_RETRY_DELAYS[
                    min(attempt - 1, len(TCP_WRITE_RETRY_DELAYS) - 1)
                ]
                _LOGGER.debug(
                    "Transient eBUSd TCP write failure (attempt %d/%d) for %s/%s -> '%s': %s; retrying in %.1fs",
                    attempt,
                    TCP_WRITE_MAX_ATTEMPTS,
                    target_circuit,
                    message,
                    payload,
                    last_err,
                    delay,
                )
                await asyncio.sleep(delay)

        _LOGGER.warning(
            "eBUSd write failed after %d attempts for %s/%s -> '%s': %s (check eBUS adapter signal/latency)",
            TCP_WRITE_MAX_ATTEMPTS,
            target_circuit,
            message,
            payload,
            last_err,
        )
        self._record_ebus_tx_error(
            f"{target_circuit}/{message}: {last_err}", write_failure=True
        )
        return False

    def resolve_write_message(self, circuit: str, message: str) -> str:
        """Resolve wire message name for a write target, validating controller aliases/blocks."""
        circuit_clean = validate_ebus_identifier("circuit", circuit)
        message_clean = validate_ebus_identifier("message", message)
        circuit_lower = circuit_clean.lower()
        target_circuit = self.resolve_circuit(circuit_clean)
        if (
            circuit_lower in self._controller_state_targets
            or target_circuit.lower() in self.controller_circuits
        ):
            resolved_msg, block_reason = self.controller_profile.resolve_write_message(
                message_clean
            )
            if block_reason is not None:
                raise HomeAssistantError(block_reason)
            return validate_ebus_identifier("message", resolved_msg)
        return message_clean

    async def async_write_parameter(
        self,
        circuit: str,
        message: str,
        value: Any,
    ) -> bool:
        """Write a parameter via acknowledged eBUSd TCP (with retries) or MQTT /set fallback.

        Returns True when the write was acknowledged over TCP or published over MQTT,
        and False when TCP exhausted all bus retries without delivering the write.
        """
        circuit = validate_ebus_identifier("circuit", circuit)
        message = self.resolve_write_message(circuit, message)
        payload = validate_ebus_write_payload(value)
        circuit_lower = circuit.lower()
        is_controller = circuit_lower in self._controller_state_targets
        is_outdoor = circuit_lower in OUTDOOR_CIRCUITS
        target_circuit = validate_ebus_identifier(
            "circuit", self.resolve_circuit(circuit)
        )

        tcp_result = await self._async_write_via_tcp(target_circuit, message, payload)
        if tcp_result is False:
            # All bus retries failed: do NOT apply a misleading optimistic state; notify
            # listeners so UI reverts immediately to the real cached bus state, and trigger
            # a confirmation read if safe.
            self._async_notify_message_listeners(circuit, message)
            if is_controller:
                for alt_circuit in self._controller_state_targets:
                    if alt_circuit != circuit_lower:
                        self._async_notify_message_listeners(alt_circuit, message)
            elif is_outdoor:
                for alt_circuit in OUTDOOR_CIRCUITS:
                    if alt_circuit != circuit_lower:
                        self._async_notify_message_listeners(alt_circuit, message)
            check_circuit = CIRCUIT_BASS3.lower() if is_controller else circuit.lower()
            if (check_circuit, message) in ACTIVE_READ_CONFIRMATION_MESSAGES:
                self._schedule_confirmation_get(
                    circuit, message, key_circuit=check_circuit
                )
            return False

        if tcp_result is None:
            topic = f"{self.mqtt_prefix}/{target_circuit}/{message}/set"
            _LOGGER.debug("Publishing eBUSd write: %s -> '%s'", topic, payload)
            await mqtt.async_publish(self.hass, topic, payload, qos=0, retain=False)

        # Optimistic local update so Home Assistant UI reflects the user's action immediately.
        # For passive 'u' messages this is the ONLY state refresh until MiGo Link (f1) or the
        # controller (10) polls the register again, so it must update the real field names.
        self._apply_optimistic_update(circuit, message, value)
        self._async_notify_message_listeners(circuit, message)
        if is_controller:
            for alt_circuit in self._controller_state_targets:
                if alt_circuit != circuit_lower:
                    self._apply_optimistic_update(alt_circuit, message, value)
                    self._async_notify_message_listeners(alt_circuit, message)
        elif is_outdoor:
            for alt_circuit in OUTDOOR_CIRCUITS:
                if alt_circuit != circuit_lower:
                    self._apply_optimistic_update(alt_circuit, message, value)
                    self._async_notify_message_listeners(alt_circuit, message)

        # Schedule confirmation /get ONLY when falling back to unacknowledged MQTT for active
        # read commands (r / r9 whitelist). When TCP confirmed 'done', no extra /get is needed.
        if tcp_result is None:
            check_circuit = CIRCUIT_BASS3.lower() if is_controller else circuit.lower()
            key = (check_circuit, message)
            if key in ACTIVE_READ_CONFIRMATION_MESSAGES:
                self._schedule_confirmation_get(
                    circuit, message, key_circuit=check_circuit
                )
        return True

    @callback
    def _schedule_confirmation_get(
        self, circuit: str, message: str, *, key_circuit: str | None = None
    ) -> None:
        """Schedule a delayed /get confirmation read for a register."""
        key = ((key_circuit or circuit).lower(), message)
        if key in self._pending_get_unsubs:
            self._pending_get_unsubs.pop(key)()

        @callback
        def _confirm_get(_now: datetime) -> None:
            self._pending_get_unsubs.pop(key, None)
            self._schedule_task(self.async_request_get(circuit, message))

        self._pending_get_unsubs[key] = async_call_later(
            self.hass, SET_CONFIRMATION_DELAY_SECONDS, _confirm_get
        )

    @callback
    def _optimistically_clear_zone_status(
        self, zone: int, expected_status: str, *, force_off: bool = False
    ) -> None:
        """Clear stale Z<n>Status ('veto'/'holidayaway'/'ventilation') optimistically and schedule /get."""
        status_msg = f"Z{zone}Status"
        opmode_msg = f"Z{zone}OpMode"
        status_now = (self.get_str(CIRCUIT_BASS3, status_msg, "value") or "").lower()
        if status_now != expected_status.lower():
            return
        op_now = (self.get_str(CIRCUIT_BASS3, opmode_msg, "value") or "").lower()
        optimistic_status = "off" if (force_off or op_now == "off") else "auto"
        for ctrl_circuit in self._controller_state_targets:
            self._apply_optimistic_update(ctrl_circuit, status_msg, optimistic_status)
            self._async_notify_message_listeners(ctrl_circuit, status_msg)
        self._schedule_confirmation_get(
            CIRCUIT_BASS3, status_msg, key_circuit=CIRCUIT_BASS3.lower()
        )

    @callback
    def _optimistically_clear_z1_status(
        self, expected_status: str, *, force_off: bool = False
    ) -> None:
        """Clear stale Z1Status ('veto'/'holidayaway') optimistically and schedule /get."""
        self._optimistically_clear_zone_status(1, expected_status, force_off=force_off)

    @callback
    def _optimistically_set_holiday_status(self) -> None:
        """Apply optimistic 'holidayaway' status across active zones + DHW and schedule /get confirmation."""
        active_zones = getattr(self, "heating_circuits", 1)
        for zone in range(1, active_zones + 1):
            status_msg = f"Z{zone}Status"
            for ctrl_circuit in self._controller_state_targets:
                self._apply_optimistic_update(ctrl_circuit, status_msg, "holidayaway")
                self._async_notify_message_listeners(ctrl_circuit, status_msg)
            self._schedule_confirmation_get(
                CIRCUIT_BASS3, status_msg, key_circuit=CIRCUIT_BASS3.lower()
            )
            self._schedule_confirmation_get(
                CIRCUIT_BASS3,
                f"Z{zone}ActualRoomTempDesired",
                key_circuit=CIRCUIT_BASS3.lower(),
            )
        for ctrl_circuit in self._controller_state_targets:
            self._apply_optimistic_update(ctrl_circuit, "HwcStatus", "holidayaway")
            self._async_notify_message_listeners(ctrl_circuit, "HwcStatus")
        self._schedule_confirmation_get(
            CIRCUIT_BASS3, "HwcStatus", key_circuit=CIRCUIT_BASS3.lower()
        )

    @callback
    def _optimistically_clear_hwc_status(self, expected_status: str) -> None:
        """Clear stale HwcStatus ('holidayaway'/'load') optimistically and schedule /get confirmation."""
        hwc_now = (self.get_str(CIRCUIT_BASS3, "HwcStatus", "value") or "").lower()
        if hwc_now == expected_status.lower():
            hwc_op = (self.get_str(CIRCUIT_BASS3, "HwcOpMode", "value") or "").lower()
            optimistic_hwc = "off" if hwc_op == "off" else "auto"
            for ctrl_circuit in self._controller_state_targets:
                self._apply_optimistic_update(ctrl_circuit, "HwcStatus", optimistic_hwc)
                self._async_notify_message_listeners(ctrl_circuit, "HwcStatus")
        self._schedule_confirmation_get(
            CIRCUIT_BASS3, "HwcStatus", key_circuit=CIRCUIT_BASS3.lower()
        )

    @callback
    def async_apply_optimistic_cooling_lock(
        self, start_date: str, end_date: str
    ) -> None:
        """Apply optimistic CoolingReleaseStatus for a Lock 1 date window and schedule /get confirmation."""
        released = _is_cooling_window_active_today(
            start_date, end_date, dt_util.now().date()
        )
        optimistic_val = "on" if released else "off"
        for ctrl_circuit in self._controller_state_targets:
            self._apply_optimistic_update(
                ctrl_circuit, "CoolingReleaseStatus", optimistic_val
            )
            self._async_notify_message_listeners(ctrl_circuit, "CoolingReleaseStatus")
        self._schedule_confirmation_get(
            CIRCUIT_BASS3, "CoolingReleaseStatus", key_circuit=CIRCUIT_BASS3.lower()
        )

    def _apply_optimistic_update(self, circuit: str, message: str, value: Any) -> None:
        """Store a written value locally using the same field names ebusd publishes.

        - Multi-value payloads ("01;01;99", "6;0;22;0") are split and mapped to their
          named fields (day/month/year, from_hour/from_min/to_hour/to_min), keeping any
          extra read-only field (e.g. CoolingTimer cooling_temp) untouched.
        - Single values update the only published field if it is not named 'value'
          (e.g. 'temp'), otherwise the canonical 'value' field.
        """
        circuit_key = circuit.lower()
        msg_lower = message.lower()
        canonical = self._canonical_names.get((circuit_key, msg_lower), message)
        self._canonical_names[(circuit_key, msg_lower)] = canonical
        current = dict(self._state.get((circuit_key, canonical)) or {})

        if isinstance(value, str) and ";" in value:
            parts = [_coerce_scalar(part) for part in value.split(";")]
            profile = getattr(self, "_controller_profile", VRC720_PROFILE)
            layout = _multi_field_layout(
                canonical,
                current,
                timer_write_fields=profile.timer_write_fields,
            )
            if layout:
                if len(parts) == 4 and layout == TIMER_WRITE_FIELDS:
                    current.update(
                        zip(
                            ("from_hour", "from_min", "to_hour", "to_min"),
                            parts,
                            strict=False,
                        )
                    )
                else:
                    current.update(zip(layout, parts, strict=False))
                    if "CoolingTimer_" in canonical and "temp" in current:
                        current["cooling_temp"] = current["temp"]
            else:
                current["value"] = value.strip()
        else:
            scalar = _coerce_scalar(value)
            if len(current) == 1 and "value" not in current:
                current[next(iter(current))] = scalar
            else:
                current["value"] = scalar

        self._state[(circuit_key, canonical)] = current
        sources = getattr(self, "_message_sources", None)
        if isinstance(sources, dict):
            sources[(circuit_key, msg_lower)] = "optimistic"
            if canonical.lower() != msg_lower:
                sources[(circuit_key, canonical.lower())] = "optimistic"

    @callback
    def async_set_optimistic_active_slots(
        self, prefix: str, day_name: str, count: int
    ) -> None:
        """Update optimistic active slot count for a day across all controller circuits."""
        short_day = DAY_SHORT_KEYS.get(day_name)
        if not short_day:
            return
        msg_name = f"{prefix}_Slots"
        for circuit in self._controller_state_targets:
            state_key = (circuit, msg_name)
            existing = dict(self._state.get(state_key, {}))
            existing[short_day] = count
            self._state[state_key] = existing
            self._async_notify_message_listeners(circuit, msg_name)

    @callback
    def async_invalidate_active_slots(self, prefix: str, day_name: str) -> None:
        """Invalidate cached active slot count for a day across all controller circuits on write failure."""
        short_day = DAY_SHORT_KEYS.get(day_name)
        if not short_day:
            return
        msg_name = f"{prefix}_Slots"
        for circuit in self._controller_state_targets:
            state_key = (circuit, msg_name)
            if state_key in self._state:
                existing = dict(self._state[state_key])
                existing.pop(short_day, None)
                self._state[state_key] = existing
                self._async_notify_message_listeners(circuit, msg_name)

    @callback
    def _async_sync_hmux0_only_entities(self, is_split_hmu: bool) -> None:
        """Disable or re-enable HMUX0-exclusive per-mode electrical sensors in Entity Registry."""
        entry_id = getattr(self.entry, "entry_id", None)
        if not isinstance(entry_id, str) or not entry_id:
            return
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(self.hass)
        hmux0_uids = {
            f"{entry_id}_{suffix}" for suffix in HMUX0_ONLY_SENSOR_UNIQUE_ID_SUFFIXES
        }
        for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry_id)):
            if getattr(reg_entry, "unique_id", None) not in hmux0_uids:
                continue
            if is_split_hmu and reg_entry.disabled_by is None:
                ent_reg.async_update_entity(
                    reg_entry.entity_id,
                    disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                )
            elif (
                not is_split_hmu
                and reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
            ):
                ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=None)

    @callback
    def _async_maybe_auto_enable_solar_entity(
        self, msg_lower: str, parsed: dict[str, Any]
    ) -> None:
        """One-shot passive auto-enable for disabled-by-default optional controller entities.

        Covers optional solar telemetry and optional hydraulic/storage probes
        (SystemFlowTemp, HcStorageTempTop/Bottom, HwcStorageTempTop/Bottom).
        Only promotes entities disabled by the integration (never overrides user
        disables and never auto-disables back, preventing config-entry reload loops).
        """
        if msg_lower in self._auto_enabled_solar_messages:
            return
        uid_suffix = PASSIVE_AUTO_ENABLE_UID_SUFFIXES.get(msg_lower)
        if not uid_suffix:
            return
        raw_val = parsed.get("value")
        if raw_val is None:
            return

        if msg_lower == "solarpump":
            if str(raw_val).strip().lower() not in (
                "on",
                "off",
                "0",
                "1",
                "true",
                "false",
                "yes",
                "no",
            ):
                return
        elif msg_lower in ("solarpumphours", "solaryieldtotal"):
            try:
                num_val = float(raw_val)
            except (ValueError, TypeError):
                return
            if not math.isfinite(num_val) or num_val <= 0.0:
                return
        else:
            try:
                temp_val = float(raw_val)
            except (ValueError, TypeError):
                return
            if not math.isfinite(temp_val) or not (-40.0 <= temp_val <= 250.0):
                return

        entry_id = getattr(self.entry, "entry_id", None)
        if not isinstance(entry_id, str) or not entry_id:
            return
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(self.hass)
        target_uid = f"{entry_id}_{uid_suffix}"
        for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry_id)):
            if getattr(reg_entry, "unique_id", None) != target_uid:
                continue
            self._auto_enabled_solar_messages.add(msg_lower)
            if reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                _LOGGER.info(
                    "Detected live optional controller telemetry (%s); auto-enabling %s",
                    msg_lower,
                    reg_entry.entity_id,
                )
                ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=None)
            return

    @callback
    def _async_maybe_auto_enable_hydraulic_entity(
        self, msg_lower: str, parsed: dict[str, Any]
    ) -> None:
        """One-shot auto-enable for disabled-by-default hydraulic backup-heater and LPC sensors.

        - RunDataHeaterFlowTemp: enables both ``vwzio_heater_flow_temp`` and
          ``backup_heater_power`` on any finite temperature in [-40, 250] °C
          (modules without an immersion heater probe such as HPIM 7 / VWZ AI reply -inf -> None,
          so a finite probe reading confirms physical backup-heater hardware even while idle).
        - RunDataBackupHeaterPower: also independently enables ``backup_heater_power`` on
          finite power >= 100 W (filters 0 W idle and HW=0504 5 W hydraulic board standby draw).
        - LpcPowerLimit: enables ``lpc_power_limit`` on active power limits (0 < W < 655350).

        Only promotes entities disabled by the integration (never overrides user
        disables and never auto-disables back).
        """
        if msg_lower in self._auto_enabled_hydraulic_messages:
            return
        uid_suffix = HYDRAULIC_AUTO_ENABLE_UID_SUFFIXES.get(msg_lower)
        if not uid_suffix:
            return
        raw_val = parsed.get("value")
        if raw_val is None:
            return
        try:
            num_val = float(raw_val)
        except (ValueError, TypeError):
            return
        if not math.isfinite(num_val):
            return

        if msg_lower == "rundatabackupheaterpower":
            if num_val < BACKUP_HEATER_AUTO_ENABLE_MIN_POWER_W:
                return
        elif msg_lower == "lpcpowerlimit":
            if not (0.0 < num_val < LPC_POWER_LIMIT_INACTIVE_SENTINEL):
                return
        elif not (-40.0 <= num_val <= 250.0):
            return

        entry_id = getattr(self.entry, "entry_id", None)
        if not isinstance(entry_id, str) or not entry_id:
            return
        from homeassistant.helpers import entity_registry as er

        target_keys = [msg_lower]
        if (
            msg_lower == "rundataheaterflowtemp"
            and "rundatabackupheaterpower" not in self._auto_enabled_hydraulic_messages
            and "rundatabackupheaterpower" in HYDRAULIC_AUTO_ENABLE_UID_SUFFIXES
        ):
            target_keys.append("rundatabackupheaterpower")

        uid_to_key = {
            f"{entry_id}_{HYDRAULIC_AUTO_ENABLE_UID_SUFFIXES[k]}": k
            for k in target_keys
        }
        ent_reg = er.async_get(self.hass)
        for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry_id)):
            matched_key = uid_to_key.get(getattr(reg_entry, "unique_id", None) or "")
            if matched_key is None:
                continue
            self._auto_enabled_hydraulic_messages.add(matched_key)
            if reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                _LOGGER.info(
                    "Detected live hydraulic telemetry (%s=%s); auto-enabling %s",
                    msg_lower,
                    num_val,
                    reg_entry.entity_id,
                )
                ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=None)

    @callback
    def _async_maybe_auto_enable_fan2_entities(
        self, msg_lower: str, parsed: dict[str, Any]
    ) -> None:
        """One-shot auto-enable for all 3 Fan 2 entities on dual-fan outdoor units.

        Triggered when any live Fan 2 speed/hours/starts telemetry reports > 0.
        Single-fan outdoor units always report 0 and keep all 3 entities disabled
        with zero periodic polling traffic.
        """
        if self._auto_enabled_fan2:
            return
        raw_val = parsed.get("value")
        if raw_val is None:
            return
        try:
            num_val = float(raw_val)
        except (ValueError, TypeError):
            return
        if not math.isfinite(num_val) or num_val <= 0.0:
            return

        entry_id = getattr(self.entry, "entry_id", None)
        if not isinstance(entry_id, str) or not entry_id:
            return
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(self.hass)
        target_uids = {f"{entry_id}_{s}" for s in FAN2_AUTO_ENABLE_UID_SUFFIXES}
        matched_any = False
        for reg_entry in list(er.async_entries_for_config_entry(ent_reg, entry_id)):
            if getattr(reg_entry, "unique_id", None) not in target_uids:
                continue
            matched_any = True
            if reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                _LOGGER.info(
                    "Detected live dual-fan outdoor telemetry (%s=%s); auto-enabling %s",
                    msg_lower,
                    num_val,
                    reg_entry.entity_id,
                )
                ent_reg.async_update_entity(reg_entry.entity_id, disabled_by=None)
        if matched_any:
            self._auto_enabled_fan2 = True

    def _is_outdoor_sw_at_least(self, min_sw: int) -> bool:
        """Return True unless outdoor SW is confirmed numerically below min_sw."""
        if self._detected_outdoor_sw is None:
            return True
        sw_str = self._detected_outdoor_sw.strip()
        if not sw_str.isdigit():
            return True
        return int(sw_str) >= min_sw

    def _is_hmu_flow_pressure_supported(self) -> bool:
        """Return True unless outdoor SW is confirmed unsupported ([id_sw=901;>=903])."""
        if self._detected_outdoor_sw is None:
            return True
        sw_str = self._detected_outdoor_sw.strip()
        if not sw_str.isdigit():
            return True
        sw_num = int(sw_str)
        return (
            sw_num >= HMU_FLOW_PRESSURE_MIN_SW or sw_num in HMU_FLOW_PRESSURE_ALLOWED_SW
        )

    def _is_hmu_compressor_mode_stats_supported(self) -> bool:
        """Return True unless outdoor SW is confirmed below 0901 ([id_sw>=901])."""
        return self._is_outdoor_sw_at_least(HMU_COMPRESSOR_MODE_STATS_MIN_SW)

    def _is_hmu_message_supported_for_sw(self, message: str) -> bool:
        """Return False when message is gated by an HMU SW threshold higher than detected SW."""
        if message == "FlowPressure":
            return self._is_hmu_flow_pressure_supported()
        if message in _HMU_SW902_COMPRESSOR_MESSAGES:
            return self._is_hmu_compressor_mode_stats_supported()
        return True

    def _record_detected_outdoor_sw(self, sw_ver: str | None) -> None:
        """Record confirmed outdoor SW version and drop SW-gated registers unsupported by it."""
        if not sw_ver or not sw_ver.strip():
            return
        self._detected_outdoor_sw = sw_ver.strip()
        self._pending_hydration = [
            (c, m)
            for (c, m) in self._pending_hydration
            if not (
                c in OUTDOOR_CIRCUITS and not self._is_hmu_message_supported_for_sw(m)
            )
        ]

    @callback
    def _async_enqueue_missing_hmu_b516_hydration(self) -> None:
        """Queue remaining b5 16 Wh counters once an HMU unit confirms b5 16 support."""
        missing_b516 = [
            (CIRCUIT_HMU, msg_name)
            for msg_name in OUTDOOR_B516_ENERGY_MESSAGES
            if not self.has_message(CIRCUIT_HMU, msg_name)
            and (CIRCUIT_HMU, msg_name) not in self._pending_hydration
        ]
        if not missing_b516:
            return
        if self._hydration_task is not None and not self._hydration_task.done():
            # Prepend to the front of the queue so PrEnergyThermal*/EnvYield* hydrate
            # immediately instead of waiting behind dozens of slow registers.
            self._pending_hydration[:0] = missing_b516
        elif self._initial_hydration_started:
            self._hydration_task = self.hass.async_create_background_task(
                self._async_run_hydration_queue(missing_b516),
                name=f"{self.entry.domain}_hmu_b516_hydration",
            )

    @callback
    def _async_notify_outdoor_b516_energy_listeners(self) -> None:
        """Notify thermal/environmental energy sensor listeners after b5 16 probe resolves."""
        for msg_name in (
            "PrEnergyThermalHc",
            "PrEnergyThermalHwc",
            "PrEnergyThermalCool",
            "PrEnergyEnvYieldHc",
            "PrEnergyEnvYieldHwc",
            "PrEnergyEnvYieldCool",
        ):
            self._async_notify_message_listeners(CIRCUIT_HMUX0, msg_name)
            self._async_notify_message_listeners(CIRCUIT_HMU, msg_name)

    @staticmethod
    def _is_transient_b516_probe_err(parsed: dict[str, Any], raw_payload: str) -> bool:
        """Return True if a b5 16 probe ERR is a transient bus/arbitration failure."""
        err_text = (
            f"{raw_payload} {' '.join(str(v) for v in parsed.values())}"
        ).lower()
        if "err:" not in err_text:
            return False
        transient_markers = (
            "timeout",
            "no signal",
            "arbitration",
            "busy",
            "syn",
        )
        return any(marker in err_text for marker in transient_markers)

    @staticmethod
    def _is_definite_b516_unsupported_err(
        parsed: dict[str, Any], raw_payload: str
    ) -> bool:
        """Return True only for deterministic protocol refusals proving HMU lacks b5 16.

        Transient bus errors (timeout, no signal, busy, arbitration) and missing CSV
        definitions ('element not found') must NOT disable b5 16 entities, otherwise
        flipping disabled_by off and back on triggers Home Assistant config-entry reloads.
        """
        err_text = (
            f"{raw_payload} {' '.join(str(v) for v in parsed.values())}"
        ).lower()
        if "err:" not in err_text:
            return False
        non_definitive_markers = (
            "element not found",
            "timeout",
            "no signal",
            "arbitration",
            "busy",
            "syn",
        )
        return not any(marker in err_text for marker in non_definitive_markers)

    def has_outdoor_b516_energy(self) -> bool:
        """Return True if the outdoor unit has confirmed b5 16 Wh energy counters."""
        if self._outdoor_b516_energy_detected:
            return True
        return any(
            self.get_float(CIRCUIT_HMUX0, msg_name, "energy") is not None
            for msg_name in OUTDOOR_B516_ENERGY_MESSAGES
        )

    def should_suppress_legacy_hmu_energy_fallback(self) -> bool:
        """Return True when coarse legacy kWh energy fallbacks must be suppressed on HMU.

        Prevents large positive/negative statistics spikes on HMU00 HW=5103 units that
        support b5 16 Wh counters during startup retained-wait, pending b5 16 probe,
        transient probe bus errors (e.g. arbitration lost with NETX2), or once any b5 16
        counter has been detected.
        """
        return (
            self.has_outdoor_b516_energy()
            or self._hydration_timer_unsub is not None
            or self._outdoor_b516_probe_pending
            or self._outdoor_b516_probe_transient_failure
        )

    @callback
    def _async_on_outdoor_circuit_changed(self, new_circuit: str) -> None:
        """Handle outdoor circuit transition (e.g. late HMU detection)."""
        is_split_hmu = new_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00)
        # Never speculatively disable HMUX0/b516 entities on HMU transition:
        # HMU00 HW=5103 supports b5 16 Wh counters, and disabling them here only to
        # re-enable them seconds later when PrEnergyElectricHc arrives causes Home
        # Assistant to schedule an endless config-entry reload loop every 30s (issue #16).
        # Legacy Split HMUs without b5 16 disable them once PrEnergyElectricHc returns
        # a deterministic refusal.
        if not is_split_hmu or self._outdoor_b516_energy_detected:
            self._async_sync_hmux0_only_entities(is_split_hmu=False)
        if is_split_hmu:
            # 1. Purge incompatible HMUX0-exclusive (and deferred b516 until probed) messages
            excluded_hmu = (
                HMUX0_EXCLUSIVE_MESSAGES
                | OPTIONAL_HMUX0_EXCLUSIVE_MESSAGES
                | (
                    frozenset()
                    if self.has_outdoor_b516_energy()
                    else HMU_DEFERRED_B516_MESSAGES
                )
            )
            self._pending_hydration = [
                (c, m)
                for (c, m) in self._pending_hydration
                if not (c in OUTDOOR_CIRCUITS and m in excluded_hmu)
                and not (c == CIRCUIT_HMUX0 and m == "PrEnergyElectricHc")
                and not (
                    c in OUTDOOR_CIRCUITS
                    and not self._is_hmu_message_supported_for_sw(m)
                )
            ]
            # 2. Find missing HMU specific messages (base hydration + enabled optional outdoor registers)
            hmu_candidates = list(
                dict.fromkeys(
                    [
                        *HMU_HW5103_HYDRATION_MESSAGES,
                        *(
                            (CIRCUIT_HMU, m)
                            for c, m in self._optional_poll_counts
                            if c in OUTDOOR_CIRCUITS
                            and not self._is_unsupported_optional_outdoor_message(c, m)
                        ),
                        *(
                            (CIRCUIT_HMU, m)
                            for c, m in self._optional_live_poll_counts
                            if c in OUTDOOR_CIRCUITS
                            and not self._is_unsupported_optional_outdoor_message(c, m)
                        ),
                    ]
                )
            )
            missing_hmu = [
                (c, m)
                for (c, m) in hmu_candidates
                if not self.has_message(c, m)
                and (c, m) not in self._pending_hydration
                and not (
                    m == "PrEnergyElectricHc" and self._outdoor_b516_energy_unsupported
                )
                and self._is_hmu_message_supported_for_sw(m)
            ]
            if missing_hmu:
                has_b516_probe = (
                    CIRCUIT_HMU,
                    "PrEnergyElectricHc",
                ) in missing_hmu and not self._outdoor_b516_energy_detected
                if self._hydration_task is not None and not self._hydration_task.done():
                    # Append missing HMU messages to currently running queue
                    if has_b516_probe:
                        self._outdoor_b516_probe_pending = True
                    self._pending_hydration.extend(missing_hmu)
                elif self._initial_hydration_started:
                    # Initial hydration already ran and finished; start a new queue for HMU
                    if has_b516_probe:
                        self._outdoor_b516_probe_pending = True
                    self._hydration_task = self.hass.async_create_background_task(
                        self._async_run_hydration_queue(missing_hmu),
                        name=f"{self.entry.domain}_hmu_late_hydration",
                    )
        if any((c, m.lower()) in THERMO_TRIGGER_MESSAGES for (c, m) in self._state):
            self._async_recalculate_thermodynamics()

    @callback
    def _async_on_controller_circuit_changed(self, new_circuit: str) -> None:
        """Purge stale retained state from old circuits and re-hydrate when controller circuit switches (e.g. 700 -> b7s)."""
        self._unsupported_bus_messages = {
            k for k in self._unsupported_bus_messages if k[0] != CIRCUIT_BASS3
        }
        if self._missing_controller_registers:
            self._missing_controller_registers = {
                m
                for m in self._missing_controller_registers
                if m.startswith(("vr_71_", "vr7x_", "big00_"))
            }
            if not self._missing_controller_registers:
                self._async_set_repair_issue(
                    ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                )

        # Purge mirrored entries sourced only from retained frames of a previous controller
        # circuit (e.g. stale retained 700/* received before b7s/* during 700 -> b7s migration)
        # so initial or late hydration fetches authoritative values from new_circuit.
        new_circuit_lower = new_circuit.lower()
        new_circuit_msgs = set(
            self._direct_controller_messages.get(new_circuit_lower, ())
        )
        for (
            src_low,
            dst_name,
        ) in self._controller_profile.scoped_message_aliases.items():
            if src_low in new_circuit_msgs:
                new_circuit_msgs.add(dst_name.lower())

        for target_circuit in self._controller_state_targets:
            stale_keys = [
                (c, m)
                for (c, m) in self._state
                if c == target_circuit
                and self._message_sources.get((target_circuit, m.lower())) == "retained"
                and m.lower() not in new_circuit_msgs
            ]
            for stale_c, stale_m in stale_keys:
                self._state.pop((stale_c, stale_m), None)
                self._canonical_names.pop((stale_c, stale_m.lower()), None)
                self._message_timestamps.pop((stale_c, stale_m.lower()), None)
                self._message_sources.pop((stale_c, stale_m.lower()), None)

        if not self._initial_hydration_started or self._unloaded:
            return
        candidate_messages = [
            *self._controller_profile.controller_hydration_messages(
                self.heating_circuits
            ),
            *self._controller_profile.timer_hydration_messages(self.heating_circuits),
            *(
                (c, m)
                for c, m in self._optional_poll_counts
                if c == CIRCUIT_BASS3
                and not self._is_unsupported_optional_controller_message(c, m)
            ),
            *(
                (c, m)
                for c, m in self._optional_live_poll_counts
                if c == CIRCUIT_BASS3
                and not self._is_unsupported_optional_controller_message(c, m)
            ),
        ]
        pending_set = set(self._pending_hydration)
        missing_ctrl = [
            (CIRCUIT_BASS3, m)
            for _c, m in dict.fromkeys(candidate_messages)
            if not self.has_message(CIRCUIT_BASS3, m)
            and (CIRCUIT_BASS3, m) not in pending_set
        ]
        if not missing_ctrl:
            return
        _LOGGER.info(
            "Controller circuit switched to '%s'; re-hydrating %d missing messages",
            new_circuit,
            len(missing_ctrl),
        )
        if self._hydration_task is not None and not self._hydration_task.done():
            self._pending_hydration.extend(missing_ctrl)
        else:
            self._hydration_task = self._schedule_background_task(
                self._async_run_hydration_queue(missing_ctrl),
                name=f"{self.entry.domain}_controller_late_hydration",
            )

    @callback
    def _async_on_hydraulic_circuit_changed(self, new_circuit: str) -> None:
        """Re-hydrate missing hydraulic registers when active circuit switches (e.g. vwzio -> vwz)."""
        if self._unloaded:
            return
        candidate_messages: list[str] = list(
            dict.fromkeys(
                [
                    *(
                        m
                        for c, m in ESSENTIAL_HYDRATION_MESSAGES
                        if c in HYDRAULIC_CIRCUITS
                    ),
                    *(
                        m
                        for c, m in FALLBACK_SLOW_VWZIO_MESSAGES
                        if c in HYDRAULIC_CIRCUITS
                    ),
                    *(
                        m
                        for c, m in self._optional_poll_counts
                        if c in HYDRAULIC_CIRCUITS
                    ),
                ]
            )
        )
        pending_msgs = {
            m for c, m in self._pending_hydration if c in HYDRAULIC_CIRCUITS
        }
        missing_hydraulic = [
            (new_circuit, m)
            for m in candidate_messages
            if not self.has_message(new_circuit, m)
            and m not in pending_msgs
            and self._unsupported_msg_key(new_circuit, m)
            not in self._unsupported_bus_messages
        ]
        if not missing_hydraulic:
            return
        if self._hydration_task is not None and not self._hydration_task.done():
            self._pending_hydration.extend(missing_hydraulic)
        elif self._initial_hydration_started:
            self._hydration_task = self.hass.async_create_background_task(
                self._async_run_hydration_queue(missing_hydraulic),
                name=f"{self.entry.domain}_hydraulic_late_hydration",
            )

    @callback
    def _async_schedule_ebusd_restart_rehydration(self) -> None:
        """Schedule a single delayed re-hydration for still-missing registers after eBUSd restarts."""
        if self._unloaded or self.hass is None:
            return
        if not (
            self._initial_hydration_started or self._hydration_timer_unsub is not None
        ):
            return
        # If initial hydration hasn't fired yet, defer it until after eBUSd finishes scanning
        if self._hydration_timer_unsub is not None:
            self._hydration_timer_unsub()
            self._hydration_timer_unsub = None
        if self._hydration_retry_unsub is not None:
            self._hydration_retry_unsub()
            self._hydration_retry_unsub = None
        if self._ebusd_restart_rehydrate_unsub is not None:
            self._ebusd_restart_rehydrate_unsub()
            self._ebusd_restart_rehydrate_unsub = None
        _LOGGER.debug(
            "eBUSd restart detected; scheduling missing-entity re-hydration in %.1fs",
            EBUSD_RESTART_REHYDRATION_DELAY_SECONDS,
        )
        self._ebusd_restart_rehydrate_unsub = async_call_later(
            self.hass,
            EBUSD_RESTART_REHYDRATION_DELAY_SECONDS,
            self._async_on_ebusd_restart_rehydrate,
        )

    @callback
    def _async_on_ebusd_restart_rehydrate(self, now: datetime) -> None:
        """Re-hydrate only still-missing entities after eBUSd finishes post-restart scan."""
        self._ebusd_restart_rehydrate_unsub = None
        if self._unloaded:
            return
        if self._hydration_task is not None and not self._hydration_task.done():
            # Initial or previous hydration is still running; retry shortly once it settles
            self._ebusd_restart_rehydrate_unsub = async_call_later(
                self.hass,
                15.0,
                self._async_on_ebusd_restart_rehydrate,
            )
            return
        self._async_start_initial_hydration(
            now, include_big00=not self.is_ebusd_tcp_enabled
        )

    @callback
    def _async_start_initial_hydration(
        self, _now: datetime, *, include_big00: bool = True
    ) -> None:
        """Start background task to hydrate missing messages after retained wait."""
        self._hydration_timer_unsub = None
        if self._hydration_retry_unsub is not None:
            self._hydration_retry_unsub()
            self._hydration_retry_unsub = None
        self._initial_hydration_started = True
        base_hydration: list[tuple[str, str]] = [
            *self._controller_profile.controller_hydration_messages(
                self.heating_circuits
            ),
            *((c, m) for c, m in ESSENTIAL_HYDRATION_MESSAGES if c != CIRCUIT_BASS3),
        ]
        if self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00):
            excluded_hmu = HMUX0_EXCLUSIVE_MESSAGES | (
                frozenset()
                if self.has_outdoor_b516_energy()
                else HMU_DEFERRED_B516_MESSAGES
            )
            missing: list[tuple[str, str]] = [
                (circuit, message)
                for circuit, message in base_hydration
                if not (circuit in OUTDOOR_CIRCUITS and message in excluded_hmu)
                and not (
                    circuit in OUTDOOR_CIRCUITS
                    and message == "PrEnergyElectricHc"
                    and self._outdoor_b516_energy_unsupported
                )
                and not self.has_message(circuit, message)
            ]
            # Rewrite outdoor probe circuit to CIRCUIT_HMU so HMU b516 probe runs first
            missing = [
                (CIRCUIT_HMU if c in OUTDOOR_CIRCUITS else c, m) for c, m in missing
            ]
            for circuit, message in HMU_HW5103_HYDRATION_MESSAGES:
                if (
                    message == "PrEnergyElectricHc"
                    and self._outdoor_b516_energy_unsupported
                ):
                    continue
                if not self._is_hmu_message_supported_for_sw(message):
                    continue
                if (
                    not self.has_message(circuit, message)
                    and (
                        circuit,
                        message,
                    )
                    not in missing
                ):
                    missing.append((circuit, message))
            # Prioritize b5 16 probe / energy counters first to avoid kWh->Wh jumps on HA restart
            if (CIRCUIT_HMU, "PrEnergyElectricHc") in missing:
                missing.remove((CIRCUIT_HMU, "PrEnergyElectricHc"))
                missing.insert(0, (CIRCUIT_HMU, "PrEnergyElectricHc"))
                if not self.has_outdoor_b516_energy():
                    self._outdoor_b516_probe_pending = True
            elif self.has_outdoor_b516_energy():
                b516_priority = [
                    (CIRCUIT_HMU, m)
                    for m in OUTDOOR_B516_ENERGY_MESSAGES
                    if (CIRCUIT_HMU, m) in missing
                ]
                if b516_priority:
                    missing = b516_priority + [
                        item for item in missing if item not in b516_priority
                    ]
        else:
            missing = [
                (circuit, message)
                for circuit, message in base_hydration
                if not self.has_message(circuit, message)
            ]
        if self.has_wireless_room_unit and not self.has_message(
            CIRCUIT_NETX3, "RoomTempDial"
        ):
            missing.append((CIRCUIT_NETX3, "RoomTempDial"))

        if self.has_vr70:
            for vr70_msg in ("SensorData", "Currenterror"):
                if not self.has_message(CIRCUIT_VR70, vr70_msg):
                    missing.append((CIRCUIT_VR70, vr70_msg))

        if self.has_vr71:
            for vr71_circuit, vr71_msg in VR71_HYDRATION_MESSAGES:
                if not self.has_message(vr71_circuit, vr71_msg):
                    missing.append((vr71_circuit, vr71_msg))

        if self.has_ebus_dhw_tank and include_big00:
            for big00_circuit, big00_msg in BIG00_HYDRATION_MESSAGES:
                if not self.has_message(big00_circuit, big00_msg):
                    missing.append((big00_circuit, big00_msg))

        for item in self._controller_profile.timer_hydration_messages(
            self.heating_circuits
        ):
            if item not in missing and not self.has_message(item[0], item[1]):
                missing.append(item)

        for item in self._collect_active_timer_slot_messages(only_if_missing=True):
            if item not in missing:
                missing.append(item)

        for item in self._optional_poll_counts:
            if (
                item not in missing
                and not self._is_unsupported_optional_outdoor_message(item[0], item[1])
                and not self._is_unsupported_optional_controller_message(
                    item[0], item[1]
                )
                and not self.has_message(item[0], item[1])
            ):
                missing.append(item)

        for item in self._optional_live_poll_counts:
            if (
                item not in missing
                and not self._is_unsupported_optional_outdoor_message(item[0], item[1])
                and not self._is_unsupported_optional_controller_message(
                    item[0], item[1]
                )
                and not self.has_message(item[0], item[1])
            ):
                missing.append(item)

        if not missing:
            _LOGGER.debug(
                "All essential eBUSd messages already hydrated via retained MQTT payloads"
            )
            if self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00):
                self._async_recalculate_thermodynamics()
                self._async_notify_outdoor_b516_energy_listeners()
            self._async_verify_custom_csv_after_hydration()
            return

        _LOGGER.info(
            "Starting staggered eBUSd initial hydration (/get) for %d missing messages (%.1fs step)",
            len(missing),
            HYDRATION_STEP_DELAY_SECONDS,
        )
        self._hydration_task = self.hass.async_create_background_task(
            self._async_run_hydration_queue(missing),
            name=f"{self.entry.domain}_initial_hydration",
        )

    def _collect_active_timer_slot_messages(
        self, *, only_if_missing: bool
    ) -> list[tuple[str, str]]:
        """Build daily weekly-timer slot /get targets from known <prefix>_Slots counts."""
        if self._controller_profile.is_vrc700:
            return []
        slot_targets: list[tuple[str, str]] = []
        for prefix in TIMER_CIRCUIT_PREFIXES.values():
            if prefix.startswith("Z2") and self.heating_circuits < 2:
                continue
            if prefix.startswith("Z3") and self.heating_circuits < 3:
                continue
            slots_data = self.get_message(CIRCUIT_BASS3, f"{prefix}_Slots")
            if not isinstance(slots_data, dict):
                continue
            max_slots = MAX_SLOTS_BY_TIMER_PREFIX.get(prefix, DEFAULT_MAX_TIMER_SLOTS)
            for day in WEEKDAYS_LIST:
                short_key = DAY_SHORT_KEYS[day]
                raw_count = slots_data.get(short_key)
                if raw_count is None:
                    continue
                try:
                    slot_count = int(float(raw_count))
                except (TypeError, ValueError):
                    continue
                for slot_idx in range(1, min(slot_count, max_slots) + 1):
                    suffix = "" if slot_idx == 1 else f"_Slot{slot_idx}"
                    msg_name = f"{prefix}_{day}{suffix}"
                    if not only_if_missing or not self.has_message(
                        CIRCUIT_BASS3, msg_name
                    ):
                        slot_targets.append((CIRCUIT_BASS3, msg_name))
        return slot_targets

    def _should_skip_hydration_item(self, circuit: str, message: str) -> bool:
        """Return True if a queued hydration item is already populated or unsupported."""
        if self.has_message(circuit, message):
            return True
        if (
            self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00)
            and circuit in OUTDOOR_CIRCUITS
            and (
                message in HMUX0_EXCLUSIVE_MESSAGES
                or (
                    message in HMU_DEFERRED_B516_MESSAGES
                    and not self.has_outdoor_b516_energy()
                )
            )
        ):
            return True
        if circuit in OUTDOOR_CIRCUITS and not self._is_hmu_message_supported_for_sw(
            message
        ):
            return True
        return (
            self._unsupported_msg_key(circuit, message)
            in self._unsupported_bus_messages
            or self._unsupported_msg_key(self.resolve_circuit(circuit), message)
            in self._unsupported_bus_messages
        )

    @callback
    def _async_on_hydration_retry(
        self, _now: datetime, candidates: list[tuple[str, str]]
    ) -> None:
        """Run one bounded retry pass for hydration targets that failed due to SYN/timeout."""
        self._hydration_retry_unsub = None
        if self._unloaded:
            return
        if self._hydration_task is not None and not self._hydration_task.done():
            return
        still_missing = list(
            dict.fromkeys(
                item
                for item in candidates
                if not self._should_skip_hydration_item(item[0], item[1])
            )
        )
        if not still_missing:
            return
        _LOGGER.info(
            "Retrying %d unanswered eBUSd hydration messages (bounded single pass)",
            len(still_missing),
        )
        self._hydration_task = self.hass.async_create_background_task(
            self._async_run_hydration_queue(still_missing, allow_retry=False),
            name=f"{self.entry.domain}_hydration_retry",
        )

    async def _async_run_hydration_queue(
        self,
        messages: list[tuple[str, str]],
        *,
        allow_retry: bool = True,
    ) -> None:
        """Publish /get sequentially with 0.8s spacing to avoid eBUS collisions."""
        self._pending_hydration = list(messages)
        attempted: list[tuple[str, str]] = []
        timer_slots_expanded = False
        try:
            while self._pending_hydration or not timer_slots_expanded:
                if not self._pending_hydration:
                    timer_slots_expanded = True
                    extra_timers = self._collect_active_timer_slot_messages(
                        only_if_missing=True
                    )
                    if extra_timers:
                        self._pending_hydration.extend(extra_timers)
                    continue
                circuit, message = self._pending_hydration.pop(0)
                if self._should_skip_hydration_item(circuit, message):
                    continue
                attempted.append((circuit, message))
                await self.async_request_get(circuit, message)
                await asyncio.sleep(HYDRATION_STEP_DELAY_SECONDS)
        except asyncio.CancelledError:
            _LOGGER.debug("Initial eBUSd hydration task cancelled")
            raise
        finally:
            self._pending_hydration.clear()
            if self._outdoor_b516_probe_pending:
                self._outdoor_b516_probe_pending = False
                self._async_recalculate_thermodynamics()
                self._async_notify_outdoor_b516_energy_listeners()
        _LOGGER.info("Completed initial staggered eBUSd hydration queue")
        self._async_verify_custom_csv_after_hydration()
        if allow_retry and attempted and not self._unloaded:
            pending_retry = list(
                dict.fromkeys(
                    item
                    for item in attempted
                    if not self._should_skip_hydration_item(item[0], item[1])
                )
            )
            if pending_retry:
                if self._hydration_retry_unsub is not None:
                    self._hydration_retry_unsub()

                @callback
                def _on_retry_timer(
                    now: datetime, items: list[tuple[str, str]] = pending_retry
                ) -> None:
                    self._async_on_hydration_retry(now, items)

                self._hydration_retry_unsub = async_call_later(
                    self.hass,
                    HYDRATION_RETRY_DELAY_SECONDS,
                    _on_retry_timer,
                )

    def _filter_stale_poll_messages(
        self,
        messages: list[tuple[str, str]],
        interval_seconds: int,
    ) -> list[tuple[str, str]]:
        """Drop messages that already received fresh live (non-retained) MQTT telemetry within the current cycle."""
        now = time.time()
        freshness_window = max(30.0, float(interval_seconds) * 0.85)
        stale: list[tuple[str, str]] = []
        for circuit, message in messages:
            last_ts = self.get_live_message_timestamp(circuit, message)
            if last_ts is None or (now - last_ts) >= freshness_window:
                stale.append((circuit, message))
        return stale

    async def _async_run_fallback_poll(self, _now: datetime) -> None:
        """Periodic fast fallback poll (full when no gateway, outdoor/hydraulic opt-in, or eBUS DHW cylinder)."""
        supplementary_gateway_mode = self.has_migo_link
        tank_only_mode = (
            supplementary_gateway_mode and not self.poll_outdoor_stats_with_gateway
        )
        if tank_only_mode and not self.has_ebus_dhw_tank:
            return
        if self._hydration_task is not None and not self._hydration_task.done():
            return
        if tank_only_mode:
            core_messages = self._filter_stale_poll_messages(
                list(BIG00_HYDRATION_MESSAGES),
                max(60, int(self.fallback_poll_interval)),
            )
            if not core_messages:
                return
            self._hydration_task = self._schedule_background_task(
                self._async_force_poll_queue(core_messages),
                name=f"{self.entry.domain}_fallback_poll",
            )
            return
        # Poll dynamic operational states, live thermodynamics & energy counters with gentle spacing
        if self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00):
            if supplementary_gateway_mode:
                # Skip registers already polled by eBUSd r1/r2/r9 in 08.hmu.HW5103.csv
                fallback_energy_messages: list[tuple[str, str]] = [
                    (CIRCUIT_HMU, "RunDataCompressorSpeed"),
                    (CIRCUIT_HMU, "RunDataFan1Speed"),
                    (CIRCUIT_HMU, "RunDataBuildingCPumpPower"),
                    (CIRCUIT_HMU, "RunDataFlowTempDesired"),
                    (CIRCUIT_HMU, "RunDataEEVPositionAbs"),
                    (CIRCUIT_HMU, "RunDataHeatOutput"),
                    (CIRCUIT_HMU, "RunDataCondensationTemp"),
                    (CIRCUIT_HMU, "RunDataCondensateTemp"),
                    (CIRCUIT_HMU, "RunDataEvaporationTemp"),
                    (CIRCUIT_HMU, "RunDataSuperheat"),
                    (CIRCUIT_HMU, "SubcoolingTemp"),
                    (CIRCUIT_HMU, "FlowPressure"),
                    (CIRCUIT_VWZIO, "PowerStatus"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHc"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHwc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHwc"),
                ]
            else:
                fallback_energy_messages = [
                    (CIRCUIT_HMU, "HMUStatusCode"),
                    (CIRCUIT_HMU, "StateCompressor"),
                    (CIRCUIT_HMU, "RunDataCompressorSpeed"),
                    (CIRCUIT_HMU, "RunDataFan1Speed"),
                    (CIRCUIT_HMU, "RunDataBuildingCPumpPower"),
                    (CIRCUIT_HMU, "PowerStatus"),
                    (CIRCUIT_HMU, "RunDataElectricPowerConsumption"),
                    (CIRCUIT_HMU, "RunDataFlowRate"),
                    (CIRCUIT_HMU, "RunDataFlowTemp"),
                    (CIRCUIT_HMU, "RunDataReturnTemp"),
                    (CIRCUIT_HMU, "RunDataFlowTempDesired"),
                    (CIRCUIT_HMU, "RunDataEEVPositionAbs"),
                    (CIRCUIT_HMU, "RunDataHeatOutput"),
                    (CIRCUIT_HMU, "RunDataCondensationTemp"),
                    (CIRCUIT_HMU, "RunDataCondensateTemp"),
                    (CIRCUIT_HMU, "RunDataEvaporationTemp"),
                    (CIRCUIT_HMU, "RunDataSuperheat"),
                    (CIRCUIT_HMU, "SubcoolingTemp"),
                    (CIRCUIT_HMU, "YieldHc"),
                    (CIRCUIT_HMU, "YieldHwc"),
                    (CIRCUIT_HMU, "YieldCooling"),
                    (CIRCUIT_HMU, "CopHc"),
                    (CIRCUIT_HMU, "CopHwc"),
                    (CIRCUIT_HMU, "CopCooling"),
                    (CIRCUIT_HMU, "TotalEnergyUsage"),
                    (CIRCUIT_HMU, "FlowPressure"),
                    (CIRCUIT_HMU, "EnergyIntegral"),
                    (CIRCUIT_HMU, "RunDataHighPressureSwitch"),
                    (CIRCUIT_VWZIO, "PowerStatus"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHc"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHwc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHwc"),
                ]
            if not self._is_hmu_flow_pressure_supported():
                fallback_energy_messages = [
                    item
                    for item in fallback_energy_messages
                    if item[1] != "FlowPressure"
                ]
            if self._outdoor_b516_energy_detected:
                fallback_energy_messages.extend(
                    (CIRCUIT_HMU, m) for m in OUTDOOR_B516_ENERGY_MESSAGES
                )
        else:
            if supplementary_gateway_mode:
                # Skip registers already polled by eBUSd r1/r2/r9 in 08.hmux0.csv
                fallback_energy_messages = [
                    (CIRCUIT_HMUX0, "HMUStatusCode"),
                    (CIRCUIT_HMUX0, "RunDataCompressorSpeed"),
                    (CIRCUIT_HMUX0, "RunDataFan1Speed"),
                    (CIRCUIT_HMUX0, "RunDataBuildingCPumpPower"),
                    (CIRCUIT_HMUX0, "PowerStatus"),
                    (CIRCUIT_HMUX0, "RunDataFlowTempDesired"),
                    (CIRCUIT_HMUX0, "RunDataEEVPositionAbs"),
                    (CIRCUIT_HMUX0, "RunDataHeatOutput"),
                    (CIRCUIT_HMUX0, "RunDataCondensationTemp"),
                    (CIRCUIT_HMUX0, "RunDataCondensateTemp"),
                    (CIRCUIT_HMUX0, "RunDataEvaporationTemp"),
                    (CIRCUIT_HMUX0, "RunDataSuperheat"),
                    (CIRCUIT_HMUX0, "SubcoolingTemp"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricHc"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricCool"),
                    (CIRCUIT_HMUX0, "PrEnergyThermalHc"),
                    (CIRCUIT_HMUX0, "PrEnergyThermalHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyThermalCool"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldHc"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldCool"),
                    (CIRCUIT_VWZIO, "PowerStatus"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHc"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHwc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHwc"),
                ]
            else:
                fallback_energy_messages = [
                    (CIRCUIT_HMUX0, "HMUStatusCode"),
                    (CIRCUIT_HMUX0, "StateCompressor"),
                    (CIRCUIT_HMUX0, "RunDataCompressorSpeed"),
                    (CIRCUIT_HMUX0, "RunDataFan1Speed"),
                    (CIRCUIT_HMUX0, "RunDataBuildingCPumpPower"),
                    (CIRCUIT_HMUX0, "PowerStatus"),
                    (CIRCUIT_HMUX0, "RunDataElectricPowerConsumption"),
                    (CIRCUIT_HMUX0, "RunDataFlowRate"),
                    (CIRCUIT_HMUX0, "RunDataFlowTemp"),
                    (CIRCUIT_HMUX0, "RunDataReturnTemp"),
                    (CIRCUIT_HMUX0, "RunDataFlowTempDesired"),
                    (CIRCUIT_HMUX0, "RunDataEEVPositionAbs"),
                    (CIRCUIT_HMUX0, "RunDataHeatOutput"),
                    (CIRCUIT_HMUX0, "RunDataCondensationTemp"),
                    (CIRCUIT_HMUX0, "RunDataCondensateTemp"),
                    (CIRCUIT_HMUX0, "RunDataEvaporationTemp"),
                    (CIRCUIT_HMUX0, "RunDataSuperheat"),
                    (CIRCUIT_HMUX0, "SubcoolingTemp"),
                    (CIRCUIT_HMUX0, "RunDataHighPressureSwitch"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricHc"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricCool"),
                    (CIRCUIT_HMUX0, "PrEnergyThermalHc"),
                    (CIRCUIT_HMUX0, "PrEnergyThermalHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyThermalCool"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldHc"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldCool"),
                    (CIRCUIT_VWZIO, "PowerStatus"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHc"),
                    (CIRCUIT_VWZIO, "PrEnergyElectricHwc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHc"),
                    (CIRCUIT_VWZIO, "PrEnergyThermalHwc"),
                ]
        if supplementary_gateway_mode:
            core_messages = list(dict.fromkeys(fallback_energy_messages))
        else:
            core_messages = list(
                dict.fromkeys(
                    [
                        *self._controller_profile.controller_fallback_fast_messages(
                            self.heating_circuits
                        ),
                        *fallback_energy_messages,
                    ]
                )
            )
            if self.has_vr70:
                core_messages.append((CIRCUIT_VR70, "SensorData"))
            elif self.has_vr71:
                core_messages.append((CIRCUIT_VR71, "SensorData1"))
                core_messages.append((CIRCUIT_VR71, "SensorData2"))
        if self.has_ebus_dhw_tank:
            for big00_item in BIG00_HYDRATION_MESSAGES:
                if big00_item not in core_messages:
                    core_messages.append(big00_item)
        core_messages = self._filter_stale_poll_messages(
            core_messages, max(60, int(self.fallback_poll_interval))
        )
        if not core_messages:
            return
        self._hydration_task = self.hass.async_create_background_task(
            self._async_force_poll_queue(core_messages),
            name=f"{self.entry.domain}_fallback_poll",
        )

    async def _async_run_fallback_slow_poll(self, _now: datetime) -> None:
        """Hourly slow poll (full when no gateway, or outdoor/hydraulic stats-only when opt-in with gateway)."""
        supplementary_gateway_mode = self.has_migo_link
        if supplementary_gateway_mode and not self.poll_outdoor_stats_with_gateway:
            return
        if self._hydration_task is not None and not self._hydration_task.done():
            return
        outdoor_circuit = (
            CIRCUIT_HMU
            if self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00)
            else CIRCUIT_HMUX0
        )
        slow_outdoor: list[tuple[str, str]] = [
            (outdoor_circuit, msg)
            for msg in FALLBACK_SLOW_OUTDOOR_COMMON_MESSAGES
            if not (outdoor_circuit == CIRCUIT_HMU and msg in HMUX0_EXCLUSIVE_MESSAGES)
            and not (
                supplementary_gateway_mode and msg == "CompressorSilentOperationLevel"
            )
        ]
        if not supplementary_gateway_mode:
            slow_outdoor.extend(
                (outdoor_circuit, msg)
                for msg in FALLBACK_SLOW_OUTDOOR_R9_RESCUE_MESSAGES
            )
        if outdoor_circuit == CIRCUIT_HMU:
            if not supplementary_gateway_mode:
                slow_outdoor.extend(
                    [
                        (CIRCUIT_HMU, "CompressorHours"),
                        (CIRCUIT_HMU, "CompressorStarts"),
                    ]
                )
            if self._is_hmu_compressor_mode_stats_supported():
                slow_outdoor.extend(
                    [
                        (CIRCUIT_HMU, "CompressorHc"),
                        (CIRCUIT_HMU, "CompressorHwc"),
                        (CIRCUIT_HMU, "CompressorCool"),
                    ]
                )
        if supplementary_gateway_mode:
            slow_messages = list(
                dict.fromkeys([*slow_outdoor, *FALLBACK_SLOW_VWZIO_MESSAGES])
            )
        else:
            slow_messages = list(
                dict.fromkeys(
                    [
                        *self._controller_profile.controller_fallback_slow_messages(
                            self.heating_circuits
                        ),
                        *slow_outdoor,
                        *FALLBACK_SLOW_VWZIO_MESSAGES,
                        *self._controller_profile.timer_hydration_messages(
                            self.heating_circuits
                        ),
                        *self._collect_active_timer_slot_messages(
                            only_if_missing=False
                        ),
                    ]
                )
            )
            if self.has_vr70:
                slow_messages.append((CIRCUIT_VR70, "Currenterror"))
            elif self.has_vr71:
                slow_messages.append((CIRCUIT_VR71, "Currenterror"))
        slow_messages = self._filter_stale_poll_messages(
            slow_messages, FALLBACK_SLOW_POLL_INTERVAL_SECONDS
        )
        if not slow_messages and supplementary_gateway_mode:
            return
        if not slow_messages and not self._collect_active_timer_slot_messages(
            only_if_missing=False
        ):
            return
        self._hydration_task = self.hass.async_create_background_task(
            self._async_force_poll_queue(
                slow_messages,
                expand_timer_slots=not supplementary_gateway_mode
                and not self._controller_profile.is_vrc700,
            ),
            name=f"{self.entry.domain}_fallback_slow_poll",
        )

    def _is_unsupported_optional_controller_message(
        self, circuit: str, message: str
    ) -> bool:
        """Return True when an optional controller register is not supported on this controller profile."""
        if circuit.lower() not in self._controller_state_targets:
            return False
        supported = (
            self._controller_profile.optional_controller_energy_messages
            | self._controller_profile.optional_controller_slow_messages
            | self._controller_profile.optional_controller_live_messages
        )
        return message not in supported

    def _is_unsupported_optional_outdoor_message(
        self, circuit: str, message: str
    ) -> bool:
        """Return True when an optional outdoor register does not belong to the active outdoor circuit."""
        if circuit not in OUTDOOR_CIRCUITS:
            return False
        is_hmu_circuit = self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00)
        if is_hmu_circuit:
            return (
                message in HMUX0_EXCLUSIVE_MESSAGES
                or message in OPTIONAL_HMUX0_EXCLUSIVE_MESSAGES
            )
        return message in HMU_EXCLUSIVE_MESSAGES

    @callback
    def async_register_optional_poll(self, circuit: str, message: str) -> CALLBACK_TYPE:
        """Register an enabled optional energy counter for startup and 6-hour polling.

        Disabled-by-default entities never call async_added_to_hass, so zero bus
        traffic is generated until a user explicitly enables an entity.
        """
        key = (circuit, message)
        self._optional_poll_counts[key] = self._optional_poll_counts.get(key, 0) + 1
        if self._optional_energy_poll_unsub is None and not self._unloaded:
            self._optional_energy_poll_unsub = async_track_time_interval(
                self.hass,
                self._async_run_optional_energy_poll,
                timedelta(seconds=OPTIONAL_ENERGY_POLL_INTERVAL_SECONDS),
            )
        if (
            self._initial_hydration_started
            and not self._unloaded
            and not self._is_unsupported_optional_outdoor_message(circuit, message)
            and not self._is_unsupported_optional_controller_message(circuit, message)
            and not self.has_message(circuit, message)
            and self.is_ebus_operational
        ):
            self._schedule_background_task(
                self.async_request_get(circuit, message),
                name=f"{DOMAIN}_optional_hydrate_{message}_{self.entry.entry_id}",
            )

        @callback
        def _unsub() -> None:
            remaining = self._optional_poll_counts.get(key, 0) - 1
            if remaining > 0:
                self._optional_poll_counts[key] = remaining
                return
            self._optional_poll_counts.pop(key, None)
            if (
                not self._optional_poll_counts
                and self._optional_energy_poll_unsub is not None
            ):
                self._optional_energy_poll_unsub()
                self._optional_energy_poll_unsub = None

        return _unsub

    @callback
    def _async_run_optional_energy_poll(self, _now: datetime) -> None:
        """Periodic 6-hour poll for user-enabled optional controller/outdoor slow counters."""
        if self._unloaded or not self._optional_poll_counts:
            return
        if not self.is_ebus_operational:
            return
        if (
            self._optional_energy_poll_task is not None
            and not self._optional_energy_poll_task.done()
        ):
            return
        messages = self._filter_stale_poll_messages(
            [
                (circuit, message)
                for circuit, message in self._optional_poll_counts
                if not self._is_unsupported_optional_outdoor_message(circuit, message)
                and not self._is_unsupported_optional_controller_message(
                    circuit, message
                )
            ],
            OPTIONAL_ENERGY_POLL_INTERVAL_SECONDS,
        )
        if not messages:
            return
        self._optional_energy_poll_task = self._schedule_background_task(
            self._async_force_poll_queue(messages),
            name=f"{DOMAIN}_optional_energy_poll_{self.entry.entry_id}",
        )

    @callback
    def async_register_optional_live_poll(
        self, circuit: str, message: str
    ) -> CALLBACK_TYPE:
        """Register an enabled optional live solar sensor for on-demand periodic polling.

        Disabled-by-default entities never call async_added_to_hass, so zero bus
        traffic is generated until enabled manually or auto-enabled by passive telemetry.
        """
        key = (circuit, message)
        self._optional_live_poll_counts[key] = (
            self._optional_live_poll_counts.get(key, 0) + 1
        )
        if self._optional_live_poll_unsub is None and not self._unloaded:
            interval = max(60, int(self.fallback_poll_interval))
            self._optional_live_poll_unsub = async_track_time_interval(
                self.hass,
                self._async_run_optional_live_poll,
                timedelta(seconds=interval),
            )
        if (
            self._initial_hydration_started
            and not self._unloaded
            and not self._is_unsupported_optional_outdoor_message(circuit, message)
            and not self._is_unsupported_optional_controller_message(circuit, message)
            and not self.has_message(circuit, message)
            and self.is_ebus_operational
        ):
            self._schedule_background_task(
                self.async_request_get(circuit, message),
                name=f"{DOMAIN}_optional_live_hydrate_{message}_{self.entry.entry_id}",
            )

        @callback
        def _unsub() -> None:
            remaining = self._optional_live_poll_counts.get(key, 0) - 1
            if remaining > 0:
                self._optional_live_poll_counts[key] = remaining
                return
            self._optional_live_poll_counts.pop(key, None)
            if (
                not self._optional_live_poll_counts
                and self._optional_live_poll_unsub is not None
            ):
                self._optional_live_poll_unsub()
                self._optional_live_poll_unsub = None

        return _unsub

    @callback
    def _async_run_optional_live_poll(self, _now: datetime) -> None:
        """Periodic poll for enabled optional live solar entities when stale."""
        if self._unloaded or not self._optional_live_poll_counts:
            return
        if not self.is_ebus_operational:
            return
        if (
            self._optional_live_poll_task is not None
            and not self._optional_live_poll_task.done()
        ):
            return
        interval = max(60, int(self.fallback_poll_interval))
        now = time.time()
        stale_messages: list[tuple[str, str]] = []
        for circuit, message in self._optional_live_poll_counts:
            if self._is_unsupported_optional_controller_message(circuit, message):
                continue
            if self._is_unsupported_optional_outdoor_message(circuit, message):
                continue
            last_ts = self.get_live_message_timestamp(circuit, message)
            if last_ts is None or (now - last_ts) >= (interval * 0.85):
                stale_messages.append((circuit, message))
        if not stale_messages:
            return
        self._optional_live_poll_task = self._schedule_background_task(
            self._async_force_poll_queue(stale_messages),
            name=f"{DOMAIN}_optional_live_poll_{self.entry.entry_id}",
        )

    @staticmethod
    def _is_invalid_position_err(parsed: dict[str, Any], raw_payload: str) -> bool:
        """Return True when eBUSd reports deterministic ERR: invalid position."""
        err_text = (
            f"{raw_payload} {' '.join(str(v) for v in parsed.values())}"
        ).lower()
        return "invalid position" in err_text

    @staticmethod
    def _unsupported_msg_key(circuit: str, message: str) -> tuple[str, str]:
        """Normalize (circuit, message) key for unsupported-register poll suppression."""
        c_low = circuit.lower()
        if c_low in ALL_CONTROLLER_CIRCUITS:
            c_norm = CIRCUIT_BASS3
        elif c_low in (CIRCUIT_HMU, CIRCUIT_HMU00):
            c_norm = CIRCUIT_HMU
        else:
            c_norm = c_low
        return (c_norm, message.lower())

    async def _async_force_poll_queue(
        self,
        messages: list[tuple[str, str]],
        *,
        expand_timer_slots: bool = False,
    ) -> None:
        """Sequentially request /get on messages with gentle spacing."""
        queue = list(messages)
        step_delay = (
            HYDRATION_STEP_DELAY_SECONDS * 1.25
            if HYDRATION_STEP_DELAY_SECONDS > 0
            else 0.0
        )
        seen = set(queue)
        slots_checked = False
        while queue or (expand_timer_slots and not slots_checked):
            if not queue:
                slots_checked = True
                for item in self._collect_active_timer_slot_messages(
                    only_if_missing=False
                ):
                    if item not in seen:
                        seen.add(item)
                        queue.append(item)
                continue
            circuit, message = queue.pop(0)
            if (
                self._unsupported_msg_key(circuit, message)
                in self._unsupported_bus_messages
                or self._unsupported_msg_key(self.resolve_circuit(circuit), message)
                in self._unsupported_bus_messages
            ):
                continue
            await self.async_request_get(circuit, message)
            await asyncio.sleep(step_delay)

    # -------------------------------------------------------------------------
    # Advanced eBUSd TCP Daemon Polling (Diagnostics & Info)
    # -------------------------------------------------------------------------

    @callback
    def _persist_discovered_tcp_options(
        self, host: str, port: int, *, enable_tcp: bool = False
    ) -> None:
        """Persist auto-discovered eBUSd TCP host/port into ConfigEntry options."""
        if self._unloaded or not self.hass or not self.entry:
            return
        options = dict(self.entry.options)
        changed = False
        if enable_tcp and not options.get(CONF_ENABLE_EBUSD_TCP):
            options[CONF_ENABLE_EBUSD_TCP] = True
            changed = True
        if str(options.get(CONF_EBUSD_TCP_HOST, "")).strip() != host:
            options[CONF_EBUSD_TCP_HOST] = host
            changed = True
        if int(options.get(CONF_EBUSD_TCP_PORT, DEFAULT_EBUSD_TCP_PORT)) != int(port):
            options[CONF_EBUSD_TCP_PORT] = int(port)
            changed = True
        if not changed:
            return

        cfg_entries = getattr(self.hass, "config_entries", None)
        update_entry = getattr(cfg_entries, "async_update_entry", None)
        if not callable(update_entry):
            return
        try:
            res = update_entry(self.entry, options=options)
            if asyncio.iscoroutine(res):
                res.close()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed persisting auto-discovered TCP options: %s", err)

    async def _async_autodiscover_ebusd_tcp(self) -> None:
        """Probe once at startup to auto-enable and autocomplete eBUSd TCP options."""
        if self._unloaded or self._is_tcp_option_configured():
            return

        detected = await async_probe_ebusd_tcp(
            self.hass,
            configured_host=self.ebusd_tcp_host,
            port=self.ebusd_tcp_port,
        )
        if detected is None or self._unloaded:
            return

        host, port = detected
        self._resolved_tcp_host = host
        self._resolved_tcp_port = port
        self._persist_discovered_tcp_options(host, port, enable_tcp=True)
        if self._ebusd_tcp_poll_unsub is None:
            self._async_setup_ebusd_tcp_polling()

    def _async_setup_ebusd_tcp_polling(self) -> None:
        """Set up or cancel periodic eBUSd TCP info polling based on options."""
        if self._ebusd_tcp_poll_unsub is not None:
            self._ebusd_tcp_poll_unsub()
            self._ebusd_tcp_poll_unsub = None

        if not self.is_ebusd_tcp_enabled:
            if (
                not self._is_tcp_option_configured()
                and not self._tcp_autodiscover_attempted
                and self.hass
                and not self._unloaded
            ):
                self._tcp_autodiscover_attempted = True
                self._tcp_autodiscover_task = self._schedule_background_task(
                    self._async_autodiscover_ebusd_tcp(),
                    name=f"{DOMAIN}_tcp_autodiscover_{self.entry.entry_id}",
                )
            return

        _LOGGER.info(
            "Advanced eBUSd TCP connection enabled; polling info from %s:%s every 60s",
            self.ebusd_tcp_host,
            self.ebusd_tcp_port,
        )

        if self.hass:
            self._schedule_background_task(
                self._async_fetch_ebusd_tcp_info(),
                name=f"{DOMAIN}_initial_tcp_info_{self.entry.entry_id}",
            )
            self._ebusd_tcp_poll_unsub = async_track_time_interval(
                self.hass,
                self._async_run_ebusd_tcp_poll,
                timedelta(seconds=60),
            )

    async def _async_run_ebusd_tcp_poll(self, _now: datetime) -> None:
        """Periodic timer callback to fetch eBUSd TCP daemon info."""
        await self._async_fetch_ebusd_tcp_info()

    async def _async_open_tcp_connection(
        self, host: str, port: int, timeout: float = 3.0
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """Open TCP connection to eBUSd socket, prioritizing HA add-on over loopback."""
        (
            reader,
            writer,
            resolved_host,
            resolved_port,
        ) = await async_open_ebusd_tcp_connection(
            self.hass, host, port, timeout=timeout
        )
        if (resolved_host != host or resolved_port != port) and host in (
            "",
            *LOOPBACK_HOSTS,
        ):
            self._resolved_tcp_host = resolved_host
            self._resolved_tcp_port = resolved_port
            self._persist_discovered_tcp_options(resolved_host, resolved_port)
        return reader, writer

    async def _async_read_tcp_block(
        self, reader: asyncio.StreamReader, timeout: float = 3.0
    ) -> list[str]:
        """Read lines from an eBUSd TCP command until terminating blank line or EOF."""
        lines: list[str] = []
        while True:
            try:
                line_bytes = await asyncio.wait_for(reader.readline(), timeout=timeout)
            except (TimeoutError, StopAsyncIteration, OSError):
                break
            if not line_bytes:
                break
            line = line_bytes.decode("ascii", errors="replace").strip()
            if not line:
                if lines:
                    break
                continue
            lines.append(line)
        return lines

    async def _async_verify_csvs_via_tcp(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        loaded_csv_devices: list[dict[str, str]],
        *,
        missing_csv_devices: list[dict[str, str]] | None = None,
    ) -> None:
        """Verify loaded CSV definitions against the latest signatures via eBUSd TCP `find` (zero bus traffic)."""
        has_ctrl_csv = any("15." in d["csv"] for d in loaded_csv_devices)
        has_outdoor_csv = any("08." in d["csv"] for d in loaded_csv_devices)
        has_vwzio_csv = any("76." in d["csv"] for d in loaded_csv_devices)
        has_vr70_csv = any(
            "52." in d["csv"] or "vr_70" in d["csv"].lower() for d in loaded_csv_devices
        )
        has_vr71_csv = any(
            "26." in d["csv"] or "vr_71" in d["csv"].lower() for d in loaded_csv_devices
        )
        has_big00_csv = any(
            "a2." in d["csv"].lower() or "big00" in d["csv"].lower()
            for d in loaded_csv_devices
        )
        missing_vr71_csv = bool(
            self.has_vr71
            and missing_csv_devices
            and any(
                d.get("address", "").lower() in ("26", "27")
                or "vr_71" in d.get("id", "").lower()
                for d in missing_csv_devices
            )
        )
        missing_big00_csv = bool(
            self.has_ebus_dhw_tank
            and missing_csv_devices
            and any(
                d.get("address", "").lower() == "a2"
                or "big00" in d.get("id", "").lower()
                for d in missing_csv_devices
            )
        )
        check_vr70 = self.has_vr70 and has_vr70_csv
        check_vr71 = self.has_vr71 and (has_vr71_csv or missing_vr71_csv)
        check_big00 = self.has_ebus_dhw_tank and (has_big00_csv or missing_big00_csv)
        if (
            not has_ctrl_csv
            and not has_outdoor_csv
            and not has_vwzio_csv
            and not check_vr70
            and not check_vr71
            and not check_big00
        ):
            return

        async def _tcp_find(msg_name: str) -> str | None:
            writer.write(f"find {msg_name}\n".encode("ascii"))
            await writer.drain()
            resp = await self._async_read_tcp_block(reader, timeout=2.0)
            if not resp:
                return None
            return resp[0]

        async def _tcp_find_defs(
            msg_name: str, *, write_only: bool = False
        ) -> tuple[list[str], bool]:
            cmd = f"find -w -f {msg_name}\n" if write_only else f"find -f {msg_name}\n"
            writer.write(cmd.encode("ascii"))
            await writer.drain()
            resp = await self._async_read_tcp_block(reader, timeout=2.0)
            missing = any(self._is_missing_element_err(line) for line in resp)
            defs = [
                line
                for line in resp
                if line and not line.upper().startswith("ERR:") and "," in line
            ]
            return defs, missing

        # 1. Controller CSVs (15.*.csv) — single latest v1.5.0 signature (Hc3CircuitType)
        #    plus optional VR 71 CSV (26.vr_71.csv -> SensorData1) when VR 71 is enabled.
        vr71_ok = True
        if check_vr71:
            if missing_vr71_csv and not has_vr71_csv:
                vr71_ok = False
                self._missing_controller_registers.add("vr_71_sensordata1")
                self._async_set_repair_issue(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)
            else:
                vr71_resp = await _tcp_find("SensorData1")
                if self._is_missing_element_err(vr71_resp):
                    vr71_ok = False
                    self._missing_controller_registers.add("vr_71_sensordata1")
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif vr71_resp is not None and not vr71_resp.startswith("ERR:"):
                    self._missing_controller_registers.discard("vr_71_sensordata1")

        if check_big00:
            if missing_big00_csv and not has_big00_csv:
                vr71_ok = False
                self._missing_controller_registers.add("big00_storagetemps")
                self._async_set_repair_issue(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)
            else:
                for big00_msg in ("StorageTemps", "EnergyLevel"):
                    big00_marker = f"big00_{big00_msg.lower()}"
                    big00_resp = await _tcp_find(big00_msg)
                    if self._is_missing_element_err(big00_resp):
                        vr71_ok = False
                        self._missing_controller_registers.add(big00_marker)
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                        )
                    elif big00_resp is not None and not big00_resp.startswith("ERR:"):
                        tokens = big00_resp.split(None, 2)
                        if (
                            len(tokens) >= 2
                            and tokens[0].lower() == CIRCUIT_BIG00
                            and tokens[1].lower() == big00_msg.lower()
                        ):
                            self._missing_controller_registers.discard(big00_marker)
                        else:
                            vr71_ok = False
                            self._missing_controller_registers.add(big00_marker)
                            self._async_set_repair_issue(
                                ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                            )
                    else:
                        vr71_ok = False

        if check_vr70 or (check_vr71 and has_vr71_csv):
            mc_defs, _missing_mc = await _tcp_find_defs("Mc1Operation", write_only=True)
            target_vr_circuits: set[str] = set()
            if check_vr70:
                target_vr_circuits.add(CIRCUIT_VR70)
            if check_vr71 and has_vr71_csv:
                target_vr_circuits.add(CIRCUIT_VR71)
            vr_mc_defs = [
                line.lower()
                for line in mc_defs
                if len(parts := line.split(",", 3)) >= 4
                and parts[1].strip().lower() in target_vr_circuits
                and parts[2].strip().lower() == "mc1operation"
            ]
            if vr_mc_defs:
                has_inverted_mc = any(
                    ",status," in line
                    and ",pump," in line
                    and line.index(",status,") < line.index(",pump,")
                    for line in vr_mc_defs
                )
                has_fixed_mc = any(
                    ",pump," in line
                    and ",status," in line
                    and line.index(",pump,") < line.index(",status,")
                    for line in vr_mc_defs
                )
                if has_inverted_mc:
                    vr71_ok = False
                    self._missing_controller_registers.add("vr7x_mc1operation_order")
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif has_fixed_mc:
                    self._missing_controller_registers.discard(
                        "vr7x_mc1operation_order"
                    )

        if check_vr71 and has_vr71_csv:
            s2_defs, _missing_s2 = await _tcp_find_defs("SensorData2")
            vr71_s2_defs = [
                line.lower()
                for line in s2_defs
                if len(parts := line.split(",", 3)) >= 4
                and parts[1].strip().lower() == CIRCUIT_VR71
                and parts[2].strip().lower() == "sensordata2"
            ]
            if vr71_s2_defs:
                has_pwm_s2 = any(",status_12," in line for line in vr71_s2_defs)
                if not has_pwm_s2:
                    vr71_ok = False
                    self._missing_controller_registers.add("vr_71_sensordata2_pwm")
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                else:
                    self._missing_controller_registers.discard("vr_71_sensordata2_pwm")

        if has_ctrl_csv:
            if not self._controller_profile.is_vrc700:
                ctrl_resp = await _tcp_find("Hc3CircuitType")
                if self._is_missing_element_err(ctrl_resp):
                    self._missing_controller_registers.add("hc3circuittype")
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif ctrl_resp is not None and not ctrl_resp.startswith("ERR:"):
                    errhist_defs, missing_errhist = await _tcp_find_defs("Errorhistory")
                    ctrl_errhist_defs = [
                        line.lower()
                        for line in errhist_defs
                        if len(parts := line.split(",", 3)) >= 4
                        and parts[1].strip().lower() in self.controller_circuits
                        and parts[2].strip().lower() == "errorhistory"
                    ]
                    has_legacy_hda = any(
                        "hda:3" in line and "bda:3" not in line
                        for line in ctrl_errhist_defs
                    )
                    has_modern_bcd = any("bda:3" in line for line in ctrl_errhist_defs)
                    if missing_errhist or has_legacy_hda:
                        self._missing_controller_registers.add("errorhistory_bcd")
                        self._async_set_repair_issue(
                            ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                        )
                    elif has_modern_bcd and vr71_ok:
                        self._missing_controller_registers = {
                            m
                            for m in self._missing_controller_registers
                            if m.startswith(("vr_71_", "vr7x_", "big00_"))
                        }
                        for c in self.controller_circuits:
                            self._state.pop((c, "Z1HolidayTemp"), None)
                            self._state.pop((c, "z1holidaytemp"), None)
                            self._state.pop((c, "Z1DayTemp"), None)
                            self._state.pop((c, "z1daytemp"), None)
                            self._canonical_names.pop((c, "z1holidaytemp"), None)
                            self._canonical_names.pop((c, "z1daytemp"), None)
                        if not self._missing_controller_registers:
                            self._async_set_repair_issue(
                                ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                            )
            else:
                vrc700_ctrl_ok = True
                for req_msg in self._controller_profile.tcp_required_find_messages:
                    resp = await _tcp_find(req_msg)
                    if self._is_missing_element_err(resp):
                        vrc700_ctrl_ok = False
                        self._missing_controller_registers.add(req_msg.lower())
                    elif resp is not None and not resp.startswith("ERR:"):
                        tokens = resp.split(None, 2)
                        if (
                            len(tokens) >= 2
                            and tokens[0].lower() in self.controller_circuits
                            and tokens[1].lower() == req_msg.lower()
                        ):
                            self._missing_controller_registers.discard(req_msg.lower())
                        else:
                            vrc700_ctrl_ok = False
                            self._missing_controller_registers.add(req_msg.lower())
                    else:
                        vrc700_ctrl_ok = False
                for (
                    sig_msg,
                    expected_hex,
                ) in self._controller_profile.tcp_required_write_signatures:
                    defs, missing_sig = await _tcp_find_defs(sig_msg, write_only=True)
                    marker = f"{sig_msg.lower()}_write_sig"
                    has_expected_write = any(
                        parts[0].strip().lower().startswith("w")
                        and parts[1].strip().lower() in self.controller_circuits
                        and parts[2].strip().lower() == sig_msg.lower()
                        and expected_hex.lower() in line.lower()
                        for line in defs
                        if len(parts := line.split(",", 3)) >= 4
                    )
                    if missing_sig or (defs and not has_expected_write):
                        vrc700_ctrl_ok = False
                        self._missing_controller_registers.add(marker)
                    elif has_expected_write:
                        self._missing_controller_registers.discard(marker)
                    else:
                        vrc700_ctrl_ok = False
                if not vrc700_ctrl_ok and self._missing_controller_registers:
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=True
                    )
                elif (
                    vrc700_ctrl_ok
                    and vr71_ok
                    and not self._missing_controller_registers
                ):
                    self._async_set_repair_issue(
                        ISSUE_OUTDATED_CONTROLLER_CSV, active=False
                    )
        elif (
            (check_vr70 or check_vr71 or check_big00)
            and vr71_ok
            and not self._missing_controller_registers
        ):
            self._async_set_repair_issue(ISSUE_OUTDATED_CONTROLLER_CSV, active=False)

        # 2. Outdoor (08.hmux0 / 08.hmu*) CSVs — verify RunDataLowPressure is
        #    defined as readable (`r;u` / `r`) on the active outdoor circuit (catches
        #    all pre-v1.6.0-rc.1 outdoor CSVs across 08.hmux0, 08.hmu, and 08.hmu.HW5103),
        #    and on HMUX0 also verify RunDataEnergyIntegral carries a poll priority (r9;u).
        if has_outdoor_csv:
            lp_defs, missing_lp = await _tcp_find_defs("RunDataLowPressure")
            readable_lp_circuits = {
                parts[1].strip().lower()
                for line in lp_defs
                if len(parts := line.split(",", 3)) >= 4
                and parts[2].strip().lower() == "rundatalowpressure"
                and any(
                    tok.strip().startswith("r")
                    for tok in parts[0].strip().lower().split(";")
                )
            }
            is_hmux0_csv = any(
                "hmux0" in d["csv"].lower() or d["id"].lower() == "hmux0"
                for d in loaded_csv_devices
            )
            outdoor_issue = (
                ISSUE_OUTDATED_HMUX0_CSV if is_hmux0_csv else ISSUE_OUTDATED_HMU_CSV
            )
            active_out_circuits = (
                (CIRCUIT_HMUX0,) if is_hmux0_csv else (CIRCUIT_HMU, CIRCUIT_HMU00)
            )
            target_missing_set = (
                self._missing_hmux0_registers
                if is_hmux0_csv
                else self._missing_hmu_registers
            )
            if missing_lp or (
                lp_defs
                and not any(c in readable_lp_circuits for c in active_out_circuits)
            ):
                target_missing_set.add("rundatalowpressure")
                self._async_set_repair_issue(outdoor_issue, active=True)
            elif any(c in readable_lp_circuits for c in active_out_circuits):
                target_missing_set.discard("rundatalowpressure")
                hmux0_ei_ok = True
                if is_hmux0_csv:
                    ei_defs, missing_ei = await _tcp_find_defs("RunDataEnergyIntegral")
                    polled_ei_circuits = {
                        parts[1].strip().lower()
                        for line in ei_defs
                        if len(parts := line.split(",", 3)) >= 4
                        and parts[2].strip().lower() == "rundataenergyintegral"
                        and any(
                            tok.strip().startswith("r")
                            and len(tok.strip()) >= 2
                            and tok.strip()[1:].isdigit()
                            for tok in parts[0].strip().lower().split(";")
                        )
                    }
                    if missing_ei or (
                        ei_defs and CIRCUIT_HMUX0 not in polled_ei_circuits
                    ):
                        hmux0_ei_ok = False
                        target_missing_set.add("rundataenergyintegral_r9")
                        self._async_set_repair_issue(outdoor_issue, active=True)
                    elif CIRCUIT_HMUX0 in polled_ei_circuits:
                        target_missing_set.discard("rundataenergyintegral_r9")
                if hmux0_ei_ok:
                    target_missing_set.clear()
                    for c_out in active_out_circuits:
                        self._missing_outdoor_silent_circuits.discard(c_out)
                        self._active_poll_legacy_outdoor_circuits.discard(c_out)
                        self._legacy_hmu_field_circuits.discard(c_out)
                    self._async_set_repair_issue(outdoor_issue, active=False)

        # 3. Hydraulic (76.vwzio* / 76.vwz) CSVs — verify LpcPowerLimit, active-readable
        #    RunDataBackupHeaterPower (`r;u`, catching HW0504 pre-rc.2 `u`-only CSVs),
        #    and decoded SecondaryCircuitStatus (`pump_mode` + `valve_mode`, #38).
        if has_vwzio_csv:
            lpc_defs, missing_lpc = await _tcp_find_defs("LpcPowerLimit")
            lpc_circuits = {
                parts[1].strip().lower()
                for line in lpc_defs
                if len(parts := line.split(",", 3)) >= 4
                and parts[2].strip().lower() == "lpcpowerlimit"
            }
            if missing_lpc or (
                lpc_defs and not any(c in lpc_circuits for c in HYDRAULIC_CIRCUITS)
            ):
                self._missing_vwzio_registers.add("lpcpowerlimit")
                self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=True)
            elif any(c in lpc_circuits for c in HYDRAULIC_CIRCUITS):
                self._missing_vwzio_registers.discard("lpcpowerlimit")
                vwzio_ok = True

                bh_defs, missing_bh = await _tcp_find_defs("RunDataBackupHeaterPower")
                readable_bh_circuits = {
                    parts[1].strip().lower()
                    for line in bh_defs
                    if len(parts := line.split(",", 3)) >= 4
                    and parts[2].strip().lower() == "rundatabackupheaterpower"
                    and any(
                        tok.strip().startswith("r")
                        for tok in parts[0].strip().lower().split(";")
                    )
                }
                if missing_bh or (
                    bh_defs
                    and not any(c in readable_bh_circuits for c in HYDRAULIC_CIRCUITS)
                ):
                    vwzio_ok = False
                    self._missing_vwzio_registers.add("rundatabackupheaterpower_r")
                    self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=True)
                elif any(c in readable_bh_circuits for c in HYDRAULIC_CIRCUITS):
                    self._missing_vwzio_registers.discard("rundatabackupheaterpower_r")

                scs_defs, missing_scs = await _tcp_find_defs("SecondaryCircuitStatus")
                decoded_scs_circuits = {
                    parts[1].strip().lower()
                    for line in scs_defs
                    if len(parts := line.split(",", 3)) >= 4
                    and parts[2].strip().lower() == "secondarycircuitstatus"
                    and "pump_mode" in line.lower()
                    and "valve_mode" in line.lower()
                }
                if missing_scs or (
                    scs_defs
                    and not any(c in decoded_scs_circuits for c in HYDRAULIC_CIRCUITS)
                ):
                    vwzio_ok = False
                    self._missing_vwzio_registers.add("secondarycircuitstatus_decoded")
                    self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=True)
                elif any(c in decoded_scs_circuits for c in HYDRAULIC_CIRCUITS):
                    self._missing_vwzio_registers.discard(
                        "secondarycircuitstatus_decoded"
                    )

                if vwzio_ok:
                    self._missing_vwzio_registers.clear()
                    self._legacy_vwzio_active_poll = False
                    self._async_set_repair_issue(ISSUE_OUTDATED_VWZIO_CSV, active=False)

    async def _async_fetch_ebusd_tcp_info(self) -> None:
        """Fetch daemon health, metrics, and loaded CSV status directly from eBUSd TCP socket."""
        if not self.is_ebusd_tcp_enabled:
            return

        host = self.ebusd_tcp_host
        port = self.ebusd_tcp_port
        reader: asyncio.StreamReader | None = None
        writer: asyncio.StreamWriter | None = None
        lines: list[str] = []
        loaded_csv_devices: list[dict[str, str]] = []
        missing_csv_devices: list[dict[str, str]] = []
        no_csv_needed_devices: list[dict[str, str]] = []
        scanned_addrs: list[str] = []
        total_scanned = 0

        try:
            reader, writer = await self._async_open_tcp_connection(
                host, port, timeout=3.0
            )
            writer.write(b"info\n")
            await writer.drain()
            lines = await self._async_read_tcp_block(reader, timeout=3.0)

            if not lines:
                return

            self._tcp_write_available = True
            self._last_ebusd_tcp_info_lines = list(lines)

            def _parse_info_lines(info_lines: list[str]) -> tuple[bool, int]:
                loaded_csv_devices.clear()
                missing_csv_devices.clear()
                no_csv_needed_devices.clear()
                scanned_addrs.clear()
                scan_is_finished = False
                scanned_count = 0
                for line in info_lines:
                    if ":" not in line:
                        continue
                    key, _, val = line.partition(":")
                    key = key.strip().lower()
                    val = val.strip()

                    if key == "version":
                        self._state[(CIRCUIT_GLOBAL, "version")] = {"value": val}
                        self._async_notify_message_listeners(CIRCUIT_GLOBAL, "version")
                    elif key == "scan":
                        scan_is_finished = val.lower() == "finished"
                        self._state[(CIRCUIT_GLOBAL, "scan")] = {"value": val}
                        self._async_notify_message_listeners(CIRCUIT_GLOBAL, "scan")
                    elif key == "symbol rate":
                        with contextlib.suppress(ValueError):
                            self._state[(CIRCUIT_GLOBAL, "symbol_rate")] = {
                                "value": int(val)
                            }
                            self._async_notify_message_listeners(
                                CIRCUIT_GLOBAL, "symbol_rate"
                            )
                    elif key == "reconnects":
                        with contextlib.suppress(ValueError):
                            self._state[(CIRCUIT_GLOBAL, "reconnects")] = {
                                "value": int(val)
                            }
                            self._async_notify_message_listeners(
                                CIRCUIT_GLOBAL, "reconnects"
                            )
                    elif key == "masters":
                        with contextlib.suppress(ValueError):
                            self._state[(CIRCUIT_GLOBAL, "masters")] = {
                                "value": int(val)
                            }
                            self._async_notify_message_listeners(
                                CIRCUIT_GLOBAL, "masters"
                            )
                    elif key in ("max arbitration micros", "arbitration micros"):
                        with contextlib.suppress(ValueError):
                            micros = int(val)
                            self._ebus_max_arbitration_us = micros
                            ms = round(micros / 1000.0, 2)
                            self._state[(CIRCUIT_GLOBAL, "arbitration_latency")] = {
                                "value": ms
                            }
                            self._async_notify_message_listeners(
                                CIRCUIT_GLOBAL, "arbitration_latency"
                            )
                    elif key == "max symbol latency":
                        with contextlib.suppress(ValueError):
                            latency_ms = int(val)
                            self._ebus_max_symbol_latency_ms = latency_ms
                            self._state[(CIRCUIT_GLOBAL, "symbol_latency")] = {
                                "value": latency_ms
                            }
                            self._async_notify_message_listeners(
                                CIRCUIT_GLOBAL, "symbol_latency"
                            )
                            self._async_notify_message_listeners(
                                CIRCUIT_GLOBAL, "arbitration_latency"
                            )
                    elif key == "poll":
                        with contextlib.suppress(ValueError):
                            self._ebus_poll_count = int(val)
                            if self._ebus_poll_count == 0:
                                self._async_refresh_ebus_health(
                                    notify_if_degraded=False
                                )
                    elif key.startswith("address ") and 'scanned "' in val:
                        scanned_count += 1
                        addr = key.replace("address", "").strip()
                        addr_lower = addr.lower()
                        scanned_part = val.partition('scanned "')[2].partition('"')[0]
                        fields = dict(
                            item.split("=", 1)
                            for item in scanned_part.split(";")
                            if "=" in item
                        )
                        dev_id = fields.get("ID", addr)
                        sw_ver = fields.get("SW", "")
                        hw_ver = fields.get("HW", "")
                        self._async_apply_scan_device_info(
                            addr_lower,
                            detected_id=dev_id,
                            detected_sw=sw_ver or None,
                            detected_hw=hw_ver or None,
                        )
                        if (
                            addr_lower in SCAN_ADDRESS_TO_DEVICE_KEY
                            and addr_lower != "a2"
                            and addr_lower not in scanned_addrs
                        ):
                            scanned_addrs.append(addr_lower)
                        if ', loaded "' in val:
                            csv_file = val.partition(', loaded "')[2].rstrip('"')
                            loaded_csv_devices.append(
                                {
                                    "address": addr,
                                    "id": dev_id,
                                    "csv": csv_file,
                                    "sw": sw_ver,
                                    "hw": hw_ver,
                                }
                            )
                        else:
                            dev_entry = {
                                "address": addr,
                                "id": dev_id,
                                "sw": sw_ver,
                                "hw": hw_ver,
                            }
                            dev_id_upper = dev_id.strip().upper()
                            if (
                                dev_id_upper in EBUSD_NO_CSV_NEEDED_DEVICE_IDS
                                or (addr_lower, dev_id_upper)
                                in EBUSD_NO_CSV_NEEDED_ADDR_IDS
                            ):
                                no_csv_needed_devices.append(dev_entry)
                            else:
                                missing_csv_devices.append(dev_entry)
                return scan_is_finished, scanned_count

            scan_finished, total_scanned = _parse_info_lines(lines)

            # Targeted `scan a2` for optional eBUS DHW cylinder (BIG00) which does not answer
            # eBUSd's normal broadcast startup scan after a daemon restart or reload.
            big00_just_scanned = False
            big00_csv_loaded = False
            if self.has_ebus_dhw_tank:

                def _is_big00_info_entry(dev: dict[str, str]) -> bool:
                    if dev["address"].lower() != "a2":
                        return False
                    dev_id = dev.get("id", "").strip().lower()
                    return not dev_id or "big00" in dev_id

                a2_present = any(
                    _is_big00_info_entry(d)
                    for d in (*loaded_csv_devices, *missing_csv_devices)
                )
                if a2_present:
                    self._big00_was_scanned = True
                    self._big00_scan_failures = 0
                elif scan_finished:
                    now_mono = time.monotonic()
                    backoff_schedule = (
                        (30.0, 120.0, 300.0, 900.0, 3600.0)
                        if self._big00_was_scanned
                        else (300.0, 600.0, 1800.0, 3600.0)
                    )
                    cooldown = backoff_schedule[
                        min(self._big00_scan_failures, len(backoff_schedule) - 1)
                    ]
                    if (
                        self._last_big00_scan_mono == 0.0
                        or (now_mono - self._last_big00_scan_mono) >= cooldown
                    ):
                        self._last_big00_scan_mono = now_mono
                        writer.write(b"scan a2\n")
                        await writer.drain()
                        scan_resp = await self._async_read_tcp_block(
                            reader, timeout=4.0
                        )
                        if (
                            scan_resp
                            and not any(
                                ln.upper().startswith("ERR:") for ln in scan_resp
                            )
                            and "empty" not in scan_resp[0].lower()
                        ):
                            _LOGGER.info(
                                "Targeted eBUSd `scan a2` discovered eBUS DHW cylinder: %s",
                                scan_resp[0],
                            )
                            # eBUSd loads vaillant/a2.big00.csv asynchronously (~5-6s after
                            # `scan a2`). Wait briefly for `loaded` in `info` before verifying
                            # CSVs or requesting BIG00 registers to avoid a transient Repair.
                            refreshed_any = False
                            discovered_a2 = False
                            for attempt in range(BIG00_POST_SCAN_INFO_RETRIES):
                                if attempt > 0:
                                    await asyncio.sleep(
                                        BIG00_POST_SCAN_INFO_DELAY_SECONDS
                                    )
                                writer.write(b"info\n")
                                await writer.drain()
                                refreshed_lines = await self._async_read_tcp_block(
                                    reader, timeout=3.0
                                )
                                if not refreshed_lines:
                                    break
                                refreshed_any = True
                                lines = refreshed_lines
                                self._last_ebusd_tcp_info_lines = list(lines)
                                scan_finished, total_scanned = _parse_info_lines(lines)
                                big00_csv_loaded = any(
                                    _is_big00_info_entry(d) for d in loaded_csv_devices
                                )
                                discovered_a2 = big00_csv_loaded or any(
                                    _is_big00_info_entry(d) for d in missing_csv_devices
                                )
                                if big00_csv_loaded or not discovered_a2:
                                    break
                            if refreshed_any:
                                if discovered_a2:
                                    self._big00_was_scanned = True
                                    self._big00_scan_failures = 0
                                    big00_just_scanned = True
                                else:
                                    self._big00_scan_failures += 1
                                    next_cd = backoff_schedule[
                                        min(
                                            self._big00_scan_failures,
                                            len(backoff_schedule) - 1,
                                        )
                                    ]
                                    _LOGGER.debug(
                                        "Targeted eBUSd `scan a2` did not expose BIG00 in `info` "
                                        "(attempt %d); next retry in %.0fs",
                                        self._big00_scan_failures,
                                        next_cd,
                                    )
                            else:
                                self._big00_scan_failures += 1
                                next_cd = backoff_schedule[
                                    min(
                                        self._big00_scan_failures,
                                        len(backoff_schedule) - 1,
                                    )
                                ]
                                _LOGGER.debug(
                                    "Targeted eBUSd `scan a2` `info` refresh timed out "
                                    "(attempt %d); next retry in %.0fs",
                                    self._big00_scan_failures,
                                    next_cd,
                                )
                        else:
                            self._big00_scan_failures += 1
                            next_cd = backoff_schedule[
                                min(
                                    self._big00_scan_failures,
                                    len(backoff_schedule) - 1,
                                )
                            ]
                            _LOGGER.debug(
                                "Targeted eBUSd `scan a2` attempt %d did not discover BIG00 "
                                "(%s); next retry in %.0fs",
                                self._big00_scan_failures,
                                scan_resp[0] if scan_resp else "timeout",
                                next_cd,
                            )

            await self._async_verify_csvs_via_tcp(
                reader,
                writer,
                loaded_csv_devices,
                missing_csv_devices=missing_csv_devices,
            )
            await self._async_fetch_scan_serials_via_tcp(reader, writer, scanned_addrs)

            if (
                big00_just_scanned
                and big00_csv_loaded
                and self.hass
                and not self._unloaded
                and (self._hydration_task is None or self._hydration_task.done())
            ):
                self._hydration_task = self._schedule_background_task(
                    self._async_force_poll_queue(list(BIG00_HYDRATION_MESSAGES)),
                    name=f"{self.entry.domain}_big00_hydrate",
                )

            with contextlib.suppress(TimeoutError, OSError):
                writer.write(b"quit\n")
                await writer.drain()
        except (TimeoutError, OSError) as err:
            self._tcp_write_available = False
            _LOGGER.debug(
                "Unable to connect to eBUSd TCP socket at %s:%s for info: %s",
                host,
                port,
                err,
            )
            return
        finally:
            if writer is not None:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()

        summary_val = (
            ", ".join(d["id"] for d in missing_csv_devices)
            if missing_csv_devices
            else "OK"
        )
        self._state[(CIRCUIT_GLOBAL, "missing_csv_devices")] = {
            "value": summary_val,
            "missing_count": len(missing_csv_devices),
            "missing_devices": [
                f"{d['id']} (addr: {d['address']}, SW: {d['sw']}, HW: {d['hw']})"
                for d in missing_csv_devices
            ],
            "no_csv_needed_devices": [
                f"{d['id']} (addr: {d['address']}, SW: {d['sw']}, HW: {d['hw']})"
                for d in no_csv_needed_devices
            ],
            "loaded_devices": [
                f"{d['address']}: {d['id']} ({d['csv']})" for d in loaded_csv_devices
            ],
            "total_scanned": total_scanned,
        }
        self._async_notify_message_listeners(CIRCUIT_GLOBAL, "missing_csv_devices")

    async def _async_fetch_scan_serials_via_tcp(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        scanned_addrs: list[str],
    ) -> None:
        """Fetch device metadata and 28-char serial numbers via eBUSd TCP scan commands."""
        if not scanned_addrs:
            return

        # Only hit TCP when at least one known scanned device still lacks a serial
        missing_before = [
            addr
            for addr in scanned_addrs
            if (device_key := SCAN_ADDRESS_TO_DEVICE_KEY.get(addr))
            and not self.get_device_serial_number(device_key)
        ]
        if not missing_before:
            return

        # 1. `scan result` reads cached scan table from eBUSd RAM (zero bus traffic)
        writer.write(b"scan result\n")
        await writer.drain()
        scan_lines = await self._async_read_tcp_block(reader, timeout=2.0)

        for line in scan_lines:
            if not line or line.upper().startswith("ERR:") or ";" not in line:
                continue
            tokens = [t.strip() for t in line.split(";")]
            if len(tokens) < 5:
                continue
            line_addr = tokens[0].lower()
            if line_addr not in SCAN_ADDRESS_TO_DEVICE_KEY:
                continue
            serial = self._extract_serial_from_semicolon_tokens(tokens, start_idx=5)
            self._async_apply_scan_device_info(
                line_addr,
                detected_id=tokens[2],
                detected_sw=tokens[3] or None,
                detected_hw=tokens[4] or None,
                detected_serial=serial,
                payload_hint=line,
            )

        # 2. Fallback: query `read -c scan.<addr> id` once per address still missing serial
        for addr in scanned_addrs:
            device_key = SCAN_ADDRESS_TO_DEVICE_KEY.get(addr)
            if (
                not device_key
                or self.get_device_serial_number(device_key)
                or addr in self._tcp_scan_id_attempted_addrs
            ):
                continue
            self._tcp_scan_id_attempted_addrs.add(addr)
            writer.write(f"read -c scan.{addr} id\n".encode("ascii"))
            await writer.drain()
            id_lines = await self._async_read_tcp_block(reader, timeout=2.0)
            for id_line in id_lines:
                clean_line = id_line.strip()
                if not clean_line or clean_line.upper().startswith("ERR:"):
                    continue
                val_part = (
                    clean_line.partition("=")[2].strip()
                    if "=" in clean_line
                    else clean_line
                )
                tokens = [t.strip() for t in val_part.split(";")]
                serial = self._extract_serial_from_semicolon_tokens(tokens)
                if not serial:
                    compact = val_part.replace(";", "").replace(" ", "").strip()
                    if self._is_valid_serial_candidate(compact, exact_len=28):
                        serial = compact
                if serial:
                    self._async_apply_scan_device_info(addr, detected_serial=serial)
                    break

    async def async_ebusd_tcp_reload(self) -> str:
        """Send reload command to eBUSd via TCP socket to reload all CSV definition files."""
        self._tcp_scan_id_attempted_addrs.clear()
        res = await self._async_send_ebusd_tcp_command("reload\n")
        await self._async_fetch_ebusd_tcp_info()
        return res

    @staticmethod
    def sanitize_ebusd_info_lines(
        lines: list[str], *, anonymize: bool = True
    ) -> list[str]:
        """Redact local IPs, MACs, and long serial numbers from eBUSd `info` lines."""
        if not anonymize:
            return list(lines)
        sanitized: list[str] = []
        for line in lines:
            clean = (
                line
                if line.lstrip().lower().startswith("version:")
                else re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "**REDACTED_IP**", line)
            )
            clean = re.sub(
                r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b",
                "**REDACTED_MAC**",
                clean,
            )
            clean = re.sub(
                r"\b\d{2};\d{2};\d{2};\d{8,12};\d{3,6};\d{5,8};[A-Za-z0-9]{1,4}\b",
                "**REDACTED_SERIAL**",
                clean,
            )
            clean = re.sub(
                r"\b(?=[0-9A-Za-z]{20,32}\b)(?=.*\d)[0-9A-Za-z]{20,32}\b",
                "**REDACTED_SERIAL**",
                clean,
            )
            clean = re.sub(r"\b\d{16,28}\b", "**REDACTED_SERIAL**", clean)
            sanitized.append(clean)
        return sanitized

    async def async_get_ebusd_info_lines(
        self, *, anonymize: bool = True
    ) -> list[str] | None:
        """Return live (or cached) eBUSd TCP `info` output when TCP diagnostics are enabled."""
        if not self.is_ebusd_tcp_enabled:
            return None
        raw_lines: list[str] = []
        try:
            res = await self._async_send_ebusd_tcp_command("info\n")
            if res:
                raw_lines = [line.strip() for line in res.splitlines() if line.strip()]
                if raw_lines:
                    self._last_ebusd_tcp_info_lines = list(raw_lines)
        except (HomeAssistantError, OSError, TimeoutError):
            raw_lines = list(self._last_ebusd_tcp_info_lines)
        if not raw_lines:
            return None
        return self.sanitize_ebusd_info_lines(raw_lines, anonymize=anonymize)

    async def async_ebusd_tcp_scan(self) -> str:
        """Send scan config command to eBUSd via TCP socket to restart device scanning."""
        self._tcp_scan_id_attempted_addrs.clear()
        res = await self._async_send_ebusd_tcp_command("scan config\n")
        await self._async_fetch_ebusd_tcp_info()
        return res

    async def _async_send_ebusd_tcp_command(self, cmd: str) -> str:
        """Send a raw command string to eBUSd TCP socket and return its decoded response."""
        if not self.is_ebusd_tcp_enabled:
            raise HomeAssistantError(
                "eBUSd TCP connection is disabled in integration options."
            )

        host = self.ebusd_tcp_host
        port = self.ebusd_tcp_port
        try:
            reader, writer = await self._async_open_tcp_connection(
                host, port, timeout=5.0
            )
        except (TimeoutError, OSError) as err:
            _LOGGER.error(
                "Failed to connect to eBUSd TCP socket at %s:%s for command '%s': %s",
                host,
                port,
                cmd.strip(),
                err,
            )
            raise HomeAssistantError(
                f"Failed to connect to eBUSd daemon at {host}:{port}: {err}"
            ) from err

        try:
            writer.write(cmd.encode("ascii"))
            await writer.drain()
            raw = await asyncio.wait_for(reader.readline(), timeout=5.0)
            resp = raw.decode("ascii", errors="replace").strip()
        except (TimeoutError, OSError) as err:
            _LOGGER.error(
                "Error communicating with eBUSd TCP socket at %s:%s for command '%s': %s",
                host,
                port,
                cmd.strip(),
                err,
            )
            raise HomeAssistantError(
                f"Error sending command '{cmd.strip()}' to eBUSd: {err}"
            ) from err
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

        return resp

    # -------------------------------------------------------------------------
    # Real-Time Thermodynamic Calculations (Section 6.2)
    # -------------------------------------------------------------------------

    def _set_calculated(self, key: str, value: Any) -> None:
        """Store a calculated metric and notify its entity listeners if changed."""
        state_key = (CALC_CIRCUIT, key)
        prev = self._state.get(state_key, {}).get("value")
        self._canonical_names[(CALC_CIRCUIT, key.lower())] = key
        self._state[state_key] = {"value": value}
        if prev != value:
            self._async_notify_message_listeners(CALC_CIRCUIT, key)

    def _clear_calculated(self, key: str) -> None:
        """Remove a calculated metric from state and notify listeners if it existed."""
        state_key = (CALC_CIRCUIT, key)
        if state_key in self._state:
            self._state.pop(state_key, None)
            self._async_notify_message_listeners(CALC_CIRCUIT, key)

    def get_outdoor_thermal_energy_wh(self, mode: str) -> float | None:
        """Return cumulative outdoor thermal energy in Wh for 'hc', 'hwc', or 'cool'.

        Prefers direct b516 PrEnergyThermal* when positive. On HMU00 firmwares such as
        SW=0522 (GeniaAir Split / aroTHERM Split) where PrEnergyThermal* stays fixed at 0
        while PrEnergyEnvYield* and PrEnergyElectric* are populated in Wh, derives thermal
        energy cleanly from EnvYield + Electric (heating/DHW) or EnvYield (cooling).
        Falls back to legacy coarse kWh counters only on non-b516 HMU/HMU00 boards.
        """
        if mode == "hc":
            therm_msg, env_msg, elec_msg = (
                "PrEnergyThermalHc",
                "PrEnergyEnvYieldHc",
                "PrEnergyElectricHc",
            )
            legacy_yield_msg, legacy_elec_msg = "YieldHc", "PrEnergySumHc"
        elif mode == "hwc":
            therm_msg, env_msg, elec_msg = (
                "PrEnergyThermalHwc",
                "PrEnergyEnvYieldHwc",
                "PrEnergyElectricHwc",
            )
            legacy_yield_msg, legacy_elec_msg = "YieldHwc", "PrEnergySumHwc"
        elif mode == "cool":
            therm_msg, env_msg, elec_msg = (
                "PrEnergyThermalCool",
                "PrEnergyEnvYieldCool",
                None,
            )
            legacy_yield_msg, legacy_elec_msg = "YieldCooling", None
        else:
            return None

        wh = self.get_float(CIRCUIT_HMUX0, therm_msg, "energy")
        if wh is not None and wh > 0.0:
            return round(wh, 1)

        # Only derive from EnvYield + Electric when PrEnergyThermal* is explicitly
        # reported as 0.0 (e.g. HMU00 SW=0522 Split units where PrEnergyThermal* stays 0).
        # Never derive while PrEnergyThermal* is simply missing (None) during hydration,
        # otherwise b5 16 units spike by ~+780 kWh until PrEnergyThermal* arrives.
        if wh is not None and wh == 0.0:
            env_wh = self.get_float(CIRCUIT_HMUX0, env_msg, "energy")
            if env_wh is not None and env_wh > 0.0:
                if elec_msg is None:
                    return round(env_wh, 1)
                elec_wh = self.get_float(CIRCUIT_HMUX0, elec_msg, "energy")
                if elec_wh is not None and elec_wh >= 0.0:
                    return round(env_wh + elec_wh, 1)
            return 0.0

        if self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00):
            if self.should_suppress_legacy_hmu_energy_fallback():
                return None
            yield_kwh = self.get_float(CIRCUIT_HMU, legacy_yield_msg, "value")
            if yield_kwh is None:
                return None
            if legacy_elec_msg is None:
                return round(yield_kwh * 1000.0, 1)
            elec_kwh = self.get_float(CIRCUIT_BASS3, legacy_elec_msg, "value")
            if elec_kwh is not None:
                return round((yield_kwh + elec_kwh) * 1000.0, 1)
        return None

    @callback
    def _async_recalculate_thermodynamics(self) -> None:
        """Recalculate Delta T, Thermal Power, Live COP, Mode Totals (Wh), and Historical COP/EER."""
        # 1. Primary Flow and Return Temperatures -> Delta T (K)
        flow_temp = self.get_float(CIRCUIT_HMUX0, "RunDataFlowTemp", "value")
        if flow_temp is None:
            flow_temp = self.get_float(CIRCUIT_HMUX0, "Status01", "flow_temp")

        return_temp = self.get_float(CIRCUIT_HMUX0, "RunDataReturnTemp", "value")
        if return_temp is None:
            return_temp = self.get_float(CIRCUIT_HMUX0, "Status01", "return_temp")

        delta_t = calculate_delta_t(flow_temp, return_temp)
        if delta_t is not None:
            self._set_calculated(CALC_DELTA_T, delta_t)

        # 2. Instantaneous Thermal Power (W)
        hmu_status = self.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status") or ""
        flow_rate = self.get_float(CIRCUIT_HMUX0, "RunDataFlowRate", "value")
        thermal_power = calculate_thermal_power(flow_rate, delta_t, hmu_status)
        if thermal_power is not None:
            self._set_calculated(CALC_THERMAL_POWER, thermal_power)

        # 3. Live Instantaneous COP / EER
        elec_power = self.get_instantaneous_electric_power()
        self._last_watchdog_elec_power = elec_power
        live_cop, is_active = calculate_live_cop(
            thermal_power, elec_power, hmu_status, frozenset(ACTIVE_COMPRESSOR_STATUSES)
        )
        if live_cop is not None:
            if is_active:
                self.last_active_cop = live_cop
            self._set_calculated(CALC_LIVE_COP, live_cop)
        else:
            self._clear_calculated(CALC_LIVE_COP)

        # 4 & 5. Per-Mode & Combined System Cumulative Electrical Energy (Wh) & Efficiency (COP / EER)
        is_split_hmu = self._active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00)
        has_outdoor_b516 = self.has_outdoor_b516_energy()
        vwzio_elec_hc = self.get_float(CIRCUIT_VWZIO, "PrEnergyElectricHc", "energy")
        vwzio_elec_hwc = self.get_float(CIRCUIT_VWZIO, "PrEnergyElectricHwc", "energy")
        vwzio_therm_hc = self.get_float(CIRCUIT_VWZIO, "PrEnergyThermalHc", "energy")
        vwzio_therm_hwc = self.get_float(CIRCUIT_VWZIO, "PrEnergyThermalHwc", "energy")

        if is_split_hmu and not has_outdoor_b516:
            if self.should_suppress_legacy_hmu_energy_fallback():
                # Wait for initial PrEnergyElectricHc probe before emitting coarse kWh fallback
                # so HMU00 HW=5103 never oscillates kWh -> Wh on Home Assistant restart.
                return
            # Legacy HMU / Split without b516: 76.vwzio only meters indoor standby/immersion heater,
            # while outdoor compressor metering lives in 08.hmu (b51a, kWh) and 15.* (b524, kWh).
            pr_sum_hc_kwh = self.get_float(CIRCUIT_BASS3, "PrEnergySumHc", "value")
            if pr_sum_hc_kwh is not None:
                self._set_calculated(
                    CALC_HEATING_TOTAL_ENERGY, round(pr_sum_hc_kwh * 1000.0, 1)
                )

            pr_sum_hwc_kwh = self.get_float(CIRCUIT_BASS3, "PrEnergySumHwc", "value")
            if pr_sum_hwc_kwh is not None:
                self._set_calculated(
                    CALC_DHW_TOTAL_ENERGY, round(pr_sum_hwc_kwh * 1000.0, 1)
                )

            total_usage_kwh = self.get_float(CIRCUIT_HMU, "TotalEnergyUsage", "value")
            if (
                total_usage_kwh is not None
                and vwzio_elec_hc is not None
                and vwzio_elec_hwc is not None
            ):
                self._set_calculated(
                    CALC_SYSTEM_TOTAL_ENERGY,
                    round(total_usage_kwh * 1000.0 + vwzio_elec_hc + vwzio_elec_hwc, 1),
                )

            yield_hc_kwh = self.get_float(CIRCUIT_HMU, "YieldHc", "value")
            yield_hwc_kwh = self.get_float(CIRCUIT_HMU, "YieldHwc", "value")
            yield_cool_kwh = self.get_float(CIRCUIT_HMU, "YieldCooling", "value")
            hmu_cop_hc = self.get_float(CIRCUIT_HMU, "CopHc", "value")
            hmu_cop_hwc = self.get_float(CIRCUIT_HMU, "CopHwc", "value")
            hmu_cop_cool = self.get_float(CIRCUIT_HMU, "CopCooling", "value")

            hc_cop: float | None = None
            if hmu_cop_hc is not None and hmu_cop_hc > 0:
                hc_cop = round(hmu_cop_hc, 2)
            elif yield_hc_kwh is not None and pr_sum_hc_kwh is not None:
                hc_cop = calculate_period_cop(
                    (yield_hc_kwh + pr_sum_hc_kwh) * 1000.0,
                    pr_sum_hc_kwh * 1000.0,
                    min_elec_energy=MIN_CUMULATIVE_ELECTRICAL_ENERGY_WH,
                )
            if hc_cop is not None:
                self._set_calculated(CALC_HC_COP, hc_cop)

            hwc_cop: float | None = None
            if hmu_cop_hwc is not None and hmu_cop_hwc > 0:
                hwc_cop = round(hmu_cop_hwc, 2)
            elif yield_hwc_kwh is not None and pr_sum_hwc_kwh is not None:
                hwc_cop = calculate_period_cop(
                    (yield_hwc_kwh + pr_sum_hwc_kwh) * 1000.0,
                    pr_sum_hwc_kwh * 1000.0,
                    min_elec_energy=MIN_CUMULATIVE_ELECTRICAL_ENERGY_WH,
                )
            if hwc_cop is not None:
                self._set_calculated(CALC_HWC_COP, hwc_cop)

            cool_eer: float | None = None
            if hmu_cop_cool is not None and hmu_cop_cool > 0:
                cool_eer = round(hmu_cop_cool, 2)
            elif yield_cool_kwh is not None and yield_cool_kwh == 0.0:
                cool_eer = 0.0
            if cool_eer is not None:
                self._set_calculated(CALC_COOL_EER, cool_eer)

            if (
                yield_hc_kwh is not None
                and yield_hwc_kwh is not None
                and yield_cool_kwh is not None
                and total_usage_kwh is not None
            ):
                outdoor_therm_wh = (
                    yield_hc_kwh + yield_hwc_kwh + yield_cool_kwh + total_usage_kwh
                ) * 1000.0
                global_efficiency = calculate_combined_efficiency(
                    (outdoor_therm_wh, vwzio_therm_hc, vwzio_therm_hwc),
                    (total_usage_kwh * 1000.0, vwzio_elec_hc, vwzio_elec_hwc),
                )
                if global_efficiency is not None:
                    self._set_calculated(CALC_GLOBAL_EFFICIENCY, global_efficiency)
        else:
            # HMUX0 (HW0402): High-resolution b516 Wh EEPROM counters on 08.hmux0 + 76.vwzio
            hmux0_elec_hc = self.get_float(
                CIRCUIT_HMUX0, "PrEnergyElectricHc", "energy"
            )
            hmux0_elec_hwc = self.get_float(
                CIRCUIT_HMUX0, "PrEnergyElectricHwc", "energy"
            )
            hmux0_elec_cool = self.get_float(
                CIRCUIT_HMUX0, "PrEnergyElectricCool", "energy"
            )

            heating_total_wh = calculate_combined_mode_energy(
                hmux0_elec_hc, vwzio_elec_hc
            )
            if heating_total_wh is not None:
                self._set_calculated(CALC_HEATING_TOTAL_ENERGY, heating_total_wh)

            dhw_total_wh = calculate_combined_mode_energy(
                hmux0_elec_hwc, vwzio_elec_hwc
            )
            if dhw_total_wh is not None:
                self._set_calculated(CALC_DHW_TOTAL_ENERGY, dhw_total_wh)

            system_total_wh = calculate_system_total_energy(
                heating_total_wh, dhw_total_wh, hmux0_elec_cool
            )
            if system_total_wh is not None:
                self._set_calculated(CALC_SYSTEM_TOTAL_ENERGY, system_total_wh)

            hmux0_therm_hc = self.get_outdoor_thermal_energy_wh("hc")
            hmux0_therm_hwc = self.get_outdoor_thermal_energy_wh("hwc")
            hmux0_therm_cool = self.get_outdoor_thermal_energy_wh("cool")

            hc_cop = calculate_combined_efficiency(
                (hmux0_therm_hc, vwzio_therm_hc),
                (hmux0_elec_hc, vwzio_elec_hc),
            )
            if hc_cop is not None:
                self._set_calculated(CALC_HC_COP, hc_cop)

            hwc_cop = calculate_combined_efficiency(
                (hmux0_therm_hwc, vwzio_therm_hwc),
                (hmux0_elec_hwc, vwzio_elec_hwc),
            )
            if hwc_cop is not None:
                self._set_calculated(CALC_HWC_COP, hwc_cop)

            cool_eer = calculate_period_cop(
                hmux0_therm_cool,
                hmux0_elec_cool,
                min_elec_energy=MIN_CUMULATIVE_ELECTRICAL_ENERGY_WH,
            )
            if cool_eer is not None:
                self._set_calculated(CALC_COOL_EER, cool_eer)

            global_efficiency = calculate_combined_efficiency(
                (
                    hmux0_therm_hc,
                    vwzio_therm_hc,
                    hmux0_therm_hwc,
                    vwzio_therm_hwc,
                    hmux0_therm_cool,
                ),
                (
                    hmux0_elec_hc,
                    vwzio_elec_hc,
                    hmux0_elec_hwc,
                    vwzio_elec_hwc,
                    hmux0_elec_cool,
                ),
            )
            if global_efficiency is not None:
                self._set_calculated(CALC_GLOBAL_EFFICIENCY, global_efficiency)

    # -------------------------------------------------------------------------
    # Smart Forced DHW Boost Manager (Section 7.2)
    # -------------------------------------------------------------------------

    async def async_trigger_dhw_boost(
        self, override_boost_temp: float | None = None
    ) -> None:
        """Activate DHW One-Time Boost (HwcSFMode=load), dynamically overcoming hysteresis."""
        async with self._dhw_boost_lock:
            await self._async_trigger_dhw_boost_locked(override_boost_temp)

    async def _async_trigger_dhw_boost_locked(
        self, override_boost_temp: float | None = None
    ) -> None:
        """Execute DHW boost activation while holding self._dhw_boost_lock."""
        storage_temp = self.get_float(CIRCUIT_BASS3, "HwcStorageTemp", "value")
        target_temp = self.get_float(CIRCUIT_BASS3, "HwcTempDesired", "value") or 50.0
        hyst = (
            self.get_float(
                CIRCUIT_BASS3, "CylinderChargeHyst", "value", DEFAULT_CYLINDER_HYST
            )
            or DEFAULT_CYLINDER_HYST
        )

        needs_hyst_bypass = (
            self.force_dhw_boost
            and storage_temp is not None
            and storage_temp > (target_temp - hyst)
        )
        needs_override_elevation = (
            override_boost_temp is not None and override_boost_temp > target_temp
        )

        if needs_hyst_bypass or needs_override_elevation:
            # Save original target temperature only if not already in a forced boost cycle
            # or awaiting a deferred setpoint restore so re-triggering preserves the baseline.
            if (
                not self._dhw_boost_active and not self._pending_dhw_boost_restore
            ) or self._saved_dhw_target_temp is None:
                self._saved_dhw_target_temp = target_temp

            # Dynamic temporary setpoint: T_storage + Hysteresis + 1.5 °C (or explicit service override if higher)
            dynamic_temp = (
                storage_temp + hyst + DHW_BOOST_HYST_MARGIN
                if storage_temp is not None
                else target_temp + hyst + DHW_BOOST_HYST_MARGIN
            )
            desired_boost = (
                max(override_boost_temp, dynamic_temp)
                if override_boost_temp is not None
                else dynamic_temp
            )
            raw_temp = min(self.controller_profile.hwc_temp_max_value, desired_boost)
            temp_setpoint = round(raw_temp * 2.0) / 2.0  # Round to 0.5 °C step

            _LOGGER.info(
                "Smart Forced DHW Boost: storage=%s°C, original_target=%.1f°C, hyst=%.1fK. "
                "Temporarily elevating HwcTempDesired to %.1f°C before sending HwcSFMode=load",
                f"{storage_temp:.1f}" if storage_temp is not None else "unknown",
                self._saved_dhw_target_temp,
                hyst,
                temp_setpoint,
            )

            # Step 1: Elevate HwcTempDesired FIRST — only arm active tracking, timeout timer,
            # and persisted store after the setpoint write succeeds (never leave phantom tracking).
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HwcTempDesired", temp_setpoint
            )

            if self._dhw_boost_restore_unsub is not None:
                self._dhw_boost_restore_unsub()
                self._dhw_boost_restore_unsub = None
            self._pending_dhw_boost_restore = False

            now_utc = dt_util.utcnow()
            self._dhw_boost_active = True
            self._dhw_boost_goal_temp = (
                override_boost_temp
                if override_boost_temp is not None
                else self._saved_dhw_target_temp
            )
            self._dhw_boost_started_at = time.monotonic()
            self._dhw_boost_started_ts = now_utc.timestamp()
            self._dhw_boost_end_time = dt_util.as_local(
                now_utc + timedelta(seconds=DHW_BOOST_MAX_TIMEOUT_SECONDS)
            )
            self._dhw_boost_seen_load = False

            # Schedule 60-minute safety restoration timer
            if self._dhw_boost_timeout_unsub is not None:
                self._dhw_boost_timeout_unsub()
            self._dhw_boost_timeout_unsub = async_call_later(
                self.hass,
                DHW_BOOST_MAX_TIMEOUT_SECONDS,
                self._async_on_dhw_boost_timeout,
            )

            await self._async_save_dhw_boost_state()
            # Physical eBUS pacing: 1.0s delay allows the controller to accept the new setpoint
            # before sending the one-time load trigger command over the 2400-baud bus.
            await asyncio.sleep(1.0)
            load_ok = await self.async_write_parameter(
                CIRCUIT_BASS3, "HwcSFMode", "load"
            )
            if load_ok is False:
                # HwcTempDesired was already elevated; roll back or keep pending restore safe.
                with contextlib.suppress(Exception):
                    await self._async_restore_dhw_target_temp_unlocked(
                        "HwcSFMode=load write failed"
                    )
                raise HomeAssistantError(
                    "Failed to write bass3/HwcSFMode=load to eBUS after retries."
                )
        else:
            _LOGGER.info(
                "Standard DHW Boost: sending HwcSFMode=load directly (storage=%s, target=%.1f°C)",
                storage_temp,
                target_temp,
            )
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HwcSFMode", "load"
            )
        if hasattr(self, "_schedule_confirmation_get"):
            self._schedule_confirmation_get(
                CIRCUIT_BASS3, "HwcStatus", key_circuit=CIRCUIT_BASS3.lower()
            )

    def _apply_dhw_boost_tracking_update(
        self, new_target: float | None = None
    ) -> tuple[bool, bool]:
        """Update or cancel in-memory DHW boost tracking; return (should_save, should_clear)."""
        if self._dhw_boost_active:
            if new_target is not None:
                self._saved_dhw_target_temp = new_target
                self._dhw_boost_goal_temp = new_target
                return True, False
            self._dhw_boost_active = False
            self._saved_dhw_target_temp = None
            self._dhw_boost_goal_temp = None
            self._dhw_boost_started_ts = None
            self._dhw_boost_end_time = None
            self._dhw_boost_seen_load = False
            if self._dhw_boost_timeout_unsub is not None:
                self._dhw_boost_timeout_unsub()
                self._dhw_boost_timeout_unsub = None
            return False, True
        if self._pending_dhw_boost_restore:
            self._pending_dhw_boost_restore = False
            self._saved_dhw_target_temp = None
            self._dhw_boost_goal_temp = None
            if self._dhw_boost_restore_unsub is not None:
                self._dhw_boost_restore_unsub()
                self._dhw_boost_restore_unsub = None
            return False, True
        return False, False

    def cancel_dhw_boost_tracking(self, new_target: float | None = None) -> None:
        """Cancel or update boost tracking if user manually adjusts temperature."""
        should_save, should_clear = self._apply_dhw_boost_tracking_update(new_target)
        if should_save:
            self.hass.async_create_task(self._async_save_dhw_boost_state())
        elif should_clear:
            self.hass.async_create_task(
                self._async_clear_store(self._dhw_boost_store, "DHW boost")
            )

    async def async_cancel_dhw_boost_tracking(
        self, new_target: float | None = None
    ) -> None:
        """Async variant to cancel or update boost tracking and persist store safely."""
        should_save, should_clear = self._apply_dhw_boost_tracking_update(new_target)
        if should_save:
            await self._async_save_dhw_boost_state()
        elif should_clear:
            await self._async_clear_store(self._dhw_boost_store, "DHW boost")

    async def async_cancel_dhw_boost(self) -> None:
        """Cancel DHW One-Time Boost (HwcSFMode=auto) and restore original setpoint if elevated."""
        async with self._dhw_boost_lock:
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HwcSFMode", "auto"
            )
            if hasattr(self, "_optimistically_clear_hwc_status"):
                self._optimistically_clear_hwc_status("load")
            if (
                self._dhw_boost_active or self._pending_dhw_boost_restore
            ) and self._saved_dhw_target_temp is not None:
                await self._async_restore_dhw_target_temp_unlocked(
                    "user cancelled boost"
                )

    @callback
    def _defer_dhw_boost_restore_offline(self) -> None:
        """Mark DHW boost setpoint restoration as deferred offline and persist it."""
        self._dhw_boost_active = False
        self._dhw_boost_goal_temp = None
        self._dhw_boost_started_ts = None
        self._dhw_boost_end_time = None
        self._dhw_boost_seen_load = False
        self._pending_dhw_boost_restore = True
        if self._saved_dhw_target_temp is not None:
            saved_temp = self._saved_dhw_target_temp
            self.hass.async_create_task(
                self._async_save_store(
                    self._dhw_boost_store,
                    {
                        "saved_target_temp": saved_temp,
                        "end_timestamp": 0.0,
                        "end_time": _DEFERRED_RESTORE_END_ISO,
                    },
                    "DHW boost",
                )
            )

    @callback
    def _async_on_dhw_boost_timeout(self, _now: datetime) -> None:
        """Handle 60-minute safety timeout for forced DHW boost."""
        self._dhw_boost_timeout_unsub = None
        if self._dhw_boost_active and self._saved_dhw_target_temp is not None:
            if self.is_ebus_operational:
                self._dhw_boost_active = False

                async def _timeout_restore_task() -> None:
                    try:
                        await self._async_restore_dhw_target_temp(
                            "60-minute safety timeout"
                        )
                    except HomeAssistantError as err:
                        _LOGGER.debug(
                            "DHW boost safety timeout restore failed; will retry on next telemetry: %s",
                            err,
                        )

                self.hass.async_create_task(_timeout_restore_task())
            else:
                self._defer_dhw_boost_restore_offline()

    @callback
    def _async_check_dhw_boost_restoration(self) -> None:
        """Check whether the forced DHW boost has completed and original setpoint should be restored."""
        if not self._dhw_boost_active or self._saved_dhw_target_temp is None:
            return

        sf_mode = (self.get_str(CIRCUIT_BASS3, "HwcSFMode", "value") or "").lower()
        hwc_status = (self.get_str(CIRCUIT_BASS3, "HwcStatus", "value") or "").lower()
        storage_temp = self.get_float(CIRCUIT_BASS3, "HwcStorageTemp", "value")

        if sf_mode == "load" or hwc_status == "load":
            self._dhw_boost_seen_load = True

        elapsed = time.monotonic() - self._dhw_boost_started_at

        restore_reason: str | None = None
        # Condition 1: HwcSFMode returned to "auto" (after either seeing "load" or 15s grace period)
        if sf_mode == "auto" and (self._dhw_boost_seen_load or elapsed > 15.0):
            restore_reason = "HwcSFMode returned to auto"
        else:
            # Condition 2: Storage temperature exceeded goal target + 1.0 °C
            goal_temp = (
                self._dhw_boost_goal_temp
                if self._dhw_boost_goal_temp is not None
                else self._saved_dhw_target_temp
            )
            if (
                storage_temp is not None
                and storage_temp >= (goal_temp + 1.0)
                and elapsed > 10.0
            ):
                restore_reason = f"HwcStorageTemp ({storage_temp:.1f}°C) reached target ({goal_temp:.1f}°C) + 1.0°C"

        if restore_reason is None:
            return

        self._dhw_boost_active = False
        if self._dhw_boost_timeout_unsub is not None:
            self._dhw_boost_timeout_unsub()
            self._dhw_boost_timeout_unsub = None

        if self.is_ebus_operational:

            async def _tracking_restore_task() -> None:
                try:
                    await self._async_restore_dhw_target_temp(restore_reason)
                except HomeAssistantError as err:
                    _LOGGER.debug(
                        "DHW boost tracking restore failed; will retry on next telemetry: %s",
                        err,
                    )

            self.hass.async_create_task(_tracking_restore_task())
        else:
            self._defer_dhw_boost_restore_offline()

    async def _async_restore_dhw_target_temp(self, reason: str) -> None:
        """Acquire the DHW boost lock and restore HwcTempDesired."""
        async with self._dhw_boost_lock:
            await self._async_restore_dhw_target_temp_unlocked(reason)

    async def _async_restore_dhw_target_temp_unlocked(self, reason: str) -> None:
        """Restore HwcTempDesired to its pre-boost setpoint while holding self._dhw_boost_lock."""
        saved_temp = self._saved_dhw_target_temp
        self._dhw_boost_active = False
        self._dhw_boost_goal_temp = None
        self._dhw_boost_started_ts = None
        self._dhw_boost_end_time = None
        self._dhw_boost_seen_load = False

        if self._dhw_boost_timeout_unsub is not None:
            self._dhw_boost_timeout_unsub()
            self._dhw_boost_timeout_unsub = None
        if self._dhw_boost_restore_unsub is not None:
            self._dhw_boost_restore_unsub()
            self._dhw_boost_restore_unsub = None

        if saved_temp is not None:
            if not self.is_ebus_operational:
                self._saved_dhw_target_temp = saved_temp
                self._pending_dhw_boost_restore = True
                await self._async_save_store(
                    self._dhw_boost_store,
                    {
                        "saved_target_temp": saved_temp,
                        "end_timestamp": 0.0,
                        "end_time": _DEFERRED_RESTORE_END_ISO,
                    },
                    "DHW boost",
                )
                _LOGGER.info(
                    "DHW boost restore requested while eBUS offline; deferring restoration of HwcTempDesired=%.1f°C",
                    saved_temp,
                )
                return

            _LOGGER.info(
                "Restoring HwcTempDesired to original setpoint %.1f°C (%s)",
                saved_temp,
                reason,
            )
            try:
                await async_write_parameter_or_raise(
                    self, CIRCUIT_BASS3, "HwcTempDesired", saved_temp
                )
            except Exception as err:
                self._saved_dhw_target_temp = saved_temp
                self._pending_dhw_boost_restore = True
                await self._async_save_store(
                    self._dhw_boost_store,
                    {
                        "saved_target_temp": saved_temp,
                        "end_timestamp": 0.0,
                        "end_time": _DEFERRED_RESTORE_END_ISO,
                    },
                    "DHW boost",
                )
                _LOGGER.warning(
                    "Failed to write HwcTempDesired restoration to bus (%s); will retry on next telemetry: %s",
                    reason,
                    err,
                )
                raise

        self._saved_dhw_target_temp = None
        self._pending_dhw_boost_restore = False
        await self._async_clear_store(self._dhw_boost_store, "DHW boost")

    async def async_activate_holiday_mode(
        self,
        temp: float = DEFAULT_HOLIDAY_TEMP,
        start_date: str | None = None,
        start_time: str | None = None,
        end_date: str | None = None,
        end_time: str | None = None,
    ) -> None:
        """Activate Holiday / Away Mode with specified setback temperature and time window."""
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        max_holiday_temp = profile.holiday_temp_max_value
        validated_temp = _finite_float(temp, min_val=5.0, max_val=max_holiday_temp)
        if validated_temp is None:
            raise HomeAssistantError(
                f"Invalid holiday temperature '{temp}'. Must be a finite value between 5.0 and {max_holiday_temp:.1f} °C."
            )
        temp = round(validated_temp * 2.0) / 2.0

        now = dt_util.now()
        cur_date_str = f"{now.day:02d};{now.month:02d};{now.year % 100:02d}"
        cur_time_str = f"{now.hour:02d};{now.minute:02d};{now.second:02d}"

        # If explicit arguments not supplied, check preselected datetime buffers
        if start_date is None and self._preselected_holiday_start_datetime is not None:
            raw_s_dt = self._preselected_holiday_start_datetime
            s_dt = (
                dt_util.as_local(raw_s_dt) if raw_s_dt.tzinfo is not None else raw_s_dt
            )
            start_date = f"{s_dt.day:02d};{s_dt.month:02d};{s_dt.year % 100:02d}"
            if start_time is None:
                start_time = f"{s_dt.hour:02d};{s_dt.minute:02d};{s_dt.second:02d}"

        if end_date is None and self._preselected_holiday_end_datetime is not None:
            raw_e_dt = self._preselected_holiday_end_datetime
            e_dt = (
                dt_util.as_local(raw_e_dt) if raw_e_dt.tzinfo is not None else raw_e_dt
            )
            end_date = f"{e_dt.day:02d};{e_dt.month:02d};{e_dt.year % 100:02d}"
            if end_time is None:
                end_time = f"{e_dt.hour:02d};{e_dt.minute:02d};{e_dt.second:02d}"

        target_start_date = _normalize_date_param(
            start_date,
            cur_date_str,
            strict=start_date is not None,
            reject_year_lte_15=not profile.has_holiday_time_registers,
        )
        target_end_date = _normalize_date_param(
            end_date,
            HOLIDAY_INDEFINITE_END_DATE,
            strict=end_date is not None,
            reject_year_lte_15=not profile.has_holiday_time_registers,
        )
        if profile.has_holiday_time_registers:
            target_start_time = _normalize_time_param(
                start_time, cur_time_str, strict=start_time is not None
            )
            target_end_time = _normalize_time_param(
                end_time, HOLIDAY_DEFAULT_END_TIME, strict=end_time is not None
            )
            _validate_holiday_window_order(
                target_start_date, target_start_time, target_end_date, target_end_time
            )
        else:
            target_start_time = "00;00;00"
            target_end_time = HOLIDAY_DEFAULT_END_TIME
            _validate_holiday_window_order(
                target_start_date,
                target_start_time,
                target_end_date,
                target_end_time,
                date_only=True,
            )

        sd, sm, sy = (int(p) for p in target_start_date.split(";"))
        ed, em, ey = (int(p) for p in target_end_date.split(";"))
        if target_end_date != HOLIDAY_INDEFINITE_END_DATE:
            end_d = date(2000 + ey, em, ed)
            if not profile.has_holiday_time_registers:
                if end_d < now.date():
                    raise HomeAssistantError(
                        f"Holiday end date ({ed:02d}.{em:02d}.{2000 + ey:04d}) is in the past. "
                        "Select today or a future end date."
                    )
            else:
                eh, emin, esec = (int(p) for p in target_end_time.split(";"))
                end_dt_local = datetime(
                    2000 + ey, em, ed, eh, emin, esec, tzinfo=now.tzinfo
                )
                if end_dt_local <= now:
                    raise HomeAssistantError(
                        f"Holiday end date/time ({ed:02d}.{em:02d}.{2000 + ey:04d} {eh:02d}:{emin:02d}) "
                        "is in the past. Select a future end date/time."
                    )
        wire_start_date = profile.format_holiday_date_payload(sd, sm, 2000 + sy)
        wire_end_date = profile.format_holiday_date_payload(ed, em, 2000 + ey)

        _LOGGER.info(
            "Activating Holiday / Away Mode: temp=%.1f°C, window=[%s to %s]",
            temp,
            wire_start_date
            if not profile.has_holiday_time_registers
            else f"{wire_start_date} {target_start_time}",
            wire_end_date
            if not profile.has_holiday_time_registers
            else f"{wire_end_date} {target_end_time}",
        )

        # Ensure any active heating or synthetic cooling quick veto across configured zones
        # is cleanly cancelled before Holiday takes over so timers cannot fire mid-holiday.
        active_zones = getattr(self, "heating_circuits", 1)
        for z in range(1, active_zones + 1):
            is_cv = (
                self.is_cooling_quick_veto_active(z)
                if hasattr(self, "is_cooling_quick_veto_active")
                else (z == 1 and getattr(self, "cooling_quick_veto_active", False))
            )
            if is_cv:
                if z == 1:
                    await self.async_cancel_cooling_quick_veto(restore=True)
                else:
                    await self.async_cancel_cooling_quick_veto(restore=True, zone=z)
                await asyncio.sleep(0.4)
            z_sf = (
                (self.get_str(CIRCUIT_BASS3, f"Z{z}SFMode", "value") or "")
                .strip()
                .lower()
                if hasattr(self, "get_str")
                else ""
            )
            if (
                (
                    hasattr(self, "is_heating_veto_tracked")
                    and self.is_heating_veto_tracked(z)
                )
                or (
                    hasattr(self, "is_pending_heating_veto_restore")
                    and self.is_pending_heating_veto_restore(z)
                )
                or z_sf == "veto"
            ):
                await self._async_execute_cancel_zone_quick_veto(
                    z, restore_opmode=False
                )
                await asyncio.sleep(0.4)

        # Step 1: Set setback temperature (EXP float)
        await async_write_parameter_or_raise(self, CIRCUIT_BASS3, "HolidayTemp", temp)
        await asyncio.sleep(0.4)

        # Step 2: Set start date (HolidayStartDate on 720, HolidayStartPeriod on 700)
        await async_write_parameter_or_raise(
            self, CIRCUIT_BASS3, profile.holiday_start_message, wire_start_date
        )
        await asyncio.sleep(0.4)

        if profile.has_holiday_time_registers:
            # Step 3: Set start time (VRC 720 only)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HolidayStartTime", target_start_time
            )
            await asyncio.sleep(0.4)

        # Step 4: Set end date (HolidayEndDate on 720, HolidayEndPeriod on 700)
        await async_write_parameter_or_raise(
            self, CIRCUIT_BASS3, profile.holiday_end_message, wire_end_date
        )

        if profile.has_holiday_time_registers:
            await asyncio.sleep(0.4)
            # Step 5: Set end time (VRC 720 only)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HolidayEndTime", target_end_time
            )

        # Immediately reflect active holidayaway status in HA UI when the holiday window starts now,
        # without waiting ~30 s for the cloud gateway (f1) to poll Z1Status/HwcStatus, while leaving
        # future scheduled holidays untouched until their real start time.
        if _is_holiday_window_active_now(
            target_start_date, target_start_time, target_end_date, target_end_time, now
        ) and hasattr(self, "_optimistically_set_holiday_status"):
            self._optimistically_set_holiday_status()

    def parse_controller_date(self, message: str) -> tuple[int, int, int] | None:
        """Parse a controller date message into (day, month, full_year)."""
        return parse_controller_date_message(self.get_message(CIRCUIT_BASS3, message))

    def _compute_holiday_remaining(self) -> tuple[int | None, bool, bool]:
        """Compute holiday status and remaining calendar days.

        Returns:
            Tuple of `(days_remaining, is_active, is_open_ended)`:
            - Inactive: `(0, False, False)`
            - Open-ended (`year == 2099`): `(None, True, True)`
            - Active timed window: `(days_diff >= 0, True, False)`
        """
        profile = self.controller_profile
        z1_status = (self.get_str(CIRCUIT_BASS3, "Z1Status", "value") or "").lower()
        start_parts = self.parse_controller_date(profile.holiday_start_message)
        end_parts = self.parse_controller_date(profile.holiday_end_message)

        if end_parts is None:
            return (0, False, False)

        day, month, full_year = end_parts
        if full_year <= 2015:
            return (0, False, False)

        start_year = start_parts[2] if start_parts is not None else None
        if start_year is not None and start_year <= 2015:
            return (0, False, False)

        if z1_status and z1_status != "holidayaway" and start_year is None:
            return (0, False, False)

        now = dt_util.now()
        if (
            not profile.has_holiday_time_registers
            and start_parts is not None
            and z1_status != "holidayaway"
        ):
            try:
                if date(start_parts[2], start_parts[1], start_parts[0]) > now.date():
                    return (0, False, False)
            except ValueError:
                return (0, False, False)

        if full_year == 2099:
            return (None, True, True)

        try:
            target_date = datetime(full_year, month, day).date()
            diff = (target_date - now.date()).days
            if diff < 0:
                return (0, False, False)
            end_dt = self._get_holiday_end_datetime()
            if end_dt is not None and end_dt <= now:
                return (0, False, False)
            return (diff, True, False)
        except (ValueError, TypeError, OverflowError):
            return (0, False, False)

    def get_holiday_remaining_days(self) -> int | None:
        """Return remaining days of holiday mode (`0` when inactive, `None` when open-ended)."""
        days, _is_active, _is_open_ended = self._compute_holiday_remaining()
        return days

    def _format_bass3_date(
        self, circuit: str, message: str, sentinel_year: int
    ) -> str | None:
        """Format a controller date field as DD/MM/YYYY, or None if sentinel."""
        if circuit == CIRCUIT_BASS3:
            parsed = self.parse_controller_date(message)
            if parsed is None:
                return None
            day, month, full_year = parsed
            sentinel_full = (
                sentinel_year if sentinel_year >= 100 else 2000 + sentinel_year
            )
            if full_year <= sentinel_full:
                return None
            return f"{day:02d}/{month:02d}/{full_year:04d}"
        msg = self.get_message(circuit, message)
        if not msg:
            return None
        day = msg.get("day")
        month = msg.get("month")
        year = msg.get("year")
        if (
            not isinstance(day, int)
            or not isinstance(month, int)
            or not isinstance(year, int)
        ):
            return None
        if year == sentinel_year:
            return None
        return f"{day:02d}/{month:02d}/20{year:02d}"

    def _format_bass3_time(
        self,
        circuit: str,
        message: str,
        date_message: str | None = None,
        sentinel_year: int | None = None,
    ) -> str | None:
        """Format a bass3 time field as HH:MM:SS, or None when its paired date is at sentinel."""
        if date_message is not None and sentinel_year is not None:
            date_msg = self.get_message(circuit, date_message)
            if not date_msg or date_msg.get("year") == sentinel_year:
                return None
        msg = self.get_message(circuit, message)
        if not msg:
            return None
        hours = msg.get("hours")
        minutes = msg.get("minutes")
        seconds = msg.get("seconds", 0)
        if (
            not isinstance(hours, int)
            or not isinstance(minutes, int)
            or not isinstance(seconds, int)
        ):
            return None
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def _get_holiday_end_datetime(self) -> datetime | None:
        """Build local end datetime from holiday end date (and time when supported)."""
        profile = self.controller_profile
        end_parts = self.parse_controller_date(profile.holiday_end_message)
        if end_parts is None:
            return None
        day, month, full_year = end_parts
        if full_year <= 2015 or full_year == 2099:
            return None
        time_msg = (
            self.get_message(CIRCUIT_BASS3, "HolidayEndTime") or {}
            if profile.has_holiday_time_registers
            else {}
        )
        h = time_msg.get("hours", 23)
        m = time_msg.get("minutes", 59)
        s = time_msg.get("seconds", 59)
        try:
            return datetime(
                full_year,
                month,
                day,
                int(h),
                int(m),
                int(s),
                tzinfo=dt_util.get_default_time_zone(),
            )
        except (ValueError, TypeError, OverflowError):
            return None

    def get_holiday_remaining_attributes(self) -> dict[str, Any]:
        """Return structured extra attributes for holiday duration remaining including hours."""
        profile = self.controller_profile
        days, is_active, is_open_ended = self._compute_holiday_remaining()

        rem_hours: int | None = None
        rem_mins: int | None = None
        rem_formatted: str | None = None
        end_dt = self._get_holiday_end_datetime()
        if is_active and not is_open_ended and end_dt is not None:
            diff_secs = (end_dt - dt_util.now()).total_seconds()
            total_mins = max(1, math.ceil(diff_secs / 60.0)) if diff_secs > 0 else 0
            _, rem_m_day = divmod(total_mins, 1440)
            rem_hours, rem_mins = divmod(rem_m_day, 60)
            rem_formatted = self._format_remaining_duration(total_mins)

        return {
            "days_remaining": days,
            "remaining_hours": rem_hours,
            "remaining_minutes": rem_mins,
            "remaining_formatted": rem_formatted,
            "is_active": is_active,
            "is_open_ended": is_open_ended,
            "start_date": self._format_bass3_date(
                CIRCUIT_BASS3, profile.holiday_start_message, 15
            ),
            "start_time": (
                self._format_bass3_time(
                    CIRCUIT_BASS3, "HolidayStartTime", "HolidayStartDate", 15
                )
                if profile.has_holiday_time_registers
                else None
            ),
            "end_date": self._format_bass3_date(
                CIRCUIT_BASS3, profile.holiday_end_message, 15
            ),
            "end_time": (
                self._format_bass3_time(
                    CIRCUIT_BASS3, "HolidayEndTime", "HolidayEndDate", 15
                )
                if profile.has_holiday_time_registers
                else None
            ),
        }

    def _compute_cooling_remaining(self) -> tuple[int | None, bool, bool]:
        """Compute cooling window status and remaining calendar days.

        Returns:
            Tuple of `(days_remaining, is_active, is_open_ended)`:
            - Inactive: `(0, False, False)`
            - Open-ended (`year == 99`): `(None, True, True)`
            - Active timed window: `(days_diff >= 0, True, False)`
        """
        if self.controller_profile.has_manual_cooling_days:
            manual_days = self.get_int(CIRCUIT_BASS3, "ManualCooling", "value")
            if manual_days is None or manual_days <= 0:
                return (0, False, False)
            return (manual_days, True, False)

        release_status = self.get_str(CIRCUIT_BASS3, "CoolingReleaseStatus", "value")
        hc_count = getattr(self, "heating_circuits", 1)
        zone_cool_modes = [
            (self.get_str(CIRCUIT_BASS3, f"Z{z}OpModeCooling", "value") or "").lower()
            for z in range(1, hc_count + 1)
        ]
        all_zones_cooling_off = (
            bool(zone_cool_modes)
            and all(m == "off" for m in zone_cool_modes if m)
            and any(m == "off" for m in zone_cool_modes)
        )
        end_msg = self.get_message(CIRCUIT_BASS3, "CoolingEndDate")

        if not end_msg:
            return (0, False, False)

        day = end_msg.get("day")
        month = end_msg.get("month")
        year = end_msg.get("year")
        if day is None or month is None or year is None or year == 19:
            return (0, False, False)

        # Explicitly off in status and not year 99
        if (
            release_status is not None
            and release_status.lower() == "off"
            and year != 99
        ):
            return (0, False, False)
        if all_zones_cooling_off and year != 99:
            return (0, False, False)

        if year == 99:
            return (None, True, True)

        try:
            target_date = datetime(2000 + int(year), int(month), int(day)).date()
            diff = (target_date - dt_util.now().date()).days
            if diff < 0:
                return (0, False, False)
            return (diff, True, False)
        except (ValueError, TypeError, OverflowError):
            return (0, False, False)

    def get_cooling_remaining_days(self) -> int | None:
        """Return remaining days of cooling period (`0` when inactive, `None` when open-ended)."""
        days, _is_active, _is_open_ended = self._compute_cooling_remaining()
        return days

    def get_cooling_remaining_attributes(self) -> dict[str, Any]:
        """Return structured extra attributes for cooling duration remaining."""
        days, is_active, is_open_ended = self._compute_cooling_remaining()
        if self.controller_profile.has_manual_cooling_days:
            return {
                "days_remaining": days,
                "is_active": is_active,
                "is_open_ended": is_open_ended,
                "start_date": None,
                "end_date": None,
                "manual_cooling_days": self.get_int(
                    CIRCUIT_BASS3, "ManualCooling", "value"
                ),
            }
        return {
            "days_remaining": days,
            "is_active": is_active,
            "is_open_ended": is_open_ended,
            "start_date": self._format_bass3_date(
                CIRCUIT_BASS3, "CoolingStartDate", 19
            ),
            "end_date": self._format_bass3_date(CIRCUIT_BASS3, "CoolingEndDate", 19),
        }

    async def async_cancel_holiday_mode(self) -> None:
        """Cancel Holiday / Away Mode and restore central controller to automatic operation."""
        _LOGGER.info("Cancelling Holiday / Away Mode and restoring auto operation")
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        self._preselected_holiday_start_datetime = None
        self._preselected_holiday_end_datetime = None

        # Step 1: Reset start date to sentinel 2015
        await async_write_parameter_or_raise(
            self,
            CIRCUIT_BASS3,
            profile.holiday_start_message,
            profile.holiday_reset_date_payload,
        )
        await asyncio.sleep(0.4)

        if profile.has_holiday_time_registers:
            # Step 2: Reset start time to 00:00:00 (VRC 720 only)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HolidayStartTime", HOLIDAY_RESET_TIME
            )
            await asyncio.sleep(0.4)

        # Step 3: Reset end date to sentinel 2015
        await async_write_parameter_or_raise(
            self,
            CIRCUIT_BASS3,
            profile.holiday_end_message,
            profile.holiday_reset_date_payload,
        )

        if profile.has_holiday_time_registers:
            await asyncio.sleep(0.4)
            # Step 4: Reset end time to 00:00:00 (VRC 720 only)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, "HolidayEndTime", HOLIDAY_RESET_TIME
            )

        if profile.holiday_cancel_message is not None:
            await asyncio.sleep(0.4)
            # Step 5: Fire cancel execution trigger flag (UCH 01, VRC 720 only)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, profile.holiday_cancel_message, 1
            )
        self._optimistically_clear_z1_status("holidayaway")
        active_zones = getattr(self, "heating_circuits", 1)
        for z in range(2, active_zones + 1):
            self._optimistically_clear_zone_status(z, "holidayaway")
        if hasattr(self, "_optimistically_clear_hwc_status"):
            self._optimistically_clear_hwc_status("holidayaway")
        if hasattr(self, "_schedule_confirmation_get"):
            for z in range(1, active_zones + 1):
                self._schedule_confirmation_get(
                    CIRCUIT_BASS3,
                    f"Z{z}ActualRoomTempDesired",
                    key_circuit=CIRCUIT_BASS3.lower(),
                )

    def _start_ventilation_countdown(self) -> None:
        """Start and persist the 30-minute ventilation countdown timer."""
        end_dt = self._utc_deadline(
            timedelta(minutes=VENTILATION_BOOST_DURATION_MINUTES)
        )
        self._ventilation_end_time = end_dt
        self.hass.async_create_task(
            self._async_save_store(
                self._ventilation_store,
                {
                    "end_timestamp": end_dt.timestamp(),
                    "end_time": end_dt.isoformat(),
                },
                "ventilation boost",
            )
        )
        self._async_notify_message_listeners(CALC_CIRCUIT, "VentilationBoostRemaining")

    def _clear_ventilation_countdown(self) -> None:
        """Clear ventilation countdown state and notify countdown listeners."""
        had_timer = self._ventilation_end_time is not None
        self._ventilation_end_time = None
        self._ventilation_ha_activated_mono = 0.0
        if had_timer:
            self.hass.async_create_task(
                self._async_clear_store(self._ventilation_store, "ventilation boost")
            )
        self._async_notify_message_listeners(CALC_CIRCUIT, "VentilationBoostRemaining")

    async def _async_restore_persisted_ventilation(self) -> None:
        """Restore active ventilation countdown across Home Assistant restarts."""
        data = await self._async_load_store(
            self._ventilation_store, "ventilation boost"
        )
        if data is None:
            return
        end_ts = self._parse_persisted_end_timestamp(data)
        now_ts = dt_util.utcnow().timestamp()
        max_remaining = float(VENTILATION_BOOST_DURATION_MINUTES * 60)
        if end_ts is None or end_ts <= now_ts:
            await self._async_clear_store(self._ventilation_store, "ventilation boost")
            return
        if end_ts - now_ts > max_remaining:
            end_ts = now_ts + max_remaining
        self._ventilation_end_time = dt_util.as_local(
            datetime.fromtimestamp(end_ts, tz=UTC)
        )
        self._async_notify_message_listeners(CALC_CIRCUIT, "VentilationBoostRemaining")

    async def async_activate_ventilation_boost(self) -> None:
        """Activate Intensive Ventilation Boost (30-minute heating pause)."""
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        if not profile.has_ventilation_boost:
            raise HomeAssistantError(
                "Intensive ventilation boost is not supported on this controller family."
            )
        await async_write_parameter_or_raise(
            self, CIRCUIT_BASS3, "VentilationBoost", "on"
        )
        self._ventilation_ha_activated_mono = time.monotonic()
        self._start_ventilation_countdown()
        active_zones = getattr(self, "heating_circuits", 1)
        for zone in range(1, active_zones + 1):
            status_msg = f"Z{zone}Status"
            for ctrl_circuit in self._controller_state_targets:
                self._apply_optimistic_update(ctrl_circuit, status_msg, "ventilation")
                self._async_notify_message_listeners(ctrl_circuit, status_msg)
            self._schedule_confirmation_get(
                CIRCUIT_BASS3, status_msg, key_circuit=CIRCUIT_BASS3.lower()
            )
            self._schedule_confirmation_get(
                CIRCUIT_BASS3,
                f"Z{zone}ActualRoomTempDesired",
                key_circuit=CIRCUIT_BASS3.lower(),
            )

    async def async_cancel_ventilation_boost(self) -> None:
        """Cancel active Intensive Ventilation Boost."""
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        if not profile.has_ventilation_boost:
            raise HomeAssistantError(
                "Intensive ventilation boost is not supported on this controller family."
            )
        await async_write_parameter_or_raise(
            self, CIRCUIT_BASS3, "VentilationBoost", "off"
        )
        self._clear_ventilation_countdown()
        self._optimistically_clear_z1_status("ventilation")
        active_zones = getattr(self, "heating_circuits", 1)
        for z in range(2, active_zones + 1):
            self._optimistically_clear_zone_status(z, "ventilation")
        for z in range(1, active_zones + 1):
            self._schedule_confirmation_get(
                CIRCUIT_BASS3,
                f"Z{z}ActualRoomTempDesired",
                key_circuit=CIRCUIT_BASS3.lower(),
            )

    @callback
    def _async_on_heating_veto_timeout(self, _now: datetime) -> None:
        """Handle backup timeout when Zone 1 heating quick veto expires."""
        self._async_handle_zone_heating_veto_timeout(1)

    @callback
    def _async_handle_zone_heating_veto_timeout(self, zone: int) -> None:
        """Handle backup timeout when a heating quick veto expires on the specified zone."""
        z_prefix = f"Z{zone}"
        store_label = (
            "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        )
        self._set_hv_unsub(zone, None)
        pre_opmode = self._get_hv_pre_opmode(zone)

        # Fixed-duration hardware controllers (e.g. VRC 700, 6.0 h): if HA started a
        # shorter duration (< 6.0 h), route through the unified live-verified early
        # cancellation path (shared with restart/offline recovery and bounded retries).
        if self._get_hv_ha_early_cancel(zone):
            self._set_hv_end_time(zone, None)
            self._set_hv_pending_restore(zone, True)
            self._set_hv_ha_early_cancel_attempts(zone, 0)
            self._notify_zone_veto_remaining(zone)
            self.hass.async_create_task(
                self._async_handle_expired_ha_early_cancel(zone)
            )
            return

        if pre_opmode != "off":
            if self._get_hv_end_time(zone) is not None or pre_opmode is not None:
                self._set_hv_end_time(zone, None)
                self._set_hv_pre_opmode(zone, None)
                self._set_hv_last_duration(zone, None)
                self._set_hv_started_mono(zone, 0.0)
                self.hass.async_create_task(
                    self._async_clear_store(self._get_hv_store(zone), store_label)
                )
                sf_mode = (
                    self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
                ).lower()
                if sf_mode == "veto" and self.is_ebus_operational:
                    self._set_last_sfmode_sync_time(zone, time.monotonic())
                    self.hass.async_create_task(
                        self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}SFMode")
                    )
                self._notify_zone_veto_remaining(zone)
            return
        if self.is_ebus_operational:

            async def _timeout_task() -> None:
                try:
                    before_status_ts = self.get_message_timestamp(
                        CIRCUIT_BASS3, f"{z_prefix}Status"
                    )
                    before_sf_ts = self.get_message_timestamp(
                        CIRCUIT_BASS3, f"{z_prefix}SFMode"
                    )
                    await self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}Status")
                    await asyncio.sleep(0.3)
                    await self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}SFMode")
                    await asyncio.sleep(1.5)

                    if self._get_hv_pre_opmode(zone) != "off":
                        return

                    after_status_ts = self.get_message_timestamp(
                        CIRCUIT_BASS3, f"{z_prefix}Status"
                    )
                    after_sf_ts = self.get_message_timestamp(
                        CIRCUIT_BASS3, f"{z_prefix}SFMode"
                    )
                    fresh_status = after_status_ts is not None and (
                        before_status_ts is None or after_status_ts > before_status_ts
                    )
                    fresh_sf = after_sf_ts is not None and (
                        before_sf_ts is None or after_sf_ts > before_sf_ts
                    )
                    z_status_now = (
                        (
                            self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value")
                            or ""
                        )
                        .strip()
                        .lower()
                    )
                    sf_mode_now = (
                        (
                            self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value")
                            or ""
                        )
                        .strip()
                        .lower()
                    )

                    status_valid = (
                        fresh_status
                        and bool(z_status_now)
                        and not z_status_now.startswith("err:")
                    )
                    sf_valid = (
                        fresh_sf
                        and bool(sf_mode_now)
                        and not sf_mode_now.startswith("err:")
                    )
                    any_valid_veto = (status_valid and z_status_now == "veto") or (
                        sf_valid and sf_mode_now == "veto"
                    )
                    any_valid_finished = (status_valid and z_status_now != "veto") or (
                        sf_valid and sf_mode_now != "veto"
                    )
                    confirmed_active = any_valid_veto
                    confirmed_finished = any_valid_finished and not any_valid_veto
                    if confirmed_active or not confirmed_finished:
                        started_mono = self._get_hv_started_mono(zone)
                        if started_mono <= 0.0:
                            started_mono = time.monotonic()
                            self._set_hv_started_mono(zone, started_mono)
                        if (time.monotonic() - started_mono) < 43200.0:
                            self._set_hv_end_time(zone, None)
                            self._set_hv_last_duration(zone, None)
                            now_dt = dt_util.now()
                            await self._async_save_store(
                                self._get_hv_store(zone),
                                {
                                    "pre_opmode": "off",
                                    "end_timestamp": now_dt.timestamp(),
                                    "end_time": now_dt.isoformat(),
                                },
                                store_label,
                            )
                            if zone == 1:
                                self._arm_heating_veto_timer(120.0)
                            else:
                                self._arm_heating_veto_timer(120.0, zone=zone)
                            self._notify_zone_veto_remaining(zone)
                            _LOGGER.info(
                                "Heating quick veto backup timer reached (zone %s), %s; deferring %sOpMode='off' restoration",
                                zone,
                                (
                                    "controller reports veto still active"
                                    if confirmed_active
                                    else "controller state not yet confirmed"
                                ),
                                z_prefix,
                            )
                            return

                    await self._async_finish_heating_veto_off_restore(
                        "heating veto duration timeout", zone=zone
                    )
                except HomeAssistantError as err:
                    _LOGGER.debug(
                        "Heating veto timeout restore failed (zone %s); will retry on next telemetry: %s",
                        zone,
                        err,
                    )
                else:
                    sf_mode = (
                        self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
                    ).lower()
                    if sf_mode == "veto" and self.is_ebus_operational:
                        self._set_last_sfmode_sync_time(zone, time.monotonic())
                        await self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}SFMode")

            self.hass.async_create_task(_timeout_task())
        else:
            self._set_hv_end_time(zone, None)
            self._set_hv_pending_restore(zone, True)
            self._set_hv_last_duration(zone, None)
            self._set_hv_started_mono(zone, 0.0)
            self._notify_zone_veto_remaining(zone)

    @callback
    def _async_check_quick_veto_restoration(
        self, *, trigger_msg: str | None = None, zone: int = 1
    ) -> None:
        """Check whether hardware countdown timer ended quick veto and restore prior state."""
        if (
            trigger_msg is not None
            and len(trigger_msg) > 2
            and trigger_msg[0] == "z"
            and trigger_msg[1] in ("1", "2", "3")
        ):
            zone = int(trigger_msg[1])
        z_prefix = f"Z{zone}"
        store_label = (
            "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        )
        if self._get_hv_activating(zone):
            return
        if trigger_msg is not None and trigger_msg != f"z{zone}sfmode":
            return
        sf_mode = (
            (self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or "")
            .strip()
            .lower()
        )
        if not sf_mode or sf_mode.startswith("err:") or sf_mode == "veto":
            return
        z_status = (
            (self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or "")
            .strip()
            .lower()
        )
        if trigger_msg is None and z_status == "veto":
            return
        pre_opmode = self._get_hv_pre_opmode(zone)
        was_early_cancel = self._get_hv_ha_early_cancel(zone)
        self._set_hv_ha_early_cancel(zone, False)
        self._set_hv_ha_target_temp(zone, None)
        self._set_hv_ha_early_cancel_attempts(zone, 0)
        self._set_hv_ha_seen_live_veto(zone, False)
        if was_early_cancel:
            restore_unsub = self._get_hv_restore_unsub(zone)
            if restore_unsub is not None:
                restore_unsub()
                self._set_hv_restore_unsub(zone, None)
        if pre_opmode != "off":
            if (
                self._get_hv_end_time(zone) is not None
                or pre_opmode is not None
                or was_early_cancel
                or self._get_hv_pending_restore(zone)
            ):
                hv_unsub = self._get_hv_unsub(zone)
                if hv_unsub is not None:
                    hv_unsub()
                    self._set_hv_unsub(zone, None)
                self._set_hv_end_time(zone, None)
                self._set_hv_pre_opmode(zone, None)
                self._set_hv_pending_restore(zone, False)
                self._set_hv_last_duration(zone, None)
                self._set_hv_started_mono(zone, 0.0)
                self.hass.async_create_task(
                    self._async_clear_store(self._get_hv_store(zone), store_label)
                )
                self._notify_zone_veto_remaining(zone)
            return
        if was_early_cancel and self._get_hv_pending_restore(zone):
            self._set_hv_pending_restore(zone, False)
        if self._get_hv_pending_restore(zone):
            return
        hv_unsub = self._get_hv_unsub(zone)
        if hv_unsub is not None:
            hv_unsub()
            self._set_hv_unsub(zone, None)
        if not self.is_ebus_operational:
            self._set_hv_end_time(zone, None)
            self._set_hv_pending_restore(zone, True)
            self._notify_zone_veto_remaining(zone)
            return
        self._set_hv_pending_restore(zone, True)

        async def _sf_restore_task() -> None:
            try:
                await self._async_finish_heating_veto_off_restore(
                    f"{z_prefix}SFMode={sf_mode}", zone=zone
                )
            except HomeAssistantError as err:
                _LOGGER.debug(
                    "Heating veto restore on %sSFMode transition failed: %s",
                    z_prefix,
                    err,
                )

        self.hass.async_create_task(_sf_restore_task())

    async def _async_finish_heating_veto_off_restore(
        self, reason: str, *, zone: int = 1
    ) -> None:
        """Clear heating veto store and write Z<n>OpMode='off'."""
        z_prefix = f"Z{zone}"
        store = self._get_hv_store(zone)
        store_label = (
            "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        )
        hv_unsub = self._get_hv_unsub(zone)
        if hv_unsub is not None:
            hv_unsub()
            self._set_hv_unsub(zone, None)
        restore_unsub = self._get_hv_restore_unsub(zone)
        if restore_unsub is not None:
            restore_unsub()
            self._set_hv_restore_unsub(zone, None)
        self._set_hv_end_time(zone, None)
        self._notify_zone_veto_remaining(zone)

        if not self.is_ebus_operational:
            self._set_hv_pre_opmode(zone, "off")
            self._set_hv_pending_restore(zone, True)
            await self._async_save_store(
                store,
                {
                    "pre_opmode": "off",
                    "end_timestamp": 0.0,
                    "end_time": _DEFERRED_RESTORE_END_ISO,
                },
                store_label,
            )
            _LOGGER.info(
                "Heating quick veto restore requested while eBUS offline; deferring %sOpMode='off' restoration",
                z_prefix,
            )
            return

        _LOGGER.info(
            "Restoring %sOpMode to 'off' after heating quick veto (%s)",
            z_prefix,
            reason,
        )
        try:
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, f"{z_prefix}OpMode", "off"
            )
        except Exception as err:
            self._set_hv_pre_opmode(zone, "off")
            self._set_hv_pending_restore(zone, True)
            await self._async_save_store(
                store,
                {
                    "pre_opmode": "off",
                    "end_timestamp": 0.0,
                    "end_time": _DEFERRED_RESTORE_END_ISO,
                },
                store_label,
            )
            _LOGGER.warning(
                "Failed to write %sOpMode='off' restoration to bus (%s); will retry on next telemetry: %s",
                z_prefix,
                reason,
                err,
            )
            raise

        self._set_hv_pending_restore(zone, False)
        self._set_hv_pre_opmode(zone, None)
        self._set_hv_last_duration(zone, None)
        self._set_hv_started_mono(zone, 0.0)
        await self._async_clear_store(store, store_label)
        self._notify_zone_veto_remaining(zone)

    def _arm_heating_veto_timer(self, delay_seconds: float, *, zone: int = 1) -> None:
        """Arm backup timer to handle heating quick veto expiration."""
        existing = self._get_hv_unsub(zone)
        if existing is not None:
            existing()
        if zone == 1:
            cb: Callable[[datetime], None] = self._async_on_heating_veto_timeout
        else:

            @callback
            def _on_zone_timeout(_now: datetime) -> None:
                self._async_handle_zone_heating_veto_timeout(zone)

            cb = _on_zone_timeout
        self._set_hv_unsub(
            zone,
            async_call_later(
                self.hass,
                max(0.0, float(delay_seconds)),
                cb,
            ),
        )

    @callback
    def _async_start_external_heating_veto_tracking(self, *, zone: int = 1) -> None:
        """Start software countdown when Z<n>SFMode externally transitions to 'veto'."""
        self._set_hv_ha_early_cancel(zone, False)
        self._set_hv_ha_target_temp(zone, None)
        z_prefix = f"Z{zone}"
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        profile_default_dur = profile.default_quick_veto_duration_hours
        configured_dur = (
            self.get_float(CIRCUIT_BASS3, f"{z_prefix}QuickVetoDuration", "value")
            if profile.has_quick_veto_duration_register
            else None
        )
        dur_val = (
            configured_dur
            if configured_dur and configured_dur > 0
            else profile_default_dur
        )
        dur_val = max(0.5, min(12.0, round(float(dur_val), 1)))
        if self._get_hv_pre_opmode(zone) is None:
            current_opmode = (
                self.get_str(CIRCUIT_BASS3, f"{z_prefix}OpMode", "value") or "auto"
            ).lower()
            self._set_hv_pre_opmode(
                zone, current_opmode if current_opmode != "off" else "auto"
            )
        hw_end = self._get_hardware_quick_veto_end_datetime(zone=zone)
        if (
            hw_end is not None
            and 0 < (rem_secs := self._seconds_until(hw_end)) <= 24 * 3600
        ):
            self._set_hv_end_time(zone, hw_end)
            self._set_hv_started_mono(zone, time.monotonic())
            self._set_hv_last_duration(zone, dur_val)
            delay_s = rem_secs
        else:
            self._set_hv_end_time(zone, self._utc_deadline(timedelta(hours=dur_val)))
            self._set_hv_started_mono(zone, time.monotonic())
            self._set_hv_last_duration(zone, dur_val)
            delay_s = dur_val * 3600.0
        if zone == 1:
            self._arm_heating_veto_timer(delay_s)
        else:
            self._arm_heating_veto_timer(delay_s, zone=zone)
        self.hass.async_create_task(self._async_save_heating_veto_state(zone=zone))
        self._notify_zone_veto_remaining(zone)

    async def async_confirm_heating_veto_active(self, zone: int = 1) -> bool:
        """Return True only when heating Quick Veto on zone is freshly confirmed on eBUS."""
        sf_msg = f"Z{zone}SFMode"
        sf_mode = (self.get_str(CIRCUIT_BASS3, sf_msg, "value") or "").strip().lower()
        if sf_mode != "veto":
            return False

        age = self.get_message_age(CIRCUIT_BASS3, sf_msg)
        if age is not None and age <= HEATING_VETO_SFMODE_FRESHNESS_SECONDS:
            return True

        if not self.is_ebus_operational:
            return False

        before_ts = self.get_message_timestamp(CIRCUIT_BASS3, sf_msg)
        try:
            await self.async_request_get(CIRCUIT_BASS3, sf_msg)
        except HomeAssistantError:
            return False

        deadline = time.monotonic() + SET_CONFIRMATION_DELAY_SECONDS
        while True:
            after_ts = self.get_message_timestamp(CIRCUIT_BASS3, sf_msg)
            if after_ts is not None and (before_ts is None or after_ts > before_ts):
                fresh_sf = (
                    (self.get_str(CIRCUIT_BASS3, sf_msg, "value") or "").strip().lower()
                )
                return fresh_sf == "veto"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(0.1, remaining))

    async def async_refresh_heating_veto_duration(
        self, duration: float, *, zone: int = 1
    ) -> None:
        """Update persisted heating quick veto deadline when duration changes mid-veto."""
        self._validate_configured_zone(zone)
        z_prefix = f"Z{zone}"
        sf_mode = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
        ).lower()
        if self._get_hv_end_time(zone) is None and sf_mode != "veto":
            return
        if self._get_hv_pre_opmode(zone) is None:
            current_opmode = (
                self.get_str(CIRCUIT_BASS3, f"{z_prefix}OpMode", "value") or "auto"
            ).lower()
            self._set_hv_pre_opmode(
                zone, current_opmode if current_opmode != "off" else "auto"
            )
        dur_val = max(0.5, min(12.0, round(float(duration), 1)))
        self._set_hv_started_mono(zone, time.monotonic())
        self._set_hv_last_duration(zone, dur_val)
        self._set_hv_end_time(zone, self._utc_deadline(timedelta(hours=dur_val)))
        if zone == 1:
            self._arm_heating_veto_timer(dur_val * 3600.0)
        else:
            self._arm_heating_veto_timer(dur_val * 3600.0, zone=zone)
        await self._async_save_heating_veto_state(zone=zone)
        self._notify_zone_veto_remaining(zone)

    async def async_set_quick_veto(
        self,
        temperature: float | None = None,
        duration: float | None = None,
    ) -> None:
        """Activate Quick Veto on Zone 1 with target temperature and duration."""
        await self._async_execute_zone_quick_veto(
            1, temperature=temperature, duration=duration
        )

    def _is_holiday_active_for_zone(self, zone: int) -> bool:
        """Return True if Holiday / Away mode is active on the zone or date window."""
        z_status = (
            self.get_str(CIRCUIT_BASS3, f"Z{zone}Status", "value") or ""
        ).lower()
        if z_status == "holidayaway":
            return True
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        if not profile.has_holiday_time_registers:
            _, is_active, _ = self._compute_holiday_remaining()
            return is_active
        return False

    async def _async_execute_zone_quick_veto(
        self,
        zone: int,
        temperature: float | None = None,
        duration: float | None = None,
    ) -> None:
        """Activate Quick Veto on heating zone (1..3) with full pre-veto memory, timer, and persistence."""
        if not self.is_ebus_operational:
            raise HomeAssistantError(
                "Cannot execute quick veto: eBUS communication is not operational."
            )

        z_prefix = f"Z{zone}"
        if self._is_holiday_active_for_zone(zone):
            raise HomeAssistantError(
                "Cannot activate quick veto while Holiday / Away mode is active."
            )

        hv_unsub = self._get_hv_unsub(zone)
        if hv_unsub is not None:
            hv_unsub()
            self._set_hv_unsub(zone, None)
        restore_unsub = self._get_hv_restore_unsub(zone)
        if restore_unsub is not None:
            restore_unsub()
            self._set_hv_restore_unsub(zone, None)
        prev_pending_restore = self._get_hv_pending_restore(zone)
        prev_pre_opmode = self._get_hv_pre_opmode(zone)
        prev_last_duration = self._get_hv_last_duration(zone)
        prev_started_mono = self._get_hv_started_mono(zone)
        prev_hv_end = self._get_hv_end_time(zone)
        prev_ha_early_cancel = self._get_hv_ha_early_cancel(zone)
        prev_ha_target_temp = self._get_hv_ha_target_temp(zone)
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)

        if prev_pending_restore:
            self._set_hv_pending_restore(zone, False)
            self._set_hv_pre_opmode(zone, None)

        current_opmode = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}OpMode", "value") or "auto"
        ).lower()
        woke_from_off = False
        self._set_hv_activating(zone, True)
        try:
            if current_opmode == "off":
                await async_write_parameter_or_raise(
                    self, CIRCUIT_BASS3, f"{z_prefix}OpMode", "auto"
                )
                woke_from_off = True
                self._set_hv_pre_opmode(zone, "off")
                await asyncio.sleep(0.3)
            elif self._get_hv_pre_opmode(zone) is None:
                self._set_hv_pre_opmode(zone, current_opmode)

            # Determine target temperature
            if temperature is not None:
                target_temp = round(float(temperature), 1)
            else:
                current_target = self.get_float(
                    CIRCUIT_BASS3, f"{z_prefix}ActualRoomTempDesired", "value"
                )
                manual_temp = self.get_float(
                    CIRCUIT_BASS3, profile.heating_manual_temp_message(zone), "value"
                )
                if (
                    current_target is not None
                    and current_target > 5.5
                    and self._get_hv_pre_opmode(zone) != "off"
                ):
                    target_temp = round(current_target + self.quick_veto_boost_delta, 1)
                elif manual_temp is not None and manual_temp > 5.0:
                    target_temp = round(manual_temp, 1)
                else:
                    target_temp = DEFAULT_COMFORT_TEMP

            target_temp = max(10.0, min(30.0, target_temp))

            # Determine duration (respecting profile hardware constraints)
            if duration is not None:
                dur_val = profile.clamp_quick_veto_duration(duration)
            else:
                configured_dur = (
                    self.get_float(
                        CIRCUIT_BASS3, f"{z_prefix}QuickVetoDuration", "value"
                    )
                    if profile.has_quick_veto_duration_register
                    else None
                )
                dur_val = (
                    profile.clamp_quick_veto_duration(configured_dur)
                    if configured_dur and configured_dur > 0
                    else profile.default_quick_veto_duration_hours
                )

            _LOGGER.info(
                "Activating Quick Veto (zone %s): target_temp=%.1f°C, duration=%.1fh",
                zone,
                target_temp,
                dur_val,
            )
            self._set_hv_last_duration(zone, dur_val)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, f"{z_prefix}QuickVetoTemp", target_temp
            )
            if profile.has_quick_veto_duration_register:
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self, CIRCUIT_BASS3, f"{z_prefix}QuickVetoDuration", dur_val
                )
            await asyncio.sleep(0.3)
            self._set_hv_started_mono(zone, time.monotonic())
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, f"{z_prefix}SFMode", "veto"
            )

            use_early_cancel = profile.supports_early_software_veto_cancel(dur_val)
            self._set_hv_ha_early_cancel(zone, use_early_cancel)
            self._set_hv_ha_target_temp(zone, target_temp if use_early_cancel else None)
            self._set_hv_ha_early_cancel_attempts(zone, 0)
            self._set_hv_ha_seen_live_veto(zone, False)
            self._set_hv_end_time(zone, self._utc_deadline(timedelta(hours=dur_val)))
            if zone == 1:
                self._arm_heating_veto_timer(dur_val * 3600.0)
            else:
                self._arm_heating_veto_timer(dur_val * 3600.0, zone=zone)
            await self._async_save_heating_veto_state(zone=zone)
            self._notify_zone_veto_remaining(zone)
        except Exception:
            if woke_from_off:
                try:
                    await self._async_finish_heating_veto_off_restore(
                        "aborted quick veto activation", zone=zone
                    )
                except (HomeAssistantError, RuntimeError, OSError) as rollback_err:
                    _LOGGER.debug(
                        "Rollback after aborted heating quick veto (zone %s) deferred: %s",
                        zone,
                        rollback_err,
                    )
            else:
                self._set_hv_pending_restore(zone, prev_pending_restore)
                self._set_hv_pre_opmode(zone, prev_pre_opmode)
                self._set_hv_last_duration(zone, prev_last_duration)
                self._set_hv_started_mono(zone, prev_started_mono)
                self._set_hv_ha_early_cancel(zone, prev_ha_early_cancel)
                self._set_hv_ha_target_temp(zone, prev_ha_target_temp)
                if prev_hv_end is not None:
                    remaining = self._seconds_until(prev_hv_end)
                    if zone == 1:
                        self._arm_heating_veto_timer(max(0.0, remaining))
                    else:
                        self._arm_heating_veto_timer(max(0.0, remaining), zone=zone)
            raise
        finally:
            self._set_hv_activating(zone, False)

    async def async_cancel_quick_veto(self, *, restore_opmode: bool = True) -> None:
        """Cancel Quick Veto on Zone 1 and optionally restore prior 'off' operating mode."""
        await self._async_execute_cancel_zone_quick_veto(
            1, restore_opmode=restore_opmode
        )

    async def _async_execute_cancel_zone_quick_veto(
        self, zone: int, *, restore_opmode: bool = True
    ) -> None:
        """Cancel Quick Veto on zone (1..3) and optionally restore prior 'off' operating mode."""
        if not self.is_ebus_operational:
            raise HomeAssistantError(
                "Cannot cancel quick veto: eBUS communication is not operational."
            )

        z_prefix = f"Z{zone}"
        store_label = (
            "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        )
        hv_unsub = self._get_hv_unsub(zone)
        if hv_unsub is not None:
            hv_unsub()
            self._set_hv_unsub(zone, None)
        restore_unsub = self._get_hv_restore_unsub(zone)
        if restore_unsub is not None:
            restore_unsub()
            self._set_hv_restore_unsub(zone, None)

        was_pending_restore = self._get_hv_pending_restore(zone)
        restored_off = (
            restore_opmode
            and not was_pending_restore
            and self._get_hv_pre_opmode(zone) == "off"
        )

        _LOGGER.info(
            "Cancelling Quick Veto (zone %s) and restoring auto operation", zone
        )
        sf_cancelled = False
        try:
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, f"{z_prefix}SFMode", "auto"
            )
            sf_cancelled = True
            if restored_off:
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self, CIRCUIT_BASS3, f"{z_prefix}OpMode", "off"
                )
        except Exception as err:
            if sf_cancelled and restored_off:
                self._set_hv_end_time(zone, None)
                self._set_hv_pre_opmode(zone, "off")
                self._set_hv_pending_restore(zone, True)
                self._set_hv_last_duration(zone, None)
                self._set_hv_started_mono(zone, 0.0)
                self._optimistically_clear_zone_status(zone, "veto", force_off=False)
                await self._async_save_store(
                    self._get_hv_store(zone),
                    {
                        "pre_opmode": "off",
                        "end_timestamp": 0.0,
                        "end_time": _DEFERRED_RESTORE_END_ISO,
                    },
                    store_label,
                )
                self._notify_zone_veto_remaining(zone)
                _LOGGER.warning(
                    "Failed to write %sOpMode='off' restoration during quick veto cancel; will retry on next telemetry: %s",
                    z_prefix,
                    err,
                )
            else:
                hv_end = self._get_hv_end_time(zone)
                if hv_end is not None:
                    remaining = self._seconds_until(hv_end)
                    if zone == 1:
                        self._arm_heating_veto_timer(max(0.0, remaining))
                    else:
                        self._arm_heating_veto_timer(max(0.0, remaining), zone=zone)
            raise

        if was_pending_restore:
            self._set_hv_pending_restore(zone, False)
        self._set_hv_pre_opmode(zone, None)
        self._set_hv_end_time(zone, None)
        self._set_hv_last_duration(zone, None)
        self._set_hv_started_mono(zone, 0.0)
        self._set_hv_ha_early_cancel(zone, False)
        self._set_hv_ha_target_temp(zone, None)
        self._set_hv_ha_early_cancel_attempts(zone, 0)
        self._set_hv_ha_seen_live_veto(zone, False)

        self._optimistically_clear_zone_status(zone, "veto", force_off=restored_off)

        await self._async_clear_store(self._get_hv_store(zone), store_label)
        self._notify_zone_veto_remaining(zone)

    def is_heating_quick_veto_active(self, zone: int = 1) -> bool:
        """Return True if a heating quick veto is active on bus state or coordinator."""
        z_prefix = f"Z{zone}"
        sf_mode = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or ""
        ).lower()
        z_status = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or ""
        ).lower()
        return (
            sf_mode == "veto"
            or z_status == "veto"
            or self.is_heating_veto_tracked(zone)
        )

    def is_cooling_active(self, zone: int = 1) -> bool:
        """Return True if cooling mode for the specified zone (1..3) is currently active."""
        if self.is_cooling_quick_veto_active(zone):
            return True
        if self.is_heating_quick_veto_active(zone):
            return False
        z_prefix = f"Z{zone}"
        profile = self.controller_profile
        outside_temp = self.get_float(CIRCUIT_BASS3, "DisplayedOutsideTemp", "value")
        if outside_temp is None:
            outside_temp = self.get_float(CIRCUIT_BROADCAST, "Outsidetemp", "temp")
        return profile.is_cooling_active(
            hc_cooling_enabled=(
                self.get_str(CIRCUIT_BASS3, f"Hc{zone}CoolingEnabled", "value") or ""
            )
            .strip()
            .lower(),
            cool_mode=(
                self.get_str(CIRCUIT_BASS3, f"{z_prefix}OpModeCooling", "value") or ""
            )
            .strip()
            .lower(),
            heat_mode=(self.get_str(CIRCUIT_BASS3, f"{z_prefix}OpMode", "value") or "")
            .strip()
            .lower(),
            cooling_release=(
                self.get_str(CIRCUIT_BASS3, "CoolingReleaseStatus", "value") or ""
            )
            .strip()
            .lower(),
            manual_cooling_days=(
                self.get_int(CIRCUIT_BASS3, "ManualCooling", "value")
                if profile.has_manual_cooling_days
                else None
            ),
            system_operating_state=(
                self.get_str(CIRCUIT_BASS3, "SystemOperatingState", "value") or ""
            )
            .strip()
            .lower(),
            broadcast_cooling_status=(
                self.get_str(CIRCUIT_BROADCAST, "CoolingStatus", "status") or ""
            )
            .strip()
            .lower(),
            latched_cooling_season=self._vrc700_cooling_season_latched,
            outside_temp=outside_temp,
            outside_temp_avg=self.get_float(CIRCUIT_BASS3, "OutsideTempAvg", "value"),
            cooling_outside_temp_threshold=self.get_float(
                CIRCUIT_BASS3, "CoolingOutsideTempThreshold", "value"
            ),
            hc_summer_temp_limit=self.get_float(
                CIRCUIT_BASS3, f"Hc{zone}SummerTempLimit", "value"
            ),
        )

    def get_zone_quick_veto_remaining_minutes(self, zone: int = 1) -> int | None:
        """Return remaining Quick Veto minutes (heating or cooling) for the specified zone."""
        if zone == 1:
            return self.get_quick_veto_remaining_minutes()
        remaining, _ = self._get_quick_veto_status(zone=zone)
        return remaining

    def _validate_configured_zone(self, zone: int) -> None:
        """Raise HomeAssistantError if `zone` is not an active configured heating circuit."""
        if (
            not isinstance(zone, int)
            or isinstance(zone, bool)
            or not self.has_zone(zone)
        ):
            raise HomeAssistantError(
                f"Zone {zone} is not configured (configured heating circuits: 1..{self.heating_circuits})."
            )

    async def async_set_zone_quick_veto(
        self,
        zone: int = 1,
        temperature: float | None = None,
        duration: float | None = None,
    ) -> None:
        """Activate Quick Veto on the specified heating zone (1..3)."""
        self._validate_configured_zone(zone)
        if zone == 1:
            await self.async_set_quick_veto(temperature=temperature, duration=duration)
            return
        await self._async_execute_zone_quick_veto(
            zone, temperature=temperature, duration=duration
        )

    async def async_cancel_zone_quick_veto(
        self, zone: int = 1, *, restore_opmode: bool = True
    ) -> None:
        """Cancel Quick Veto on the specified heating zone (1..3)."""
        self._validate_configured_zone(zone)
        if zone == 1:
            await self.async_cancel_quick_veto(restore_opmode=restore_opmode)
            return
        await self._async_execute_cancel_zone_quick_veto(
            zone, restore_opmode=restore_opmode
        )

    async def async_set_cooling_quick_veto(
        self,
        temperature: float | None = None,
        duration: float | None = None,
        *,
        zone: int = 1,
    ) -> None:
        """Activate Cooling Quick Veto on the specified zone with target temperature and duration."""
        self._validate_configured_zone(zone)
        if not self.is_ebus_operational:
            raise HomeAssistantError(
                "Cannot execute cooling quick veto: eBUS communication is not operational."
            )

        z_prefix = f"Z{zone}"
        if self._is_holiday_active_for_zone(zone):
            raise HomeAssistantError(
                "Cannot activate cooling quick veto while Holiday / Away mode is active."
            )

        # Cancel any running timers without resetting pre-veto memory
        cv_unsub = self._get_cv_unsub(zone)
        if cv_unsub is not None:
            cv_unsub()
            self._set_cv_unsub(zone, None)

        cv_get_unsub = self._get_cv_get_unsub(zone)
        if cv_get_unsub is not None:
            cv_get_unsub()
            self._set_cv_get_unsub(zone, None)

        cv_restore_unsub = self._get_cv_restore_unsub(zone)
        if cv_restore_unsub is not None:
            cv_restore_unsub()
            self._set_cv_restore_unsub(zone, None)

        prev_pending_restore = self._get_cv_pending_restore(zone)
        prev_pre_opmode = self._get_cv_pre_opmode(zone)
        prev_pre_temp = self._get_cv_pre_temp(zone)
        prev_end_time = self._get_cv_end_time(zone)

        if prev_pending_restore:
            self._set_cv_pending_restore(zone, False)
            self._set_cv_pre_opmode(zone, None)
            self._set_cv_pre_temp(zone, None)

        current_opmode = (
            self.get_str(CIRCUIT_BASS3, f"{z_prefix}OpModeCooling", "value") or "auto"
        ).lower()

        # Capture pre-veto operating mode if starting fresh
        if self._get_cv_pre_opmode(zone) is None:
            self._set_cv_pre_opmode(zone, current_opmode)

        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        cooling_setpoint_msg = profile.cooling_manual_temp_message(zone)
        manual_temp = self.get_float(CIRCUIT_BASS3, cooling_setpoint_msg, "value")
        desired_temp = self.get_float(
            CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired", "value"
        )

        # Determine current baseline target (only for computing default boost drop)
        if desired_temp is not None and desired_temp < SENTINEL_COOLING_THRESHOLD:
            current_target = desired_temp
        elif manual_temp is not None and 10.0 <= manual_temp <= 30.0:
            current_target = manual_temp
        else:
            current_target = DEFAULT_COOLING_TEMP

        # Preserve original Z<n>CoolingManualTemp separately so active schedule slots
        # never overwrite the user's configured manual cooling setpoint on restore.
        if self._get_cv_pre_temp(zone) is None:
            if manual_temp is not None and 10.0 <= manual_temp <= 30.0:
                self._set_cv_pre_temp(zone, manual_temp)
            elif (
                current_opmode == "day"
                and desired_temp is not None
                and 10.0 <= desired_temp <= 30.0
            ):
                self._set_cv_pre_temp(zone, desired_temp)

        # Determine target temperature
        if temperature is not None:
            target_temp = round(float(temperature), 1)
        else:
            if current_opmode == "auto" and (
                desired_temp is None or desired_temp >= SENTINEL_COOLING_THRESHOLD
            ):
                # Outside scheduled cooling slot: take manual setpoint
                target_temp = (
                    manual_temp
                    if (manual_temp is not None and 10.0 <= manual_temp <= 30.0)
                    else DEFAULT_COOLING_TEMP
                )
            else:
                # In manual or actively cooling in slot: apply cooling boost delta (lower temp)
                target_temp = round(
                    current_target - self.cooling_quick_veto_boost_delta, 1
                )

        target_temp = max(15.0, min(30.0, target_temp))

        # Determine duration
        if duration is not None:
            dur_val = profile.clamp_quick_veto_duration(duration)
        else:
            configured_dur = (
                self.get_float(CIRCUIT_BASS3, f"{z_prefix}QuickVetoDuration", "value")
                if profile.has_quick_veto_duration_register
                else None
            )
            dur_val = (
                profile.clamp_quick_veto_duration(configured_dur)
                if configured_dur and configured_dur > 0
                else profile.default_quick_veto_duration_hours
            )

        _LOGGER.info(
            "Activating Cooling Quick Veto (zone %s): target_temp=%.1f°C, duration=%.1fh (pre_opmode=%s, pre_temp=%s)",
            zone,
            target_temp,
            dur_val,
            self._get_cv_pre_opmode(zone),
            self._get_cv_pre_temp(zone),
        )

        # If from auto (or not day), switch Z<n>OpModeCooling to "day" so heat pump produces cooling continuously
        switched_to_day = False
        wrote_manual_temp = False
        try:
            if current_opmode != "day":
                await async_write_parameter_or_raise(
                    self, CIRCUIT_BASS3, f"{z_prefix}OpModeCooling", "day"
                )
                switched_to_day = True
                await asyncio.sleep(0.3)

            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, cooling_setpoint_msg, target_temp
            )
            wrote_manual_temp = True
            if profile.has_cooling_manual_temp_register:
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self, CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired", target_temp
                )
        except Exception:
            if (switched_to_day or wrote_manual_temp) and prev_end_time is None:
                try:
                    if zone == 1:
                        await self.async_cancel_cooling_quick_veto(restore=True)
                    else:
                        await self.async_cancel_cooling_quick_veto(
                            restore=True, zone=zone
                        )
                except (HomeAssistantError, RuntimeError, OSError) as rollback_err:
                    _LOGGER.debug(
                        "Rollback after aborted cooling quick veto (zone %s) deferred: %s",
                        zone,
                        rollback_err,
                    )
            else:
                self._set_cv_pending_restore(zone, prev_pending_restore)
                self._set_cv_pre_opmode(zone, prev_pre_opmode)
                self._set_cv_pre_temp(zone, prev_pre_temp)
                if prev_end_time is not None:
                    remaining = self._seconds_until(prev_end_time)
                    if zone == 1:
                        self._arm_cooling_veto_timer(max(0.0, remaining))
                    else:
                        self._arm_cooling_veto_timer(max(0.0, remaining), zone=zone)
            raise

        self._set_cv_active_temp(zone, target_temp)
        self._set_cv_end_time(zone, self._utc_deadline(timedelta(hours=dur_val)))

        seconds = dur_val * 3600.0
        if zone == 1:
            self._arm_cooling_veto_timer(seconds)
            await self._async_save_cooling_veto_state()
        else:
            self._arm_cooling_veto_timer(seconds, zone=zone)
            await self._async_save_cooling_veto_state(zone=zone)
        self._async_notify_message_listeners(
            CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired"
        )
        self._async_notify_message_listeners(CIRCUIT_BASS3, f"{z_prefix}OpModeCooling")
        self._async_notify_message_listeners(CIRCUIT_BASS3, cooling_setpoint_msg)
        self._notify_zone_veto_remaining(zone)

    def _arm_cooling_veto_timer(self, delay_seconds: float, *, zone: int = 1) -> None:
        """Arm backup timer to cancel cooling quick veto on expiration."""
        cv_unsub = self._get_cv_unsub(zone)
        if cv_unsub is not None:
            cv_unsub()
            self._set_cv_unsub(zone, None)

        @callback
        def _async_on_cooling_veto_timeout(_now: datetime) -> None:
            self._set_cv_unsub(zone, None)

            async def _timeout_task() -> None:
                try:
                    if zone == 1:
                        await self.async_cancel_cooling_quick_veto(restore=True)
                    else:
                        await self.async_cancel_cooling_quick_veto(
                            restore=True, zone=zone
                        )
                except HomeAssistantError as err:
                    _LOGGER.debug(
                        "Cooling veto timeout restore (zone %s) will retry on next telemetry: %s",
                        zone,
                        err,
                    )

            self.hass.async_create_task(_timeout_task())

        self._set_cv_unsub(
            zone,
            async_call_later(
                self.hass,
                max(0.0, float(delay_seconds)),
                _async_on_cooling_veto_timeout,
            ),
        )

    async def async_refresh_cooling_veto_duration(
        self, duration: float, *, zone: int = 1
    ) -> None:
        """Update cooling veto timer and persisted deadline without rewriting temperature."""
        self._validate_configured_zone(zone)
        if not self.is_cooling_quick_veto_active(zone):
            return
        dur_val = max(0.5, min(12.0, round(float(duration), 1)))
        self._set_cv_end_time(zone, self._utc_deadline(timedelta(hours=dur_val)))
        if zone == 1:
            self._arm_cooling_veto_timer(dur_val * 3600.0)
            await self._async_save_cooling_veto_state()
        else:
            self._arm_cooling_veto_timer(dur_val * 3600.0, zone=zone)
            await self._async_save_cooling_veto_state(zone=zone)
        self._notify_zone_veto_remaining(zone)

    async def async_update_cooling_quick_veto_temperature(
        self, temperature: float, *, zone: int = 1
    ) -> None:
        """Update target temperature of active cooling quick veto without altering remaining duration."""
        self._validate_configured_zone(zone)
        if not self.is_cooling_quick_veto_active(zone):
            if zone == 1:
                await self.async_set_cooling_quick_veto(temperature=temperature)
            else:
                await self.async_set_cooling_quick_veto(
                    temperature=temperature, zone=zone
                )
            return

        z_prefix = f"Z{zone}"
        profile = getattr(self, "_controller_profile", VRC720_PROFILE)
        cooling_setpoint_msg = profile.cooling_manual_temp_message(zone)
        target_temp = max(15.0, min(30.0, round(float(temperature), 1)))

        await async_write_parameter_or_raise(
            self, CIRCUIT_BASS3, cooling_setpoint_msg, target_temp
        )
        if profile.has_cooling_manual_temp_register:
            await asyncio.sleep(0.3)
            await async_write_parameter_or_raise(
                self, CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired", target_temp
            )
        self._set_cv_active_temp(zone, target_temp)
        await self._async_save_cooling_veto_state(zone=zone)
        self._async_notify_message_listeners(
            CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired"
        )
        self._async_notify_message_listeners(CIRCUIT_BASS3, f"{z_prefix}OpModeCooling")
        self._async_notify_message_listeners(CIRCUIT_BASS3, cooling_setpoint_msg)
        self._notify_zone_veto_remaining(zone)

    async def async_cancel_cooling_quick_veto(
        self,
        restore: bool = True,
        restore_temp: bool | None = None,
        *,
        zone: int = 1,
    ) -> None:
        """Cancel Cooling Quick Veto and optionally restore prior operating mode and setpoint."""
        self._validate_configured_zone(zone)
        z_prefix = f"Z{zone}"
        store = self._get_cv_store(zone)
        store_label = (
            "cooling quick veto" if zone == 1 else f"cooling quick veto zone {zone}"
        )

        cv_unsub = self._get_cv_unsub(zone)
        if cv_unsub is not None:
            cv_unsub()
            self._set_cv_unsub(zone, None)

        cv_get_unsub = self._get_cv_get_unsub(zone)
        if cv_get_unsub is not None:
            cv_get_unsub()
            self._set_cv_get_unsub(zone, None)

        cv_restore_unsub = self._get_cv_restore_unsub(zone)
        if cv_restore_unsub is not None:
            cv_restore_unsub()
            self._set_cv_restore_unsub(zone, None)

        end_time = self._get_cv_end_time(zone)
        active_temp = self._get_cv_active_temp(zone)
        pre_opmode = self._get_cv_pre_opmode(zone)
        pre_temp = self._get_cv_pre_temp(zone)

        should_restore_temp = restore if restore_temp is None else restore_temp

        if restore or should_restore_temp:
            if not self.is_ebus_operational:
                if restore:
                    self._set_cv_end_time(zone, None)
                    self._set_cv_active_temp(zone, None)
                    self._set_cv_pre_opmode(zone, pre_opmode)
                    self._set_cv_pre_temp(zone, pre_temp)
                    self._set_cv_pending_restore(zone, True)
                    await self._async_save_store(
                        store,
                        {
                            "end_timestamp": 0.0,
                            "end_time": _DEFERRED_RESTORE_END_ISO,
                            "pre_opmode": pre_opmode,
                            "pre_temp": pre_temp,
                        },
                        store_label,
                    )
                    _LOGGER.info(
                        "Cooling quick veto cancelled while offline (zone %s); deferring bus restoration until eBUS is operational",
                        zone,
                    )
                    self._notify_zone_veto_remaining(zone)
                    return

                # Preset change path (restore=False): preserve veto state in memory, re-arm timer with max(0.0, remaining), raise error
                self._set_cv_end_time(zone, end_time)
                self._set_cv_active_temp(zone, active_temp)
                self._set_cv_pre_opmode(zone, pre_opmode)
                self._set_cv_pre_temp(zone, pre_temp)
                if end_time is not None:
                    remaining = self._seconds_until(end_time)
                    if zone == 1:
                        self._arm_cooling_veto_timer(max(0.0, remaining))
                    else:
                        self._arm_cooling_veto_timer(max(0.0, remaining), zone=zone)
                raise HomeAssistantError(
                    "Cannot cancel cooling quick veto: eBUS communication is not operational."
                )

            _LOGGER.info(
                "Cancelling Cooling Quick Veto (zone %s): restore=%s, restore_temp=%s (pre_opmode=%s, pre_temp=%s)",
                zone,
                restore,
                should_restore_temp,
                pre_opmode,
                pre_temp,
            )
            try:
                if restore and pre_opmode is not None and pre_opmode != "day":
                    await async_write_parameter_or_raise(
                        self, CIRCUIT_BASS3, f"{z_prefix}OpModeCooling", pre_opmode
                    )
                    await asyncio.sleep(0.3)

                if (
                    should_restore_temp
                    and pre_temp is not None
                    and pre_temp < SENTINEL_COOLING_THRESHOLD
                ):
                    profile = getattr(self, "_controller_profile", VRC720_PROFILE)
                    await async_write_parameter_or_raise(
                        self,
                        CIRCUIT_BASS3,
                        profile.cooling_manual_temp_message(zone),
                        pre_temp,
                    )
                    if (
                        restore
                        and pre_opmode == "day"
                        and profile.has_cooling_manual_temp_register
                    ):
                        await asyncio.sleep(0.3)
                        await async_write_parameter_or_raise(
                            self,
                            CIRCUIT_BASS3,
                            f"{z_prefix}CoolingTempDesired",
                            pre_temp,
                        )
            except Exception as err:
                if restore:
                    self._set_cv_end_time(zone, None)
                    self._set_cv_active_temp(zone, None)
                    self._set_cv_pre_opmode(zone, pre_opmode)
                    self._set_cv_pre_temp(zone, pre_temp)
                    self._set_cv_pending_restore(zone, True)
                    await self._async_save_store(
                        store,
                        {
                            "end_timestamp": 0.0,
                            "end_time": _DEFERRED_RESTORE_END_ISO,
                            "pre_opmode": pre_opmode,
                            "pre_temp": pre_temp,
                        },
                        store_label,
                    )
                    _LOGGER.warning(
                        "Failed to write cooling quick veto restoration to bus (zone %s); will retry on next telemetry: %s",
                        zone,
                        err,
                    )
                    self._notify_zone_veto_remaining(zone)
                else:
                    self._set_cv_end_time(zone, end_time)
                    self._set_cv_active_temp(zone, active_temp)
                    self._set_cv_pre_opmode(zone, pre_opmode)
                    self._set_cv_pre_temp(zone, pre_temp)
                    if end_time is not None:
                        remaining = self._seconds_until(end_time)
                        if zone == 1:
                            self._arm_cooling_veto_timer(max(0.0, remaining))
                        else:
                            self._arm_cooling_veto_timer(max(0.0, remaining), zone=zone)
                    _LOGGER.warning(
                        "Failed to restore cooling quick veto setpoint during cancellation (zone %s): %s",
                        zone,
                        err,
                    )
                raise

            # Returning to auto/night: invalidate stale veto setpoint and schedule
            # confirmation read of Z<n>CoolingTempDesired so HA picks up the controller's
            # real schedule/setback setpoint (or 99 °C sentinel).
            if restore and pre_opmode != "day":
                if zone == 1:
                    self.schedule_cooling_desired_refresh(notify=False)
                else:
                    self.schedule_cooling_desired_refresh(notify=False, zone=zone)

        self._set_cv_end_time(zone, None)
        self._set_cv_active_temp(zone, None)
        self._set_cv_pending_restore(zone, False)
        self._set_cv_pre_opmode(zone, None)
        self._set_cv_pre_temp(zone, None)
        if zone == 1:
            await self._async_clear_cooling_veto_store()
        else:
            await self._async_clear_cooling_veto_store(zone=zone)

        self._async_notify_message_listeners(
            CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired"
        )
        self._async_notify_message_listeners(CIRCUIT_BASS3, f"{z_prefix}OpModeCooling")
        self._async_notify_message_listeners(
            CIRCUIT_BASS3, f"{z_prefix}CoolingManualTemp"
        )
        self._notify_zone_veto_remaining(zone)

    def schedule_cooling_desired_refresh(
        self,
        *,
        invalidate_cached: bool = True,
        notify: bool = True,
        zone: int = 1,
    ) -> None:
        """Invalidate cached boost Z<n>CoolingTempDesired and schedule a delayed /get read."""
        desired_msg = f"Z{zone}CoolingTempDesired"
        desired_msg_lower = desired_msg.lower()
        if invalidate_cached:
            for key in list(self._state):
                if (
                    key[0].lower() in self._controller_state_targets
                    and key[1].lower() == desired_msg_lower
                ):
                    self._state.pop(key, None)

        cv_get_unsub = self._get_cv_get_unsub(zone)
        if cv_get_unsub is not None:
            cv_get_unsub()
            self._set_cv_get_unsub(zone, None)

        @callback
        def _async_refresh_cooling_desired(_now: datetime) -> None:
            self._set_cv_get_unsub(zone, None)
            self._schedule_task(self.async_request_get(CIRCUIT_BASS3, desired_msg))

        self._set_cv_get_unsub(
            zone,
            async_call_later(
                self.hass,
                SET_CONFIRMATION_DELAY_SECONDS,
                _async_refresh_cooling_desired,
            ),
        )
        if notify:
            self._async_notify_message_listeners(CIRCUIT_BASS3, desired_msg)

    @staticmethod
    def _parse_persisted_end_timestamp(data: dict[str, Any]) -> float | None:
        """Extract validated finite Unix timestamp from persisted 'end_timestamp' or ISO 'end_time'."""
        end_ts_raw = data.get("end_timestamp")
        if end_ts_raw is not None:
            ts = _finite_float(end_ts_raw, min_val=0.0, max_val=4_102_444_800.0)
            if ts is not None:
                return ts
        end_iso = data.get("end_time")
        if isinstance(end_iso, str):
            with contextlib.suppress(ValueError, OverflowError, OSError):
                ts = datetime.fromisoformat(end_iso).timestamp()
                return _finite_float(ts, min_val=0.0, max_val=4_102_444_800.0)
        return None

    async def _async_save_store(
        self, store: Store[dict[str, Any]], data: dict[str, Any], label: str
    ) -> None:
        """Persist state dictionary to Home Assistant storage with warning on error."""
        try:
            await store.async_save(data)
        except (OSError, ValueError, TypeError, HomeAssistantError) as err:
            _LOGGER.warning("Failed to persist %s state: %s", label, err)

    async def _async_clear_store(
        self, store: Store[dict[str, Any]], label: str
    ) -> None:
        """Remove persisted state dictionary from Home Assistant storage."""
        try:
            await store.async_remove()
        except (OSError, ValueError, TypeError, HomeAssistantError) as err:
            _LOGGER.warning("Failed to remove persisted %s state: %s", label, err)

    async def _async_load_store(
        self, store: Store[dict[str, Any]], label: str
    ) -> dict[str, Any] | None:
        """Load persisted state dictionary from Home Assistant storage."""
        try:
            data = await store.async_load()
        except (OSError, ValueError, TypeError, HomeAssistantError) as err:
            _LOGGER.warning("Failed to load persisted %s state: %s", label, err)
            return None
        if not data or not isinstance(data, dict):
            return None
        return data

    @callback
    def _async_schedule_pending_restores(self) -> None:
        """Schedule deferred restores for overrides that expired while HA/eBUS was offline."""
        delay = (
            1.5
            if self._initial_hydration_started
            else INITIAL_HYDRATION_WAIT_SECONDS + 2.0
        )

        def _schedule_if_needed(
            pending: bool,
            unsub_attr: str,
            coro_factory: Callable[[], Coroutine[Any, Any, None]],
        ) -> None:
            if not pending or getattr(self, unsub_attr) is not None:
                return

            @callback
            def _on_delay(_now: datetime) -> None:
                setattr(self, unsub_attr, None)
                self.hass.async_create_task(coro_factory())

            setattr(
                self,
                unsub_attr,
                async_call_later(self.hass, delay, _on_delay),
            )

        _schedule_if_needed(
            self._pending_cooling_veto_restore,
            "_cooling_veto_restore_unsub",
            self._async_execute_pending_cooling_veto_restore,
        )
        _schedule_if_needed(
            self._pending_heating_veto_restore,
            "_heating_veto_restore_unsub",
            self._async_execute_pending_heating_veto_restore,
        )
        for z in range(2, self.heating_circuits + 1):
            if (
                self._get_cv_pending_restore(z)
                and self._get_cv_restore_unsub(z) is None
            ):

                @callback
                def _on_cv_delay(_now: datetime, tz: int = z) -> None:
                    self._set_cv_restore_unsub(tz, None)
                    self.hass.async_create_task(
                        self._async_execute_pending_cooling_veto_restore(zone=tz)
                    )

                self._set_cv_restore_unsub(
                    z, async_call_later(self.hass, delay, _on_cv_delay)
                )
            if (
                self._get_hv_pending_restore(z)
                and self._get_hv_restore_unsub(z) is None
            ):

                @callback
                def _on_hv_delay(_now: datetime, tz: int = z) -> None:
                    self._set_hv_restore_unsub(tz, None)
                    self.hass.async_create_task(
                        self._async_execute_pending_heating_veto_restore(zone=tz)
                    )

                self._set_hv_restore_unsub(
                    z, async_call_later(self.hass, delay, _on_hv_delay)
                )
        _schedule_if_needed(
            self._pending_dhw_boost_restore,
            "_dhw_boost_restore_unsub",
            self._async_execute_pending_dhw_boost_restore,
        )

    async def _async_save_cooling_veto_state(self, *, zone: int = 1) -> None:
        """Persist active cooling quick veto state across Home Assistant restarts."""
        cv_end = self._get_cv_end_time(zone)
        if cv_end is None:
            await self._async_clear_cooling_veto_store(zone=zone)
            return
        data = {
            "end_timestamp": cv_end.timestamp(),
            "end_time": cv_end.isoformat(),
            "active_temp": self._get_cv_active_temp(zone),
            "pre_opmode": self._get_cv_pre_opmode(zone),
            "pre_temp": self._get_cv_pre_temp(zone),
        }
        label = "cooling quick veto" if zone == 1 else f"cooling quick veto zone {zone}"
        await self._async_save_store(self._get_cv_store(zone), data, label)

    async def _async_clear_cooling_veto_store(self, *, zone: int = 1) -> None:
        """Remove persisted cooling quick veto state from Home Assistant storage."""
        label = "cooling quick veto" if zone == 1 else f"cooling quick veto zone {zone}"
        await self._async_clear_store(self._get_cv_store(zone), label)

    async def _async_restore_persisted_cooling_veto(self, *, zone: int = 1) -> None:
        """Restore or finalize a persisted cooling quick veto after Home Assistant restart."""
        label = "cooling quick veto" if zone == 1 else f"cooling quick veto zone {zone}"
        data = await self._async_load_store(self._get_cv_store(zone), label)
        if data is None:
            return

        end_ts = self._parse_persisted_end_timestamp(data)
        if end_ts is None:
            await self._async_clear_cooling_veto_store(zone=zone)
            return

        pre_opmode_raw = data.get("pre_opmode")
        pre_opmode = (
            pre_opmode_raw.strip().lower()
            if isinstance(pre_opmode_raw, str)
            and pre_opmode_raw.strip().lower() in ("auto", "day", "night", "off")
            else None
        )
        pre_temp = _finite_float(data.get("pre_temp"), min_val=10.0, max_val=35.0)
        active_temp = _finite_float(data.get("active_temp"), min_val=10.0, max_val=35.0)

        self._set_cv_pre_opmode(zone, pre_opmode)
        self._set_cv_pre_temp(zone, pre_temp)
        self._set_cv_active_temp(zone, active_temp)

        now_ts = dt_util.utcnow().timestamp()
        remaining = end_ts - now_ts
        if remaining > 0:
            max_veto_secs = 12.0 * 3600.0
            if remaining > max_veto_secs:
                remaining = max_veto_secs
                end_ts = now_ts + remaining
            self._set_cv_end_time(
                zone, dt_util.as_local(datetime.fromtimestamp(end_ts, tz=UTC))
            )
            if zone == 1:
                self._arm_cooling_veto_timer(remaining)
            else:
                self._arm_cooling_veto_timer(remaining, zone=zone)
            _LOGGER.info(
                "Restored active cooling quick veto (zone %s) after restart (%.0fs remaining, active_temp=%s, pre_opmode=%s, pre_temp=%s)",
                zone,
                remaining,
                self._get_cv_active_temp(zone),
                self._get_cv_pre_opmode(zone),
                self._get_cv_pre_temp(zone),
            )
            self._notify_zone_veto_remaining(zone)
        else:
            self._set_cv_end_time(zone, None)
            self._set_cv_active_temp(zone, None)
            if self.is_ebus_operational:
                if zone == 1:
                    await self.async_cancel_cooling_quick_veto(restore=True)
                else:
                    await self.async_cancel_cooling_quick_veto(restore=True, zone=zone)
            else:
                self._set_cv_pending_restore(zone, True)
                _LOGGER.info(
                    "Persisted cooling quick veto (zone %s) expired while offline; deferring bus restoration until eBUS is operational (pre_opmode=%s, pre_temp=%s)",
                    zone,
                    self._get_cv_pre_opmode(zone),
                    self._get_cv_pre_temp(zone),
                )
                self._notify_zone_veto_remaining(zone)

    async def _async_execute_pending_cooling_veto_restore(
        self, *, zone: int = 1
    ) -> None:
        """Execute deferred restoration for a persisted cooling veto that expired offline."""
        if not self._get_cv_pending_restore(zone):
            return
        if not self.is_ebus_operational:
            return
        _LOGGER.info(
            "Executing deferred restoration of expired cooling quick veto (zone %s, pre_opmode=%s, pre_temp=%s)",
            zone,
            self._get_cv_pre_opmode(zone),
            self._get_cv_pre_temp(zone),
        )
        try:
            if zone == 1:
                await self.async_cancel_cooling_quick_veto(restore=True)
            else:
                await self.async_cancel_cooling_quick_veto(restore=True, zone=zone)
        except HomeAssistantError as err:
            _LOGGER.debug(
                "Deferred cooling quick veto restore (zone %s) failed; will retry on next telemetry: %s",
                zone,
                err,
            )

    async def _async_save_heating_veto_state(self, *, zone: int = 1) -> None:
        """Persist active heating quick veto across Home Assistant restarts."""
        store = self._get_hv_store(zone)
        label = "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        hv_end = self._get_hv_end_time(zone)
        if hv_end is None:
            await self._async_clear_store(store, label)
            return
        data: dict[str, Any] = {
            "pre_opmode": self._get_hv_pre_opmode(zone) or "auto",
            "end_timestamp": hv_end.timestamp(),
            "end_time": hv_end.isoformat(),
        }
        if self._get_hv_ha_early_cancel(zone):
            data["ha_early_cancel"] = True
            ha_temp = self._get_hv_ha_target_temp(zone)
            if ha_temp is not None:
                data["ha_target_temp"] = ha_temp
        await self._async_save_store(store, data, label)

    async def _async_restore_persisted_heating_veto(self, *, zone: int = 1) -> None:
        """Restore or finalize a persisted heating quick veto after restart."""
        z_prefix = f"Z{zone}"
        store = self._get_hv_store(zone)
        label = "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        data = await self._async_load_store(store, label)
        if data is None:
            return
        pre_opmode_raw = data.get("pre_opmode")
        if not isinstance(
            pre_opmode_raw, str
        ) or pre_opmode_raw.strip().lower() not in ("auto", "day", "night", "off"):
            await self._async_clear_store(store, label)
            return
        pre_opmode = pre_opmode_raw.strip().lower()

        end_ts = self._parse_persisted_end_timestamp(data)
        if end_ts is None:
            await self._async_clear_store(store, label)
            return

        self._set_hv_pre_opmode(zone, pre_opmode)
        ha_early_cancel = bool(data.get("ha_early_cancel", False))
        raw_ha_temp = data.get("ha_target_temp")
        ha_target_temp = (
            float(raw_ha_temp)
            if isinstance(raw_ha_temp, (int, float))
            and not isinstance(raw_ha_temp, bool)
            else None
        )
        now_ts = dt_util.utcnow().timestamp()
        remaining = end_ts - now_ts
        if remaining > 0:
            max_veto_secs = 12.0 * 3600.0
            if remaining > max_veto_secs:
                remaining = max_veto_secs
                end_ts = now_ts + remaining
            self._set_hv_ha_early_cancel(zone, ha_early_cancel)
            self._set_hv_ha_target_temp(zone, ha_target_temp)
            self._set_hv_ha_seen_live_veto(zone, ha_early_cancel)
            self._set_hv_end_time(
                zone, dt_util.as_local(datetime.fromtimestamp(end_ts, tz=UTC))
            )
            if zone == 1:
                self._arm_heating_veto_timer(remaining)
            else:
                self._arm_heating_veto_timer(remaining, zone=zone)
            _LOGGER.info(
                "Restored active heating quick veto (zone %s) from '%s' after restart (%.0fs remaining)",
                zone,
                pre_opmode,
                remaining,
            )
            self._notify_zone_veto_remaining(zone)
        else:
            self._set_hv_end_time(zone, None)
            if ha_early_cancel:
                self._set_hv_ha_early_cancel(zone, True)
                self._set_hv_ha_target_temp(zone, ha_target_temp)
                self._set_hv_ha_early_cancel_attempts(zone, 0)
                self._set_hv_ha_seen_live_veto(zone, True)
                self._set_hv_pending_restore(zone, True)
                await self._async_handle_expired_ha_early_cancel(zone)
                return
            if pre_opmode != "off":
                self._set_hv_pre_opmode(zone, None)
                await self._async_clear_store(store, label)
                self._notify_zone_veto_remaining(zone)
                return
            sf_mode = (
                (self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or "")
                .strip()
                .lower()
            )
            z_status = (
                (self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or "")
                .strip()
                .lower()
            )
            if sf_mode == "veto":
                return
            if (
                self.is_ebus_operational
                and sf_mode
                and not sf_mode.startswith("err:")
                and z_status != "veto"
            ):
                await self._async_finish_heating_veto_off_restore(
                    "persisted veto expired during restart", zone=zone
                )
            else:
                self._set_hv_pending_restore(zone, True)
                _LOGGER.info(
                    "Persisted heating quick veto (zone %s) from 'off' expired; deferring bus restoration until eBUS is operational and controller state is confirmed",
                    zone,
                )

    async def _async_save_expired_ha_early_cancel_state(
        self,
        zone: int,
        *,
        pre_opmode: str | None,
        expected_temp: float | None,
    ) -> None:
        """Persist expired HA early-cancel intent so restarts preserve it."""
        store = self._get_hv_store(zone)
        store_label = (
            "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        )
        payload: dict[str, Any] = {
            "pre_opmode": pre_opmode or "auto",
            "end_timestamp": 0.0,
            "end_time": _DEFERRED_RESTORE_END_ISO,
            "ha_early_cancel": True,
        }
        if expected_temp is not None:
            payload["ha_target_temp"] = expected_temp
        await self._async_save_store(store, payload, store_label)

    async def _async_schedule_bounded_early_cancel_retry(
        self,
        zone: int,
        *,
        pre_opmode: str | None,
        expected_temp: float | None,
        reason: str,
    ) -> None:
        """Preserve HA early-cancel intent and schedule a bounded retry, or disarm after max attempts."""
        store = self._get_hv_store(zone)
        store_label = (
            "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
        )
        attempts = self._get_hv_ha_early_cancel_attempts(zone) + 1
        self._set_hv_ha_early_cancel_attempts(zone, attempts)

        restore_unsub = self._get_hv_restore_unsub(zone)
        if restore_unsub is not None:
            restore_unsub()
            self._set_hv_restore_unsub(zone, None)

        if attempts > _EARLY_CANCEL_MAX_RETRIES:
            _LOGGER.warning(
                "Giving up HA early software cancellation of quick veto (zone %s) after %d attempts (%s); "
                "leaving native hardware veto duration untouched",
                zone,
                _EARLY_CANCEL_MAX_RETRIES,
                reason,
            )
            self._set_hv_ha_early_cancel(zone, False)
            self._set_hv_ha_target_temp(zone, None)
            self._set_hv_ha_early_cancel_attempts(zone, 0)
            self._set_hv_ha_seen_live_veto(zone, False)
            self._set_hv_pending_restore(zone, False)
            if pre_opmode != "off":
                self._set_hv_pre_opmode(zone, None)
                self._set_hv_last_duration(zone, None)
                self._set_hv_started_mono(zone, 0.0)
                await self._async_clear_store(store, store_label)
            else:
                await self._async_save_store(
                    store,
                    {
                        "pre_opmode": "off",
                        "end_timestamp": 0.0,
                        "end_time": _DEFERRED_RESTORE_END_ISO,
                    },
                    store_label,
                )
            self._notify_zone_veto_remaining(zone)
            return

        self._set_hv_ha_early_cancel(zone, True)
        self._set_hv_ha_target_temp(zone, expected_temp)
        self._set_hv_pending_restore(zone, True)
        await self._async_save_expired_ha_early_cancel_state(
            zone, pre_opmode=pre_opmode, expected_temp=expected_temp
        )
        _LOGGER.debug(
            "Deferring HA early-cancel quick veto (zone %s, attempt %d/%d, %s); retrying in %.0fs",
            zone,
            attempts,
            _EARLY_CANCEL_MAX_RETRIES,
            reason,
            _EARLY_CANCEL_RETRY_DELAY_SECONDS,
        )

        @callback
        def _on_retry(_now: datetime, tz: int = zone) -> None:
            self._set_hv_restore_unsub(tz, None)
            self.hass.async_create_task(self._async_handle_expired_ha_early_cancel(tz))

        self._set_hv_restore_unsub(
            zone,
            async_call_later(
                self.hass,
                _EARLY_CANCEL_RETRY_DELAY_SECONDS,
                _on_retry,
            ),
        )

    async def _async_handle_expired_ha_early_cancel(self, zone: int) -> None:
        """Unified live-verified path for expired HA early-cancel quick vetos.

        Used by live timeout expiration, restart recovery, bus reconnection, and bounded
        retries. Confirms fresh live (non-retained) Z{zone}SFMode and Z{zone}QuickVetoTemp
        before cancelling, preserves intent with bounded retries on missing/retained telemetry
        or write failures, defers without burning attempts while eBUS is offline, and restores
        Z{zone}OpMode='off' when pre_opmode == 'off'.
        """
        if self._hv_ha_early_cancel_running.get(zone, False):
            return
        if not self._get_hv_ha_early_cancel(zone):
            return

        self._hv_ha_early_cancel_running[zone] = True
        try:
            z_prefix = f"Z{zone}"
            store = self._get_hv_store(zone)
            store_label = (
                "heating quick veto" if zone == 1 else f"heating quick veto zone {zone}"
            )
            pre_opmode = self._get_hv_pre_opmode(zone)
            expected_temp = self._get_hv_ha_target_temp(zone)

            if expected_temp is None:
                self._set_hv_pending_restore(zone, False)
                self._set_hv_ha_early_cancel(zone, False)
                self._set_hv_ha_target_temp(zone, None)
                self._set_hv_ha_early_cancel_attempts(zone, 0)
                self._set_hv_ha_seen_live_veto(zone, False)
                await self._async_clear_store(store, store_label)
                self._notify_zone_veto_remaining(zone)
                return

            if not self.is_ebus_operational:
                self._set_hv_pending_restore(zone, True)
                await self._async_save_expired_ha_early_cancel_state(
                    zone, pre_opmode=pre_opmode, expected_temp=expected_temp
                )
                _LOGGER.info(
                    "HA early-cancel quick veto (zone %s) expired while eBUS offline; "
                    "preserving intent until eBUS is operational",
                    zone,
                )
                return

            sf_msg = f"{z_prefix}SFMode"
            temp_msg = f"{z_prefix}QuickVetoTemp"

            def _read_live_state() -> tuple[str, bool, float | None, bool, str]:
                now_ts = time.time()
                sf_val = (
                    (self.get_str(CIRCUIT_BASS3, sf_msg, "value") or "").strip().lower()
                )
                z_st = (
                    (self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or "")
                    .strip()
                    .lower()
                )
                temp_val = self.get_float(CIRCUIT_BASS3, temp_msg, "value")
                sf_source = self.get_message_source(CIRCUIT_BASS3, sf_msg)
                temp_source = self.get_message_source(CIRCUIT_BASS3, temp_msg)
                sf_live_ts = self.get_live_message_timestamp(CIRCUIT_BASS3, sf_msg)
                temp_live_ts = self.get_live_message_timestamp(CIRCUIT_BASS3, temp_msg)
                sf_live_ok = (
                    sf_source == "live"
                    and sf_live_ts is not None
                    and (now_ts - sf_live_ts) <= _EARLY_CANCEL_LIVE_FRESHNESS_SECONDS
                    and bool(sf_val)
                    and not sf_val.startswith("err:")
                )
                temp_live_ok = (
                    temp_source == "live"
                    and temp_live_ts is not None
                    and (now_ts - temp_live_ts) <= _EARLY_CANCEL_LIVE_FRESHNESS_SECONDS
                    and temp_val is not None
                )
                return sf_val, sf_live_ok, temp_val, temp_live_ok, z_st

            sf_mode, sf_fresh, live_temp, temp_fresh, z_status = _read_live_state()

            # Actively probe live SFMode / QuickVetoTemp if missing, stale, or retained-only
            if not sf_fresh or (sf_mode == "veto" and not temp_fresh):
                try:
                    if not sf_fresh:
                        await self.async_request_get(CIRCUIT_BASS3, sf_msg)
                    if not temp_fresh:
                        await self.async_request_get(CIRCUIT_BASS3, temp_msg)
                except HomeAssistantError as err:
                    await self._async_schedule_bounded_early_cancel_retry(
                        zone,
                        pre_opmode=pre_opmode,
                        expected_temp=expected_temp,
                        reason=f"live probe error: {err}",
                    )
                    return

                for _ in range(10):
                    sf_mode, sf_fresh, live_temp, temp_fresh, z_status = (
                        _read_live_state()
                    )
                    if sf_fresh and (sf_mode != "veto" or temp_fresh):
                        break
                    await asyncio.sleep(0.1)
                else:
                    sf_mode, sf_fresh, live_temp, temp_fresh, z_status = (
                        _read_live_state()
                    )

            # Re-check whether an external MQTT update disarmed early cancel while awaiting
            if not self._get_hv_ha_early_cancel(zone):
                return

            if not sf_fresh:
                await self._async_schedule_bounded_early_cancel_retry(
                    zone,
                    pre_opmode=pre_opmode,
                    expected_temp=expected_temp,
                    reason=f"missing or retained {sf_msg}",
                )
                return

            if sf_mode == "veto":
                if not temp_fresh or live_temp is None:
                    await self._async_schedule_bounded_early_cancel_retry(
                        zone,
                        pre_opmode=pre_opmode,
                        expected_temp=expected_temp,
                        reason=f"missing or retained {temp_msg}",
                    )
                    return

                if abs(live_temp - expected_temp) >= 0.2:
                    _LOGGER.info(
                        "Skipping expired HA early-cancel quick veto (zone %s): live %s=%.1f°C "
                        "does not match expected %.1f°C (external veto)",
                        zone,
                        temp_msg,
                        live_temp,
                        expected_temp,
                    )
                    restore_unsub = self._get_hv_restore_unsub(zone)
                    if restore_unsub is not None:
                        restore_unsub()
                        self._set_hv_restore_unsub(zone, None)
                    self._set_hv_pending_restore(zone, False)
                    self._set_hv_ha_early_cancel(zone, False)
                    self._set_hv_ha_target_temp(zone, None)
                    self._set_hv_ha_early_cancel_attempts(zone, 0)
                    self._set_hv_ha_seen_live_veto(zone, False)
                    self._set_hv_end_time(zone, None)
                    self._set_hv_last_duration(zone, None)
                    await self._async_clear_store(store, store_label)
                    self._notify_zone_veto_remaining(zone)
                    return

                restore_off = pre_opmode == "off"
                self._set_hv_pending_restore(zone, False)
                try:
                    await self._async_execute_cancel_zone_quick_veto(
                        zone, restore_opmode=restore_off
                    )
                except HomeAssistantError as err:
                    if self._get_hv_pending_restore(zone):
                        # SFMode=auto succeeded; only OpMode='off' restore failed and is now queued
                        self._set_hv_ha_early_cancel(zone, False)
                        self._set_hv_ha_target_temp(zone, None)
                        self._set_hv_ha_early_cancel_attempts(zone, 0)
                        self._set_hv_ha_seen_live_veto(zone, False)
                    else:
                        await self._async_schedule_bounded_early_cancel_retry(
                            zone,
                            pre_opmode=pre_opmode,
                            expected_temp=expected_temp,
                            reason=f"cancel write failed: {err}",
                        )
                return

            # Live SFMode confirms hardware veto already ended
            restore_unsub = self._get_hv_restore_unsub(zone)
            if restore_unsub is not None:
                restore_unsub()
                self._set_hv_restore_unsub(zone, None)
            self._set_hv_ha_early_cancel(zone, False)
            self._set_hv_ha_target_temp(zone, None)
            self._set_hv_ha_early_cancel_attempts(zone, 0)
            self._set_hv_ha_seen_live_veto(zone, False)
            if pre_opmode == "off" and z_status != "veto":
                try:
                    await self._async_finish_heating_veto_off_restore(
                        "persisted HA early-cancel veto already finished",
                        zone=zone,
                    )
                except HomeAssistantError as err:
                    _LOGGER.debug(
                        "Deferred heating veto 'off' restore (zone %s) failed; will retry on next telemetry: %s",
                        zone,
                        err,
                    )
            elif pre_opmode == "off":
                self._set_hv_pending_restore(zone, True)
            else:
                self._set_hv_pending_restore(zone, False)
                self._set_hv_pre_opmode(zone, None)
                self._set_hv_last_duration(zone, None)
                self._set_hv_started_mono(zone, 0.0)
                await self._async_clear_store(store, store_label)
                self._notify_zone_veto_remaining(zone)
        finally:
            self._hv_ha_early_cancel_running[zone] = False

    async def _async_execute_pending_heating_veto_restore(
        self, *, zone: int = 1
    ) -> None:
        """Execute deferred restoration for a persisted heating veto from 'off' or early cancel."""
        if not self._get_hv_pending_restore(zone) or not self.is_ebus_operational:
            return
        if self._get_hv_ha_early_cancel(zone):
            await self._async_handle_expired_ha_early_cancel(zone)
            return
        z_prefix = f"Z{zone}"
        sf_mode = (
            (self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or "")
            .strip()
            .lower()
        )
        z_status = (
            (self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or "")
            .strip()
            .lower()
        )
        if sf_mode == "veto":
            self._set_hv_pending_restore(zone, False)
            _LOGGER.info(
                "Deferred heating quick veto restore paused: controller reports %sSFMode=veto still active",
                z_prefix,
            )
            return
        if not sf_mode or sf_mode.startswith("err:") or z_status == "veto":
            now_mono = time.monotonic()
            if (now_mono - self._get_last_sfmode_sync_time(zone)) >= 30.0:
                self._set_last_sfmode_sync_time(zone, now_mono)
                try:
                    await self.async_request_get(CIRCUIT_BASS3, f"{z_prefix}SFMode")
                except HomeAssistantError as err:
                    _LOGGER.debug(
                        "Failed to query %sSFMode before deferred heating veto restore: %s",
                        z_prefix,
                        err,
                    )
                    return
                if (
                    not self._get_hv_pending_restore(zone)
                    or not self.is_ebus_operational
                ):
                    return
                sf_mode = (
                    (self.get_str(CIRCUIT_BASS3, f"{z_prefix}SFMode", "value") or "")
                    .strip()
                    .lower()
                )
                z_status = (
                    (self.get_str(CIRCUIT_BASS3, f"{z_prefix}Status", "value") or "")
                    .strip()
                    .lower()
                )
                if sf_mode == "veto":
                    self._set_hv_pending_restore(zone, False)
                    _LOGGER.info(
                        "Deferred heating quick veto restore paused: controller reports %sSFMode=veto still active",
                        z_prefix,
                    )
                    return
            if not sf_mode or sf_mode.startswith("err:") or z_status == "veto":
                _LOGGER.debug(
                    "Deferred heating quick veto restore waiting for controller %sSFMode confirmation",
                    z_prefix,
                )
                return
        try:
            await self._async_finish_heating_veto_off_restore(
                "persisted heating quick veto expired while offline", zone=zone
            )
        except HomeAssistantError as err:
            _LOGGER.debug(
                "Deferred heating quick veto restore (zone %s) failed; will retry on next telemetry: %s",
                zone,
                err,
            )

    async def _async_save_dhw_boost_state(self) -> None:
        """Persist active forced DHW boost state across Home Assistant restarts."""
        if (
            not self._dhw_boost_active
            or self._dhw_boost_end_time is None
            or self._saved_dhw_target_temp is None
        ):
            await self._async_clear_store(self._dhw_boost_store, "DHW boost")
            return
        data = {
            "started_timestamp": self._dhw_boost_started_ts,
            "end_timestamp": self._dhw_boost_end_time.timestamp(),
            "end_time": self._dhw_boost_end_time.isoformat(),
            "saved_target_temp": self._saved_dhw_target_temp,
            "goal_temp": self._dhw_boost_goal_temp,
            "seen_load": self._dhw_boost_seen_load,
        }
        await self._async_save_store(self._dhw_boost_store, data, "DHW boost")

    async def _async_restore_persisted_dhw_boost(self) -> None:
        """Restore or finalize a persisted forced DHW boost after Home Assistant restart."""
        data = await self._async_load_store(self._dhw_boost_store, "DHW boost")
        if data is None:
            return

        saved_temp = _finite_float(
            data.get("saved_target_temp"), min_val=30.0, max_val=70.0
        )
        end_ts = self._parse_persisted_end_timestamp(data)
        if saved_temp is None or end_ts is None:
            await self._async_clear_store(self._dhw_boost_store, "DHW boost")
            return

        goal_temp = (
            _finite_float(data.get("goal_temp"), min_val=30.0, max_val=70.0)
            or saved_temp
        )
        started_ts = (
            _finite_float(
                data.get("started_timestamp"), min_val=0.0, max_val=4_102_444_800.0
            )
            or end_ts - DHW_BOOST_MAX_TIMEOUT_SECONDS
        )
        seen_load = bool(data.get("seen_load", False))

        now_ts = dt_util.utcnow().timestamp()
        remaining = end_ts - now_ts
        if remaining > 0:
            if remaining > DHW_BOOST_MAX_TIMEOUT_SECONDS:
                remaining = float(DHW_BOOST_MAX_TIMEOUT_SECONDS)
                end_ts = now_ts + remaining
            self._saved_dhw_target_temp = saved_temp
            self._dhw_boost_goal_temp = goal_temp
            self._dhw_boost_active = True
            self._dhw_boost_started_ts = started_ts
            self._dhw_boost_end_time = dt_util.as_local(
                datetime.fromtimestamp(end_ts, tz=UTC)
            )
            self._dhw_boost_seen_load = seen_load
            elapsed_since_start = max(0.0, now_ts - started_ts)
            self._dhw_boost_started_at = time.monotonic() - elapsed_since_start

            if self._dhw_boost_timeout_unsub is not None:
                self._dhw_boost_timeout_unsub()
            self._dhw_boost_timeout_unsub = async_call_later(
                self.hass, remaining, self._async_on_dhw_boost_timeout
            )
            _LOGGER.info(
                "Restored active forced DHW boost after restart (%.0fs remaining, saved_target=%.1f°C, goal=%.1f°C)",
                remaining,
                saved_temp,
                goal_temp,
            )
        else:
            self._saved_dhw_target_temp = saved_temp
            self._dhw_boost_goal_temp = goal_temp
            self._dhw_boost_active = False
            self._dhw_boost_started_ts = None
            self._dhw_boost_end_time = None
            self._dhw_boost_seen_load = False
            if self.is_ebus_operational:
                await self._async_restore_dhw_target_temp(
                    "persisted 60-minute boost timeout expired during restart"
                )
            else:
                self._pending_dhw_boost_restore = True
                _LOGGER.info(
                    "Persisted forced DHW boost expired while offline; deferring restoration of HwcTempDesired=%.1f°C until eBUS is operational",
                    saved_temp,
                )

    async def _async_execute_pending_dhw_boost_restore(self) -> None:
        """Execute deferred restoration of pre-boost HwcTempDesired after restart/offline expiry."""
        async with self._dhw_boost_lock:
            if not self._pending_dhw_boost_restore or not self.is_ebus_operational:
                return
            try:
                await self._async_restore_dhw_target_temp_unlocked(
                    "deferred DHW boost setpoint restoration"
                )
            except HomeAssistantError as err:
                _LOGGER.debug(
                    "Deferred DHW boost restore failed; will retry on next telemetry: %s",
                    err,
                )

    # -------------------------------------------------------------------------
    # Passive Scan & Hardware/Software Version Detection
    # -------------------------------------------------------------------------

    def get_device_sw_version(self, device_key: str) -> str | None:
        """Return detected or default software version for device."""
        return self._device_versions.get(device_key, {}).get("sw")

    def get_device_hw_version(self, device_key: str) -> str | None:
        """Return detected or default hardware version for device."""
        return self._device_versions.get(device_key, {}).get("hw")

    def get_device_serial_number(self, device_key: str) -> str | None:
        """Return detected serial number for device if available."""
        return self._device_versions.get(device_key, {}).get("serial_number")

    def get_device_detected_id(self, device_key: str) -> str | None:
        """Return detected eBUS scan ID for device if available (e.g. NETX2, NETX3)."""
        return self._device_versions.get(device_key, {}).get("id")

    @staticmethod
    def _is_valid_serial_candidate(
        candidate: str, *, min_len: int = 20, exact_len: int | None = None
    ) -> bool:
        """Return True if candidate looks like a valid serial string rather than an eBUSd error."""
        if not candidate or " " in candidate or candidate.upper().startswith("ERR:"):
            return False
        if exact_len is not None:
            return len(candidate) == exact_len
        return len(candidate) >= min_len

    @classmethod
    def _extract_serial_from_semicolon_tokens(
        cls, tokens: list[str], *, start_idx: int = 0
    ) -> str | None:
        """Extract a 28-character Vaillant/Saunier serial from 7 semicolon-delimited ID tokens."""
        id_tokens = [t.strip() for t in tokens[start_idx:] if t.strip()]
        if start_idx == 0:
            if len(id_tokens) != 7:
                return None
        elif len(id_tokens) < 7:
            return None
        candidate = "".join(id_tokens[:7])
        if cls._is_valid_serial_candidate(candidate, exact_len=28):
            return candidate
        return None

    @callback
    def _async_apply_scan_device_info(
        self,
        addr: str,
        *,
        detected_id: str = "",
        detected_sw: str | None = None,
        detected_hw: str | None = None,
        detected_serial: str | None = None,
        payload_hint: str = "",
        is_retained: bool = False,
    ) -> None:
        """Apply detected SW/HW/ID/serial metadata to circuit state and Device Registry."""
        addr_lower = addr.lower().strip()
        device_key = SCAN_ADDRESS_TO_DEVICE_KEY.get(addr_lower)
        if not device_key:
            return

        # Record outdoor SW before _async_on_outdoor_circuit_changed runs hydration logic
        if device_key == DEVICE_OUTDOOR_UNIT and detected_sw:
            self._record_detected_outdoor_sw(detected_sw)

        hint_upper = f"{detected_id} {payload_hint}".upper()
        clean_id_upper = detected_id.strip().upper()
        # A real eBUS scan device ID is a short token (<= 10 chars, e.g. BASS3, 70000, B7S00).
        # Never treat a 28-char serial number or serial-only payload_hint as a scan ID.
        if len(clean_id_upper) > 10 or ";" in clean_id_upper:
            clean_id_upper = ""
        is_serial_only_update = (
            not clean_id_upper
            and not detected_sw
            and not detected_hw
            and bool(detected_serial)
        )

        # Detect active controller circuit from address 15 scan without ever mutating
        # the configured ControllerProfile live (cross-family mismatch raises a Repair).
        controller_circuit_changed = False
        if addr_lower == "15":
            # Never act on stale retained scan.15 topics: wait for live MQTT or TCP scan
            # before creating mismatch Repairs or updating controller SW/HW/serial.
            if is_retained:
                _LOGGER.debug(
                    "Ignoring retained scan.15 metadata (%s) until confirmed by live MQTT or TCP scan",
                    clean_id_upper or payload_hint,
                )
                return

            detected_ctrl_token = clean_id_upper
            if (
                not detected_ctrl_token
                and not is_serial_only_update
                and ";" in payload_hint
            ):
                # Extract structured ID from MF;ID;SW;HW scan strings only (never substring-search serials)
                semi_tokens = [
                    t.strip().upper() for t in payload_hint.split(";") if t.strip()
                ]
                if len(semi_tokens) >= 2 and semi_tokens[0] in (
                    "VAILLANT",
                    "SAUNIER DUVAL",
                    "SAUNIERDUVAL",
                    "SD",
                ):
                    cand = semi_tokens[1]
                    if len(cand) <= 10:
                        detected_ctrl_token = cand
                        clean_id_upper = cand

            family_match = (
                self._controller_profile.matches_scan_id(detected_ctrl_token)
                if detected_ctrl_token
                else None
            )
            if family_match is False:
                _LOGGER.warning(
                    "Detected controller '%s' on eBUS address 15, which does not match configured controller family '%s'. Use Reconfigure to switch controller family.",
                    detected_ctrl_token,
                    self._controller_profile.family.value,
                )
                self._async_set_repair_issue(
                    ISSUE_CONTROLLER_FAMILY_MISMATCH,
                    active=True,
                    placeholders={
                        "configured_family": self._controller_profile.family.value,
                        "detected_id": detected_ctrl_token,
                    },
                )
                # Do not contaminate the configured controller's Device Registry with
                # SW/HW/serial metadata from a different controller family.
                return
            elif detected_ctrl_token:
                if family_match is True:
                    self._async_set_repair_issue(
                        ISSUE_CONTROLLER_FAMILY_MISMATCH, active=False
                    )
                if not self._controller_profile.is_vrc700:
                    controller_matches: tuple[tuple[str, str, str], ...] = (
                        ("CTLV3", CIRCUIT_CTLV3, "Vaillant sensoCOMFORT (CTLV3)"),
                        ("CTLV2", CIRCUIT_CTLV2, "Vaillant sensoCOMFORT (CTLV2)"),
                        ("CTLS3", CIRCUIT_CTLS3, "Saunier Duval MiPro Sense (CTLS3)"),
                        ("CTLS2", CIRCUIT_CTLS2, "Saunier Duval MiPro Sense (CTLS2)"),
                        ("BASV2", CIRCUIT_BASV2, "Vaillant sensoCOMFORT (BASV2)"),
                        ("BASV", CIRCUIT_BASV3, "Vaillant sensoCOMFORT (BASV3)"),
                        ("BASS2", CIRCUIT_BASS2, "Saunier Duval MiPro Sense (BASS2)"),
                        ("BASS", CIRCUIT_BASS3, "Saunier Duval MiPro Sense (BASS3)"),
                        ("72000", CIRCUIT_720, "Vaillant sensoCOMFORT VRC 720 (72000)"),
                    )
                    matched_ctrl: tuple[str, str] | None = None
                    for token, target_circuit, label in controller_matches:
                        if detected_ctrl_token.startswith(token):
                            matched_ctrl = (target_circuit, label)
                            break
                    if matched_ctrl is None and detected_ctrl_token == "720":
                        matched_ctrl = (
                            CIRCUIT_720,
                            "Vaillant sensoCOMFORT VRC 720 (720)",
                        )
                    if matched_ctrl is not None:
                        target_circuit, label = matched_ctrl
                        self._live_controller_circuit_seen = True
                        if self._active_controller_circuit != target_circuit:
                            _LOGGER.info(
                                "Detected %s on eBUS address 15; setting controller circuit to %s",
                                label,
                                target_circuit,
                            )
                            self._active_controller_circuit = target_circuit
                            controller_circuit_changed = True
                            self._async_on_controller_circuit_changed(target_circuit)
                else:
                    vrc700_matches: tuple[tuple[str, str, str], ...] = (
                        ("B7S", CIRCUIT_B7S, "Saunier Duval MiPro R (B7S00)"),
                        (
                            "700",
                            CIRCUIT_700,
                            "Vaillant multiMATIC VRC 700 / MiPro (70000)",
                        ),
                    )
                    matched_vrc700: tuple[str, str] | None = None
                    for token, target_circuit, label in vrc700_matches:
                        if detected_ctrl_token.startswith(token):
                            matched_vrc700 = (target_circuit, label)
                            break
                    if matched_vrc700 is not None:
                        target_circuit, label = matched_vrc700
                        self._live_controller_circuit_seen = True
                        if self._active_controller_circuit != target_circuit:
                            _LOGGER.info(
                                "Detected %s on eBUS address 15; setting controller circuit to %s",
                                label,
                                target_circuit,
                            )
                            self._active_controller_circuit = target_circuit
                            controller_circuit_changed = True
                            self._async_on_controller_circuit_changed(target_circuit)

        # Detect active outdoor unit circuit from address 08 scan
        if addr_lower == "08" and not is_serial_only_update:
            if (
                ("HMU00" in hint_upper or "HMU" in hint_upper)
                and "HMUX" not in hint_upper
                and self._active_outdoor_circuit != CIRCUIT_HMU
            ):
                _LOGGER.info(
                    "Detected Vaillant aroTHERM HMU00 on eBUS address 08; setting outdoor circuit to %s",
                    CIRCUIT_HMU,
                )
                self._active_outdoor_circuit = CIRCUIT_HMU
                self._async_on_outdoor_circuit_changed(CIRCUIT_HMU)
            elif "HMUX" in hint_upper and self._active_outdoor_circuit != CIRCUIT_HMUX0:
                _LOGGER.info(
                    "Detected Saunier Duval / Vaillant HMUX0 on eBUS address 08; setting outdoor circuit to %s",
                    CIRCUIT_HMUX0,
                )
                self._active_outdoor_circuit = CIRCUIT_HMUX0
                self._async_on_outdoor_circuit_changed(CIRCUIT_HMUX0)

        # Detect active hydraulic interface circuit from address 76 scan (VWZIO vs VWZ00/VWZ)
        if addr_lower == "76" and not is_serial_only_update:
            if (
                "VWZIO" in hint_upper
                and self._active_hydraulic_circuit != CIRCUIT_VWZIO
            ):
                _LOGGER.info(
                    "Detected hydraulic interface VWZIO on eBUS address 76; setting hydraulic circuit to %s",
                    CIRCUIT_VWZIO,
                )
                self._active_hydraulic_circuit = CIRCUIT_VWZIO
                self._async_on_hydraulic_circuit_changed(CIRCUIT_VWZIO)
            elif "VWZ" in hint_upper and "VWZIO" not in hint_upper:
                target_hyd = CIRCUIT_VWZ00 if "76.VWZ00" in hint_upper else CIRCUIT_VWZ
                if self._active_hydraulic_circuit != target_hyd:
                    _LOGGER.info(
                        "Detected hydraulic interface %s on eBUS address 76; setting hydraulic circuit to %s",
                        clean_id_upper or "VWZ",
                        target_hyd,
                    )
                    self._active_hydraulic_circuit = target_hyd
                    self._async_on_hydraulic_circuit_changed(target_hyd)

        # Update cache and notify Device Registry if any property changed
        target_dict = self._device_versions.setdefault(device_key, {})
        updated = controller_circuit_changed
        clean_id = detected_id.strip().upper()
        if clean_id and target_dict.get("id") != clean_id:
            target_dict["id"] = clean_id
            updated = True
        if detected_sw and target_dict.get("sw") != detected_sw:
            target_dict["sw"] = detected_sw
            updated = True
        if detected_hw and target_dict.get("hw") != detected_hw:
            target_dict["hw"] = detected_hw
            updated = True
        if detected_serial and target_dict.get("serial_number") != detected_serial:
            target_dict["serial_number"] = detected_serial
            updated = True

        if updated:
            _LOGGER.info(
                "Passively detected hardware info for %s (%s): SW=%s, HW=%s, Serial=%s",
                device_key,
                addr_lower,
                target_dict.get("sw"),
                target_dict.get("hw"),
                target_dict.get("serial_number"),
            )
            self._async_update_device_registry(device_key)

    @callback
    def _async_handle_scan_message(
        self,
        parts: list[str],
        raw_payload: Any,
        *,
        is_retained: bool = False,
    ) -> None:
        """Passively extract SW, HW, and serial numbers from ebusd scan.* MQTT messages."""
        circuit_name = parts[0]
        addr = circuit_name.lower().replace("scan.", "").strip()
        if addr not in SCAN_ADDRESS_TO_DEVICE_KEY:
            return

        payload_str = (
            raw_payload.decode("utf-8", errors="replace")
            if isinstance(raw_payload, (bytes, bytearray))
            else str(raw_payload)
        ).strip()
        if not payload_str:
            return

        parsed = parse_ebusd_payload(payload_str)
        if payload_str.upper().startswith("ERR:") or self._is_ebusd_err_msg(parsed):
            return
        val_str = str(parsed.get("value", "") or payload_str).strip()

        detected_sw: str | None = None
        detected_hw: str | None = None
        detected_serial: str | None = None

        # 1. Check dictionary keys (from ebusd --mqttjson or parsed dict)
        for k, v in parsed.items():
            k_lower = k.lower()
            if k_lower == "sw" and v is not None:
                detected_sw = str(v).strip()
            elif k_lower == "hw" and v is not None:
                detected_hw = str(v).strip()

        # 2. Check semicolon-delimited string format (e.g. "Vaillant;HMUX0;0407;0504")
        if ";" in val_str:
            tokens = [t.strip() for t in val_str.split(";")]
            clean = [t for t in tokens if t]
            # Standard scan string: MF;ID;SW;HW
            if len(clean) >= 4 and clean[0].lower() in (
                "vaillant",
                "saunier duval",
                "saunierduval",
                "sd",
            ):
                detected_sw = clean[2]
                detected_hw = clean[3]
            elif len(clean) == 3 and not any(len(t) > 6 for t in clean):
                detected_sw = clean[1]
                detected_hw = clean[2]

            # 3a. 7-part semicolon token string (e.g. "21;24;10;0020123456;1234;567890;N1")
            detected_serial = self._extract_serial_from_semicolon_tokens(tokens)

        # 3b. JSON fields from Scan.<zz>/Id
        if not detected_serial:
            p_product = str(parsed.get("product") or "").strip()
            p_counter = str(parsed.get("counter") or "").strip()
            if p_product and p_counter:
                p_prefix = str(parsed.get("prefix") or "").strip()
                p_year = str(parsed.get("year") or "").strip()
                p_week = str(parsed.get("week") or "").strip()
                p_supplier = str(parsed.get("supplier") or "").strip()
                p_suffix = str(parsed.get("suffix") or "").strip()
                candidate = f"{p_prefix}{p_year}{p_week}{p_product}{p_supplier}{p_counter}{p_suffix}"
                if len(candidate) == 28:
                    detected_serial = candidate

        # 3c. Explicit serial / id fields
        if not detected_serial:
            for field in ("serial", "serial_number", "serialnumber"):
                if field in parsed:
                    candidate = str(parsed[field]).strip()
                    if self._is_valid_serial_candidate(candidate, min_len=20):
                        detected_serial = candidate
                        break
            if not detected_serial and "id" in parsed:
                candidate = str(parsed["id"]).strip()
                if self._is_valid_serial_candidate(candidate, exact_len=28):
                    detected_serial = candidate

        # 3d. Raw 28-char string under an Id topic (e.g. Scan.08/Id)
        if (
            not detected_serial
            and len(parts) >= 2
            and parts[1].lower() in ("id", "identification")
            and not val_str.upper().startswith("ERR:")
        ):
            clean_val = val_str.replace(";", "").replace(" ", "").strip()
            if self._is_valid_serial_candidate(clean_val, exact_len=28):
                detected_serial = clean_val

        is_id_subtopic = len(parts) >= 2 and parts[1].lower() in (
            "id",
            "identification",
        )
        # An `id` / `identification` subtopic can carry either a 28-char serial
        # (e.g. Scan.15/Id = "21;24;10;0020123456;1234;567890;N1" or JSON serial fields)
        # OR a short device ID token (<= 10 alphanumeric chars, e.g. scan.08/id = "hmu00").
        # Never interpret a serial payload as a device ID or controller family hint.
        is_serial_only_payload = is_id_subtopic and (
            bool(detected_serial)
            or ";" in val_str
            or len(val_str) > 10
            or not val_str.isalnum()
            or any(
                k in parsed
                for k in (
                    "prefix",
                    "year",
                    "week",
                    "product",
                    "supplier",
                    "counter",
                    "suffix",
                    "serial",
                    "serial_number",
                    "serialnumber",
                )
            )
        )
        raw_scan_id = ""
        if not is_serial_only_payload:
            cand_id = str(parsed.get("id") or parsed.get("ID") or "").strip()
            if cand_id and len(cand_id) <= 10 and ";" not in cand_id:
                raw_scan_id = cand_id
            elif (
                is_id_subtopic and val_str and len(val_str) <= 10 and val_str.isalnum()
            ):
                raw_scan_id = val_str
            elif ";" in val_str:
                tokens_id = [t.strip() for t in val_str.split(";") if t.strip()]
                if (
                    len(tokens_id) >= 4
                    and tokens_id[0].lower()
                    in ("vaillant", "saunier duval", "saunierduval", "sd")
                    and len(tokens_id[1]) <= 10
                ):
                    raw_scan_id = tokens_id[1]

        self._async_apply_scan_device_info(
            addr,
            detected_id=raw_scan_id,
            detected_sw=None if is_serial_only_payload else detected_sw,
            detected_hw=None if is_serial_only_payload else detected_hw,
            detected_serial=detected_serial,
            payload_hint="" if is_serial_only_payload else val_str,
            is_retained=is_retained,
        )

    @callback
    def _async_update_device_registry(
        self, device_key: str, *, model_only: bool = False
    ) -> None:
        """Update Home Assistant Device Registry with detected hardware/software versions and serial."""
        if not self.hass:
            return

        try:
            from homeassistant.helpers import device_registry as dr

            dev_reg = dr.async_get(self.hass)
            device = self._get_device_registry_entry(dev_reg, device_key)
            if not device:
                return

            ver_info = self._device_versions.get(device_key, {})
            kwargs: dict[str, Any] = {}
            if not model_only:
                if ver_info.get("sw"):
                    kwargs["sw_version"] = ver_info["sw"]
                if ver_info.get("hw"):
                    kwargs["hw_version"] = ver_info["hw"]
                if ver_info.get("serial_number"):
                    kwargs["serial_number"] = ver_info["serial_number"]
            if (
                device_key == DEVICE_WIRELESS_THERMOSTAT
                and ver_info.get("id") == "NETX2"
            ):
                kwargs["model"] = "Communication Gateway NETX2 (VR 921)"
                netx2_name = (
                    "Communication Gateway (VR 921)"
                    if self.manufacturer == MANUFACTURER_VAILLANT
                    else "Communication Gateway (NETX2)"
                )
                if getattr(device, "name", None) != netx2_name:
                    kwargs["name"] = netx2_name
            elif device_key == DEVICE_CLIMATE_CONTROLLER:
                ctrl_model = self._controller_profile.format_device_model(
                    self._active_controller_circuit,
                    is_vaillant=self.manufacturer == MANUFACTURER_VAILLANT,
                )
                if getattr(device, "model", None) != ctrl_model:
                    kwargs["model"] = ctrl_model

            if kwargs:
                dev_reg.async_update_device(device.id, **kwargs)
                _LOGGER.debug(
                    "Updated Device Registry for %s_%s with %s",
                    self.entry.entry_id,
                    device_key,
                    kwargs,
                )
        except Exception:
            _LOGGER.exception("Failed to update Device Registry for %s", device_key)


_EBUS_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_MAX_EBUS_WRITE_PAYLOAD_LEN = 256


def validate_ebus_identifier(label: str, raw: str) -> str:
    """Validate an eBUS circuit or register identifier against topic/command injection."""
    cleaned = str(raw).strip()
    if not cleaned or not _EBUS_IDENTIFIER_RE.fullmatch(cleaned):
        raise HomeAssistantError(
            f"Invalid eBUS {label} '{raw}'. Must be 1-64 characters matching [A-Za-z0-9_.-]."
        )
    return cleaned


def validate_ebus_write_payload(value: Any) -> str:
    """Validate an eBUS write value before sending over TCP or MQTT."""
    if isinstance(value, float) and not math.isfinite(value):
        raise HomeAssistantError(
            f"Invalid non-finite numeric value '{value}' for eBUS write."
        )
    payload = str(value)
    if not payload or len(payload) > _MAX_EBUS_WRITE_PAYLOAD_LEN:
        raise HomeAssistantError(
            f"Invalid eBUS write payload length (must be 1..{_MAX_EBUS_WRITE_PAYLOAD_LEN} characters)."
        )
    if any(
        ord(c) < 0x20 or ord(c) == 0x7F or c in ("\t", "\r", "\n", '"', "'")
        for c in payload
    ):
        raise HomeAssistantError(
            "Invalid eBUS write payload: quotes and control characters are not allowed."
        )
    return payload


def _finite_float(
    val: Any,
    *,
    min_val: float | None = None,
    max_val: float | None = None,
) -> float | None:
    """Convert `val` to a finite float, rejecting bool/NaN/Inf and optional bounds."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(num):
        return None
    if min_val is not None and num < min_val:
        return None
    if max_val is not None and num > max_val:
        return None
    return num


def _normalize_date_param(
    val: str | None,
    default: str,
    *,
    strict: bool = False,
    reject_year_lte_15: bool = False,
) -> str:
    """Normalize and validate input date to DD;MM;YY (2-digit year) for ebusd BASS3."""
    if not val:
        return default
    s = str(val).strip().replace("-", "/").replace(";", "/").replace(".", "/")
    parts = s.split("/")
    if len(parts) == 3:
        try:
            if len(parts[0]) == 4:  # YYYY/MM/DD
                full_year = int(parts[0])
                month, day = int(parts[1]), int(parts[2])
                if not (2000 <= full_year <= 2099):
                    raise ValueError("Year out of 2000..2099 range")
                year = full_year % 100
            else:  # DD/MM/YYYY or DD/MM/YY
                day, month = int(parts[0]), int(parts[1])
                raw_y = int(parts[2])
                if len(parts[2]) == 4:
                    if not (2000 <= raw_y <= 2099):
                        raise ValueError("Year out of 2000..2099 range")
                    year = raw_y % 100
                else:
                    if not (0 <= raw_y <= 99):
                        raise ValueError("2-digit year out of 0..99 range")
                    year = raw_y
            # Validate real calendar date (year 99 open-ended sentinel allows 01/01/99)
            date(2000 + year, month, day)
            if strict and (year == 15 or (reject_year_lte_15 and year <= 15)):
                raise ValueError(
                    "Year <= 2015 is reserved as inactive holiday sentinel"
                )
            return f"{day:02d};{month:02d};{year:02d}"
        except (ValueError, TypeError) as err:
            if strict:
                raise HomeAssistantError(
                    f"Invalid date '{val}'. Expected a valid calendar date (YYYY-MM-DD or DD/MM/YYYY)."
                ) from err
            return default
    if strict:
        raise HomeAssistantError(
            f"Invalid date '{val}'. Expected a valid calendar date (YYYY-MM-DD or DD/MM/YYYY)."
        )
    return default


def _normalize_time_param(
    val: str | None, default: str, *, strict: bool = False
) -> str:
    """Normalize and validate input time to HH;MM;SS for ebusd BASS3."""
    if not val:
        return default
    s = str(val).strip().replace(":", ";")
    parts = s.split(";")
    if len(parts) in (2, 3):
        try:
            h = int(parts[0])
            m = int(parts[1])
            sec = int(parts[2]) if len(parts) == 3 else 0
            if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= sec <= 59):
                raise ValueError("Time component out of range")
            return f"{h:02d};{m:02d};{sec:02d}"
        except (ValueError, TypeError) as err:
            if strict:
                raise HomeAssistantError(
                    f"Invalid time '{val}'. Expected HH:MM or HH:MM:SS (00:00:00–23:59:59)."
                ) from err
            return default
    if strict:
        raise HomeAssistantError(
            f"Invalid time '{val}'. Expected HH:MM or HH:MM:SS (00:00:00–23:59:59)."
        )
    return default


def _validate_holiday_window_order(
    start_date: str,
    start_time: str,
    end_date: str,
    end_time: str,
    *,
    date_only: bool = False,
) -> None:
    """Ensure a bounded holiday window has end after start (or >= start when date-only)."""
    sd, sm, sy = (int(p) for p in start_date.split(";"))
    sh, smin, ss = (int(p) for p in start_time.split(";"))
    ed, em, ey = (int(p) for p in end_date.split(";"))
    eh, emin, es = (int(p) for p in end_time.split(";"))
    if ey == 99:
        return
    if date_only:
        if date(2000 + ey, em, ed) < date(2000 + sy, sm, sd):
            raise HomeAssistantError(
                f"Holiday end date ({end_date}) cannot be earlier than start date ({start_date})."
            )
        return
    start_dt = datetime(2000 + sy, sm, sd, sh, smin, ss)
    end_dt = datetime(2000 + ey, em, ed, eh, emin, es)
    if end_dt <= start_dt:
        raise HomeAssistantError(
            f"Holiday end ({end_date} {end_time}) must be after start ({start_date} {start_time})."
        )


def _is_holiday_window_active_now(
    start_date: str,
    start_time: str,
    end_date: str,
    end_time: str,
    now: datetime,
) -> bool:
    """Return True if a normalized holiday window is active immediately at `now`."""
    try:
        sd, sm, sy = (int(p) for p in start_date.split(";"))
        sh, smin, ss = (int(p) for p in start_time.split(";"))
        ed, em, ey = (int(p) for p in end_date.split(";"))
        eh, emin, es = (int(p) for p in end_time.split(";"))
    except (ValueError, TypeError):
        return False

    if sy == 15 or ey == 15:
        return False

    try:
        start_dt = datetime(2000 + sy, sm, sd, sh, smin, ss, tzinfo=now.tzinfo)
    except (ValueError, OverflowError):
        return False

    if start_dt > now + timedelta(seconds=60):
        return False

    if ey == 99:
        return True

    try:
        end_dt = datetime(2000 + ey, em, ed, eh, emin, es, tzinfo=now.tzinfo)
    except (ValueError, OverflowError):
        return False

    return end_dt > now


def _is_cooling_window_active_today(
    start_date: str, end_date: str, today: date
) -> bool:
    """Return True if a normalized DD;MM;YY Lock 1 cooling window covers `today`."""
    try:
        sd, sm, sy = (int(p) for p in start_date.split(";"))
        ed, em, ey = (int(p) for p in end_date.split(";"))
    except (ValueError, TypeError):
        return False

    if sy == 19 or ey == 19:
        return False

    try:
        start_dt = date(2000 + sy, sm, sd)
    except (ValueError, OverflowError):
        return False

    if start_dt > today:
        return False

    if ey == 99:
        return True

    try:
        end_dt = date(2000 + ey, em, ed)
    except (ValueError, OverflowError):
        return False

    return today <= end_dt
