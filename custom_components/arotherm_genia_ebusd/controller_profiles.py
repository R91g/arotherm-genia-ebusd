"""Controller family abstraction (VRC 720 / MiPro Sense vs VRC 700 / MiPro).

Centralizes all protocol, circuit, polling queue, alias, and CSV Repair
differences between controller families so coordinator.py and platform modules
remain clean and strictly isolated.
"""

from __future__ import annotations

import re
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

_VRC700_WEEKDAY_BY_LOWER: Mapping[str, str] = {
    day.lower(): day for day in WEEKDAYS_LIST
}
_VRC700_TIMER_WRITE_PREFIX_ALIASES: tuple[tuple[str, str], ...] = (
    ("circulationtimer_", "CcTimer_"),
    ("silenttimer_", "NoiseReductionTimer_"),
    ("coolingtimer_", "Z1CoolingTimer_"),
)
_VRC720_MULTI_SLOT_TIMER_RE = re.compile(
    r"^(?:z[123]timer|z[123]coolingtimer|coolingtimer|hwctimer|"
    r"circulationtimer|cctimer|silenttimer|noisereductiontimer)"
    r"_(?:slots|[a-z]+_slot\d+)$",
    re.IGNORECASE,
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


# Weekly schedule entities (calendars + weekly summary sensors) shared by both
# VRC 720 (b5 55) and VRC 700 (b5 24). Retained as explicit suffix sets so
# _async_sync_profile_entities can reversibly re-enable entries that v1.6.0-beta.1
# disabled via RegistryEntryDisabler.INTEGRATION without touching USER-disabled ones.
WEEKLY_SCHEDULE_CALENDAR_UNIQUE_ID_SUFFIXES: frozenset[str] = frozenset(
    {
        "calendar_z1timer",
        "calendar_hwctimer",
        "calendar_coolingtimer",
        "calendar_circulationtimer",
        "calendar_silenttimer",
        "calendar_z2timer",
        "calendar_z2coolingtimer",
        "calendar_z3timer",
        "calendar_z3coolingtimer",
    }
)

WEEKLY_SCHEDULE_SENSOR_UNIQUE_ID_SUFFIXES: frozenset[str] = frozenset(
    {
        "bass3_z1timer_weekly_schedule",
        "bass3_hwctimer_weekly_schedule",
        "bass3_coolingtimer_weekly_schedule",
        "bass3_circulationtimer_weekly_schedule",
        "bass3_silenttimer_weekly_schedule",
        "bass3_z2timer_weekly_schedule",
        "bass3_z2coolingtimer_weekly_schedule",
        "bass3_z3timer_weekly_schedule",
        "bass3_z3coolingtimer_weekly_schedule",
    }
)

# Default-disabled VRC 720-exclusive optional energy/yield sensors.
# Kept separate so _async_sync_profile_entities disables them if active when switching
# 720 -> 700, but never auto-enables them by default when restarting or switching to 720.
VRC720_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES: frozenset[str] = frozenset(
    {
        "bass3_prenergysumhcthisyear_value",
        "bass3_prenergysumhclastyear_value",
        "bass3_prenergysumhwcthisyear_value",
        "bass3_prenergysumhwclastyear_value",
        "bass3_prenergysumcooling_value",
        "bass3_prenergysumtotalthismonth_value",
        "bass3_prenergysumtotallastmonth_value",
        "bass3_prenergysumtotalthisyear_value",
        "bass3_prenergysumtotallastyear_value",
        "bass3_yieldthismonth_value",
        "bass3_yieldlastmonth_value",
        "bass3_yieldthisyear_value",
        "bass3_yieldlastyear_value",
    }
)

# Entity unique_id suffixes (lowercase, without entry_id prefix) exclusive to each family.
# Used by _async_sync_profile_entities for reversible 720 <-> 700 reconfiguration.
VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES: frozenset[str] = (
    frozenset(
        {
            "switch_bass3_ventilation_boost",
            "switch_bass3_coolinglock1_season",
            "datetime_bass3_cooling_start",
            "datetime_bass3_cooling_end",
            "calculated_ventilationboostremaining_value",
            "bass3_z2roomhumidity_value",
            "bass3_z3roomhumidity_value",
            *(f"binary_bass3_z{z}heatingstate_value" for z in (1, 2, 3)),
            *(f"number_bass3_z{z}manualtemp_value" for z in (1, 2, 3)),
            *(f"number_bass3_z{z}coolingmanualtemp_value" for z in (1, 2, 3)),
            *(f"number_bass3_z{z}quickvetoduration_value" for z in (1, 2, 3)),
        }
    )
    | VRC720_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES
)

VRC700_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES: frozenset[str] = frozenset(
    {
        "binary_bass3_hwcenabled_value",
    }
)

VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES: frozenset[str] = (
    frozenset(
        {
            "number_700_manualcooling_value",
            *(f"number_700_z{z}daytemp_value" for z in (1, 2, 3)),
        }
    )
    | VRC700_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES
)

VRC700_DAY_TEMP_UNIQUE_ID_SUFFIXES: frozenset[str] = frozenset(
    f"number_700_z{z}daytemp_value" for z in (1, 2, 3)
)


@dataclass(frozen=True, slots=True)
class ControllerProfile:
    """Declarative hardware and protocol profile for a climate controller family."""

    family: ControllerFamily
    default_circuit: str
    controller_circuits: tuple[str, ...]
    scan_id_prefixes: tuple[str, ...]
    schedule_protocol: str
    has_weekly_schedule_backend: bool
    supports_per_slot_temperature: bool
    max_heating_timer_slots: int
    timer_write_fields: tuple[str, ...]
    default_quick_veto_duration_hours: float
    has_quick_veto_duration_register: bool
    has_cooling_date_lock: bool
    has_manual_cooling_days: bool
    has_ventilation_boost: bool
    has_heating_state_register: bool
    has_holiday_time_registers: bool
    has_extended_energy_counters: bool
    has_hwc_enabled_register: bool
    multi_zone_humidity: bool
    has_manual_heating_temp_register: bool
    has_day_temp_register: bool
    has_cooling_manual_temp_register: bool
    heating_manual_temp_suffix: str
    cooling_manual_temp_suffix: str
    holiday_start_message: str
    holiday_end_message: str
    holiday_cancel_message: str | None
    holiday_reset_date_payload: str
    holiday_indefinite_end_date_payload: str
    scoped_message_aliases: Mapping[str, str]
    logical_to_wire_messages: Mapping[str, str]
    z1_day_temp_is_legacy_probe: bool
    night_temp_max_value: float
    dew_point_offset_min_value: float
    hwc_temp_max_value: float
    holiday_temp_max_value: float
    cooling_op_mode_options: tuple[str, ...]
    exclusive_unique_id_suffixes: frozenset[str]
    inactive_profile_unique_id_suffixes: frozenset[str]
    blocked_write_message_prefixes: tuple[str, ...]
    blocked_write_timer_circuit_types: frozenset[str]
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

    def supports_capability(self, capability: str | None) -> bool:
        """Return True when the optional declarative capability flag is enabled on this profile."""
        if capability is None:
            return True
        return bool(getattr(self, capability, False))

    def heating_manual_temp_message(self, zone: int = 1) -> str:
        """Return the zone manual/day heating setpoint register name (Z{n}ManualTemp or Z{n}DayTemp)."""
        return f"Z{zone}{self.heating_manual_temp_suffix}"

    def cooling_manual_temp_message(self, zone: int = 1) -> str:
        """Return the zone cooling setpoint register name (Z{n}CoolingManualTemp or Z{n}CoolingTemp)."""
        return f"Z{zone}{self.cooling_manual_temp_suffix}"

    def format_holiday_date_payload(self, day: int, month: int, full_year: int) -> str:
        """Format a calendar date for eBUSd Holiday start/end writes (DD;MM;YY or DD.MM.YYYY)."""
        if self.has_holiday_time_registers:
            return f"{day:02d};{month:02d};{full_year % 100:02d}"
        return f"{day:02d}.{month:02d}.{full_year:04d}"

    def clamp_quick_veto_duration(self, duration: float) -> float:
        """Clamp requested quick veto duration to the valid range for this controller family."""
        max_hours = (
            12.0
            if self.has_quick_veto_duration_register
            else self.default_quick_veto_duration_hours
        )
        return max(0.5, min(max_hours, round(float(duration), 1)))

    def supports_early_software_veto_cancel(self, duration: float) -> bool:
        """Return True when HA must actively cancel a fixed-duration hardware veto early."""
        return (
            not self.has_quick_veto_duration_register
            and duration < self.default_quick_veto_duration_hours - 1e-6
        )

    def is_cooling_active(
        self,
        *,
        hc_cooling_enabled: str,
        cool_mode: str,
        heat_mode: str,
        cooling_release: str,
        manual_cooling_days: int | None,
        system_operating_state: str,
        broadcast_cooling_status: str,
        latched_cooling_season: bool = False,
        outside_temp: float | None = None,
        outside_temp_avg: float | None = None,
        cooling_outside_temp_threshold: float | None = None,
        hc_summer_temp_limit: float | None = None,
    ) -> bool:
        """Evaluate whether cooling mode is active for a zone under this controller's seasonal rules.

        - VRC 720 (date-locked cooling season): ``cool_mode == 'day'`` or heating explicitly off
          with ``cooling_release == 'on'`` is active cooling. When BOTH heating and cooling are
          enabled year-round (``Z{n}OpMode`` and ``Z{n}OpModeCooling`` in ``auto``/``night``),
          ``CoolingReleaseStatus`` can remain ``'on'`` even in winter (#41), so live
          ``SystemOperatingState`` / ``broadcast/CoolingStatus``, latched cooling season, and
          outdoor temperatures vs ``CoolingOutsideTempThreshold`` / ``Hc{n}SummerTempLimit``
          disambiguate winter standby/DHW from summer cooling.
        - VRC 700 (no cooling date lock): ``Z{n}OpMode`` and ``Z{n}OpModeCooling='auto'``
          coexist year-round by default and ``CoolingReleaseStatus`` reflects the installer
          automatic-cooling setting (stays ``'on'`` in winter). Cooling requires
          ``cool_mode`` enabled for this zone; with active heating and ``ManualCooling == 0``,
          cooling requires live cooling evidence (``SystemOperatingState == 'cooling'`` or
          ``broadcast/CoolingStatus == 'on'``), a latched cooling season while in standby/dhw,
          or heating explicitly off (``Z{n}OpMode == 'off'``).
        """
        if hc_cooling_enabled in ("off", "0", "no", "false"):
            return False

        if self.has_manual_cooling_days and not self.has_cooling_date_lock:
            if cool_mode == "off":
                return False
            if manual_cooling_days is not None and manual_cooling_days > 0:
                if cooling_release == "off":
                    return False
                return system_operating_state != "heating"
            if cool_mode not in ("auto", "day", "night"):
                return False
            heat_active = heat_mode in ("auto", "day", "night")
            if not heat_active:
                return True
            real_cooling_evidence = (
                system_operating_state == "cooling"
                or broadcast_cooling_status in ("on", "1", "true")
            )
            if real_cooling_evidence:
                return True
            return latched_cooling_season and system_operating_state != "heating"

        if cool_mode in ("auto", "day", "night"):
            if cool_mode == "day":
                return True
            if cooling_release == "off":
                return False
            heat_active = heat_mode in ("auto", "day", "night")
            if cooling_release == "on":
                if not heat_active:
                    return True
                if system_operating_state == "cooling" or broadcast_cooling_status in (
                    "on",
                    "1",
                    "true",
                ):
                    return True
                if system_operating_state == "heating":
                    return False
                if latched_cooling_season:
                    return True
                valid_out_avg = (
                    outside_temp_avg
                    if outside_temp_avg is not None
                    and -50.0 <= outside_temp_avg <= 60.0
                    else None
                )
                valid_out = (
                    outside_temp
                    if outside_temp is not None and -50.0 <= outside_temp <= 60.0
                    else None
                )
                cooling_temp = valid_out_avg if valid_out_avg is not None else valid_out
                if (
                    cooling_outside_temp_threshold is not None
                    and 0.0 < cooling_outside_temp_threshold < 60.0
                    and cooling_temp is not None
                ):
                    return cooling_temp >= cooling_outside_temp_threshold
                if (
                    hc_summer_temp_limit is not None
                    and 0.0 < hc_summer_temp_limit < 60.0
                    and valid_out is not None
                ):
                    return valid_out >= hc_summer_temp_limit
                return True
            return not heat_active

        return False

    def wire_message_for_logical(self, logical_message: str) -> str:
        """Map a logical entity register name to the wire CSV name for active polling."""
        return self.logical_to_wire_messages.get(logical_message, logical_message)

    def number_bounds_override(self, key: str) -> tuple[float | None, float | None]:
        """Return optional (min_override, max_override) bounds for profile-specific number ranges."""
        if key in ("z1_night_temp", "z2_night_temp", "z3_night_temp"):
            return (None, self.night_temp_max_value)
        if key in (
            "hc1_dew_point_offset",
            "hc2_dew_point_offset",
            "hc3_dew_point_offset",
        ):
            return (self.dew_point_offset_min_value, None)
        if key == "hwc_temp_desired":
            return (None, self.hwc_temp_max_value)
        if key == "holiday_temp":
            return (None, self.holiday_temp_max_value)
        return (None, None)

    def select_options_override(self, key: str) -> list[str] | None:
        """Return optional profile-specific select options list for a select key."""
        if key in (
            "z1_op_mode_cooling",
            "z2_op_mode_cooling",
            "z3_op_mode_cooling",
        ):
            return list(self.cooling_op_mode_options)
        return None

    def get_write_block_reason(self, message: str) -> str | None:
        """Return a reason string if writes to `message` are blocked on this profile, else None."""
        msg_lower = message.strip().lower()
        for prefix in self.blocked_write_message_prefixes:
            if msg_lower == prefix or msg_lower.startswith(f"{prefix}_"):
                return (
                    f"Writing '{message}' is currently blocked on {self.family.value} "
                    "(read-only until the eBUS write instance byte 0xff vs 0x00 is confirmed on hardware)."
                )
        return None

    def resolve_write_message(self, message: str) -> tuple[str, str | None]:
        """Resolve a controller write message name and optional block reason for this profile.

        On VRC 700 (b5 24):
        - Rejects VRC 720-only `_SlotN` / `_Slots` schedule register writes.
        - Translates VRC 720 canonical weekday schedule aliases to their 15.700.csv /
          15.b7s.csv wire names (`CirculationTimer_<Day>` -> `CcTimer_<Day>`,
          `SilentTimer_<Day>` -> `NoiseReductionTimer_<Day>`,
          `CoolingTimer_<Day>` -> `Z1CoolingTimer_<Day>`).
        """
        stripped = message.strip()
        if not self.is_vrc700:
            return stripped, self.get_write_block_reason(stripped)

        if _VRC720_MULTI_SLOT_TIMER_RE.match(stripped):
            return (
                stripped,
                (
                    f"Writing '{stripped}' is not supported on {self.family.value}: "
                    "b5 24 schedules use a single message per weekday (for example "
                    "'Z1Timer_Monday', 'CcTimer_Monday', 'NoiseReductionTimer_Monday') "
                    "without '_SlotN' or '_Slots' registers."
                ),
            )

        msg_lower = stripped.lower()
        for alias_prefix, wire_prefix in _VRC700_TIMER_WRITE_PREFIX_ALIASES:
            if msg_lower.startswith(alias_prefix):
                suffix = stripped[len(alias_prefix) :]
                canonical_day = _VRC700_WEEKDAY_BY_LOWER.get(suffix.lower())
                if canonical_day is not None:
                    resolved = f"{wire_prefix}{canonical_day}"
                    return resolved, self.get_write_block_reason(resolved)

        return stripped, self.get_write_block_reason(stripped)

    def get_timer_write_block_reason(self, circuit_type: str) -> str | None:
        """Return a reason string if weekly timer writes for `circuit_type` are blocked, else None."""
        if circuit_type.strip().lower() in self.blocked_write_timer_circuit_types:
            return (
                f"Writing '{circuit_type}' time program is currently blocked on {self.family.value} "
                "(read-only until the eBUS write instance byte 0xff vs 0x00 is confirmed on hardware)."
            )
        return None

    def get_schedule_service_block_reason(
        self, circuit_type: str | None = None, *, is_write: bool = False
    ) -> str | None:
        """Return a reason string if weekly schedule services are blocked on this profile."""
        if is_write and circuit_type is not None:
            specific = self.get_timer_write_block_reason(circuit_type)
            if specific is not None:
                return specific
        if not self.has_weekly_schedule_backend:
            action = "writing" if is_write else "reading"
            return (
                f"Weekly time program {action} is not yet supported on {self.family.value} "
                "(the b5 24 schedule backend is planned for v1.6.0-beta.2). "
                "Use read_parameter or dump_mqtt_values for diagnostic bus telemetry."
            )
        return None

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

    def timer_midnight_rollover_messages(
        self, heating_circuits: int = 1
    ) -> list[tuple[str, str]]:
        """Return one subscribed message per active weekly timer program to trigger midnight UI refresh."""
        if self.is_vrc700:
            prefixes: list[str] = [
                "Z1Timer",
                "HwcTimer",
                "Z1CoolingTimer",
                "CcTimer",
                "NoiseReductionTimer",
            ]
            if heating_circuits >= 2:
                prefixes.extend(("Z2Timer", "Z2CoolingTimer"))
            if heating_circuits >= 3:
                prefixes.extend(("Z3Timer", "Z3CoolingTimer"))
            return [(CIRCUIT_BASS3, f"{prefix}_Monday") for prefix in prefixes]

        b555_prefixes: list[str] = [
            "Z1Timer",
            "HwcTimer",
            "CoolingTimer",
            "CirculationTimer",
            "SilentTimer",
        ]
        if heating_circuits >= 2:
            b555_prefixes.extend(("Z2Timer", "Z2CoolingTimer"))
        if heating_circuits >= 3:
            b555_prefixes.extend(("Z3Timer", "Z3CoolingTimer"))
        return [(CIRCUIT_BASS3, f"{prefix}_Slots") for prefix in b555_prefixes]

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
            vrc700_circuit = (
                active_circuit
                if active_circuit in self.controller_circuits
                else CIRCUIT_700
            )
            return format_climate_controller_model(
                vrc700_circuit, is_vaillant=is_vaillant
            )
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
    has_weekly_schedule_backend=True,
    supports_per_slot_temperature=True,
    max_heating_timer_slots=12,
    timer_write_fields=(
        "total_slots",
        "from_hour",
        "from_min",
        "to_hour",
        "to_min",
        "temp",
    ),
    default_quick_veto_duration_hours=DEFAULT_QUICK_VETO_DURATION,
    has_quick_veto_duration_register=True,
    has_cooling_date_lock=True,
    has_manual_cooling_days=False,
    has_ventilation_boost=True,
    has_heating_state_register=True,
    has_holiday_time_registers=True,
    has_extended_energy_counters=True,
    has_hwc_enabled_register=False,
    multi_zone_humidity=True,
    has_manual_heating_temp_register=True,
    has_day_temp_register=False,
    has_cooling_manual_temp_register=True,
    heating_manual_temp_suffix="ManualTemp",
    cooling_manual_temp_suffix="CoolingManualTemp",
    holiday_start_message="HolidayStartDate",
    holiday_end_message="HolidayEndDate",
    holiday_cancel_message="HolidayCancel",
    holiday_reset_date_payload=HOLIDAY_RESET_DATE,
    holiday_indefinite_end_date_payload=HOLIDAY_INDEFINITE_END_DATE,
    scoped_message_aliases={},
    logical_to_wire_messages={},
    z1_day_temp_is_legacy_probe=True,
    night_temp_max_value=25.0,
    dew_point_offset_min_value=-5.0,
    hwc_temp_max_value=68.0,
    holiday_temp_max_value=24.0,
    cooling_op_mode_options=("off", "auto", "day", "night"),
    exclusive_unique_id_suffixes=VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES,
    inactive_profile_unique_id_suffixes=VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES,
    blocked_write_message_prefixes=(),
    blocked_write_timer_circuit_types=frozenset(),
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
    scan_id_prefixes=("700", "B7S"),
    schedule_protocol="b524",
    has_weekly_schedule_backend=True,
    supports_per_slot_temperature=False,
    max_heating_timer_slots=3,
    timer_write_fields=("0", "1", "2", "3", "4", "5"),
    default_quick_veto_duration_hours=6.0,
    has_quick_veto_duration_register=False,
    has_cooling_date_lock=False,
    has_manual_cooling_days=True,
    has_ventilation_boost=False,
    has_heating_state_register=False,
    has_holiday_time_registers=False,
    has_extended_energy_counters=False,
    has_hwc_enabled_register=True,
    multi_zone_humidity=False,
    has_manual_heating_temp_register=False,
    has_day_temp_register=True,
    has_cooling_manual_temp_register=False,
    heating_manual_temp_suffix="DayTemp",
    cooling_manual_temp_suffix="CoolingTemp",
    holiday_start_message="HolidayStartPeriod",
    holiday_end_message="HolidayEndPeriod",
    holiday_cancel_message=None,
    holiday_reset_date_payload="01.01.2015",
    holiday_indefinite_end_date_payload="01.01.2099",
    scoped_message_aliases={
        "roomhumidity": "Z1RoomHumidity",
        "prenergysum": "PrEnergySumTotal",
    },
    logical_to_wire_messages={
        "PrEnergySumTotal": "PrEnergySum",
    },
    z1_day_temp_is_legacy_probe=False,
    night_temp_max_value=30.0,
    dew_point_offset_min_value=-10.0,
    hwc_temp_max_value=70.0,
    holiday_temp_max_value=30.0,
    cooling_op_mode_options=("off", "auto", "day"),
    exclusive_unique_id_suffixes=VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES,
    inactive_profile_unique_id_suffixes=VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES,
    blocked_write_message_prefixes=(),
    blocked_write_timer_circuit_types=frozenset(),
    optional_controller_energy_messages=_VRC700_OPTIONAL_ENERGY_MESSAGES,
    optional_controller_slow_messages=OPTIONAL_CONTROLLER_SLOW_MESSAGES
    | frozenset({"HwcEnabled"}),
    optional_controller_live_messages=OPTIONAL_CONTROLLER_LIVE_MESSAGES,
    tcp_required_find_messages=(
        "SystemOperatingState",
        "Z1Status",
        "Hc3CircuitType",
        "HwcEnabled",
    ),
    tcp_required_write_signatures=(("HwcSFMode", "020101ff0d00"),),
    mqtt_missing_register_markers=frozenset(
        {
            "systemoperatingstate",
            "z1status",
            "z1coolingtempdesired",
            "z1timeslotactive",
            "z1coolingtimeslotactive",
            "hwcenabled",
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


def get_coordinator_profile(coordinator: Any) -> ControllerProfile:
    """Return a real ControllerProfile from a coordinator (defaults to VRC720 for mocks)."""
    profile = getattr(coordinator, "controller_profile", None)
    return profile if isinstance(profile, ControllerProfile) else VRC720_PROFILE


def parse_controller_date_message(
    msg: Mapping[str, Any] | None,
) -> tuple[int, int, int] | None:
    """Parse a controller date message dict into (day, month, full_year).

    Supports both VRC 720 structured dicts (``{'day': d, 'month': m, 'year': yy}``)
    and VRC 700 HDA:3 string payloads (``{'value': 'DD.MM.YYYY'}``).
    """
    if not isinstance(msg, Mapping):
        return None
    day = msg.get("day")
    month = msg.get("month")
    year = msg.get("year")
    if (
        isinstance(day, int)
        and not isinstance(day, bool)
        and isinstance(month, int)
        and not isinstance(month, bool)
        and isinstance(year, int)
        and not isinstance(year, bool)
    ):
        full_year = year if year >= 100 else 2000 + year
        return (day, month, full_year)

    raw = msg.get("value")
    if not isinstance(raw, str):
        raw = msg.get("date")
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if "." in text:
        parts = text.split(".")
        if len(parts) == 3:
            try:
                d_i, m_i, y_i = int(parts[0]), int(parts[1]), int(parts[2])
                full_year = y_i if y_i >= 100 else 2000 + y_i
                return (d_i, m_i, full_year)
            except ValueError:
                return None
    if "-" in text:
        parts = text.split("-")
        if len(parts) == 3:
            try:
                y_i, m_i, d_i = int(parts[0]), int(parts[1]), int(parts[2])
                full_year = y_i if y_i >= 100 else 2000 + y_i
                return (d_i, m_i, full_year)
            except ValueError:
                return None
    return None
