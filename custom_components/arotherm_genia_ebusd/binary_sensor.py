"""Binary Sensor platform for Saunier Duval GeniaAir Max ES & MiPro Sense."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CALC_CIRCUIT,
    CIRCUIT_BASS3,
    CIRCUIT_BROADCAST,
    CIRCUIT_GLOBAL,
    CIRCUIT_HMUX0,
    CIRCUIT_VR70,
    CIRCUIT_VR71,
    CIRCUIT_VWZIO,
    CONTROLLER_CIRCUITS,
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_HYDRAULIC_INTERFACE,
    DEVICE_MIXER_MODULE,
    DEVICE_OUTDOOR_UNIT,
    DOMAIN,
    EBUS_HEALTH_OK,
    HMU_FAULT_STATUS_CODES,
    OPTIONAL_CONTROLLER_LIVE_MESSAGES,
    OPTIONAL_CONTROLLER_SLOW_MESSAGES,
    OUTDOOR_CIRCUITS,
    WATER_PRESSURE_HIGH_BAR,
    WATER_PRESSURE_LOW_BAR,
)
from .controller_profiles import get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator
from .entity import SaunierGeniaEntity
from .sensor_descriptions import (
    _get_controller_error,
    _get_outdoor_error,
    _get_system_water_pressure,
    _get_vr70_error,
    _get_vr71_error,
    _get_vwzio_error,
)


@dataclass(frozen=True, kw_only=True)
class SaunierGeniaBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe a Saunier Duval eBUSd Binary Sensor entity."""

    device_key: str
    circuit: str
    message: str
    field: str
    is_on_fn: Callable[[SaunierGeniaCoordinator], bool | None]
    attr_fn: Callable[[SaunierGeniaCoordinator], dict[str, Any]] | None = None
    requires_vr70: bool = False
    requires_vr71: bool = False
    min_zone: int = 1
    required_capability: str | None = None
    unique_id_suffix: str | None = None


def _check_compressor_active(coord: SaunierGeniaCoordinator) -> bool | None:
    state_bytes = coord.get_str(CIRCUIT_HMUX0, "StateCompressor", "state_bytes")
    if state_bytes:
        parts = state_bytes.strip().split()
        if len(parts) >= 4:
            try:
                b5 = int(parts[0], 16)
                b8 = int(parts[3], 16)
                return b5 == 0x09 or b8 > 0
            except ValueError:
                pass
    status = coord.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status")
    if status is not None:
        s_lower = status.lower().strip()
        if s_lower in (
            "heat_compressor_active",
            "hwc_compressor_active",
            "cool_compressor_active",
            "deicing",
            "deicing_active",
        ):
            return True
        if s_lower in (
            "standby",
            "frost_protect",
            "heat_prerun",
            "hwc_prerun",
            "cool_prerun",
            "heat_overrun",
            "hwc_overrun",
            "cool_overrun",
            "heat_compressor_shutdown",
            "heat_compressor_blocked",
            "hwc_compressor_blocked",
            "cool_compressor_shutdown",
            "cool_compressor_blocked",
        ):
            return False
    rps = coord.get_float(CIRCUIT_HMUX0, "RunDataCompressorSpeed", "value")
    if rps is not None:
        return rps > 0
    modulation = coord.get_float(CIRCUIT_HMUX0, "StateCompressor", "modulation")
    if modulation is not None:
        return modulation > 0
    return None


def _check_primary_pump(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_HMUX0, "StatusCirPump", "value")
    if val is None:
        return None
    return val.lower() in ("on", "100", "1", "true")


def _check_defrost_active(coord: SaunierGeniaCoordinator) -> bool | None:
    return coord.is_defrost_active


def _check_energy_integration(coord: SaunierGeniaCoordinator) -> bool | None:
    status = coord.get_str(CIRCUIT_HMUX0, "PowerStatus", "status")
    if status is None:
        return None
    return status.lower() in (
        "active",
        "heating",
        "hwc",
        "cooling",
        "defrost",
        "1",
        "2",
        "3",
        "4",
    )


def _check_z1_heating_demand(coord: SaunierGeniaCoordinator) -> bool | None:
    status = coord.get_str(CIRCUIT_BASS3, "Z1HeatingState", "value")
    if status is None:
        return None
    return status.lower() in ("on", "1", "true")


def _check_cooling_release(coord: SaunierGeniaCoordinator) -> bool | None:
    """Check literal hardware cooling authorization from BASS3 CoolingReleaseStatus.

    Returns True (Authorized) ONLY when the heat pump firmware physically authorizes cooling
    (which requires both active calendar dates AND outdoor temperature >= 15 °C).
    Returns False (Blocked) if blocked by calendar dates or cold outdoor temperature.
    """
    status = coord.get_str(CIRCUIT_BASS3, "CoolingReleaseStatus", "value")
    if status is None:
        return None
    return status.lower() in ("on", "1", "true")


def _check_hwc_enabled(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True if DHW storage cylinder is enabled (HwcEnabled on VRC 700 / MiPro)."""
    val = coord.get_str(CIRCUIT_BASS3, "HwcEnabled", "value")
    if val is None:
        return None
    return val.lower() in ("yes", "on", "1", "true")


def _check_broadcast_cooling(coord: SaunierGeniaCoordinator) -> bool | None:
    status = coord.get_str(CIRCUIT_BROADCAST, "CoolingStatus", "status")
    if status is None:
        return None
    return status.lower() in ("on", "1", "true")


def _check_ebusd_signal(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_GLOBAL, "signal", "value")
    if val is None:
        return None
    return val.lower() in ("true", "1", "on", "yes")


def _check_ebusd_running(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_GLOBAL, "running", "value")
    if val is None:
        return None
    return val.lower() in ("true", "1", "on", "yes")


def _check_ebus_bus_problem(coord: SaunierGeniaCoordinator) -> bool:
    status, _attrs = coord.get_ebus_bus_health()
    return status != EBUS_HEALTH_OK


def _get_ebus_bus_problem_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    status, attrs = coord.get_ebus_bus_health()
    return {"health_status": status, **attrs}


def _check_maintenance_due(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_BASS3, "MaintenanceDue", "value")
    if val is None:
        return None
    return val.lower() in ("yes", "1", "on", "true")


def _get_maintenance_due_attrs(
    coord: SaunierGeniaCoordinator,
) -> dict[str, Any] | None:
    raw = coord.get_str(CIRCUIT_BASS3, "MaintenanceDate", "value")
    if raw:
        return {"next_maintenance_date": raw.strip()}
    return None


def _check_four_way_valve(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_HMUX0, "RunDataFourWayValve", "value")
    if val is None:
        return None
    lower = val.strip().lower()
    if lower in ("on", "1", "yes", "true"):
        return True
    if lower in ("off", "0", "no", "false"):
        return False
    return None


def _check_vwzio_secondary_pump(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True when VWZIO SecondaryCircuitStatus pump_mode bit 0 (MA1) is active."""
    pump_mode = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "pump_mode")
    if not isinstance(pump_mode, int) or isinstance(pump_mode, bool):
        return None
    return bool(pump_mode & 0x01)


def _get_vwzio_secondary_pump_attrs(
    coord: SaunierGeniaCoordinator,
) -> dict[str, Any] | None:
    """Return extra attributes for the VWZIO secondary circuit pump (MA1)."""
    pump_mode = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "pump_mode")
    if not isinstance(pump_mode, int) or isinstance(pump_mode, bool):
        return None
    return {
        "pump_mode": pump_mode,
        "dhw_circulation_pump_active": bool(pump_mode & 0x02),
    }


def _check_vwzio_hwc_valve(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True when VWZIO 3-way diverter valve (UV1) is in DHW position (valve_mode=2)."""
    valve_mode = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "valve_mode")
    if not isinstance(valve_mode, int) or isinstance(valve_mode, bool):
        return None
    if valve_mode == 2:
        return True
    if valve_mode in (0, 1):
        return False
    return None


def _get_vwzio_hwc_valve_attrs(
    coord: SaunierGeniaCoordinator,
) -> dict[str, Any] | None:
    """Return extra attributes for the VWZIO DHW 3-way diverter valve (UV1)."""
    valve_mode = coord.get_int(CIRCUIT_VWZIO, "SecondaryCircuitStatus", "valve_mode")
    if not isinstance(valve_mode, int) or isinstance(valve_mode, bool):
        return None
    attrs: dict[str, Any] = {"valve_mode": valve_mode}
    if valve_mode == 2:
        attrs["valve_position"] = "dhw"
    elif valve_mode == 1:
        attrs["valve_position"] = "heating"
    return attrs


def _check_high_pressure_cutout(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True when the NC refrigerant high-pressure switch opens (cutout active)."""
    val = coord.get_str(CIRCUIT_HMUX0, "RunDataHighPressureSwitch", "value")
    if val is None:
        return None
    lower = val.strip().lower()
    if lower in ("1", "yes", "on", "true"):
        return False
    if lower in ("0", "no", "off", "false"):
        return True
    return None


def _check_app_session_status(coord: SaunierGeniaCoordinator) -> bool | None:
    lpc_val = coord.get_str(CIRCUIT_BASS3, "GatewayLpcSignal", "value")
    if lpc_val is not None:
        return True
    val = coord.get_str(CIRCUIT_BASS3, "AppSessionStatus", "status")
    if val is None:
        return None
    return val.lower() in ("connected", "1", "on", "true")


def _app_session_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any] | None:
    lpc_val = coord.get_str(CIRCUIT_BASS3, "GatewayLpcSignal", "value")
    if lpc_val is not None:
        return {"lpc_signal": lpc_val}
    return None


def _check_z1_time_slot_active(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_BASS3, "Z1TimeSlotActive", "value")
    if val is None:
        return None
    return val.lower() in ("yes", "1", "on", "true")


def _check_z1_cooling_time_slot_active(coord: SaunierGeniaCoordinator) -> bool | None:
    val = coord.get_str(CIRCUIT_BASS3, "Z1CoolingTimeSlotActive", "value")
    if val is None:
        return None
    return val.lower() in ("yes", "1", "on", "true")


def _get_hmu_fault_status(coord: SaunierGeniaCoordinator) -> str | None:
    """Return the active HMUStatusCode if it represents a fault/protection code, else None."""
    status = coord.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status")
    if status is None:
        return None
    s_lower = status.lower().strip()
    return s_lower if s_lower in HMU_FAULT_STATUS_CODES else None


_VR7X_PUMP_ON_VALUES: frozenset[str] = frozenset(
    {"on", "1", "2", "cooling", "true", "yes"}
)


def _check_vr70_mc1_pump(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True if VR 70 mixer circuit 1 pump is running."""
    val = coord.get_str(CIRCUIT_VR70, "Mc1Operation", "pump")
    if val is None:
        return None
    return val.lower() in _VR7X_PUMP_ON_VALUES


def _check_vr70_mc2_pump(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True if VR 70 mixer circuit 2 pump is running."""
    val = coord.get_str(CIRCUIT_VR70, "Mc2Operation", "pump")
    if val is None:
        return None
    return val.lower() in _VR7X_PUMP_ON_VALUES


def _make_vr71_mc_pump_checker(
    mc_idx: int,
) -> Callable[[SaunierGeniaCoordinator], bool | None]:
    """Return a pump status checker for VR 71 mixer circuit 1..3."""

    def _checker(coord: SaunierGeniaCoordinator) -> bool | None:
        val = coord.get_str(CIRCUIT_VR71, f"Mc{mc_idx}Operation", "pump")
        if val is None:
            return None
        return val.lower() in _VR7X_PUMP_ON_VALUES

    return _checker


def _make_zone_bool_checker(
    message: str, field: str = "value"
) -> Callable[[SaunierGeniaCoordinator], bool | None]:
    """Return a boolean checker for a controller Z<n>/Hc<n> binary register."""

    def _checker(coord: SaunierGeniaCoordinator) -> bool | None:
        val = coord.get_str(CIRCUIT_BASS3, message, field)
        if val is None:
            return None
        return val.lower() in ("on", "1", "true", "yes")

    return _checker


def _get_mixer_error(coord: SaunierGeniaCoordinator) -> str | None:
    """Return Currenterror from whichever mixer module (VR 70 or VR 71) has reported."""
    vr71_err = _get_vr71_error(coord)
    if vr71_err is not None:
        return vr71_err
    return _get_vr70_error(coord)


def _check_solar_pump(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True if the solar thermal circuit pump is running."""
    val = coord.get_str(CIRCUIT_BASS3, "SolarPump", "value")
    if val is None:
        return None
    return val.lower() in ("on", "1", "true", "yes")


def _check_active_fault(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True if any board reports Currenterror or HMUStatusCode is a fault code, False if OK, None if unhydrated."""
    statuses = (
        _get_outdoor_error(coord),
        _get_controller_error(coord),
        _get_vwzio_error(coord),
        _get_mixer_error(coord),
    )
    reported = [s for s in statuses if s is not None]
    hmu_status = coord.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status")
    if not reported and hmu_status is None:
        return None
    if any(s != "OK" for s in reported):
        return True
    return _get_hmu_fault_status(coord) is not None


def _get_active_fault_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return per-board Currenterror and HMUStatusCode fault diagnostics for active_fault."""
    attrs: dict[str, Any] = {
        "outdoor_unit": _get_outdoor_error(coord),
        "climate_controller": _get_controller_error(coord),
        "hydraulic_interface": _get_vwzio_error(coord),
        "mixer_module": _get_mixer_error(coord),
        "hmu_fault_status": _get_hmu_fault_status(coord),
    }
    return {k: v for k, v in attrs.items() if v is not None}


def _evaluate_system_health(
    coord: SaunierGeniaCoordinator,
) -> tuple[bool | None, dict[str, Any]]:
    """Evaluate aggregated heat-pump health alerts across faults, HMU status, pressure, and eBUS link."""
    outdoor_err = _get_outdoor_error(coord)
    controller_err = _get_controller_error(coord)
    hydraulic_err = _get_vwzio_error(coord)
    vr70_err = _get_mixer_error(coord)
    hmu_raw = coord.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status")
    hmu_fault = _get_hmu_fault_status(coord)
    pressure = _get_system_water_pressure(coord)
    ebus_known = (
        coord.get_str(CIRCUIT_GLOBAL, "running", "value") is not None
        or coord.get_str(CIRCUIT_GLOBAL, "signal", "value") is not None
        or coord._last_telemetry_time is not None
    )
    ebus_ok = coord.is_ebus_operational

    any_hydrated = (
        any(
            x is not None
            for x in (
                outdoor_err,
                controller_err,
                hydraulic_err,
                vr70_err,
                hmu_raw,
                pressure,
            )
        )
        or ebus_known
    )
    if not any_hydrated:
        return None, {}

    alerts: list[str] = []
    if outdoor_err is not None and outdoor_err != "OK":
        alerts.append("outdoor_fault")
    if controller_err is not None and controller_err != "OK":
        alerts.append("controller_fault")
    if hydraulic_err is not None and hydraulic_err != "OK":
        alerts.append("hydraulic_fault")
    if vr70_err is not None and vr70_err != "OK":
        alerts.append("mixer_module_fault")
    if hmu_fault is not None:
        alerts.append("hmu_status_fault")
    if pressure is not None:
        if pressure < WATER_PRESSURE_LOW_BAR:
            alerts.append("low_water_pressure")
        elif pressure > WATER_PRESSURE_HIGH_BAR:
            alerts.append("high_water_pressure")
    if ebus_known and coord.is_ebus_offline_alert_active:
        alerts.append("ebus_offline")

    attrs: dict[str, Any] = {
        "alerts": alerts,
        "alert_count": len(alerts),
        "ebus_operational": ebus_ok,
    }
    if pressure is not None:
        attrs["water_pressure_bar"] = pressure
    if outdoor_err is not None:
        attrs["outdoor_unit_error"] = outdoor_err
    if controller_err is not None:
        attrs["climate_controller_error"] = controller_err
    if hydraulic_err is not None:
        attrs["hydraulic_interface_error"] = hydraulic_err
    if vr70_err is not None:
        attrs["mixer_module_error"] = vr70_err
    if hmu_fault is not None:
        attrs["hmu_fault_status"] = hmu_fault

    return bool(alerts), attrs


def _check_system_health_alert(coord: SaunierGeniaCoordinator) -> bool | None:
    """Return True if any aggregated heat-pump health alert is active."""
    is_alert, _ = _evaluate_system_health(coord)
    return is_alert


def _get_system_health_alert_attrs(coord: SaunierGeniaCoordinator) -> dict[str, Any]:
    """Return structured health alert details for notifications and dashboards."""
    _, attrs = _evaluate_system_health(coord)
    return attrs


BINARY_SENSOR_DESCRIPTIONS: tuple[SaunierGeniaBinarySensorEntityDescription, ...] = (
    SaunierGeniaBinarySensorEntityDescription(
        key="compressor_active",
        translation_key="compressor_active",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="StateCompressor",
        field="modulation",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=_check_compressor_active,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="primary_circulation_pump",
        translation_key="primary_circulation_pump",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="StatusCirPump",
        field="value",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=_check_primary_pump,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="defrost_active",
        translation_key="defrost_active",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="HMUStatusCode",
        field="status",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=_check_defrost_active,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="energy_integration_active",
        translation_key="energy_integration_active",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="PowerStatus",
        field="status",
        device_class=BinarySensorDeviceClass.POWER,
        is_on_fn=_check_energy_integration,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="hc1_pump_status",
        translation_key="hc1_pump_status",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Hc1PumpStatus",
        field="value",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=_make_zone_bool_checker("Hc1PumpStatus"),
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="z1_heating_demand",
        translation_key="z1_heating_demand",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1HeatingState",
        field="value",
        device_class=BinarySensorDeviceClass.HEAT,
        is_on_fn=_check_z1_heating_demand,
        required_capability="has_heating_state_register",
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="cooling_release_status",
        translation_key="cooling_release_status",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="CoolingReleaseStatus",
        field="value",
        is_on_fn=_check_cooling_release,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="hwc_enabled",
        translation_key="hwc_enabled",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="HwcEnabled",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_on_fn=_check_hwc_enabled,
        required_capability="has_hwc_enabled_register",
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="broadcast_cooling_active",
        translation_key="broadcast_cooling_active",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BROADCAST,
        message="CoolingStatus",
        field="status",
        device_class=BinarySensorDeviceClass.COLD,
        is_on_fn=_check_broadcast_cooling,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="ebusd_signal",
        translation_key="ebusd_signal",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="signal",
        field="value",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_ebusd_signal,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="ebusd_running",
        translation_key="ebusd_running",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="running",
        field="value",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_ebusd_running,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="ebus_bus_problem",
        translation_key="ebus_bus_problem",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_GLOBAL,
        message="ebus_bus_health",
        field="value",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_ebus_bus_problem,
        attr_fn=_get_ebus_bus_problem_attrs,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="maintenance_due",
        translation_key="maintenance_due",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="MaintenanceDue",
        field="value",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_maintenance_due,
        attr_fn=_get_maintenance_due_attrs,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="four_way_valve",
        translation_key="four_way_valve",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataFourWayValve",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_four_way_valve,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="vwzio_secondary_pump",
        translation_key="vwzio_secondary_pump",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="SecondaryCircuitStatus",
        field="pump_mode",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=_check_vwzio_secondary_pump,
        attr_fn=_get_vwzio_secondary_pump_attrs,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="vwzio_hwc_valve",
        translation_key="vwzio_hwc_valve",
        device_key=DEVICE_HYDRAULIC_INTERFACE,
        circuit=CIRCUIT_VWZIO,
        message="SecondaryCircuitStatus",
        field="valve_mode",
        is_on_fn=_check_vwzio_hwc_valve,
        attr_fn=_get_vwzio_hwc_valve_attrs,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="high_pressure_cutout",
        translation_key="high_pressure_cutout",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="RunDataHighPressureSwitch",
        field="value",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_high_pressure_cutout,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="app_session_status",
        translation_key="app_session_status",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="GatewayLpcSignal",
        field="value",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_app_session_status,
        attr_fn=_app_session_attrs,
        unique_id_suffix="binary_bass3_appsessionstatus_status",
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="z1_time_slot_active",
        translation_key="z1_time_slot_active",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1TimeSlotActive",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_z1_time_slot_active,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="z1_cooling_time_slot_active",
        translation_key="z1_cooling_time_slot_active",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="Z1CoolingTimeSlotActive",
        field="value",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_on_fn=_check_z1_cooling_time_slot_active,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="active_fault",
        translation_key="active_fault",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CIRCUIT_HMUX0,
        message="Currenterror",
        field="error",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_active_fault,
        attr_fn=_get_active_fault_attrs,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="system_health_alert",
        translation_key="system_health_alert",
        device_key=DEVICE_OUTDOOR_UNIT,
        circuit=CALC_CIRCUIT,
        message="SystemHealthAlert",
        field="value",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=_check_system_health_alert,
        attr_fn=_get_system_health_alert_attrs,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="vr70_mc1_pump",
        translation_key="vr70_mc1_pump",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Mc1Operation",
        field="pump",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=_check_vr70_mc1_pump,
        requires_vr70=True,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="vr70_mc2_pump",
        translation_key="vr70_mc2_pump",
        device_key=DEVICE_MIXER_MODULE,
        circuit=CIRCUIT_VR70,
        message="Mc2Operation",
        field="pump",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_registry_enabled_default=False,
        is_on_fn=_check_vr70_mc2_pump,
        requires_vr70=True,
    ),
    SaunierGeniaBinarySensorEntityDescription(
        key="solar_pump",
        translation_key="solar_pump",
        device_key=DEVICE_CLIMATE_CONTROLLER,
        circuit=CIRCUIT_BASS3,
        message="SolarPump",
        field="value",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_registry_enabled_default=False,
        is_on_fn=_check_solar_pump,
    ),
    *(
        SaunierGeniaBinarySensorEntityDescription(
            key=f"vr71_mc{mc_idx}_pump",
            translation_key=f"vr71_mc{mc_idx}_pump",
            device_key=DEVICE_MIXER_MODULE,
            circuit=CIRCUIT_VR71,
            message=f"Mc{mc_idx}Operation",
            field="pump",
            device_class=BinarySensorDeviceClass.RUNNING,
            entity_registry_enabled_default=mc_idx <= 2,
            is_on_fn=_make_vr71_mc_pump_checker(mc_idx),
            requires_vr71=True,
        )
        for mc_idx in (1, 2, 3)
    ),
    *(
        desc
        for zone in (2, 3)
        for desc in (
            SaunierGeniaBinarySensorEntityDescription(
                key=f"hc{zone}_pump_status",
                translation_key=f"hc{zone}_pump_status",
                device_key=DEVICE_CLIMATE_CONTROLLER,
                circuit=CIRCUIT_BASS3,
                message=f"Hc{zone}PumpStatus",
                field="value",
                device_class=BinarySensorDeviceClass.RUNNING,
                is_on_fn=_make_zone_bool_checker(f"Hc{zone}PumpStatus"),
                min_zone=zone,
            ),
            SaunierGeniaBinarySensorEntityDescription(
                key=f"z{zone}_heating_demand",
                translation_key=f"z{zone}_heating_demand",
                device_key=DEVICE_CLIMATE_CONTROLLER,
                circuit=CIRCUIT_BASS3,
                message=f"Z{zone}HeatingState",
                field="value",
                device_class=BinarySensorDeviceClass.HEAT,
                is_on_fn=_make_zone_bool_checker(f"Z{zone}HeatingState"),
                min_zone=zone,
                required_capability="has_heating_state_register",
            ),
            SaunierGeniaBinarySensorEntityDescription(
                key=f"z{zone}_time_slot_active",
                translation_key=f"z{zone}_time_slot_active",
                device_key=DEVICE_CLIMATE_CONTROLLER,
                circuit=CIRCUIT_BASS3,
                message=f"Z{zone}TimeSlotActive",
                field="value",
                entity_category=EntityCategory.DIAGNOSTIC,
                is_on_fn=_make_zone_bool_checker(f"Z{zone}TimeSlotActive"),
                min_zone=zone,
            ),
            SaunierGeniaBinarySensorEntityDescription(
                key=f"z{zone}_cooling_time_slot_active",
                translation_key=f"z{zone}_cooling_time_slot_active",
                device_key=DEVICE_CLIMATE_CONTROLLER,
                circuit=CIRCUIT_BASS3,
                message=f"Z{zone}CoolingTimeSlotActive",
                field="value",
                entity_category=EntityCategory.DIAGNOSTIC,
                entity_registry_enabled_default=False,
                is_on_fn=_make_zone_bool_checker(f"Z{zone}CoolingTimeSlotActive"),
                min_zone=zone,
            ),
        )
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Saunier Duval eBUSd Binary Sensor entities."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    active_zones = getattr(coordinator, "heating_circuits", 1)
    profile = get_coordinator_profile(coordinator)
    # Entity Factory: Instantiate diagnostic binary sensors (compressor state, primary pump,
    # heating demand, cooling lock release, physical eBUS bus signal quality, multi-zone, and VR 70/71 pumps).
    async_add_entities(
        SaunierGeniaBinarySensor(coordinator, description)
        for description in BINARY_SENSOR_DESCRIPTIONS
        if not (description.requires_vr70 and not coordinator.has_vr70)
        and not (
            description.requires_vr71 and not getattr(coordinator, "has_vr71", False)
        )
        and description.min_zone <= active_zones
        and profile.supports_capability(description.required_capability)
    )


class SaunierGeniaBinarySensor(SaunierGeniaEntity, BinarySensorEntity):
    """Representation of a Saunier Duval eBUSd Binary Sensor."""

    entity_description: SaunierGeniaBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: SaunierGeniaCoordinator,
        description: SaunierGeniaBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        subs = [(description.circuit, description.message)]
        if description.key == "compressor_active":
            subs.append((CIRCUIT_HMUX0, "RunDataCompressorSpeed"))
            subs.append((CIRCUIT_HMUX0, "HMUStatusCode"))
        elif description.key == "defrost_active":
            subs.append((CIRCUIT_HMUX0, "PowerStatus"))
            subs.append((CIRCUIT_HMUX0, "StateCompressor"))
        elif description.key == "maintenance_due":
            subs.append((CIRCUIT_BASS3, "MaintenanceDate"))
        elif description.key == "app_session_status":
            subs.append((CIRCUIT_BASS3, "AppSessionStatus"))
        elif description.key == "active_fault":
            subs.extend([(c, "Currenterror") for c in OUTDOOR_CIRCUITS])
            subs.extend([(c, "HMUStatusCode") for c in OUTDOOR_CIRCUITS])
            subs.extend(
                [
                    (c, "Currenterror")
                    for c in getattr(
                        coordinator, "controller_circuits", CONTROLLER_CIRCUITS
                    )
                ]
            )
            subs.append((CIRCUIT_VWZIO, "Currenterror"))
            subs.append((CIRCUIT_VR70, "Currenterror"))
            subs.append((CIRCUIT_VR71, "Currenterror"))
        elif description.key == "ebus_bus_problem":
            subs.append((CIRCUIT_GLOBAL, "running"))
            subs.append((CIRCUIT_GLOBAL, "signal"))
        elif description.key == "system_health_alert":
            subs.extend([(c, "Currenterror") for c in OUTDOOR_CIRCUITS])
            subs.extend([(c, "HMUStatusCode") for c in OUTDOOR_CIRCUITS])
            subs.extend([(c, "FlowPressure") for c in OUTDOOR_CIRCUITS])
            subs.extend([(c, "RunDataWaterPressure") for c in OUTDOOR_CIRCUITS])
            subs.extend([(c, "Status07") for c in OUTDOOR_CIRCUITS])
            subs.extend(
                [
                    (CIRCUIT_VWZIO, "RunDataWaterPressure"),
                    (CIRCUIT_VWZIO, "SecondaryCircuitStatus"),
                    (CIRCUIT_VWZIO, "StationState"),
                ]
            )
            subs.extend(
                [
                    (c, "Currenterror")
                    for c in getattr(
                        coordinator, "controller_circuits", CONTROLLER_CIRCUITS
                    )
                ]
            )
            subs.append((CIRCUIT_VWZIO, "Currenterror"))
            subs.append((CIRCUIT_VR70, "Currenterror"))
            subs.append((CIRCUIT_VR71, "Currenterror"))
            subs.append((CIRCUIT_BASS3, "WaterPressure"))
            subs.append((CIRCUIT_GLOBAL, "running"))
            subs.append((CIRCUIT_GLOBAL, "signal"))

        c = description.circuit.lower()
        m = description.message.lower()
        f = description.field.lower()
        unique_id_suffix = description.unique_id_suffix or f"binary_{c}_{m}_{f}"

        super().__init__(
            coordinator=coordinator,
            device_key=description.device_key,
            translation_key=description.translation_key or description.key,
            subscriptions=list(dict.fromkeys(subs)),
            unique_id_suffix=unique_id_suffix,
        )
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        """Subscribe to updates and register optional live/slow binary sensors when enabled."""
        await super().async_added_to_hass()
        desc = self.entity_description
        profile = getattr(self.coordinator, "controller_profile", None)
        live_msgs = (
            profile.optional_controller_live_messages
            if profile is not None
            else OPTIONAL_CONTROLLER_LIVE_MESSAGES
        )
        slow_msgs = (
            profile.optional_controller_slow_messages
            if profile is not None
            else OPTIONAL_CONTROLLER_SLOW_MESSAGES
        )
        if desc.circuit == CIRCUIT_BASS3 and desc.message in live_msgs:
            self.async_on_remove(
                self.coordinator.async_register_optional_live_poll(
                    desc.circuit, desc.message
                )
            )
        elif desc.circuit == CIRCUIT_BASS3 and desc.message in slow_msgs:
            self.async_on_remove(
                self.coordinator.async_register_optional_poll(
                    desc.circuit, desc.message
                )
            )

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor is active."""
        return self.entity_description.is_on_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes for the binary sensor."""
        if self.entity_description.attr_fn is not None:
            return self.entity_description.attr_fn(self.coordinator)
        return None
