"""Sensor entity descriptions for Saunier Duval GeniaAir Max ES & MiPro Sense.

Entity Organization & Device Architecture:
- Section A: Synthetic Thermodynamic & Energy Calculations (CALC_CIRCUIT -> DEVICE_OUTDOOR_UNIT)
  Delta T, instantaneous thermal power (1.163 factor), Live COP, Historical COP/EER, and Combined Wh Totals.
- Section B: Outdoor Unit Sensors (08.hmux0 -> DEVICE_OUTDOOR_UNIT)
  Refrigeration circuit, compressor modulation, temperatures, high pressure, flow rates, and operating statistics.
- Section C: Climate Controller Sensors (15.bass3 -> DEVICE_CLIMATE_CONTROLLER)
  Zone temperatures, weekly timer schedules, heating curves, seasonal windows, and water pressure.
- Section D: Hydraulic Interface (76.vwzio -> DEVICE_HYDRAULIC_INTERFACE)
  Secondary circulation pump states, backup immersion heater runtime, and hydraulic error logs.
- Section E: Wireless Room Thermostat (04.netx3 / f6.netx3 -> DEVICE_WIRELESS_THERMOSTAT)
  Ambient room temperature and RF dial status.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolumeFlowRate,
)

from .const import (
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
    CIRCUIT_BASS3,
    CIRCUIT_BIG00,
    CIRCUIT_BROADCAST,
    CIRCUIT_GLOBAL,
    CIRCUIT_HMU,
    CIRCUIT_HMU00,
    CIRCUIT_HMUX0,
    CIRCUIT_NETX3,
    CIRCUIT_NETX3_ALT,
    CIRCUIT_VR70,
    CIRCUIT_VR71,
    CIRCUIT_VWZIO,
    CONTROLLER_CIRCUITS,
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_DHW_TANK,
    DEVICE_HYDRAULIC_INTERFACE,
    DEVICE_MIXER_MODULE,
    DEVICE_OUTDOOR_UNIT,
    DEVICE_WIRELESS_THERMOSTAT,
    EBUS_HEALTH_OPTIONS,
    HC1_CIRCUIT_TYPE_OPTIONS,
    HMU_STATUS_CODES,
    HWC_STATUS_OPTIONS,
    LPC_POWER_LIMIT_INACTIVE_SENTINEL,
    MULTI_INPUT_SETTING_OPTIONS,
    MULTI_RELAY_SETTING_CODE_MAP,
    MULTI_RELAY_SETTING_OPTIONS,
    OUTDOOR_CIRCUITS,
    ROOM_ZONE_MAPPING_OPTIONS,
    SENTINEL_HEATING_THRESHOLD,
    SETMODE_HC_MODES,
    SG_READY_STATUS_OPTIONS,
    SYSTEM_OPERATING_STATES,
    VWZIO_SECONDARY_HWC_OPTIONS,
    VWZIO_SECONDARY_STATUS_OPTIONS,
    Z1_STATUS_OPTIONS,
)
from .controller_profiles import get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator

TEMP_DELTA_DEVICE_CLASS = getattr(SensorDeviceClass, "TEMPERATURE_DELTA", None)


@dataclass(frozen=True, kw_only=True)
class SaunierGeniaSensorEntityDescription(SensorEntityDescription):
    """Describe a Saunier Duval eBUSd Sensor entity."""

    device_key: str
    circuit: str
    message: str
    field: str = "value"
    fallback_circuit: str | None = None
    fallback_message: str | None = None
    fallback_field: str | None = None
    is_integer: bool = False
    value_fn: Callable[[SaunierGeniaCoordinator], Any] | None = None
    attr_fn: Callable[[SaunierGeniaCoordinator], dict[str, Any]] | None = None
    requires_wireless_unit: bool = False
    requires_vr70: bool = False
    requires_vr71: bool = False
    requires_ebus_dhw_tank: bool = False
    min_zone: int = 1
    hmux0_only: bool = False
    required_capability: str | None = None
    # Optional override to keep a stable unique_id when the data source changes
    unique_id_suffix: str | None = None


def _get_ebus_bus_health(coord: SaunierGeniaCoordinator) -> str:
    """Return eBUS bus RX/TX health status enum."""
    return coord.get_ebus_bus_health()[0]


def _multi_relay_setting_value(coord: SaunierGeniaCoordinator) -> str | None:
    """Resolve MultiRelaySetting string or raw UIN code (including 4=not_connected, 5=cool on older CSVs)."""
    val_str = coord.get_str(CIRCUIT_BASS3, "MultiRelaySetting", "value")
    if val_str is None:
        return None
    normalized = val_str.strip().lower()
    if normalized in MULTI_RELAY_SETTING_OPTIONS:
        return normalized
    return MULTI_RELAY_SETTING_CODE_MAP.get(normalized)


def _get_ebus_bus_health_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return eBUS bus RX/TX diagnostic attributes."""
    return coord.get_ebus_bus_health()[1]


def _get_ebusd_arbitration_latency_attrs(
    coord: SaunierGeniaCoordinator,
) -> dict[str, Any]:
    """Return exact arbitration micros and symbol latency ms from ebusd info."""
    return {
        "max_arbitration_us": coord._ebus_max_arbitration_us,
        "max_symbol_latency_ms": coord._ebus_max_symbol_latency_ms,
    }


def _format_currenterror_msg(msg: dict[str, Any] | None) -> str | None:
    """Format Currenterror payload (error..error_4), returning 'OK' when all slots are '-' or 0."""
    if not msg:
        return None
    errors: list[str] = []
    for key in ("error", "error_0", "error_1", "error_2", "error_3", "error_4"):
        if key in msg and msg[key] is not None:
            val_str = str(msg[key]).strip()
            if val_str and val_str not in ("-", "0", "65535", "none", "None"):
                errors.append(val_str)
    return ", ".join(errors) if errors else "OK"


def _get_vwzio_error(coord: SaunierGeniaCoordinator) -> str | None:
    """Format vwzio Currenterror (error..error_4), returning 'OK' when all slots are '-' or 0."""
    return _format_currenterror_msg(coord.get_message(CIRCUIT_VWZIO, "Currenterror"))


def _get_monotonic_outdoor_counter(
    coord: SaunierGeniaCoordinator,
    primary_msg: str,
    fallback_msg: str,
    field: str = "value",
) -> int | None:
    """Read a monotonic outdoor counter across RunStats* and HMU D-code aliases without stale shadowing."""
    vals = [
        val
        for circuit, msg in (
            (CIRCUIT_HMUX0, primary_msg),
            (CIRCUIT_HMU, fallback_msg),
        )
        if (val := coord.get_int(circuit, msg, field)) is not None
    ]
    return max(vals) if vals else None


def _get_energy_integral(coord: SaunierGeniaCoordinator) -> int | None:
    """Return the freshest compressor energy integral (°min) across RunDataEnergyIntegral and EnergyIntegral.

    On HMU00 (08.hmu.HW5103.csv), EnergyIntegral (b51a) is polled natively by eBUSd
    (r9;u) while RunDataEnergyIntegral (b509) is r;u. Prefer whichever source has the
    newer live timestamp (live over retained, falling back to message timestamp) so a
    one-shot startup hydration or retained RunDataEnergyIntegral never shadows live
    EnergyIntegral updates (issue #37).
    """
    is_hmu = getattr(coord, "active_outdoor_circuit", None) in (
        CIRCUIT_HMU,
        CIRCUIT_HMU00,
    )
    live_ts_fn = getattr(coord, "get_live_message_timestamp", None)
    msg_ts_fn = getattr(coord, "get_message_timestamp", None)
    candidates: list[tuple[int, float, int, int]] = []
    for circuit, msg, pref in (
        (CIRCUIT_HMUX0, "RunDataEnergyIntegral", 0 if is_hmu else 1),
        (CIRCUIT_HMU, "EnergyIntegral", 1 if is_hmu else 0),
    ):
        val = coord.get_int(circuit, msg, "value")
        if val is None:
            continue
        live_ts = live_ts_fn(circuit, msg) if callable(live_ts_fn) else None
        if isinstance(live_ts, (int, float)):
            candidates.append((2, float(live_ts), pref, val))
            continue
        msg_ts = msg_ts_fn(circuit, msg) if callable(msg_ts_fn) else None
        if isinstance(msg_ts, (int, float)):
            candidates.append((1, float(msg_ts), pref, val))
        else:
            candidates.append((0, 0.0, pref, val))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1], item[2]))[3]


def _get_compressor_hours(coord: SaunierGeniaCoordinator) -> int | None:
    """Return the freshest monotonic total compressor operating hours."""
    return _get_monotonic_outdoor_counter(
        coord, "RunStatsCompressorHours", "CompressorHours"
    )


def _get_compressor_starts(coord: SaunierGeniaCoordinator) -> int | None:
    """Return the freshest monotonic total compressor start count."""
    return _get_monotonic_outdoor_counter(
        coord, "RunStatsCompressorStarts", "CompressorStarts"
    )


def _get_hwc_valve_switches(coord: SaunierGeniaCoordinator) -> int | None:
    """Read DHW 3-way valve switches (0x0bc1), with legacy RunStatsHwcStarts fallback."""
    for circuit, msg in (
        (CIRCUIT_HMUX0, "RunStatsHwcValveSwitches"),
        (CIRCUIT_VWZIO, "RunStatsHwcValveSwitches"),
        (CIRCUIT_HMUX0, "RunStatsHwcStarts"),
        (CIRCUIT_VWZIO, "RunStatsHwcStarts"),
    ):
        val = coord.get_int(circuit, msg, "value")
        if val is not None:
            return val
    return None


def _get_condensate_tray_heater_hours(coord: SaunierGeniaCoordinator) -> int | None:
    """Read condensate tray heater hours (0x0be3), with legacy RunStatsDeiceHours fallback."""
    for circuit, msg in (
        (CIRCUIT_HMUX0, "RunStatsCondensateTrayHeaterHours"),
        (CIRCUIT_HMU, "RunStatsCondensateTrayHeaterHours"),
        (CIRCUIT_HMUX0, "RunStatsDeiceHours"),
        (CIRCUIT_HMU, "RunStatsDeiceHours"),
    ):
        val = coord.get_int(circuit, msg, "value")
        if val is not None:
            return val
    return None


def _get_condensate_tray_heater_switches(coord: SaunierGeniaCoordinator) -> int | None:
    """Read condensate tray heater switches (0x0be4), with legacy RunStatsDeiceStarts fallback."""
    for circuit, msg in (
        (CIRCUIT_HMUX0, "RunStatsCondensateTrayHeaterSwitches"),
        (CIRCUIT_HMU, "RunStatsCondensateTrayHeaterSwitches"),
        (CIRCUIT_HMUX0, "RunStatsDeiceStarts"),
        (CIRCUIT_HMU, "RunStatsDeiceStarts"),
    ):
        val = coord.get_int(circuit, msg, "value")
        if val is not None:
            return val
    return None


def _get_maintenance_date(coord: SaunierGeniaCoordinator) -> date | None:
    """Parse controller MaintenanceDate (DD.MM.YYYY or YYYY-MM-DD) as a date object."""
    raw = coord.get_str(CIRCUIT_BASS3, "MaintenanceDate", "value")
    if not raw:
        return None
    text = raw.strip()
    if "." in text:
        parts = text.split(".")
        if len(parts) == 3:
            try:
                return date(int(parts[2]), int(parts[1]), int(parts[0]))
            except ValueError:
                return None
    if "-" in text:
        parts = text.split("-")
        if len(parts) == 3:
            try:
                return date(int(parts[0]), int(parts[1]), int(parts[2]))
            except ValueError:
                return None
    return None


def _get_vr70_error(coord: SaunierGeniaCoordinator) -> str | None:
    """Format vr_70 Currenterror (error..error_4), returning 'OK' when all slots are '-' or 0."""
    return _format_currenterror_msg(coord.get_message(CIRCUIT_VR70, "Currenterror"))


def _get_vr71_error(coord: SaunierGeniaCoordinator) -> str | None:
    """Format vr_71 Currenterror (error..error_4), returning 'OK' when all slots are '-' or 0."""
    return _format_currenterror_msg(coord.get_message(CIRCUIT_VR71, "Currenterror"))


def _make_zone_actual_desired_getter(
    zone: int,
) -> Callable[[SaunierGeniaCoordinator], float | None]:
    """Return a sentinel-filtered desired room temperature getter for Zone 2 or 3."""

    def _getter(coord: SaunierGeniaCoordinator) -> float | None:
        val = coord.get_float(CIRCUIT_BASS3, f"Z{zone}ActualRoomTempDesired", "value")
        if val is None:
            return None
        op_mode = (
            coord.get_str(CIRCUIT_BASS3, f"Z{zone}OpMode", "value") or ""
        ).lower()
        if op_mode == "off" and val <= SENTINEL_HEATING_THRESHOLD:
            return None
        return round(val, 1)

    return _getter


def _make_zone_room_humidity_getter(
    zone: int,
) -> Callable[[SaunierGeniaCoordinator], float | None]:
    """Return a filtered room humidity getter for Zone 2 or 3."""

    def _getter(coord: SaunierGeniaCoordinator) -> float | None:
        val = coord.get_float(CIRCUIT_BASS3, f"Z{zone}RoomHumidity", "value")
        if val is None or val <= 0.0 or val > 100.0:
            return None
        return round(val, 1)

    return _getter


_ROOM_ZONE_MAPPING_CODE_MAP: dict[str, str] = {
    "0": "none",
    "1": "vrc700",
    "2": "vr91_1",
    "3": "vr91_2",
    "4": "vr91_3",
}


def _make_zone_room_mapping_getter(
    zone: int,
) -> Callable[[SaunierGeniaCoordinator], str | None]:
    """Return normalized room-to-zone thermostat mapping enum for Zone 2 or 3."""

    def _getter(coord: SaunierGeniaCoordinator) -> str | None:
        raw = coord.get_str(CIRCUIT_BASS3, f"Z{zone}RoomZoneMapping", "value")
        if raw is None:
            return None
        cleaned = raw.strip().lower()
        mapped = _ROOM_ZONE_MAPPING_CODE_MAP.get(cleaned, cleaned)
        return mapped if mapped in ROOM_ZONE_MAPPING_OPTIONS else None

    return _getter


def _make_zone_quick_veto_remaining_getter(
    zone: int,
) -> Callable[[SaunierGeniaCoordinator], int | None]:
    """Return remaining Quick Veto minutes getter for Zone 2 or 3."""

    def _getter(coord: SaunierGeniaCoordinator) -> int | None:
        return coord.get_zone_quick_veto_remaining_minutes(zone)

    return _getter


def _build_secondary_zone_sensors(
    zone: int,
) -> tuple[SaunierGeniaSensorEntityDescription, ...]:
    """Generate sensor entity descriptions for heating zone 2 or 3."""
    return (
        SaunierGeniaSensorEntityDescription(
            key=f"z{zone}_room_temp",
            translation_key=f"z{zone}_room_temp",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Z{zone}RoomTemp",
            field="value",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"z{zone}_room_humidity",
            translation_key=f"z{zone}_room_humidity",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Z{zone}RoomHumidity",
            field="value",
            native_unit_of_measurement=PERCENTAGE,
            device_class=SensorDeviceClass.HUMIDITY,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
            value_fn=_make_zone_room_humidity_getter(zone),
            min_zone=zone,
            required_capability="multi_zone_humidity",
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"z{zone}_actual_room_temp_desired",
            translation_key=f"z{zone}_actual_room_temp_desired",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Z{zone}ActualRoomTempDesired",
            field="value",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
            value_fn=_make_zone_actual_desired_getter(zone),
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"hc{zone}_flow_temp",
            translation_key=f"hc{zone}_flow_temp",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Hc{zone}FlowTemp",
            field="value",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"hc{zone}_actual_flow_temp_desired",
            translation_key=f"hc{zone}_actual_flow_temp_desired",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Hc{zone}ActualFlowTempDesired",
            field="value",
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"z{zone}_status",
            translation_key=f"z{zone}_status",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Z{zone}Status",
            field="value",
            device_class=SensorDeviceClass.ENUM,
            options=Z1_STATUS_OPTIONS,
            entity_category=EntityCategory.DIAGNOSTIC,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"hc{zone}_circuit_type",
            translation_key=f"hc{zone}_circuit_type",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Hc{zone}CircuitType",
            field="mctype",
            device_class=SensorDeviceClass.ENUM,
            options=HC1_CIRCUIT_TYPE_OPTIONS,
            entity_category=EntityCategory.DIAGNOSTIC,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"hc{zone}_status",
            translation_key=f"hc{zone}_status",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Hc{zone}Status",
            field="value",
            entity_category=EntityCategory.DIAGNOSTIC,
            is_integer=True,
            entity_registry_enabled_default=False,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"z{zone}_room_zone_mapping",
            translation_key=f"z{zone}_room_zone_mapping",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Z{zone}RoomZoneMapping",
            field="value",
            device_class=SensorDeviceClass.ENUM,
            options=ROOM_ZONE_MAPPING_OPTIONS,
            entity_category=EntityCategory.DIAGNOSTIC,
            value_fn=_make_zone_room_mapping_getter(zone),
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"hc{zone}_heat_curve_adaptation",
            translation_key=f"hc{zone}_heat_curve_adaptation",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Hc{zone}HeatCurveAdaption",
            field="value",
            state_class=SensorStateClass.MEASUREMENT,
            entity_category=EntityCategory.DIAGNOSTIC,
            suggested_display_precision=2,
            entity_registry_enabled_default=False,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"hc{zone}_mixer_movement",
            translation_key=f"hc{zone}_mixer_movement",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Hc{zone}MixerMovement",
            field="value",
            state_class=SensorStateClass.MEASUREMENT,
            entity_category=EntityCategory.DIAGNOSTIC,
            suggested_display_precision=0,
            entity_registry_enabled_default=False,
            min_zone=zone,
        ),
        SaunierGeniaSensorEntityDescription(
            key=f"z{zone}_quick_veto_remaining_time",
            translation_key=f"z{zone}_quick_veto_remaining_time",
            device_key=DEVICE_CLIMATE_CONTROLLER,
            circuit=CIRCUIT_BASS3,
            message=f"Z{zone}QuickVetoEndTime",
            field="value",
            native_unit_of_measurement=UnitOfTime.MINUTES,
            device_class=SensorDeviceClass.DURATION,
            entity_category=EntityCategory.DIAGNOSTIC,
            is_integer=True,
            value_fn=_make_zone_quick_veto_remaining_getter(zone),
            min_zone=zone,
        ),
    )


_INVALID_VR_PROBE_STATES: frozenset[str] = frozenset(
    {
        "cutoff",
        "circuit",
        "error",
        "err",
        "open",
        "short",
        "disconnected",
        "off",
    }
)


def _make_vr71_probe_temp_getter(
    message: str,
    field: str,
) -> Callable[[SaunierGeniaCoordinator], float | None]:
    """Return validated NTC probe temperature for VR 71 (filtering cutoff/circuit and rail sentinels)."""

    def _getter(coord: SaunierGeniaCoordinator) -> float | None:
        msg = coord.get_message(CIRCUIT_VR71, message)
        if not msg:
            return None
        for status_key in (f"{field}_status", f"{field}_sensor", "sensor", "status"):
            st = msg.get(status_key)
            if isinstance(st, str) and st.strip().lower() in _INVALID_VR_PROBE_STATES:
                return None
        raw = msg.get(field)
        if isinstance(raw, dict):
            st = raw.get("sensor") or raw.get("status")
            if isinstance(st, str) and st.strip().lower() in _INVALID_VR_PROBE_STATES:
                return None
            raw = raw.get("temp", raw.get("value"))
        if isinstance(raw, str):
            cleaned = raw.strip()
            if not cleaned or cleaned.lower() in (
                "-",
                "null",
                "none",
                *_INVALID_VR_PROBE_STATES,
            ):
                return None
            if ";" in cleaned:
                tokens = [t.strip() for t in cleaned.split(";")]
                if any(t.lower() in _INVALID_VR_PROBE_STATES for t in tokens[1:]):
                    return None
                cleaned = tokens[0]
            try:
                val: float | None = float(cleaned)
            except (ValueError, TypeError):
                return None
        else:
            val = coord.get_float(CIRCUIT_VR71, message, field)
        if val is None or not math.isfinite(val):
            return None
        # Vaillant D2C temp valid range in 26.vr_71.tsp is [-50, 180] °C;
        # values outside (-50.0, 180.0) are open/shorted NTC rail sentinels.
        if val <= -50.0 or val >= 180.0:
            return None
        return val

    return _getter


_INVALID_VR_PWM_STATES: frozenset[str] = frozenset(
    {
        "cutoff",
        "circuit",
        "error",
        "err",
        "open",
        "short",
        "not_configured",
    }
)


def _make_vr71_pwm_getter(
    pwm_field: str,
    status_field: str,
    legacy_field: str | None = None,
) -> Callable[[SaunierGeniaCoordinator], float | None]:
    """Return a validated PWM duty-cycle getter (0..100 %) for VR 71 S12/S13."""

    def _getter(coord: SaunierGeniaCoordinator) -> float | None:
        msg = coord.get_message(CIRCUIT_VR71, "SensorData2")
        if not isinstance(msg, dict):
            return None
        for sk in (status_field, f"{pwm_field}_status"):
            status_val = msg.get(sk)
            if (
                isinstance(status_val, str)
                and status_val.strip().lower() in _INVALID_VR_PWM_STATES
            ):
                return None
        val = coord.get_float(CIRCUIT_VR71, "SensorData2", pwm_field)
        if val is None and legacy_field is not None:
            val = coord.get_float(CIRCUIT_VR71, "SensorData2", legacy_field)
        if val is None or not math.isfinite(val):
            return None
        # Filter legacy pre-PWM D2C misdecodings (e.g. -895.81 or -2048.0)
        if val < 0.0 or val > 100.0:
            return None
        return val

    return _getter


def _make_vr71_pwm_attrs(
    status_field: str,
) -> Callable[[SaunierGeniaCoordinator], dict[str, Any]]:
    """Return connection status attribute for VR 71 PWM signal terminals S12/S13."""

    def _attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
        status_val = coord.get_str(CIRCUIT_VR71, "SensorData2", status_field)
        if status_val is None:
            return {}
        return {"connection_status": status_val}

    return _attrs


def _build_vr71_sensors() -> tuple[SaunierGeniaSensorEntityDescription, ...]:
    """Generate sensor entity descriptions for the optional VR 71 / FM5 mixer module (26.vr_71)."""
    descs: list[SaunierGeniaSensorEntityDescription] = []
    for s_idx in range(1, 8):
        field_name = f"s{s_idx}"
        descs.append(
            SaunierGeniaSensorEntityDescription(
                key=f"vr71_sensor_s{s_idx}",
                translation_key=f"vr71_sensor_s{s_idx}",
                device_key=DEVICE_MIXER_MODULE,
                circuit=CIRCUIT_VR71,
                message="SensorData1",
                field=field_name,
                native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                device_class=SensorDeviceClass.TEMPERATURE,
                state_class=SensorStateClass.MEASUREMENT,
                suggested_display_precision=1,
                entity_registry_enabled_default=s_idx <= 6,
                value_fn=_make_vr71_probe_temp_getter("SensorData1", field_name),
                requires_vr71=True,
            )
        )
    for field_name in ("s8", "s9", "s10", "s11"):
        descs.append(
            SaunierGeniaSensorEntityDescription(
                key=f"vr71_sensor_{field_name}",
                translation_key=f"vr71_sensor_{field_name}",
                device_key=DEVICE_MIXER_MODULE,
                circuit=CIRCUIT_VR71,
                message="SensorData2",
                field=field_name,
                native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                device_class=SensorDeviceClass.TEMPERATURE,
                state_class=SensorStateClass.MEASUREMENT,
                suggested_display_precision=1,
                entity_registry_enabled_default=False,
                value_fn=_make_vr71_probe_temp_getter("SensorData2", field_name),
                requires_vr71=True,
            )
        )
    # VR 71 terminals S12 & S13 (legacy field sx) are 3-pin PWM signal terminals
    # (status byte + D1C duty cycle %; 100 % = connected & off, 0 % = disconnected).
    for key_suffix, desc_field, pwm_field, status_field, legacy_field in (
        ("s12", "s12", "s12", "status_12", None),
        ("sx", "sx", "s13", "status_13", "sx"),
    ):
        descs.append(
            SaunierGeniaSensorEntityDescription(
                key=f"vr71_sensor_{key_suffix}",
                translation_key=f"vr71_sensor_{key_suffix}",
                device_key=DEVICE_MIXER_MODULE,
                circuit=CIRCUIT_VR71,
                message="SensorData2",
                field=desc_field,
                native_unit_of_measurement=PERCENTAGE,
                state_class=SensorStateClass.MEASUREMENT,
                suggested_display_precision=1,
                entity_registry_enabled_default=False,
                value_fn=_make_vr71_pwm_getter(pwm_field, status_field, legacy_field),
                attr_fn=_make_vr71_pwm_attrs(status_field),
                requires_vr71=True,
            )
        )
    for mc_idx in (1, 2, 3):
        enabled = mc_idx <= 2
        descs.extend(
            [
                SaunierGeniaSensorEntityDescription(
                    key=f"vr71_mc{mc_idx}_flow_temp_desired",
                    translation_key=f"vr71_mc{mc_idx}_flow_temp_desired",
                    device_key=DEVICE_MIXER_MODULE,
                    circuit=CIRCUIT_VR71,
                    message=f"Mc{mc_idx}Operation",
                    field="flowtempdesired",
                    native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                    device_class=SensorDeviceClass.TEMPERATURE,
                    state_class=SensorStateClass.MEASUREMENT,
                    suggested_display_precision=1,
                    entity_registry_enabled_default=enabled,
                    requires_vr71=True,
                ),
                SaunierGeniaSensorEntityDescription(
                    key=f"vr71_mc{mc_idx}_mixer_position",
                    translation_key=f"vr71_mc{mc_idx}_mixer_position",
                    device_key=DEVICE_MIXER_MODULE,
                    circuit=CIRCUIT_VR71,
                    message=f"Mc{mc_idx}Operation",
                    field="mixer",
                    native_unit_of_measurement=PERCENTAGE,
                    state_class=SensorStateClass.MEASUREMENT,
                    is_integer=True,
                    entity_registry_enabled_default=enabled,
                    requires_vr71=True,
                ),
            ]
        )
    descs.append(
        SaunierGeniaSensorEntityDescription(
            key="vr71_current_error",
            translation_key="vr71_current_error",
            device_key=DEVICE_MIXER_MODULE,
            circuit=CIRCUIT_VR71,
            message="Currenterror",
            field="error",
            entity_category=EntityCategory.DIAGNOSTIC,
            value_fn=_get_vr71_error,
            requires_vr71=True,
        )
    )
    return tuple(descs)


def _get_outdoor_error(coord: SaunierGeniaCoordinator) -> str | None:
    """Format outdoor unit Currenterror (error..error_4), returning 'OK' when all slots are '-' or 0."""
    for circuit in OUTDOOR_CIRCUITS:
        msg = coord.get_message(circuit, "Currenterror")
        if msg:
            return _format_currenterror_msg(msg)
    return None


def _get_controller_error(coord: SaunierGeniaCoordinator) -> str | None:
    """Format climate controller Currenterror (error..error_4), returning 'OK' when all slots are '-' or 0."""
    for circuit in getattr(coord, "controller_circuits", CONTROLLER_CIRCUITS):
        msg = coord.get_message(circuit, "Currenterror")
        if msg:
            return _format_currenterror_msg(msg)
    return None


def _is_hydraulic_cooling_active(coord: SaunierGeniaCoordinator) -> bool:
    """Return True only when active cooling is running (never on CoolingReleaseStatus alone).

    CoolingReleaseStatus is the hardware cooling-season authorization flag, which can
    stay 'on' year-round even during winter heating while Z1OpModeCooling is 'off'.
    """
    sys_state = coord.get_str(CIRCUIT_BASS3, "SystemOperatingState", "value")
    if isinstance(sys_state, str):
        s_low = sys_state.strip().lower()
        if s_low == "cooling":
            return True
        if s_low == "heating":
            return False

    bc_cool = coord.get_str(CIRCUIT_BROADCAST, "CoolingStatus", "status")
    if isinstance(bc_cool, str) and bc_cool.strip().lower() in ("on", "1", "true"):
        return True

    for out_circuit in (CIRCUIT_HMUX0, CIRCUIT_HMU):
        pwr_status = coord.get_str(out_circuit, "PowerStatus", "status")
        if isinstance(pwr_status, str):
            p_low = pwr_status.strip().lower()
            if p_low == "cooling":
                return True
            if p_low == "heating":
                return False
        hmu_code = coord.get_str(out_circuit, "HMUStatusCode", "status")
        if isinstance(hmu_code, str):
            h_low = hmu_code.strip().lower()
            if h_low.startswith("cool_"):
                return True
            if h_low.startswith("heat_"):
                return False

    is_cooling_fn = getattr(coord, "is_cooling_active", None)
    if callable(is_cooling_fn):
        res = is_cooling_fn(1)
        if isinstance(res, bool):
            return res
    return False


def _get_vwzio_secondary_status(coord: SaunierGeniaCoordinator) -> str | None:
    """Return secondary circuit pump / heating state from vwzio in human-readable enum."""
    # 1. Explicit active special states from Status01.pumpstate (venting/overrun)
    pumpstate = coord.get_str(CIRCUIT_VWZIO, "Status01", "pumpstate")
    p_lower = pumpstate.lower().strip() if isinstance(pumpstate, str) else None
    if p_lower in ("venting", "8"):
        return "venting"
    if p_lower in ("overrun", "2"):
        return "overrun"

    # 2. Modern decoded SecondaryCircuitStatus (b512 0f) — takes priority over
    #    Status01.pumpstate=="off", because VWZIO firmware leaves Status01 byte 6
    #    at 0x00 during normal heating and DHW operation.
    #    pump_mode bit 0 = secondary circuit pump (MA1), bit 1 = DHW circulation pump
    #    valve_mode 1 = heating, 2 = DHW (3-way diverter valve UV1)
    raw_pm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "pump_mode")
    raw_vm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "valve_mode")
    pump_mode = (
        raw_pm if isinstance(raw_pm, int) and not isinstance(raw_pm, bool) else None
    )
    valve_mode = (
        raw_vm if isinstance(raw_vm, int) and not isinstance(raw_vm, bool) else None
    )
    if pump_mode is not None or valve_mode is not None:
        if valve_mode == 2:
            return "dhw"
        if pump_mode is not None and (pump_mode & 0x01) != 0:
            return "cooling" if _is_hydraulic_cooling_active(coord) else "heating"
        return "standby"

    # 3. Fallback: Status01 pumpstate (legacy / VWZ00)
    if p_lower is not None:
        if p_lower in ("off", "0"):
            return "standby"
        if p_lower in ("hwc", "4"):
            return "dhw"
        if p_lower in ("on", "1"):
            return "cooling" if _is_hydraulic_cooling_active(coord) else "heating"

    # 4. Fallback: inspect byte 0 of legacy SecondaryCircuitStatus (HEX:7)
    val = coord.get_str(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "status")
    if val is not None:
        parts = val.strip().split()
        if parts:
            try:
                b0 = int(parts[0], 16)
                if b0 >= 0x20:
                    return (
                        "cooling" if _is_hydraulic_cooling_active(coord) else "heating"
                    )
                return "standby"
            except ValueError:
                pass

    # 5. Last fallback: Hc1..Hc<n>PumpStatus from regulator
    raw_hc = getattr(coord, "heating_circuits", 1)
    hc_count = (
        max(1, min(3, raw_hc))
        if isinstance(raw_hc, int) and not isinstance(raw_hc, bool)
        else 1
    )
    pump_vals = [
        coord.get_int(CIRCUIT_BASS3, f"Hc{z}PumpStatus", "value")
        for z in range(1, hc_count + 1)
    ]
    if any(p == 1 for p in pump_vals):
        return "heating"
    if any(p == 0 for p in pump_vals):
        return "standby"

    return None


def _get_vwzio_secondary_attrs(
    coord: SaunierGeniaCoordinator,
) -> dict[str, Any]:
    """Return extra attributes for vwzio secondary circuit status."""
    msg = coord.get_message(CIRCUIT_VWZIO, "SecondaryCircuitStatus") or {}
    status01 = coord.get_message(CIRCUIT_VWZIO, "Status01") or {}
    raw_pm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "pump_mode")
    raw_vm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "valve_mode")
    pump_mode = (
        raw_pm if isinstance(raw_pm, int) and not isinstance(raw_pm, bool) else None
    )
    valve_mode = (
        raw_vm if isinstance(raw_vm, int) and not isinstance(raw_vm, bool) else None
    )
    attrs: dict[str, Any] = {
        "pump_mode": pump_mode,
        "valve_mode": valve_mode,
        "secondary_pump_active": (
            bool(pump_mode & 0x01) if pump_mode is not None else None
        ),
        "dhw_circulation_pump_active": (
            bool(pump_mode & 0x02) if pump_mode is not None else None
        ),
        "valve_position": (
            "dhw" if valve_mode == 2 else "heating" if valve_mode == 1 else None
        ),
        "valvestate": msg.get("valvestate"),
        "secondary_pump_status": msg.get("secondary_pump_status"),
        "raw_status": msg.get("status"),
        "pumpstate": status01.get("pumpstate"),
        "flow_temp": status01.get("flow_temp", status01.get("temp")),
        "return_temp": status01.get("return_temp", status01.get("temp_1")),
        "storage_temp": status01.get(
            "storage_temp", status01.get("temp_4", msg.get("storage_temp"))
        ),
    }
    val = msg.get("status")
    if val and isinstance(val, str):
        parts = val.strip().split()
        if len(parts) >= 2:
            try:
                b0 = int(parts[0], 16)
                b1 = int(parts[1], 16)
                attrs["raw_int16"] = b0 + (b1 << 8)
            except ValueError:
                pass
    return {k: v for k, v in attrs.items() if v is not None}


def _get_vwzio_secondary_hwc_status(coord: SaunierGeniaCoordinator) -> str | None:
    """Return secondary circuit DHW state."""
    # 1. First priority: modern decoded SecondaryCircuitStatus.valve_mode (1=heating, 2=DHW)
    raw_vm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "valve_mode")
    valve_mode = (
        raw_vm if isinstance(raw_vm, int) and not isinstance(raw_vm, bool) else None
    )
    if valve_mode is not None:
        if valve_mode == 2:
            return "dhw"
        if valve_mode in (0, 1):
            return "standby"

    # 2. Second priority: Status01 pumpstate (legacy / VWZ00 fallback)
    pumpstate = coord.get_str(CIRCUIT_VWZIO, "Status01", "pumpstate")
    if pumpstate is not None:
        p_lower = pumpstate.lower().strip()
        if p_lower in ("hwc", "4"):
            return "dhw"
        if p_lower in ("off", "0", "on", "1", "overrun", "2", "venting", "8"):
            return "standby"

    # 3. Third priority: legacy pre-v1.4.1 SecondaryCircuitStatusHwc (HEX:7)
    msg = coord.get_str(CIRCUIT_VWZIO, "SecondaryCircuitStatusHwc", "status")
    if msg:
        msg_clean = msg.strip()
        if msg_clean.upper().startswith("ERR:"):
            return None
        parts = msg_clean.split()
        if parts:
            try:
                b0 = int(parts[0], 16)
                return "dhw" if b0 >= 0x20 else "standby"
            except ValueError:
                token_lower = parts[0].lower()
                if token_lower in ("dhw", "hwc", "on"):
                    return "dhw"
        return "standby"
    return None


def _get_vwzio_secondary_hwc_attrs(
    coord: SaunierGeniaCoordinator,
) -> dict[str, Any]:
    """Return extra attributes for vwzio secondary circuit DHW status."""
    msg = coord.get_message(CIRCUIT_VWZIO, "SecondaryCircuitStatus") or {}
    legacy_msg = coord.get_message(CIRCUIT_VWZIO, "SecondaryCircuitStatusHwc") or {}
    raw_vm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "valve_mode")
    raw_pm = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "pump_mode")
    valve_mode = (
        raw_vm if isinstance(raw_vm, int) and not isinstance(raw_vm, bool) else None
    )
    pump_mode = (
        raw_pm if isinstance(raw_pm, int) and not isinstance(raw_pm, bool) else None
    )
    attrs: dict[str, Any] = {
        "valve_mode": valve_mode,
        "valve_position": (
            "dhw" if valve_mode == 2 else "heating" if valve_mode == 1 else None
        ),
        "pump_mode": pump_mode,
        "raw_status": legacy_msg.get("status") or msg.get("status"),
    }
    return {k: v for k, v in attrs.items() if v is not None}


_SG_READY_CODE_TO_STATE: dict[int, str] = {
    0: "normal",
    1: "pv_boost",
    2: "evu_lock",
    3: "evu_lock_pv_boost",
}
_SG_READY_NAME_TO_CODE: dict[str, int] = {
    "normal": 0,
    "0": 0,
    "pv_boost": 1,
    "1": 1,
    "evu_lock": 2,
    "2": 2,
    "evu_lock_pv_boost": 3,
    "3": 3,
}
_SG_READY_CODE_TO_BWP_STATE: dict[int, int] = {
    0: 2,  # SG Ready State 2: Normal operation
    1: 3,  # SG Ready State 3: Recommendation / PV boost (ME active)
    2: 1,  # SG Ready State 1: Utility lockout (EVU / S21 active)
    3: 4,  # SG Ready State 4: Both contacts active (EVU overrides ME on Vaillant)
}


def _resolve_vwzio_sg_ready_code(coord: SaunierGeniaCoordinator) -> int | None:
    """Resolve the 2-bit SG Ready / EVU contact bitmask from 76.vwzio b5 12 0f."""
    # 1. Preferred: decoded sg_ready_status field from modern 76.vwzio*.csv
    raw = coord.get_str(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "sg_ready_status")
    if raw is not None:
        key = raw.strip().lower()
        if key in _SG_READY_NAME_TO_CODE:
            return _SG_READY_NAME_TO_CODE[key]

    # 2. Backward-compatible fallback: byte 2 of legacy HEX:7 SecondaryCircuitStatus*
    best_code: int | None = None
    best_ts: float = -1.0
    for msg_name in (
        "SecondaryCircuitStatus",
        "SecondaryCircuitStatusStandby",
        "SecondaryCircuitStatusHwc",
        "SecondaryCircuitStatus03",
    ):
        hex_str = coord.get_str(CIRCUIT_VWZIO, msg_name, "status")
        if not hex_str:
            continue
        parts = hex_str.strip().split()
        if len(parts) < 3:
            continue
        try:
            b2 = int(parts[2], 16)
        except ValueError:
            continue
        if b2 not in _SG_READY_CODE_TO_STATE:
            continue
        ts = coord.get_message_timestamp(CIRCUIT_VWZIO, msg_name) or 0.0
        if best_code is None or ts >= best_ts:
            best_code = b2
            best_ts = ts
    return best_code


def _get_vwzio_sg_ready_status(coord: SaunierGeniaCoordinator) -> str | None:
    """Return live SG Ready / EVU contact state from passive 76.vwzio b5 12 0f frames."""
    code = _resolve_vwzio_sg_ready_code(coord)
    if code is None:
        return None
    return _SG_READY_CODE_TO_STATE.get(code)


def _get_vwzio_sg_ready_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return SG Ready contact breakdown and MultiInputSetting configuration."""
    attrs: dict[str, Any] = {}
    code = _resolve_vwzio_sg_ready_code(coord)
    if code is not None:
        attrs["sg_ready_state"] = _SG_READY_CODE_TO_BWP_STATE[code]
        attrs["me_pv_contact"] = bool(code & 0x01)
        attrs["evu_lock_contact"] = bool(code & 0x02)
    multi_input = coord.get_str(CIRCUIT_BASS3, "MultiInputSetting", "value")
    if multi_input is not None:
        attrs["multi_input_setting"] = multi_input
    return attrs


def _read_lpc_parts(
    coord: SaunierGeniaCoordinator, message: str, field: str
) -> tuple[float | None, float | None]:
    """Read an LPC (§14a EnWG / EEBUS b531) field from outdoor unit (08) and hydraulic interface (76)."""
    outdoor = coord.get_float(CIRCUIT_HMUX0, message, field)
    if outdoor is None:
        outdoor = coord.get_float(CIRCUIT_HMU, message, field)
    hydraulic = coord.get_float(CIRCUIT_VWZIO, message, field)
    return outdoor, hydraulic


def _is_lpc_limit_active(val: float | None) -> bool:
    """Return True when a single device LPC limit is a valid active cap (below 655350 W sentinel)."""
    return val is not None and 0 <= val < LPC_POWER_LIMIT_INACTIVE_SENTINEL


def _get_lpc_power_limit(coord: SaunierGeniaCoordinator) -> float | None:
    """Return combined active §14a EnWG load power limit in W, or None when inactive (655350 W).

    Vaillant/Saunier Duval EEBUS gateways split the total §14a EnWG budget across both
    electric consumers independently: outdoor unit (`08` hmu/hmux0) and hydraulic station
    backup heater (`76` vwzio). For example, a 1500 W limit is sent as 1500 W to `08` and
    0 W to `76`. Summing active limits yields the true system-wide cap while returning None
    when all reporting devices hold the 655350 W (0xFFFF) inactive sentinel.
    """
    outdoor, hydraulic = _read_lpc_parts(coord, "LpcPowerLimit", "value")
    active_values = [
        val
        for val in (outdoor, hydraulic)
        if val is not None and _is_lpc_limit_active(val)
    ]
    if not active_values:
        return None
    return round(sum(active_values), 1)


def _get_lpc_nominal_range_summary(
    coord: SaunierGeniaCoordinator,
) -> tuple[float | None, float | None, dict[str, Any]]:
    """Return combined (min_w, max_w, per-device attrs) from LpcNominalPowerRange."""
    out_min, hyd_min = _read_lpc_parts(coord, "LpcNominalPowerRange", "min_power")
    out_max, hyd_max = _read_lpc_parts(coord, "LpcNominalPowerRange", "max_power")

    attrs: dict[str, Any] = {}
    if out_min is not None and out_min >= 0:
        attrs["outdoor_unit_nominal_min_w"] = round(out_min, 1)
    if out_max is not None and out_max >= 0:
        attrs["outdoor_unit_nominal_max_w"] = round(out_max, 1)
    if hyd_min is not None and hyd_min >= 0:
        attrs["hydraulic_interface_nominal_min_w"] = round(hyd_min, 1)
    if hyd_max is not None and hyd_max >= 0:
        attrs["hydraulic_interface_nominal_max_w"] = round(hyd_max, 1)

    valid_mins = [v for v in (out_min, hyd_min) if v is not None and v >= 0]
    valid_maxs = [v for v in (out_max, hyd_max) if v is not None and v >= 0]
    total_min = round(sum(valid_mins), 1) if valid_mins else None
    total_max = round(sum(valid_maxs), 1) if valid_maxs else None
    if total_min is not None:
        attrs["nominal_min_power_w"] = total_min
    if total_max is not None:
        attrs["nominal_max_power_w"] = total_max
    return total_min, total_max, attrs


def _get_lpc_power_limit_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return §14a EnWG LPC active flag, per-device breakdown, gateway signal, and nominal range."""
    attrs: dict[str, Any] = {}
    outdoor, hydraulic = _read_lpc_parts(coord, "LpcPowerLimit", "value")
    out_active = _is_lpc_limit_active(outdoor)
    hyd_active = _is_lpc_limit_active(hydraulic)

    if (outdoor is not None and outdoor >= 0) or (
        hydraulic is not None and hydraulic >= 0
    ):
        attrs["lpc_active"] = out_active or hyd_active
    if outdoor is not None and outdoor >= 0:
        attrs["outdoor_unit_limit_w"] = round(outdoor, 1) if out_active else None
        attrs["outdoor_unit_raw_w"] = round(outdoor, 1)
    if hydraulic is not None and hydraulic >= 0:
        attrs["hydraulic_interface_limit_w"] = (
            round(hydraulic, 1) if hyd_active else None
        )
        attrs["hydraulic_interface_raw_w"] = round(hydraulic, 1)

    gw_signal = coord.get_str(CIRCUIT_BASS3, "GatewayLpcSignal", "value")
    if gw_signal is not None:
        attrs["gateway_lpc_signal"] = gw_signal.lower()

    _, _, range_attrs = _get_lpc_nominal_range_summary(coord)
    attrs.update(range_attrs)
    return attrs


def _get_lpc_nominal_max_power(coord: SaunierGeniaCoordinator) -> float | None:
    """Return combined §14a EnWG LPC maximum / failsafe nominal power in W."""
    _, total_max, _ = _get_lpc_nominal_range_summary(coord)
    return total_max


def _get_lpc_nominal_max_power_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return §14a EnWG LPC minimum and maximum nominal power attributes."""
    _, _, attrs = _get_lpc_nominal_range_summary(coord)
    return attrs


def _get_broadcast_datetime(coord: SaunierGeniaCoordinator) -> str | None:
    """Combine Broadcast/Vdatetime date and time."""
    msg = coord.get_message(CIRCUIT_BROADCAST, "Vdatetime")
    if not msg:
        msg = coord.get_message(CIRCUIT_BROADCAST, "Datetime")
    if not msg:
        return None
    date_val = msg.get("date")
    time_val = msg.get("time")
    if date_val and time_val:
        return f"{date_val} {time_val}"
    return str(date_val or time_val) if (date_val or time_val) else None


def _get_z1_actual_desired_filtered(
    coord: SaunierGeniaCoordinator,
) -> float | None:
    """Return Z1ActualRoomTempDesired filtering the 5.0°C off/setback sentinel."""
    val = coord.get_float(CIRCUIT_BASS3, "Z1ActualRoomTempDesired", "value")
    if val is None:
        return None
    if val <= SENTINEL_HEATING_THRESHOLD:
        op_mode = (coord.get_str(CIRCUIT_BASS3, "Z1OpMode", "value") or "").lower()
        if op_mode != "day":
            return None
    return round(val, 2)


def _get_system_water_pressure(coord: SaunierGeniaCoordinator) -> float | None:
    """Return hydraulic water pressure (bar) with full fallback chain.

    Chain:
    1. 15/WaterPressure (press on VRC 720, value on VRC 700)
    2. 08/FlowPressure.value (HMU b5 1a)
    3. 08/RunDataWaterPressure.value (HMUX0 / HMU b5 09, e.g. HMU00 SW=0902)
    4. 08/Status07.pressure (HMU b5 11 display state)
    5. 76/RunDataWaterPressure.value (VWZIO b5 09)
    6. 76/SecondaryCircuitStatus.pressure (VWZIO b5 12 0f)
    7. 76/StationState.pressure (VWZIO b5 12 0f0613)
    """
    for field in ("press", "value"):
        pressure = coord.get_float(CIRCUIT_BASS3, "WaterPressure", field)
        if pressure is not None:
            return round(pressure, 2)
    for message, field in (
        ("FlowPressure", "value"),
        ("RunDataWaterPressure", "value"),
        ("Status07", "pressure"),
    ):
        for circuit in (CIRCUIT_HMUX0, CIRCUIT_HMU):
            pressure = coord.get_float(circuit, message, field)
            if pressure is not None:
                return round(pressure, 2)
    for message, field in (
        ("RunDataWaterPressure", "value"),
        ("SecondaryCircuitStatus", "pressure"),
        ("StationState", "pressure"),
    ):
        pressure = coord.get_float(CIRCUIT_VWZIO, message, field)
        if pressure is not None:
            return round(pressure, 2)
    return None


def _get_wireless_room_target_temp(coord: SaunierGeniaCoordinator) -> float | None:
    """Return Zone 1 manual/day heating setpoint mirrored for the wireless room unit."""
    profile = get_coordinator_profile(coord)
    return coord.get_float(
        CIRCUIT_BASS3, profile.heating_manual_temp_message(1), "value"
    )


def _get_z1_room_humidity(coord: SaunierGeniaCoordinator) -> float | None:
    """Return Zone 1 relative room humidity (%) if within valid physical bounds (0 < RH <= 100)."""
    val = coord.get_float(CIRCUIT_BASS3, "Z1RoomHumidity", "value")
    if val is None or val <= 0.0 or val > 100.0:
        return None
    return round(val, 1)


def _get_live_cop_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return last_active_cop attribute for calculated_live_cop."""
    return {"last_active_cop": coord.last_active_cop}


def _get_compressor_modulation(coord: SaunierGeniaCoordinator) -> float | None:
    """Return true compressor modulation (%) from StateCompressor.

    In b511 00 (StateCompressor), byte 3 ('modulation') is Vaillant's
    modulationValue1 (exact match to b51a ff3225 in 0.5 % steps, 0..200 raw ->
    0.0..100.0 %), while byte 8 (the 4th byte of state_bytes) is modulationValue2
    (Status07 relative compressor load, which tracks modulation closely on HMUX0
    HW=0504 but diverges during ramps on HMU00 HW=5103).

    Modern CSVs expose 'mode_flags' (and lack legacy 'comp_speed'), so prefer
    byte 3 ('modulation') there and fall back to state_bytes[3] / 2.0 for legacy
    CSVs where 'modulation' was mistakenly mapped to byte 4 (mode bitmask).
    """
    sc_msg = coord.get_message(CIRCUIT_HMUX0, "StateCompressor") or {}
    if "mode_flags" in sc_msg or (
        "comp_speed" not in sc_msg and "modulation" in sc_msg
    ):
        mod = coord.get_float(CIRCUIT_HMUX0, "StateCompressor", "modulation")
        if mod is not None:
            return mod
    state_bytes = coord.get_str(CIRCUIT_HMUX0, "StateCompressor", "state_bytes")
    if state_bytes:
        parts = state_bytes.strip().split()
        if len(parts) >= 4:
            try:
                return int(parts[3], 16) / 2.0
            except ValueError:
                pass
    return coord.get_float(CIRCUIT_HMUX0, "StateCompressor", "modulation")


def _get_subcooling(coord: SaunierGeniaCoordinator) -> float | None:
    """Return condenser subcooling (K), preferring direct D.375 SubcoolingTemp over derived diff."""
    direct = coord.get_float(CIRCUIT_HMUX0, "SubcoolingTemp", "value")
    if direct is None:
        direct = coord.get_float(CIRCUIT_HMU, "SubcoolingTemp", "value")
    if direct is not None:
        return round(direct, 2)
    t_cond = coord.get_float(CIRCUIT_HMUX0, "RunDataCondensationTemp", "value")
    if t_cond is None:
        t_cond = coord.get_float(CIRCUIT_HMU, "RunDataCondensationTemp", "value")
    t_liquid = coord.get_float(CIRCUIT_HMUX0, "RunDataCondensateTemp", "value")
    if t_liquid is None:
        t_liquid = coord.get_float(CIRCUIT_HMU, "RunDataCondensateTemp", "value")
    if t_cond is not None and t_liquid is not None:
        return round(t_cond - t_liquid, 2)
    return None


def _get_monotonic_outdoor_runtime_hours(
    coord: SaunierGeniaCoordinator,
    primary_msg: str,
    fallback_msg: str,
) -> float | None:
    """Return freshest monotonic compressor mode operating hours from minutes without stale shadowing."""
    vals = [
        val
        for circuit, msg in (
            (CIRCUIT_HMUX0, primary_msg),
            (CIRCUIT_HMU, fallback_msg),
        )
        if (val := coord.get_float(circuit, msg, "runtime")) is not None
    ]
    return round(max(vals) / 60.0, 1) if vals else None


def _get_compressor_hc_hours(coord: SaunierGeniaCoordinator) -> float | None:
    """Return compressor heating operating hours from minutes."""
    return _get_monotonic_outdoor_runtime_hours(
        coord, "RunStatsCompressorHc", "CompressorHc"
    )


def _get_compressor_hc_starts(coord: SaunierGeniaCoordinator) -> int | None:
    """Return freshest monotonic compressor heating start count."""
    return _get_monotonic_outdoor_counter(
        coord, "RunStatsCompressorHc", "CompressorHc", "cycles"
    )


def _get_compressor_hwc_hours(coord: SaunierGeniaCoordinator) -> float | None:
    """Return compressor DHW operating hours from minutes."""
    return _get_monotonic_outdoor_runtime_hours(
        coord, "RunStatsCompressorHwc", "CompressorHwc"
    )


def _get_compressor_hwc_starts(coord: SaunierGeniaCoordinator) -> int | None:
    """Return freshest monotonic compressor DHW start count."""
    return _get_monotonic_outdoor_counter(
        coord, "RunStatsCompressorHwc", "CompressorHwc", "cycles"
    )


def _get_compressor_cool_hours(coord: SaunierGeniaCoordinator) -> float | None:
    """Return compressor cooling operating hours from minutes."""
    return _get_monotonic_outdoor_runtime_hours(
        coord, "RunStatsCompressorCool", "CompressorCool"
    )


def _get_compressor_cool_starts(coord: SaunierGeniaCoordinator) -> int | None:
    """Return freshest monotonic compressor cooling start count."""
    return _get_monotonic_outdoor_counter(
        coord, "RunStatsCompressorCool", "CompressorCool", "cycles"
    )


def _get_hydraulic_heater_hc_hours(coord: SaunierGeniaCoordinator) -> float | None:
    """Return immersion heater heating operating hours from minutes."""
    mins = coord.get_float(CIRCUIT_VWZIO, "RunStatsHeaterHc", "runtime")
    return round(mins / 60.0, 1) if mins is not None else None


def _get_hydraulic_heater_hwc_hours(coord: SaunierGeniaCoordinator) -> float | None:
    """Return immersion heater DHW operating hours from minutes."""
    mins = coord.get_float(CIRCUIT_VWZIO, "RunStatsHeaterHwc", "runtime")
    return round(mins / 60.0, 1) if mins is not None else None


def _get_electric_power(coord: SaunierGeniaCoordinator) -> float | None:
    """Return instantaneous electrical power consumption (W).

    Uses whichever of RunDataElectricPowerConsumption (active r1 poll) or
    PowerStatus (passive 60s poll) has the newer timestamp.
    """
    return coord.get_instantaneous_electric_power()


def _get_thermal_hc_wh(coord: SaunierGeniaCoordinator) -> float | None:
    """Return cumulative heating thermal energy delivered in Wh.

    Uses coordinator.get_outdoor_thermal_energy_wh('hc') (direct b516 PrEnergyThermalHc,
    b516 EnvYield+Electric derivation on HMU00 firmwares where PrEnergyThermal* stays 0,
    or legacy kWh fallback on non-b516 HMU/HMU00).
    """
    return coord.get_outdoor_thermal_energy_wh("hc")


def _get_thermal_hwc_wh(coord: SaunierGeniaCoordinator) -> float | None:
    """Return cumulative DHW thermal energy delivered in Wh.

    Uses coordinator.get_outdoor_thermal_energy_wh('hwc') (direct b516 PrEnergyThermalHwc,
    b516 EnvYield+Electric derivation on HMU00 firmwares where PrEnergyThermal* stays 0,
    or legacy kWh fallback on non-b516 HMU/HMU00).
    """
    return coord.get_outdoor_thermal_energy_wh("hwc")


def _get_thermal_cool_wh(coord: SaunierGeniaCoordinator) -> float | None:
    """Return cumulative cooling energy extracted in Wh.

    Uses coordinator.get_outdoor_thermal_energy_wh('cool') (direct b516 PrEnergyThermalCool,
    b516 EnvYieldCool derivation on HMU00 firmwares where PrEnergyThermalCool stays 0,
    or legacy YieldCooling kWh fallback on non-b516 HMU/HMU00).
    """
    return coord.get_outdoor_thermal_energy_wh("cool")


def _should_use_legacy_hmu_yield(coord: SaunierGeniaCoordinator) -> bool:
    """Return True when legacy HMU kWh yield fallback is safe to emit."""
    if coord.active_outdoor_circuit not in (CIRCUIT_HMU, CIRCUIT_HMU00):
        return False
    suppress_fn = getattr(coord, "should_suppress_legacy_hmu_energy_fallback", None)
    return not (callable(suppress_fn) and suppress_fn())


def _get_env_yield_hc_wh(coord: SaunierGeniaCoordinator) -> float | None:
    """Return cumulative heating environmental energy yield in Wh.

    Prefers direct b516 PrEnergyEnvYieldHc (Wh) on HMUX0 and HMU00 HW5103,
    falling back to YieldHc (kWh -> Wh) on legacy HMU/HMU00.
    """
    wh = coord.get_float(CIRCUIT_HMUX0, "PrEnergyEnvYieldHc", "energy")
    if wh is not None:
        return round(wh, 1)
    if _should_use_legacy_hmu_yield(coord):
        kwh = coord.get_float(CIRCUIT_HMU, "YieldHc", "value")
        return round(kwh * 1000.0, 1) if kwh is not None else None
    return None


def _get_env_yield_hwc_wh(coord: SaunierGeniaCoordinator) -> float | None:
    """Return cumulative DHW environmental energy yield in Wh.

    Prefers direct b516 PrEnergyEnvYieldHwc (Wh) on HMUX0 and HMU00 HW5103,
    falling back to YieldHwc (kWh -> Wh) on legacy HMU/HMU00.
    """
    wh = coord.get_float(CIRCUIT_HMUX0, "PrEnergyEnvYieldHwc", "energy")
    if wh is not None:
        return round(wh, 1)
    if _should_use_legacy_hmu_yield(coord):
        kwh = coord.get_float(CIRCUIT_HMU, "YieldHwc", "value")
        return round(kwh * 1000.0, 1) if kwh is not None else None
    return None


def _get_env_yield_cool_wh(coord: SaunierGeniaCoordinator) -> float | None:
    """Return cumulative cooling environmental energy yield in Wh.

    Prefers direct b516 PrEnergyEnvYieldCool (Wh) on HMUX0 and HMU00 HW5103,
    falling back to YieldCooling (kWh -> Wh) on legacy HMU/HMU00.
    """
    wh = coord.get_float(CIRCUIT_HMUX0, "PrEnergyEnvYieldCool", "energy")
    if wh is not None:
        return round(wh, 1)
    if _should_use_legacy_hmu_yield(coord):
        kwh = coord.get_float(CIRCUIT_HMU, "YieldCooling", "value")
        return round(kwh * 1000.0, 1) if kwh is not None else None
    return None


SENSOR_DESCRIPTIONS: tuple[SaunierGeniaSensorEntityDescription, ...] = (
    # =========================================================================
    # B) Outdoor Unit Sensors (08.hmux0 -> DEVICE_OUTDOOR_UNIT)
    # =========================================================================
    SaunierGeniaSensorEntityDescription(
        key="hmu_status_code",
        translation_key="hmu_status_code",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="HMUStatusCode",
        field="status",
        device_class=SensorDeviceClass.ENUM,
        options=HMU_STATUS_CODES,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hmu_current_error",
        translation_key="hmu_current_error",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="Currenterror",
        field="error",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="Currenterror",
        fallback_field="error",
        value_fn=_get_outdoor_error,
    ),
    SaunierGeniaSensorEntityDescription(
        key="electric_power_consumption",
        translation_key="electric_power_consumption",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataElectricPowerConsumption",
        field="power",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="PowerStatus",
        fallback_field="power",
        unique_id_suffix="hmux0_rundataelectricpowerconsumption_power",
        value_fn=_get_electric_power,
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_thermal_power",
        translation_key="calculated_thermal_power",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_THERMAL_POWER,
        field="value",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_delta_t",
        translation_key="calculated_delta_t",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_DELTA_T,
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=TEMP_DELTA_DEVICE_CLASS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_live_cop",
        translation_key="calculated_live_cop",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_LIVE_COP,
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        attr_fn=_get_live_cop_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_hc_cop",
        translation_key="calculated_hc_cop",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_HC_COP,
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_hwc_cop",
        translation_key="calculated_hwc_cop",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_HWC_COP,
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_cool_eer",
        translation_key="calculated_cool_eer",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_COOL_EER,
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_global_efficiency",
        translation_key="calculated_global_efficiency",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_GLOBAL_EFFICIENCY,
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_system_total_energy",
        translation_key="calculated_system_total_energy",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_SYSTEM_TOTAL_ENERGY,
        field="value",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_heating_total_energy",
        translation_key="calculated_heating_total_energy",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_HEATING_TOTAL_ENERGY,
        field="value",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="calculated_dhw_total_energy",
        translation_key="calculated_dhw_total_energy",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message=CALC_DHW_TOTAL_ENERGY,
        field="value",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="primary_flow_rate",
        translation_key="primary_flow_rate",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataFlowRate",
        field="value",
        fallback_field="flow_rate",
        unique_id_suffix="hmux0_rundataflowrate_value",
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_HOUR,
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="refrigerant_high_pressure",
        translation_key="refrigerant_high_pressure",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataHighPressure",
        field="press",
        native_unit_of_measurement=UnitOfPressure.BAR,
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="refrigerant_low_pressure",
        translation_key="refrigerant_low_pressure",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataLowPressure",
        field="value",
        native_unit_of_measurement=UnitOfPressure.BAR,
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="flow_temp_precision",
        translation_key="flow_temp_precision",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataFlowTemp",
        field="value",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="Status01",
        fallback_field="flow_temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="return_temp_precision",
        translation_key="return_temp_precision",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataReturnTemp",
        field="value",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="Status01",
        fallback_field="return_temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="air_inlet_temp",
        translation_key="air_inlet_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataAirInletTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="compressor_inlet_temp",
        translation_key="compressor_inlet_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataCompressorInletTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="compressor_outlet_temp",
        translation_key="compressor_outlet_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataCompressorOutletTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="eev_outlet_temp",
        translation_key="eev_outlet_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataEEVOutletTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="condenser_out_temp",
        translation_key="condenser_out_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataCondenserOutTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="evaporation_temp",
        translation_key="evaporation_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataEvaporationTemp",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataEvaporationTemp",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="condensation_temp",
        translation_key="condensation_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataCondensationTemp",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataCondensationTemp",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="condensate_temp",
        translation_key="condensate_temp",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataCondensateTemp",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataCondensateTemp",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="superheat",
        translation_key="superheat",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataSuperheat",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataSuperheat",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=TEMP_DELTA_DEVICE_CLASS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="subcooling",
        translation_key="subcooling",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message="Subcooling",
        field="value",
        value_fn=_get_subcooling,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=TEMP_DELTA_DEVICE_CLASS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="superheat_target",
        translation_key="superheat_target",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataSuperheatTarget",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataSuperheatTarget",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=TEMP_DELTA_DEVICE_CLASS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="subcooling_target",
        translation_key="subcooling_target",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="SubcoolingTargetTemp",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="SubcoolingTargetTemp",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=TEMP_DELTA_DEVICE_CLASS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="inverter_current_limit",
        translation_key="inverter_current_limit",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataInverterCurrentLimit",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataInverterCurrentLimit",
        fallback_field="value",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_integral",
        translation_key="energy_integral",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataEnergyIntegral",
        field="value",
        value_fn=_get_energy_integral,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="EnergyIntegral",
        fallback_field="value",
        native_unit_of_measurement="°min",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="compressor_flow_temp_desired",
        translation_key="compressor_flow_temp_desired",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataFlowTempDesired",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataFlowTempDesired",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="heat_output_internal",
        translation_key="heat_output_internal",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataHeatOutput",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunDataHeatOutput",
        fallback_field="value",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    SaunierGeniaSensorEntityDescription(
        key="building_cpump_power",
        translation_key="building_cpump_power",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataBuildingCPumpPower",
        field="value",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="compressor_speed_rps",
        translation_key="compressor_speed_rps",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataCompressorSpeed",
        field="value",
        native_unit_of_measurement="rps",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="compressor_modulation",
        translation_key="compressor_modulation",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="StateCompressor",
        field="modulation",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_get_compressor_modulation,
    ),
    SaunierGeniaSensorEntityDescription(
        key="fan1_speed",
        translation_key="fan1_speed",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataFan1Speed",
        field="value",
        native_unit_of_measurement="rpm",
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="fan2_speed",
        translation_key="fan2_speed",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataFan2Speed",
        field="value",
        native_unit_of_measurement="rpm",
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="eev_position_abs",
        translation_key="eev_position_abs",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataEEVPositionAbs",
        field="value",
        native_unit_of_measurement="steps",
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="setmode_flow_temp_desired",
        translation_key="setmode_flow_temp_desired",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="SetMode",
        field="flowtempdesired",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="setmode_hc_mode",
        translation_key="setmode_hc_mode",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="SetMode",
        field="hcmode",
        device_class=SensorDeviceClass.ENUM,
        options=SETMODE_HC_MODES,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_electric_cool",
        translation_key="energy_electric_cool",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyElectricCool",
        field="energy",
        hmux0_only=True,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_thermal_hc",
        translation_key="energy_thermal_hc",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyThermalHc",
        field="energy",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="YieldHc",
        fallback_field="value",
        value_fn=_get_thermal_hc_wh,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        # Net cumulative heating thermal energy: Vaillant HMU00 subtracts defrost heat
        # extracted from the heating circuit (-80..-584 Wh per defrost), so the register
        # can dip slightly without resetting to 0. SensorStateClass.TOTAL avoids false
        # "not strictly increasing" Recorder warnings while keeping full LTS/Energy support.
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_thermal_hwc",
        translation_key="energy_thermal_hwc",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyThermalHwc",
        field="energy",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="YieldHwc",
        fallback_field="value",
        value_fn=_get_thermal_hwc_wh,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_thermal_cool",
        translation_key="energy_thermal_cool",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyThermalCool",
        field="energy",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="YieldCooling",
        fallback_field="value",
        value_fn=_get_thermal_cool_wh,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_env_yield_hc",
        translation_key="energy_env_yield_hc",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyEnvYieldHc",
        field="energy",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="YieldHc",
        fallback_field="value",
        value_fn=_get_env_yield_hc_wh,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_env_yield_hwc",
        translation_key="energy_env_yield_hwc",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyEnvYieldHwc",
        field="energy",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="YieldHwc",
        fallback_field="value",
        value_fn=_get_env_yield_hwc_wh,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_env_yield_cool",
        translation_key="energy_env_yield_cool",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyEnvYieldCool",
        field="energy",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="YieldCooling",
        fallback_field="value",
        value_fn=_get_env_yield_cool_wh,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_electric_hc_outdoor",
        translation_key="energy_electric_hc_outdoor",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyElectricHc",
        field="energy",
        hmux0_only=True,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="energy_electric_hwc_outdoor",
        translation_key="energy_electric_hwc_outdoor",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PrEnergyElectricHwc",
        field="energy",
        hmux0_only=True,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_hmu_hours",
        translation_key="stats_hmu_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsHMUHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_hours",
        translation_key="stats_compressor_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorHours",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorHours",
        fallback_field="value",
        value_fn=_get_compressor_hours,
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_starts",
        translation_key="stats_compressor_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorStarts",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorStarts",
        fallback_field="value",
        value_fn=_get_compressor_starts,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_hc_hours",
        translation_key="stats_hc_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsHcHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_hc_starts",
        translation_key="stats_hc_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsAuxHeaterSwitches",
        field="value",
        fallback_circuit=CIRCUIT_VWZIO,
        fallback_message="RunStatsAuxHeaterSwitches",
        fallback_field="value",
        unique_id_suffix="hmux0_runstatshcstarts_value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_hwc_hours",
        translation_key="stats_hwc_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsHwcHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_cooling_hours",
        translation_key="stats_cooling_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCoolingHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_hwc_valve_switches",
        translation_key="stats_hwc_valve_switches",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsHwcValveSwitches",
        field="value",
        value_fn=_get_hwc_valve_switches,
        fallback_circuit=CIRCUIT_VWZIO,
        fallback_message="RunStatsHwcValveSwitches",
        fallback_field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_building_cpump_hours",
        translation_key="stats_building_cpump_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsBuildingPumpHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_building_cpump_starts",
        translation_key="stats_building_cpump_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsBuildingCPumpStarts",
        field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_4port_valve_hours",
        translation_key="stats_4port_valve_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStats4PortValveHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_4port_valve_switches",
        translation_key="stats_4port_valve_switches",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStats4PortValveSwitches",
        field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_fan1_hours",
        translation_key="stats_fan1_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsFan1Hours",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsFan1Hours",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_fan1_starts",
        translation_key="stats_fan1_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsFan1Starts",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsFan1Starts",
        fallback_field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_fan2_hours",
        translation_key="stats_fan2_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsFan2Hours",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsFan2Hours",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_fan2_starts",
        translation_key="stats_fan2_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsFan2Starts",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsFan2Starts",
        fallback_field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_condensate_tray_heater_hours",
        translation_key="stats_condensate_tray_heater_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCondensateTrayHeaterHours",
        field="value",
        value_fn=_get_condensate_tray_heater_hours,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsCondensateTrayHeaterHours",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_condensate_tray_heater_switches",
        translation_key="stats_condensate_tray_heater_switches",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCondensateTrayHeaterSwitches",
        field="value",
        value_fn=_get_condensate_tray_heater_switches,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsCondensateTrayHeaterSwitches",
        fallback_field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_crank_case_heater_hours",
        translation_key="stats_crank_case_heater_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCrankCaseHeaterHours",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsCrankCaseHeaterHours",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_crank_case_heater_switches",
        translation_key="stats_crank_case_heater_switches",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCrankCaseHeaterSwitches",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsCrankCaseHeaterSwitches",
        fallback_field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_safety_relay_hours",
        translation_key="stats_compressor_safety_relay_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorSafetyRelayHours",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsCompressorSafetyRelayHours",
        fallback_field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_safety_relay_switches",
        translation_key="stats_compressor_safety_relay_switches",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorSafetyRelaySwitches",
        field="value",
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="RunStatsCompressorSafetyRelaySwitches",
        fallback_field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_hc_hours",
        translation_key="stats_compressor_hc_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorHc",
        field="runtime",
        value_fn=_get_compressor_hc_hours,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorHc",
        fallback_field="runtime",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_hc_starts",
        translation_key="stats_compressor_hc_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorHc",
        field="cycles",
        value_fn=_get_compressor_hc_starts,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorHc",
        fallback_field="cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_hwc_hours",
        translation_key="stats_compressor_hwc_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorHwc",
        field="runtime",
        value_fn=_get_compressor_hwc_hours,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorHwc",
        fallback_field="runtime",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_hwc_starts",
        translation_key="stats_compressor_hwc_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorHwc",
        field="cycles",
        value_fn=_get_compressor_hwc_starts,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorHwc",
        fallback_field="cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_cool_hours",
        translation_key="stats_compressor_cool_hours",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorCool",
        field="runtime",
        value_fn=_get_compressor_cool_hours,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorCool",
        fallback_field="runtime",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_compressor_cool_starts",
        translation_key="stats_compressor_cool_starts",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunStatsCompressorCool",
        field="cycles",
        value_fn=_get_compressor_cool_starts,
        fallback_circuit=CIRCUIT_HMU,
        fallback_message="CompressorCool",
        fallback_field="cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    # =========================================================================
    # C) Climate Controller Sensors (15.bass3 -> DEVICE_CLIMATE_CONTROLLER)
    # =========================================================================
    SaunierGeniaSensorEntityDescription(
        key="system_operating_state",
        translation_key="system_operating_state",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SystemOperatingState",
        field="value",
        device_class=SensorDeviceClass.ENUM,
        options=SYSTEM_OPERATING_STATES,
    ),
    SaunierGeniaSensorEntityDescription(
        key="controller_current_error",
        translation_key="controller_current_error",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Currenterror",
        field="error",
        value_fn=_get_controller_error,
    ),
    SaunierGeniaSensorEntityDescription(
        key="water_pressure",
        translation_key="water_pressure",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="WaterPressure",
        field="press",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="FlowPressure",
        fallback_field="value",
        value_fn=_get_system_water_pressure,
        native_unit_of_measurement=UnitOfPressure.BAR,
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="displayed_outside_temp",
        translation_key="displayed_outside_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="DisplayedOutsideTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="outside_temp_avg",
        translation_key="outside_temp_avg",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="OutsideTempAvg",
        field="value",
        fallback_circuit=CIRCUIT_BROADCAST,
        fallback_message="OutsideTempAvg",
        fallback_field="temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="z1_room_temp",
        translation_key="z1_room_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1RoomTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="z1_room_humidity",
        translation_key="z1_room_humidity",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1RoomHumidity",
        field="value",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_get_z1_room_humidity,
    ),
    SaunierGeniaSensorEntityDescription(
        key="z1_actual_room_temp_desired",
        translation_key="z1_actual_room_temp_desired",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1ActualRoomTempDesired",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_get_z1_actual_desired_filtered,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc1_flow_temp",
        translation_key="hc1_flow_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Hc1FlowTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc1_actual_flow_temp_desired",
        translation_key="hc1_actual_flow_temp_desired",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Hc1ActualFlowTempDesired",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hwc_storage_temp",
        translation_key="hwc_storage_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HwcStorageTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hwc_flow_temp",
        translation_key="hwc_flow_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HwcFlowTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="system_flow_temp",
        translation_key="system_flow_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SystemFlowTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc_storage_temp_top",
        translation_key="hc_storage_temp_top",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HcStorageTempTop",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc_storage_temp_bottom",
        translation_key="hc_storage_temp_bottom",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HcStorageTempBottom",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hwc_storage_temp_top",
        translation_key="hwc_storage_temp_top",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HwcStorageTempTop",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hwc_storage_temp_bottom",
        translation_key="hwc_storage_temp_bottom",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HwcStorageTempBottom",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="z1_status",
        translation_key="z1_status",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1Status",
        field="value",
        device_class=SensorDeviceClass.ENUM,
        options=Z1_STATUS_OPTIONS,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hwc_status",
        translation_key="hwc_status",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HwcStatus",
        field="value",
        device_class=SensorDeviceClass.ENUM,
        options=HWC_STATUS_OPTIONS,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hydraulic_scheme",
        translation_key="hydraulic_scheme",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HydraulicScheme",
        field="value",
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc1_circuit_type",
        translation_key="hc1_circuit_type",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Hc1CircuitType",
        field="mctype",
        device_class=SensorDeviceClass.ENUM,
        options=HC1_CIRCUIT_TYPE_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc1_heat_curve_adaptation",
        translation_key="hc1_heat_curve_adaptation",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Hc1HeatCurveAdaption",
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hc1_mixer_movement",
        translation_key="hc1_mixer_movement",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Hc1MixerMovement",
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="multi_relay_setting",
        translation_key="multi_relay_setting",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="MultiRelaySetting",
        field="value",
        value_fn=_multi_relay_setting_value,
        device_class=SensorDeviceClass.ENUM,
        options=MULTI_RELAY_SETTING_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="multi_input_setting",
        translation_key="multi_input_setting",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="MultiInputSetting",
        field="value",
        device_class=SensorDeviceClass.ENUM,
        options=MULTI_INPUT_SETTING_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="holiday_duration_remaining",
        translation_key="holiday_duration_remaining",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HolidayEndDate",
        field="day",
        native_unit_of_measurement=UnitOfTime.DAYS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        value_fn=lambda coord: coord.get_holiday_remaining_days(),
        attr_fn=lambda coord: coord.get_holiday_remaining_attributes(),
    ),
    SaunierGeniaSensorEntityDescription(
        key="cooling_duration_remaining",
        translation_key="cooling_duration_remaining",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="CoolingEndDate",
        field="day",
        native_unit_of_measurement=UnitOfTime.DAYS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        value_fn=lambda coord: coord.get_cooling_remaining_days(),
        attr_fn=lambda coord: coord.get_cooling_remaining_attributes(),
    ),
    SaunierGeniaSensorEntityDescription(
        key="quick_veto_remaining_time",
        translation_key="quick_veto_remaining_time",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CALC_CIRCUIT,
        message="QuickVetoRemaining",
        field="value",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        value_fn=lambda coord: coord.get_quick_veto_remaining_minutes(),
        attr_fn=lambda coord: coord.get_quick_veto_remaining_attributes(),
    ),
    SaunierGeniaSensorEntityDescription(
        key="ventilation_remaining_time",
        translation_key="ventilation_remaining_time",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CALC_CIRCUIT,
        message="VentilationBoostRemaining",
        field="value",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        value_fn=lambda coord: coord.get_ventilation_remaining_minutes(),
        attr_fn=lambda coord: coord.get_ventilation_remaining_attributes(),
        required_capability="has_ventilation_boost",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hc_this_month",
        translation_key="bass3_energy_hc_this_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHcThisMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hc_last_month",
        translation_key="bass3_energy_hc_last_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHcLastMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hc_total",
        translation_key="bass3_energy_hc_total",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHc",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hc_this_year",
        translation_key="bass3_energy_hc_this_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHcThisYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hc_last_year",
        translation_key="bass3_energy_hc_last_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHcLastYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hwc_this_month",
        translation_key="bass3_energy_hwc_this_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHwcThisMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hwc_last_month",
        translation_key="bass3_energy_hwc_last_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHwcLastMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hwc_total",
        translation_key="bass3_energy_hwc_total",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHwc",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hwc_this_year",
        translation_key="bass3_energy_hwc_this_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHwcThisYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_hwc_last_year",
        translation_key="bass3_energy_hwc_last_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumHwcLastYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_cooling_total",
        translation_key="bass3_energy_cooling_total",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumCooling",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_total",
        translation_key="bass3_energy_total",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumTotal",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_total_this_month",
        translation_key="bass3_energy_total_this_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumTotalThisMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_total_last_month",
        translation_key="bass3_energy_total_last_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumTotalLastMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_total_this_year",
        translation_key="bass3_energy_total_this_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumTotalThisYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_energy_total_last_year",
        translation_key="bass3_energy_total_last_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="PrEnergySumTotalLastYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_yield_total",
        translation_key="bass3_yield_total",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="YieldTotal",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_yield_this_month",
        translation_key="bass3_yield_this_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="YieldThisMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_yield_last_month",
        translation_key="bass3_yield_last_month",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="YieldLastMonth",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_yield_this_year",
        translation_key="bass3_yield_this_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="YieldThisYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="bass3_yield_last_year",
        translation_key="bass3_yield_last_year",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="YieldLastYear",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        is_integer=True,
        entity_registry_enabled_default=False,
        required_capability="has_extended_energy_counters",
    ),
    SaunierGeniaSensorEntityDescription(
        key="solar_yield_total",
        translation_key="solar_yield_total",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarYieldTotal",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="solar_collector_temp",
        translation_key="solar_collector_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarCollectorTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="solar_yield_temp",
        translation_key="solar_yield_temp",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarYieldTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="solar_storage_temp_bottom",
        translation_key="solar_storage_temp_bottom",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarStorageTempBottom",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="solar_storage_temp_top",
        translation_key="solar_storage_temp_top",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarStorageTempTop",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="solar_pump_hours",
        translation_key="solar_pump_hours",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarPumpHours",
        field="value",
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        is_integer=True,
        entity_registry_enabled_default=False,
    ),
    # =========================================================================
    # D) Hydraulic Interface (76.vwzio) & Wireless Thermostat (04 / Broadcast)
    # =========================================================================
    SaunierGeniaSensorEntityDescription(
        key="vwzio_secondary_circuit_status",
        translation_key="vwzio_secondary_circuit_status",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="SecondaryCircuitStatus",
        field="status",
        device_class=SensorDeviceClass.ENUM,
        options=VWZIO_SECONDARY_STATUS_OPTIONS,
        fallback_circuit=CIRCUIT_VWZIO,
        fallback_message="Status01",
        fallback_field="pumpstate",
        value_fn=_get_vwzio_secondary_status,
        attr_fn=_get_vwzio_secondary_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_secondary_circuit_hwc",
        translation_key="vwzio_secondary_circuit_hwc",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="SecondaryCircuitStatusHwc",
        field="status",
        device_class=SensorDeviceClass.ENUM,
        options=VWZIO_SECONDARY_HWC_OPTIONS,
        fallback_circuit=CIRCUIT_VWZIO,
        fallback_message="Status01",
        fallback_field="pumpstate",
        value_fn=_get_vwzio_secondary_hwc_status,
        attr_fn=_get_vwzio_secondary_hwc_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="sg_ready_status",
        translation_key="sg_ready_status",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="SecondaryCircuitStatus",
        field="sg_ready_status",
        device_class=SensorDeviceClass.ENUM,
        options=SG_READY_STATUS_OPTIONS,
        value_fn=_get_vwzio_sg_ready_status,
        attr_fn=_get_vwzio_sg_ready_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="lpc_power_limit",
        translation_key="lpc_power_limit",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="LpcPowerLimit",
        field="value",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_get_lpc_power_limit,
        attr_fn=_get_lpc_power_limit_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="lpc_nominal_max_power",
        translation_key="lpc_nominal_max_power",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="LpcNominalPowerRange",
        field="max_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_get_lpc_nominal_max_power,
        attr_fn=_get_lpc_nominal_max_power_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_current_error",
        translation_key="vwzio_current_error",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="Currenterror",
        field="error",
        value_fn=_get_vwzio_error,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_electric_power",
        translation_key="vwzio_electric_power",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="PowerStatus",
        field="power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_energy_electric_hc",
        translation_key="vwzio_energy_electric_hc",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="PrEnergyElectricHc",
        field="energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_energy_electric_hwc",
        translation_key="vwzio_energy_electric_hwc",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="PrEnergyElectricHwc",
        field="energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_energy_thermal_hc",
        translation_key="vwzio_energy_thermal_hc",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="PrEnergyThermalHc",
        field="energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_energy_thermal_hwc",
        translation_key="vwzio_energy_thermal_hwc",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="PrEnergyThermalHwc",
        field="energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_heater_energy",
        translation_key="vwzio_heater_energy",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunStatsHeaterEnergy",
        field="value",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vwzio_heater_flow_temp",
        translation_key="vwzio_heater_flow_temp",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunDataHeaterFlowTemp",
        field="value",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_vwzio_heater_hc_hours",
        translation_key="stats_vwzio_heater_hc_hours",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunStatsHeaterHc",
        field="runtime",
        value_fn=_get_hydraulic_heater_hc_hours,
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_vwzio_heater_hc_starts",
        translation_key="stats_vwzio_heater_hc_starts",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunStatsHeaterHc",
        field="cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_vwzio_heater_hwc_hours",
        translation_key="stats_vwzio_heater_hwc_hours",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunStatsHeaterHwc",
        field="runtime",
        value_fn=_get_hydraulic_heater_hwc_hours,
        native_unit_of_measurement=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="stats_vwzio_heater_hwc_starts",
        translation_key="stats_vwzio_heater_hwc_starts",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunStatsHeaterHwc",
        field="cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="wireless_room_temp_dial",
        translation_key="wireless_room_temp_dial",
        device_key=DEVICE_WIRELESS_THERMOSTAT,
        circuit=CIRCUIT_NETX3,
        message="RoomTempDial",
        field="temp",
        fallback_circuit=CIRCUIT_NETX3_ALT,
        fallback_message="RoomTempDial",
        fallback_field="temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_wireless_unit=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="wireless_room_target_temp",
        translation_key="wireless_room_target_temp",
        device_key=DEVICE_WIRELESS_THERMOSTAT,
        # The NETX3 thermostat does not publish its own target on the bus
        # (04.netx3.csv / f6.netx3.csv only define RoomTempDial). This sensor
        # mirrors the climate controller's Zone 1 manual/day heating setpoint.
        circuit=CIRCUIT_BASS3,
        message="Z1ManualTemp",
        field="value",
        value_fn=_get_wireless_room_target_temp,
        # Preserve the historical unique_id (was circuit 04 / RoomTargetTemp / temp)
        unique_id_suffix="04_roomtargettemp_temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_wireless_unit=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="broadcast_outside_temp",
        translation_key="broadcast_outside_temp",
        device_key=DEVICE_WIRELESS_THERMOSTAT,
        circuit=CIRCUIT_BROADCAST,
        message="Outsidetemp",
        field="temp",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    SaunierGeniaSensorEntityDescription(
        key="broadcast_datetime",
        translation_key="broadcast_datetime",
        device_key=DEVICE_WIRELESS_THERMOSTAT,
        circuit=CIRCUIT_BROADCAST,
        message="Vdatetime",
        field="date;time",
        fallback_circuit=CIRCUIT_BROADCAST,
        fallback_message="Datetime",
        fallback_field="date",
        value_fn=_get_broadcast_datetime,
    ),
    # -------------------------------------------------------------------------
    # Physical eBUS Bus Health & ebusd Daemon Diagnostics (ebusd/global/)
    # -------------------------------------------------------------------------
    SaunierGeniaSensorEntityDescription(
        key="ebusd_uptime",
        translation_key="ebusd_uptime",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="uptime",
        field="value",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_version",
        translation_key="ebusd_version",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="version",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_scan_status",
        translation_key="ebusd_scan_status",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="scan",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_symbol_rate",
        translation_key="ebusd_symbol_rate",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="symbol_rate",
        field="value",
        native_unit_of_measurement="symbols/s",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_reconnects",
        translation_key="ebusd_reconnects",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="reconnects",
        field="value",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_masters",
        translation_key="ebusd_masters",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="masters",
        field="value",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_arbitration_latency",
        translation_key="ebusd_arbitration_latency",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="arbitration_latency",
        field="value",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        attr_fn=_get_ebusd_arbitration_latency_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_symbol_latency",
        translation_key="ebusd_symbol_latency",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="symbol_latency",
        field="value",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_integer=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebus_bus_health",
        translation_key="ebus_bus_health",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="ebus_bus_health",
        field="value",
        device_class=SensorDeviceClass.ENUM,
        options=EBUS_HEALTH_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_get_ebus_bus_health,
        attr_fn=_get_ebus_bus_health_attrs,
    ),
    SaunierGeniaSensorEntityDescription(
        key="ebusd_missing_csv_devices",
        translation_key="ebusd_missing_csv_devices",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="missing_csv_devices",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    # -------------------------------------------------------------------------
    # Section F: Optional VR 70 Mixer / Expansion Module (52.vr_70)
    # -------------------------------------------------------------------------
    SaunierGeniaSensorEntityDescription(
        key="vr70_sensor_s1",
        translation_key="vr70_sensor_s1",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="SensorData",
        field="s1",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_sensor_s2",
        translation_key="vr70_sensor_s2",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="SensorData",
        field="s2",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_sensor_s3",
        translation_key="vr70_sensor_s3",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="SensorData",
        field="s3",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_sensor_s4",
        translation_key="vr70_sensor_s4",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="SensorData",
        field="s4",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_sensor_s5",
        translation_key="vr70_sensor_s5",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="SensorData",
        field="s5",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_sensor_s6",
        translation_key="vr70_sensor_s6",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="SensorData",
        field="s6",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_mc1_flow_temp_desired",
        translation_key="vr70_mc1_flow_temp_desired",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Mc1Operation",
        field="flowtempdesired",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_mc1_mixer_position",
        translation_key="vr70_mc1_mixer_position",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Mc1Operation",
        field="mixer",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_mc2_flow_temp_desired",
        translation_key="vr70_mc2_flow_temp_desired",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Mc2Operation",
        field="flowtempdesired",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_mc2_mixer_position",
        translation_key="vr70_mc2_mixer_position",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Mc2Operation",
        field="mixer",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        entity_registry_enabled_default=False,
        requires_vr70=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="vr70_current_error",
        translation_key="vr70_current_error",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Currenterror",
        field="error",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_get_vr70_error,
        requires_vr70=True,
    ),
    # -------------------------------------------------------------------------
    # Section G: Optional EU Data Act Diagnostics (Disabled by Default)
    # -------------------------------------------------------------------------
    SaunierGeniaSensorEntityDescription(
        key="building_pump_modulation",
        translation_key="building_pump_modulation",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="BuildingPumpModulation",
        field="value",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hw_scop_hc_month",
        translation_key="hw_scop_hc_month",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataScopHcMonth",
        field="value",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="CopHcMonth",
        fallback_field="value",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hw_scop_hc_total",
        translation_key="hw_scop_hc_total",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataScopHcTotal",
        field="value",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="CopHc",
        fallback_field="value",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hw_scop_hwc_month",
        translation_key="hw_scop_hwc_month",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataScopHwcMonth",
        field="value",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="CopHwcMonth",
        fallback_field="value",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="hw_scop_hwc_total",
        translation_key="hw_scop_hwc_total",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataScopHwcTotal",
        field="value",
        fallback_circuit=CIRCUIT_HMUX0,
        fallback_message="CopHwc",
        fallback_field="value",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
    ),
    SaunierGeniaSensorEntityDescription(
        key="maintenance_date",
        translation_key="maintenance_date",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="MaintenanceDate",
        field="value",
        device_class=SensorDeviceClass.DATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_get_maintenance_date,
    ),
    SaunierGeniaSensorEntityDescription(
        key="backup_heater_power",
        translation_key="backup_heater_power",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="RunDataBackupHeaterPower",
        field="value",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
    ),
    # -------------------------------------------------------------------------
    # Section H: Optional Multi-Zone Sensors (Zones 2 & 3, gated by heating_circuits)
    # -------------------------------------------------------------------------
    *_build_secondary_zone_sensors(2),
    *_build_secondary_zone_sensors(3),
    # -------------------------------------------------------------------------
    # Section I: Optional VR 71 / FM5 Mixer Module (26.vr_71)
    # -------------------------------------------------------------------------
    *_build_vr71_sensors(),
    # -------------------------------------------------------------------------
    # Section J: Optional eBUS DHW Cylinder (a2.big00, e.g. Vaillant uniSTOR exclusive)
    # -------------------------------------------------------------------------
    SaunierGeniaSensorEntityDescription(
        key="dhw_tank_temp_top",
        translation_key="dhw_tank_temp_top",
        device_key=DEVICE_DHW_TANK,
        circuit=CIRCUIT_BIG00,
        message="StorageTemps",
        field="top",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_ebus_dhw_tank=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="dhw_tank_temp_bottom",
        translation_key="dhw_tank_temp_bottom",
        device_key=DEVICE_DHW_TANK,
        circuit=CIRCUIT_BIG00,
        message="StorageTemps",
        field="bottom",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        requires_ebus_dhw_tank=True,
    ),
    SaunierGeniaSensorEntityDescription(
        key="dhw_tank_energy_level",
        translation_key="dhw_tank_energy_level",
        device_key=DEVICE_DHW_TANK,
        circuit=CIRCUIT_BIG00,
        message="EnergyLevel",
        field="level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        is_integer=True,
        suggested_display_precision=0,
        requires_ebus_dhw_tank=True,
    ),
)

WEEKLY_SCHEDULE_SENSORS: tuple[tuple[str, str], ...] = (
    ("z1_weekly_schedule_summary", "Z1Timer"),
    ("hwc_weekly_schedule_summary", "HwcTimer"),
    ("cooling_weekly_schedule_summary", "CoolingTimer"),
    ("circulation_weekly_schedule_summary", "CirculationTimer"),
    ("silent_mode_weekly_schedule_summary", "SilentTimer"),
)

SECONDARY_WEEKLY_SCHEDULE_SENSORS: tuple[tuple[str, str, int], ...] = (
    ("z2_weekly_schedule_summary", "Z2Timer", 2),
    ("z2_cooling_weekly_schedule_summary", "Z2CoolingTimer", 2),
    ("z3_weekly_schedule_summary", "Z3Timer", 3),
    ("z3_cooling_weekly_schedule_summary", "Z3CoolingTimer", 3),
)
