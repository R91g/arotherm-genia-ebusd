"""Sensor platform for Saunier Duval GeniaAir Max ES & MiPro Sense (Telemetry, Energy, COP, Weekly Timers)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CALC_CIRCUIT,
    CIRCUIT_BASS3,
    CIRCUIT_GLOBAL,
    CIRCUIT_HMU,
    CIRCUIT_HMUX0,
    CIRCUIT_VWZIO,
    CONTROLLER_CIRCUITS,
    DAY_SHORT_KEYS,
    DEFAULT_MAX_TIMER_SLOTS,
    DEVICE_CLIMATE_CONTROLLER,
    DOMAIN,
    MAX_SLOTS_BY_TIMER_PREFIX,
    OPTIONAL_CONTROLLER_ENERGY_MESSAGES,
    OPTIONAL_CONTROLLER_LIVE_MESSAGES,
    OPTIONAL_CONTROLLER_SLOW_MESSAGES,
    OPTIONAL_OUTDOOR_LIVE_MESSAGES,
    OPTIONAL_OUTDOOR_SLOW_MESSAGES,
    OPTIONAL_VWZIO_LIVE_MESSAGES,
    OPTIONAL_VWZIO_SLOW_MESSAGES,
    OUTDOOR_CIRCUITS,
    WEEKDAYS_LIST,
)
from .controller_profiles import get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator
from .entity import SaunierGeniaEntity
from .sensor_descriptions import (
    SECONDARY_WEEKLY_SCHEDULE_SENSORS,
    SENSOR_DESCRIPTIONS,
    WEEKLY_SCHEDULE_SENSORS,
    SaunierGeniaSensorEntityDescription,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Saunier Duval eBUSd Sensor entities."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = []
    active_zones = getattr(coordinator, "heating_circuits", 1)
    profile = get_coordinator_profile(coordinator)

    # Entity Factory: Iterate over declarative entity descriptions from sensor_descriptions.py.
    # Dynamically filter entities based on the user's hardware configuration and controller profile.
    for description in SENSOR_DESCRIPTIONS:
        if (
            description.requires_wireless_unit
            and not coordinator.has_wireless_room_unit
        ):
            continue
        if description.requires_vr70 and not coordinator.has_vr70:
            continue
        if description.requires_vr71 and not getattr(coordinator, "has_vr71", False):
            continue
        if description.min_zone > active_zones:
            continue
        if not profile.supports_capability(description.required_capability):
            continue
        entities.append(SaunierGeniaSensor(coordinator, description))

    # Weekly schedule summary entities (aggregates the 7 daily time slots into weekly timetable sensors)
    if profile.has_weekly_schedule_backend:
        for translation_key, timer_prefix in WEEKLY_SCHEDULE_SENSORS:
            entities.append(
                SaunierGeniaWeeklyScheduleSensor(
                    coordinator, translation_key, timer_prefix
                )
            )
        for (
            translation_key,
            timer_prefix,
            min_zone,
        ) in SECONDARY_WEEKLY_SCHEDULE_SENSORS:
            if min_zone <= active_zones:
                entities.append(
                    SaunierGeniaWeeklyScheduleSensor(
                        coordinator, translation_key, timer_prefix
                    )
                )

    async_add_entities(entities)


class SaunierGeniaSensor(SaunierGeniaEntity, SensorEntity):
    """Representation of a Saunier Duval eBUSd Telemetry or Energy Sensor."""

    entity_description: SaunierGeniaSensorEntityDescription

    def __init__(
        self,
        coordinator: SaunierGeniaCoordinator,
        description: SaunierGeniaSensorEntityDescription,
    ) -> None:
        """Initialize the sensor entity."""
        raw_hc = getattr(coordinator, "heating_circuits", 1)
        hc_count = (
            max(1, min(3, raw_hc))
            if isinstance(raw_hc, int) and not isinstance(raw_hc, bool)
            else 1
        )
        profile = get_coordinator_profile(coordinator)
        subs = [(description.circuit, description.message)]
        if description.fallback_circuit and description.fallback_message:
            subs.append((description.fallback_circuit, description.fallback_message))
        if description.key == "water_pressure":
            subs.extend(
                [
                    (c, msg)
                    for c in OUTDOOR_CIRCUITS
                    for msg in ("FlowPressure", "RunDataWaterPressure", "Status07")
                ]
            )
        elif description.key == "wireless_room_target_temp":
            subs.append((CIRCUIT_BASS3, profile.heating_manual_temp_message(1)))
        elif description.key == "z1_actual_room_temp_desired":
            subs.append((CIRCUIT_BASS3, "Z1OpMode"))
        elif description.key == "z2_actual_room_temp_desired":
            subs.append((CIRCUIT_BASS3, "Z2OpMode"))
        elif description.key == "z3_actual_room_temp_desired":
            subs.append((CIRCUIT_BASS3, "Z3OpMode"))
        elif description.key in (
            "z2_quick_veto_remaining_time",
            "z3_quick_veto_remaining_time",
        ):
            zone_num = 2 if description.key.startswith("z2_") else 3
            z_prefix = f"Z{zone_num}"
            subs.extend(
                [
                    (CALC_CIRCUIT, f"{z_prefix}QuickVetoRemaining"),
                    (CIRCUIT_BASS3, f"{z_prefix}SFMode"),
                    (CIRCUIT_BASS3, f"{z_prefix}Status"),
                    (CIRCUIT_BASS3, f"{z_prefix}QuickVetoTemp"),
                    (CIRCUIT_BASS3, f"{z_prefix}CoolingTempDesired"),
                    (CIRCUIT_BASS3, profile.cooling_manual_temp_message(zone_num)),
                    (CIRCUIT_BASS3, f"{z_prefix}OpModeCooling"),
                ]
            )
            if profile.has_quick_veto_duration_register:
                subs.extend(
                    [
                        (CIRCUIT_BASS3, f"{z_prefix}QuickVetoDuration"),
                        (CIRCUIT_BASS3, f"{z_prefix}QuickVetoEndDate"),
                    ]
                )
        elif description.key == "holiday_duration_remaining":
            subs.extend(
                [
                    (CIRCUIT_BASS3, profile.holiday_start_message),
                    (CIRCUIT_BASS3, profile.holiday_end_message),
                    (CIRCUIT_BASS3, "Z1Status"),
                    (CALC_CIRCUIT, "HolidayRemaining"),
                ]
            )
            if profile.has_holiday_time_registers:
                subs.extend(
                    [
                        (CIRCUIT_BASS3, "HolidayStartTime"),
                        (CIRCUIT_BASS3, "HolidayEndTime"),
                    ]
                )
        elif description.key == "cooling_duration_remaining":
            subs.extend(
                [
                    (CIRCUIT_BASS3, "CoolingReleaseStatus"),
                    *(
                        (CIRCUIT_BASS3, f"Z{z}OpModeCooling")
                        for z in range(1, hc_count + 1)
                    ),
                ]
            )
            if profile.has_manual_cooling_days:
                subs.append((CIRCUIT_BASS3, "ManualCooling"))
            else:
                subs.append((CIRCUIT_BASS3, "CoolingStartDate"))
        elif description.key == "vwzio_secondary_circuit_status":
            subs.extend(
                [
                    *(
                        (CIRCUIT_BASS3, f"Hc{z}PumpStatus")
                        for z in range(1, hc_count + 1)
                    ),
                    (CIRCUIT_BASS3, "CoolingReleaseStatus"),
                ]
            )
        elif description.key == "sg_ready_status":
            subs.extend(
                [
                    (CIRCUIT_BASS3, "MultiInputSetting"),
                    (CIRCUIT_VWZIO, "SecondaryCircuitStatusStandby"),
                    (CIRCUIT_VWZIO, "SecondaryCircuitStatusHwc"),
                    (CIRCUIT_VWZIO, "SecondaryCircuitStatus03"),
                ]
            )
        elif description.key == "lpc_power_limit":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "LpcPowerLimit"),
                    (CIRCUIT_HMU, "LpcPowerLimit"),
                    (CIRCUIT_BASS3, "GatewayLpcSignal"),
                    (CIRCUIT_VWZIO, "LpcNominalPowerRange"),
                    (CIRCUIT_HMUX0, "LpcNominalPowerRange"),
                    (CIRCUIT_HMU, "LpcNominalPowerRange"),
                ]
            )
        elif description.key == "lpc_nominal_max_power":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "LpcNominalPowerRange"),
                    (CIRCUIT_HMU, "LpcNominalPowerRange"),
                ]
            )
        elif description.key == "quick_veto_remaining_time":
            subs.extend(
                [
                    (CIRCUIT_BASS3, "Z1SFMode"),
                    (CIRCUIT_BASS3, "Z1QuickVetoTemp"),
                    (CIRCUIT_BASS3, "Z1CoolingTempDesired"),
                    (CIRCUIT_BASS3, profile.cooling_manual_temp_message(1)),
                    (CIRCUIT_BASS3, "Z1OpModeCooling"),
                ]
            )
            if profile.has_quick_veto_duration_register:
                subs.extend(
                    [
                        (CIRCUIT_BASS3, "Z1QuickVetoDuration"),
                        (CIRCUIT_BASS3, "Z1QuickVetoEndTime"),
                        (CIRCUIT_BASS3, "Z1QuickVetoEndDate"),
                    ]
                )
        elif description.key == "ventilation_remaining_time":
            subs.extend(
                [
                    (CIRCUIT_BASS3, "Z1Status"),
                    (CIRCUIT_BASS3, "Z1SFMode"),
                ]
            )
        elif description.key == "electric_power_consumption":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "PowerStatus"),
                    (CIRCUIT_HMUX0, "RunDataElectricPowerConsumption"),
                    (CIRCUIT_HMU, "PowerStatus"),
                    (CIRCUIT_HMU, "RunDataElectricPowerConsumption"),
                ]
            )
        elif description.key == "hmu_current_error":
            subs.extend([(c, "Currenterror") for c in OUTDOOR_CIRCUITS])
        elif description.key == "controller_current_error":
            subs.extend(
                [
                    (c, "Currenterror")
                    for c in getattr(
                        coordinator, "controller_circuits", CONTROLLER_CIRCUITS
                    )
                ]
            )
        elif description.key == "energy_thermal_hc":
            subs.extend(
                [
                    (CIRCUIT_BASS3, "PrEnergySumHc"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldHc"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricHc"),
                ]
            )
        elif description.key == "energy_thermal_hwc":
            subs.extend(
                [
                    (CIRCUIT_BASS3, "PrEnergySumHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyEnvYieldHwc"),
                    (CIRCUIT_HMUX0, "PrEnergyElectricHwc"),
                ]
            )
        elif description.key == "energy_thermal_cool":
            subs.append((CIRCUIT_HMUX0, "PrEnergyEnvYieldCool"))
        elif description.key == "ebus_bus_health":
            subs.extend(
                [
                    (CIRCUIT_GLOBAL, "running"),
                    (CIRCUIT_GLOBAL, "signal"),
                ]
            )
        elif description.key == "subcooling":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "SubcoolingTemp"),
                    (CIRCUIT_HMU, "SubcoolingTemp"),
                    (CIRCUIT_HMUX0, "RunDataCondensationTemp"),
                    (CIRCUIT_HMUX0, "RunDataCondensateTemp"),
                    (CIRCUIT_HMU, "RunDataCondensationTemp"),
                    (CIRCUIT_HMU, "RunDataCondensateTemp"),
                ]
            )
        elif description.key == "stats_hwc_valve_switches":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "RunStatsHwcStarts"),
                    (CIRCUIT_VWZIO, "RunStatsHwcStarts"),
                ]
            )
        elif description.key == "stats_condensate_tray_heater_hours":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "RunStatsDeiceHours"),
                    (CIRCUIT_HMU, "RunStatsDeiceHours"),
                ]
            )
        elif description.key == "stats_condensate_tray_heater_switches":
            subs.extend(
                [
                    (CIRCUIT_HMUX0, "RunStatsDeiceStarts"),
                    (CIRCUIT_HMU, "RunStatsDeiceStarts"),
                ]
            )

        c = description.circuit.lower()
        m = description.message.lower()
        f = description.field.lower()
        unique_id_suffix = description.unique_id_suffix or f"{c}_{m}_{f}"

        super().__init__(
            coordinator=coordinator,
            device_key=description.device_key,
            translation_key=description.translation_key or description.key,
            subscriptions=list(dict.fromkeys(subs)),
            unique_id_suffix=unique_id_suffix,
        )
        self.entity_description = description
        if description.key in {
            "ebusd_symbol_rate",
            "ebusd_reconnects",
            "ebusd_masters",
            "ebusd_arbitration_latency",
            "ebusd_symbol_latency",
            "ebusd_missing_csv_devices",
        }:
            self._attr_entity_registry_enabled_default = (
                coordinator.is_ebusd_tcp_enabled
            )

    async def async_added_to_hass(self) -> None:
        """Subscribe to updates and register optional energy counters for 6h polling."""
        await super().async_added_to_hass()
        desc = self.entity_description
        if desc.circuit == CIRCUIT_BASS3:
            profile = getattr(self.coordinator, "controller_profile", None)
            energy_msgs = (
                profile.optional_controller_energy_messages
                if profile is not None
                else OPTIONAL_CONTROLLER_ENERGY_MESSAGES
            )
            slow_msgs = (
                profile.optional_controller_slow_messages
                if profile is not None
                else OPTIONAL_CONTROLLER_SLOW_MESSAGES
            )
            live_msgs = (
                profile.optional_controller_live_messages
                if profile is not None
                else OPTIONAL_CONTROLLER_LIVE_MESSAGES
            )
            if desc.message in energy_msgs or desc.message in slow_msgs:
                self.async_on_remove(
                    self.coordinator.async_register_optional_poll(
                        desc.circuit, desc.message
                    )
                )
            elif desc.message in live_msgs:
                self.async_on_remove(
                    self.coordinator.async_register_optional_live_poll(
                        desc.circuit, desc.message
                    )
                )
        elif desc.circuit == CIRCUIT_HMUX0:
            if desc.message in OPTIONAL_OUTDOOR_LIVE_MESSAGES:
                self.async_on_remove(
                    self.coordinator.async_register_optional_live_poll(
                        desc.circuit, desc.message
                    )
                )
            elif desc.message in OPTIONAL_OUTDOOR_SLOW_MESSAGES:
                self.async_on_remove(
                    self.coordinator.async_register_optional_poll(
                        desc.circuit, desc.message
                    )
                )
                if (
                    desc.fallback_circuit == CIRCUIT_HMUX0
                    and desc.fallback_message in OPTIONAL_OUTDOOR_SLOW_MESSAGES
                ):
                    self.async_on_remove(
                        self.coordinator.async_register_optional_poll(
                            desc.fallback_circuit, desc.fallback_message
                        )
                    )
        elif desc.circuit == CIRCUIT_VWZIO:
            if desc.message in OPTIONAL_VWZIO_LIVE_MESSAGES:
                self.async_on_remove(
                    self.coordinator.async_register_optional_live_poll(
                        desc.circuit, desc.message
                    )
                )
            elif desc.message in OPTIONAL_VWZIO_SLOW_MESSAGES:
                self.async_on_remove(
                    self.coordinator.async_register_optional_poll(
                        desc.circuit, desc.message
                    )
                )
                if desc.key == "lpc_nominal_max_power":
                    self.async_on_remove(
                        self.coordinator.async_register_optional_poll(
                            CIRCUIT_HMUX0, desc.message
                        )
                    )

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        desc = self.entity_description
        if desc.value_fn is not None:
            return desc.value_fn(self.coordinator)

        if desc.device_class == SensorDeviceClass.ENUM:
            val_str = self.coordinator.get_str(desc.circuit, desc.message, desc.field)
            if val_str is None:
                return None
            val_lower = val_str.lower()
            if desc.options and val_lower in desc.options:
                return val_lower
            return None

        if desc.is_integer:
            val_int = self.coordinator.get_int(desc.circuit, desc.message, desc.field)
            if val_int is None and desc.fallback_circuit and desc.fallback_message:
                val_int = self.coordinator.get_int(
                    desc.fallback_circuit,
                    desc.fallback_message,
                    desc.fallback_field or "value",
                )
            return val_int

        val_float = self.coordinator.get_float(desc.circuit, desc.message, desc.field)
        if val_float is None and desc.fallback_circuit and desc.fallback_message:
            val_float = self.coordinator.get_float(
                desc.fallback_circuit,
                desc.fallback_message,
                desc.fallback_field or "value",
            )
        if val_float is not None:
            return val_float

        if (
            desc.device_class == SensorDeviceClass.TEMPERATURE
            or desc.state_class is not None
            or desc.native_unit_of_measurement is not None
        ):
            return None

        return self.coordinator.get_field(desc.circuit, desc.message, desc.field)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement defined on the entity description."""
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes."""
        if self.entity_description.attr_fn is not None:
            return self.entity_description.attr_fn(self.coordinator)
        msg_data = self.coordinator.get_message(
            self.entity_description.circuit, self.entity_description.message
        )
        if isinstance(msg_data, dict):
            extra = {
                k: v for k, v in msg_data.items() if k != self.entity_description.field
            }
            if extra:
                return extra
        return None


class SaunierGeniaWeeklyScheduleSensor(SaunierGeniaEntity, SensorEntity):
    """Summary sensor for b5 55 Weekly Schedules (Heating Z1, DHW, Cooling, Circulation)."""

    def __init__(
        self,
        coordinator: SaunierGeniaCoordinator,
        translation_key: str,
        timer_prefix: str,
    ) -> None:
        """Initialize the weekly schedule summary sensor."""
        max_slots = MAX_SLOTS_BY_TIMER_PREFIX.get(timer_prefix, DEFAULT_MAX_TIMER_SLOTS)
        subs: list[tuple[str, str]] = [(CIRCUIT_BASS3, f"{timer_prefix}_Slots")]
        for day in WEEKDAYS_LIST:
            for slot_idx in range(1, max_slots + 1):
                suffix = "" if slot_idx == 1 else f"_Slot{slot_idx}"
                subs.append((CIRCUIT_BASS3, f"{timer_prefix}_{day}{suffix}"))

        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key=translation_key,
            subscriptions=subs,
            unique_id_suffix=f"bass3_{timer_prefix.lower()}_weekly_schedule",
        )
        self._timer_prefix = timer_prefix
        self._max_slots = max_slots

    def _format_slot(self, day: str, slot_num: int) -> str | None:
        """Format a single slot (1, 2, or 3) for a given day as 'HH:MM - HH:MM'."""
        suffix = "" if slot_num == 1 else f"_Slot{slot_num}"
        msg = self.coordinator.get_message(
            CIRCUIT_BASS3, f"{self._timer_prefix}_{day}{suffix}"
        )
        if not msg:
            return None

        fh = msg.get("from_hour")
        fm = msg.get("from_min")
        th = msg.get("to_hour")
        tm = msg.get("to_min")
        if fh is None or fm is None or th is None or tm is None:
            return None

        try:
            fh_i, fm_i, th_i, tm_i = int(fh), int(fm), int(th), int(tm)
        except (ValueError, TypeError):
            return None

        if (fh_i == 0 and fm_i == 0 and th_i == 0 and tm_i == 0) or (
            fh_i >= 24 or th_i > 24
        ):
            return None

        slot_str = f"{fh_i:02d}:{fm_i:02d} - {th_i:02d}:{tm_i:02d}"
        cooling_temp = msg.get("cooling_temp", msg.get("temp"))
        if cooling_temp is not None:
            try:
                slot_str = f"{slot_str} ({float(cooling_temp):.1f} °C)"
            except (ValueError, TypeError):
                pass
        return slot_str

    def _parse_day_slot_count(
        self, slots_msg: dict[str, Any], day: str, *, default: int = 1
    ) -> int:
        """Parse active slot count (0..self._max_slots) for a day, ignoring bools and invalid values."""
        short_key = DAY_SHORT_KEYS[day]
        raw_count = slots_msg.get(short_key)
        if raw_count is None or isinstance(raw_count, bool):
            return default
        try:
            parsed = (
                int(float(raw_count)) if isinstance(raw_count, str) else int(raw_count)
            )
        except (ValueError, TypeError):
            return default
        return parsed if 0 <= parsed <= self._max_slots else default

    def _get_day_slots(self, day: str) -> list[str]:
        """Return list of formatted active slots for the given day."""
        slots_msg = (
            self.coordinator.get_message(CIRCUIT_BASS3, f"{self._timer_prefix}_Slots")
            or {}
        )
        max_slots = self._parse_day_slot_count(slots_msg, day)

        formatted: list[str] = []
        for s_idx in range(1, max_slots + 1):
            s_val = self._format_slot(day, s_idx)
            if s_val:
                formatted.append(s_val)
        return formatted

    @property
    def native_value(self) -> str | None:
        """Return active schedule window(s) for today."""
        now_weekday = dt_util.now().weekday()  # 0 = Monday .. 6 = Sunday
        today_name = WEEKDAYS_LIST[now_weekday]
        today_slots = self._get_day_slots(today_name)
        if today_slots:
            # Strip temperature suffix from primary state string to keep it concise (e.g. "06:00 - 22:00")
            clean_slots = [s.split(" (")[0] for s in today_slots]
            return " / ".join(clean_slots)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return structured weekly schedule from Monday to Sunday with active slot counts."""
        slots_msg = (
            self.coordinator.get_message(CIRCUIT_BASS3, f"{self._timer_prefix}_Slots")
            or {}
        )
        schedule_dict: dict[str, dict[str, Any]] = {}
        for day in WEEKDAYS_LIST:
            active_count = self._parse_day_slot_count(slots_msg, day)
            day_entry: dict[str, Any] = {
                "active_slots": active_count,
                "Slot 1": self._format_slot(day, 1) if active_count >= 1 else None,
                "Slot 2": self._format_slot(day, 2) if active_count >= 2 else None,
                "Slot 3": self._format_slot(day, 3) if active_count >= 3 else None,
            }
            for s_idx in range(4, active_count + 1):
                day_entry[f"Slot {s_idx}"] = self._format_slot(day, s_idx)
            schedule_dict[day] = day_entry
        return {
            "timer_prefix": self._timer_prefix,
            "weekly_schedule": schedule_dict,
        }
