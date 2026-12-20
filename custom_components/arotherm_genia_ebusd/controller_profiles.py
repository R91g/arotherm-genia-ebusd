"""Controller family abstraction (VRC 720 / MiPro Sense vs VRC 700 / MiPro).

Centralizes all protocol, circuit, polling queue, alias, and CSV Repair
differences between controller families so coordinator.py and platform modules
remain clean and strictly isolated.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .const import (
    CIRCUIT_700,
    CIRCUIT_BASS3,
    CONTROLLER_CIRCUITS,
    CONTROLLER_FAMILY_VRC700,
    CONTROLLER_FAMILY_VRC720,
    DEFAULT_QUICK_VETO_DURATION,
    ESSENTIAL_HYDRATION_MESSAGES,
    FALLBACK_FAST_BASS3_MESSAGES,
    FALLBACK_SLOW_BASS3_MESSAGES,
    HOLIDAY_INDEFINITE_END_DATE,
    HOLIDAY_RESET_DATE,
    OPTIONAL_CONTROLLER_ENERGY_MESSAGES,
    OPTIONAL_CONTROLLER_LIVE_MESSAGES,
    OPTIONAL_CONTROLLER_SLOW_MESSAGES,
    VRC700_CONTROLLER_CIRCUITS,
    WEEKDAYS_LIST,
    build_zone_fallback_fast_messages,
    build_zone_fallback_slow_messages,
    build_zone_hydration_messages,
    format_climate_controller_model,
    resolve_controller_family,
)


class ControllerFamily(StrEnum):
    """Supported Vaillant / Saunier Duval climate controller families."""

    VRC720 = CONTROLLER_FAMILY_VRC720
    VRC700 = CONTROLLER_FAMILY_VRC700


# Registers that exist ONLY on VRC 720 / MiPro Sense (b5 55) and MUST NEVER
# appear in 15.700.csv or in any VRC 700 hydration/fallback/optional polling queue.
VRC720_ONLY_REGISTERS: frozenset[str] = frozenset(
    {
        "Z1ManualTemp",
        "Z2ManualTemp",
        "Z3ManualTemp",
        "Z1CoolingManualTemp",
        "Z2CoolingManualTemp",
        "Z3CoolingManualTemp",
        "Z1QuickVetoDuration",
        "Z2QuickVetoDuration",
        "Z3QuickVetoDuration",
        "Z1QuickVetoEndTime",
        "Z2QuickVetoEndTime",
        "Z3QuickVetoEndTime",
        "Z1QuickVetoEndDate",
        "Z2QuickVetoEndDate",
        "Z3QuickVetoEndDate",
        "Z1HeatingState",
        "Z2HeatingState",
        "Z3HeatingState",
        "Z1RoomHumidity",
        "Z2RoomHumidity",
        "Z3RoomHumidity",
        "CoolingStartDate",
        "CoolingEndDate",
        "HolidayStartDate",
        "HolidayStartTime",
        "HolidayEndDate",
        "HolidayEndTime",
        "HolidayCancel",
        "VentilationBoost",
        "Z1Timer_Slots",
        "Z2Timer_Slots",
        "Z3Timer_Slots",
        "HwcTimer_Slots",
        "CoolingTimer_Slots",
        "Z2CoolingTimer_Slots",
        "Z3CoolingTimer_Slots",
        "CirculationTimer_Slots",
        "SilentTimer_Slots",
        "YieldThisMonth",
        "YieldLastMonth",
        "YieldThisYear",
        "YieldLastYear",
        "PrEnergySumHcThisYear",
        "PrEnergySumHcLastYear",
        "PrEnergySumHwcThisYear",
        "PrEnergySumHwcLastYear",
        "PrEnergySumCooling",
        "PrEnergySumTotal",
        "PrEnergySumTotalThisMonth",
        "PrEnergySumTotalLastMonth",
        "PrEnergySumTotalThisYear",
        "PrEnergySumTotalLastYear",
    }
    | {f"CoolingTimer_{day}" for day in WEEKDAYS_LIST}
    | {f"CirculationTimer_{day}" for day in WEEKDAYS_LIST}
    | {f"SilentTimer_{day}" for day in WEEKDAYS_LIST}
)

# VRC 700 Zone 1 fast operational fallback queue (uses logical CIRCUIT_BASS3 so
# coordinator.resolve_circuit() routes every /get to active circuit "700").
_VRC700_FAST_Z1_MESSAGES: tuple[tuple[str, str], ...] = (
    (CIRCUIT_BASS3, "Z1SFMode"),
    (CIRCUIT_BASS3, "Z1Status"),
    (CIRCUIT_BASS3, "Z1OpMode"),
    (CIRCUIT_BASS3, "Z1OpModeCooling"),
    (CIRCUIT_BASS3, "Z1RoomTemp"),
    (CIRCUIT_BASS3, "RoomHumidity"),
    (CIRCUIT_BASS3, "Z1ActualRoomTempDesired"),
    (CIRCUIT_BASS3, "Z1DayTemp"),
    (CIRCUIT_BASS3, "Z1CoolingTempDesired"),
    (CIRCUIT_BASS3, "Z1CoolingTemp"),
    (CIRCUIT_BASS3, "Z1NightTemp"),
    (CIRCUIT_BASS3, "Z1QuickVetoTemp"),
    (CIRCUIT_BASS3, "Z1TimeSlotActive"),
    (CIRCUIT_BASS3, "Z1CoolingTimeSlotActive"),
    (CIRCUIT_BASS3, "ManualCooling"),
    (CIRCUIT_BASS3, "SystemOperatingState"),
    (CIRCUIT_BASS3, "HwcOpMode"),
    (CIRCUIT_BASS3, "HwcSFMode"),
    (CIRCUIT_BASS3, "HwcTempDesired"),
    (CIRCUIT_BASS3, "HwcStatus"),
    (CIRCUIT_BASS3, "HwcStorageTemp"),
    (CIRCUIT_BASS3, "HwcFlowTemp"),
    (CIRCUIT_BASS3, "DisplayedOutsideTemp"),
    (CIRCUIT_BASS3, "OutsideTempAvg"),
    (CIRCUIT_BASS3, "WaterPressure"),
    (CIRCUIT_BASS3, "Hc1FlowTemp"),
    (CIRCUIT_BASS3, "Hc1ActualFlowTempDesired"),
    (CIRCUIT_BASS3, "CoolingReleaseStatus"),
    (CIRCUIT_BASS3, "Currenterror"),
    (CIRCUIT_BASS3, "Hc1PumpStatus"),
)

_VRC700_SLOW_Z1_MESSAGES: tuple[tuple[str, str], ...] = (
    (CIRCUIT_BASS3, "HwcLegionellaDay"),
    (CIRCUIT_BASS3, "HwcLegionellaTime"),
    (CIRCUIT_BASS3, "HydraulicScheme"),
    (CIRCUIT_BASS3, "HolidayTemp"),
    (CIRCUIT_BASS3, "HolidayStartPeriod"),
    (CIRCUIT_BASS3, "HolidayEndPeriod"),
    (CIRCUIT_BASS3, "Hc1HeatCurve"),
    (CIRCUIT_BASS3, "Hc1ExcessTemp"),
    (CIRCUIT_BASS3, "Hc1MinFlowTempDesired"),
    (CIRCUIT_BASS3, "Hc1MaxFlowTempDesired"),
    (CIRCUIT_BASS3, "Hc1SummerTempLimit"),
    (CIRCUIT_BASS3, "CoolingFlowTempDesiredMin"),
    (CIRCUIT_BASS3, "EmergencyFlowTempDesired"),
    (CIRCUIT_BASS3, "Hc1AutoOffMode"),
    (CIRCUIT_BASS3, "Hc1RoomTempSwitchOn"),
    (CIRCUIT_BASS3, "HwcMaxFlowTempDesired"),
    (CIRCUIT_BASS3, "CylinderChargeHyst"),
    (CIRCUIT_BASS3, "CylinderChargeOffset"),
    (CIRCUIT_BASS3, "MaxCylinderChargeTime"),
    (CIRCUIT_BASS3, "HwcLockTime"),
    (CIRCUIT_BASS3, "HwcParallelLoading"),
    (CIRCUIT_BASS3, "AdaptHeatCurve"),
    (CIRCUIT_BASS3, "BufferChargeOffset"),
    (CIRCUIT_BASS3, "MaxRoomHumidity"),
    (CIRCUIT_BASS3, "BivalencePointHc"),
    (CIRCUIT_BASS3, "BivalencePointHwc"),
    (CIRCUIT_BASS3, "AlternativePoint"),
    (CIRCUIT_BASS3, "CoolingOutsideTempThreshold"),
    (CIRCUIT_BASS3, "DewPointMonitoring"),
    (CIRCUIT_BASS3, "Hc1CoolingEnabled"),
    (CIRCUIT_BASS3, "Hc1DewPointOffset"),
    (CIRCUIT_BASS3, "OffsetOutsideTemp"),
    (CIRCUIT_BASS3, "ContinuosHeating"),
    (CIRCUIT_BASS3, "FrostOverRideTime"),
    (CIRCUIT_BASS3, "MultiRelaySetting"),
    (CIRCUIT_BASS3, "MultiInputSetting"),
    (CIRCUIT_BASS3, "MaintenanceDue"),
    (CIRCUIT_BASS3, "MaintenanceDate"),
    (CIRCUIT_BASS3, "Hc1CircuitType"),
    (CIRCUIT_BASS3, "Hc1MixerMovement"),
    (CIRCUIT_BASS3, "Hc1HeatCurveAdaption"),
    (CIRCUIT_BASS3, "PrEnergySumHcThisMonth"),
    (CIRCUIT_BASS3, "PrEnergySumHcLastMonth"),
    (CIRCUIT_BASS3, "PrEnergySumHc"),
    (CIRCUIT_BASS3, "PrEnergySumHwcThisMonth"),
    (CIRCUIT_BASS3, "PrEnergySumHwcLastMonth"),
    (CIRCUIT_BASS3, "PrEnergySumHwc"),
)

_VRC700_SECONDARY_ZONE_FAST_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("Z", "SFMode"),
    ("Z", "Status"),
    ("Z", "OpMode"),
    ("Z", "OpModeCooling"),
    ("Z", "RoomTemp"),
    ("Z", "ActualRoomTempDesired"),
    ("Z", "DayTemp"),
    ("Z", "CoolingTempDesired"),
    ("Z", "CoolingTemp"),
    ("Z", "NightTemp"),
    ("Z", "QuickVetoTemp"),
    ("Z", "TimeSlotActive"),
    ("Z", "CoolingTimeSlotActive"),
    ("Hc", "FlowTemp"),
    ("Hc", "ActualFlowTempDesired"),
    ("Hc", "PumpStatus"),
)

_VRC700_SECONDARY_ZONE_SLOW_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("Hc", "CircuitType"),
    ("Hc", "Status"),
    ("Hc", "HeatCurve"),
    ("Hc", "ExcessTemp"),
    ("Hc", "MinFlowTempDesired"),
    ("Hc", "MaxFlowTempDesired"),
    ("Hc", "SummerTempLimit"),
    ("Hc", "CoolingFlowTempDesiredMin"),
    ("Hc", "AutoOffMode"),
    ("Hc", "RoomTempSwitchOn"),
    ("Hc", "CoolingEnabled"),
    ("Hc", "DewPointMonitoring"),
    ("Hc", "DewPointOffset"),
    ("Hc", "MixerMovement"),
    ("Hc", "HeatCurveAdaption"),
    ("Z", "RoomZoneMapping"),
)

_VRC700_OPTIONAL_ENERGY_MESSAGES: frozenset[str] = frozenset(
    {
        "YieldTotal",
        "SolarYieldTotal",
        "PrEnergySum",
    }
)


def _build_vrc700_zone_fast_messages(zone: int) -> list[tuple[str, str]]:
    if zone not in (2, 3):
        return []
    return [
        (CIRCUIT_BASS3, f"{prefix}{zone}{suffix}")
        for prefix, suffix in _VRC700_SECONDARY_ZONE_FAST_SUFFIXES
    ]


def _build_vrc700_zone_slow_messages(zone: int) -> list[tuple[str, str]]:
    if zone not in (2, 3):
        return []
    return [
        (CIRCUIT_BASS3, f"{prefix}{zone}{suffix}")
        for prefix, suffix in _VRC700_SECONDARY_ZONE_SLOW_SUFFIXES
    ]


def _build_vrc700_timer_messages(heating_circuits: int) -> list[tuple[str, str]]:
    """Build weekly b5 24 timer messages (7 weekdays per active program)."""
    prefixes: list[str] = [
        "Z1Timer",
        "HwcTimer",
        "Z1CoolingTimer",
        "CcTimer",
        "NoiseReductionTimer",
    ]
    if heating_circuits >= 2:
        prefixes.extend(["Z2Timer", "Z2CoolingTimer"])
    if heating_circuits >= 3:
        prefixes.extend(["Z3Timer", "Z3CoolingTimer"])
    return [
        (CIRCUIT_BASS3, f"{prefix}_{day}")
        for prefix in prefixes
        for day in WEEKDAYS_LIST
    ]


@dataclass(frozen=True, slots=True)
class ControllerProfile:
    """Declarative hardware and protocol profile for a climate controller family."""

    family: ControllerFamily
    default_circuit: str
    controller_circuits: tuple[str, ...]
    scan_id_prefixes: tuple[str, ...]
    schedule_protocol: str
    supports_per_slot_temperature: bool
    max_heating_timer_slots: int
    default_quick_veto_duration_hours: float
    has_quick_veto_duration_register: bool
    has_cooling_date_lock: bool
    has_manual_cooling_days: bool
    has_ventilation_boost: bool
    has_heating_state_register: bool
    has_holiday_time_registers: bool
    multi_zone_humidity: bool
    heating_manual_temp_suffix: str
    cooling_manual_temp_suffix: str
    holiday_start_message: str
    holiday_end_message: str
    holiday_cancel_message: str | None
    holiday_reset_date_payload: str
    holiday_indefinite_end_date_payload: str
    scoped_message_aliases: Mapping[str, str]
    z1_day_temp_is_legacy_probe: bool
    optional_controller_energy_messages: frozenset[str]
    optional_controller_slow_messages: frozenset[str]
    optional_controller_live_messages: frozenset[str]
    tcp_required_find_messages: tuple[str, ...]
    tcp_required_write_signatures: tuple[tuple[str, str], ...]
    mqtt_missing_register_markers: frozenset[str]

    @property
    def is_vrc700(self) -> bool:
        """Return True when this profile represents the VRC 700 / MiPro family."""
        return self.family == ControllerFamily.VRC700

    def controller_hydration_messages(
        self, heating_circuits: int = 1
    ) -> list[tuple[str, str]]:
        """Return controller-only messages to hydrate on startup for the configured zones."""
        if self.is_vrc700:
            msgs = [*_VRC700_FAST_Z1_MESSAGES, *_VRC700_SLOW_Z1_MESSAGES]
            for zone in range(2, heating_circuits + 1):
                msgs.extend(_build_vrc700_zone_fast_messages(zone))
                msgs.extend(_build_vrc700_zone_slow_messages(zone))
            return msgs

        msgs = [(c, m) for c, m in ESSENTIAL_HYDRATION_MESSAGES if c == CIRCUIT_BASS3]
        for zone in range(2, heating_circuits + 1):
            msgs.extend(build_zone_hydration_messages(zone))
        return msgs

    def controller_fallback_fast_messages(
        self, heating_circuits: int = 1
    ) -> list[tuple[str, str]]:
        """Return fast operational fallback polling messages for the controller."""
        if self.is_vrc700:
            msgs = list(_VRC700_FAST_Z1_MESSAGES)
            for zone in range(2, heating_circuits + 1):
                msgs.extend(_build_vrc700_zone_fast_messages(zone))
            return msgs

        msgs = list(FALLBACK_FAST_BASS3_MESSAGES)
        for zone in range(2, heating_circuits + 1):
            msgs.extend(build_zone_fallback_fast_messages(zone))
        return msgs

    def controller_fallback_slow_messages(
        self, heating_circuits: int = 1
    ) -> list[tuple[str, str]]:
        """Return slow/configuration fallback polling messages for the controller."""
        if self.is_vrc700:
            msgs = list(_VRC700_SLOW_Z1_MESSAGES)
            for zone in range(2, heating_circuits + 1):
                msgs.extend(_build_vrc700_zone_slow_messages(zone))
            return msgs

        msgs = list(FALLBACK_SLOW_BASS3_MESSAGES)
        for zone in range(2, heating_circuits + 1):
            msgs.extend(build_zone_fallback_slow_messages(zone))
        return msgs

    def timer_hydration_messages(
        self, heating_circuits: int = 1
    ) -> list[tuple[str, str]]:
        """Return static weekly timer messages for profiles without *_Slots counters."""
        if self.is_vrc700:
            return _build_vrc700_timer_messages(heating_circuits)
        return []

    def resolve_scoped_alias(self, circuit: str, msg_lower: str) -> str | None:
        """Resolve a profile- and circuit-scoped alias (e.g. 700/RoomHumidity -> Z1RoomHumidity)."""
        if circuit.lower() not in self.controller_circuits:
            return None
        return self.scoped_message_aliases.get(msg_lower)

    def format_device_name(self, *, is_vaillant: bool) -> str:
        """Return the Home Assistant Device Registry name for the climate controller."""
        if self.is_vrc700:
            return (
                "multiMATIC VRC 700 (Climate Controller)"
                if is_vaillant
                else "MiPro (Climate Controller)"
            )
        return (
            "sensoCOMFORT (Climate Controller)"
            if is_vaillant
            else "MiPro Sense (Climate Controller)"
        )

    def format_device_model(
        self, active_circuit: str | None, *, is_vaillant: bool
    ) -> str:
        """Return the Home Assistant Device Registry model label for the climate controller."""
        if self.is_vrc700:
            return format_climate_controller_model(CIRCUIT_700, is_vaillant=is_vaillant)
        return format_climate_controller_model(active_circuit, is_vaillant=is_vaillant)

    def matches_scan_id(self, device_id: str | None) -> bool | None:
        """Return True if scan.15 ID matches this family, False if it matches the other, None if unknown."""
        if not device_id:
            return None
        clean = str(device_id).strip().upper()
        if not clean:
            return None
        if clean.startswith(self.scan_id_prefixes):
            return True
        other = VRC720_PROFILE if self.is_vrc700 else VRC700_PROFILE
        if clean.startswith(other.scan_id_prefixes):
            return False
        return None


VRC720_PROFILE = ControllerProfile(
    family=ControllerFamily.VRC720,
    default_circuit=CIRCUIT_BASS3,
    controller_circuits=CONTROLLER_CIRCUITS,
    scan_id_prefixes=("BASS", "BASV", "CTLS", "CTLV", "720"),
    schedule_protocol="b555",
    supports_per_slot_temperature=True,
    max_heating_timer_slots=12,
    default_quick_veto_duration_hours=DEFAULT_QUICK_VETO_DURATION,
    has_quick_veto_duration_register=True,
    has_cooling_date_lock=True,
    has_manual_cooling_days=False,
    has_ventilation_boost=True,
    has_heating_state_register=True,
    has_holiday_time_registers=True,
    multi_zone_humidity=True,
    heating_manual_temp_suffix="ManualTemp",
    cooling_manual_temp_suffix="CoolingManualTemp",
    holiday_start_message="HolidayStartDate",
    holiday_end_message="HolidayEndDate",
    holiday_cancel_message="HolidayCancel",
    holiday_reset_date_payload=HOLIDAY_RESET_DATE,
    holiday_indefinite_end_date_payload=HOLIDAY_INDEFINITE_END_DATE,
    scoped_message_aliases={},
    z1_day_temp_is_legacy_probe=True,
    optional_controller_energy_messages=OPTIONAL_CONTROLLER_ENERGY_MESSAGES,
    optional_controller_slow_messages=OPTIONAL_CONTROLLER_SLOW_MESSAGES,
    optional_controller_live_messages=OPTIONAL_CONTROLLER_LIVE_MESSAGES,
    tcp_required_find_messages=("Hc3CircuitType",),
    tcp_required_write_signatures=(),
    mqtt_missing_register_markers=frozenset(
        {
            "z1coolingmanualtemp",
            "coolingstartdate",
            "coolingenddate",
            "silenttimer_slots",
            "ventilationboost",
            "hc2circuittype",
            "hc3circuittype",
        }
    ),
)

VRC700_PROFILE = ControllerProfile(
    family=ControllerFamily.VRC700,
    default_circuit=CIRCUIT_700,
    controller_circuits=VRC700_CONTROLLER_CIRCUITS,
    scan_id_prefixes=("700",),
    schedule_protocol="b524",
    supports_per_slot_temperature=False,
    max_heating_timer_slots=3,
    default_quick_veto_duration_hours=6.0,
    has_quick_veto_duration_register=False,
    has_cooling_date_lock=False,
    has_manual_cooling_days=True,
    has_ventilation_boost=False,
    has_heating_state_register=False,
    has_holiday_time_registers=False,
    multi_zone_humidity=False,
    heating_manual_temp_suffix="DayTemp",
    cooling_manual_temp_suffix="CoolingTemp",
    holiday_start_message="HolidayStartPeriod",
    holiday_end_message="HolidayEndPeriod",
    holiday_cancel_message=None,
    holiday_reset_date_payload="01.01.2015",
    holiday_indefinite_end_date_payload="01.01.2099",
    scoped_message_aliases={"roomhumidity": "Z1RoomHumidity"},
    z1_day_temp_is_legacy_probe=False,
    optional_controller_energy_messages=_VRC700_OPTIONAL_ENERGY_MESSAGES,
    optional_controller_slow_messages=OPTIONAL_CONTROLLER_SLOW_MESSAGES,
    optional_controller_live_messages=OPTIONAL_CONTROLLER_LIVE_MESSAGES,
    tcp_required_find_messages=("SystemOperatingState", "Z1Status", "Hc3CircuitType"),
    tcp_required_write_signatures=(("HwcSFMode", "020101ff0d00"),),
    mqtt_missing_register_markers=frozenset(
        {
            "systemoperatingstate",
            "z1status",
            "z1coolingtempdesired",
            "z1timeslotactive",
            "z1coolingtimeslotactive",
        }
    ),
)

CONTROLLER_PROFILES: Mapping[ControllerFamily, ControllerProfile] = {
    ControllerFamily.VRC720: VRC720_PROFILE,
    ControllerFamily.VRC700: VRC700_PROFILE,
}


def get_controller_profile(family: str | ControllerFamily | None) -> ControllerProfile:
    """Return the ControllerProfile for a family identifier (defaults to VRC720)."""
    if family == ControllerFamily.VRC700 or family == CONTROLLER_FAMILY_VRC700:
        return VRC700_PROFILE
    return VRC720_PROFILE


def get_controller_profile_from_data(data: Mapping[str, Any]) -> ControllerProfile:
    """Resolve ControllerProfile directly from ConfigEntry.data."""
    return get_controller_profile(resolve_controller_family(data))
