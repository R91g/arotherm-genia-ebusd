"""Climate platform for Saunier Duval MiPro Sense Zone 1 (Double-Lock + Anti-Sentinel)."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import (
    CALC_CIRCUIT,
    CIRCUIT_BASS3,
    CIRCUIT_BROADCAST,
    CIRCUIT_GLOBAL,
    CIRCUIT_HMUX0,
    CIRCUIT_NETX3,
    CIRCUIT_NETX3_ALT,
    DEFAULT_COMFORT_TEMP,
    DEFAULT_COOLING_TEMP,
    DEFAULT_HOLIDAY_TEMP,
    DEVICE_CLIMATE_CONTROLLER,
    DOMAIN,
    PRESET_AWAY,
    PRESET_BOOST,
    PRESET_COMFORT,
    PRESET_ECO,
    PRESET_MANUAL,
    PRESET_VENTILATION,
    SENTINEL_COOLING_THRESHOLD,
    SENTINEL_HEATING_THRESHOLD,
)
from .controller_profiles import get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator, async_write_parameter_or_raise
from .entity import SaunierGeniaEntity

SEASON_HEATING = "heating"
SEASON_COOLING = "cooling"

# Z1OpModeCooling / Z1OpMode values that mean the season circuit is enabled
COOLING_ACTIVE_MODES: frozenset[str] = frozenset({"auto", "day", "night"})
HEATING_ACTIVE_MODES: frozenset[str] = frozenset({"auto", "day", "night"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MiPro Sense / sensoCOMFORT Climate entities for active heating zones (1..3)."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SaunierGeniaZoneClimate] = [SaunierGeniaZone1Climate(coordinator)]
    for zone_num in range(2, getattr(coordinator, "heating_circuits", 1) + 1):
        entities.append(SaunierGeniaZoneClimate(coordinator, zone=zone_num))
    async_add_entities(entities)


class SaunierGeniaZoneClimate(SaunierGeniaEntity, ClimateEntity, RestoreEntity):
    """Representation of a Climate Zone (1..3) with Double-Lock and Sentinel Filtering."""

    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _attr_max_temp = 30.0

    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, coordinator: SaunierGeniaCoordinator, zone: int = 1) -> None:
        """Initialize the climate entity for the given heating zone (1..3)."""
        self._zone: int = zone
        self._z: str = f"Z{zone}"
        self._hc: str = f"Hc{zone}"
        profile = get_coordinator_profile(coordinator)
        self._attr_hvac_modes = [
            HVACMode.OFF,
            HVACMode.HEAT,
            HVACMode.COOL,
        ]
        self._attr_preset_modes = [
            PRESET_COMFORT,
            PRESET_MANUAL,
            PRESET_ECO,
            PRESET_BOOST,
            PRESET_AWAY,
        ]
        if profile.has_ventilation_boost:
            self._attr_preset_modes.append(PRESET_VENTILATION)
        z = self._z
        hc = self._hc
        subscriptions = [
            (CIRCUIT_BASS3, f"{z}RoomTemp"),
            (CIRCUIT_BASS3, f"{z}ActualRoomTempDesired"),
            (CIRCUIT_BASS3, profile.cooling_manual_temp_message(zone)),
            (CIRCUIT_BASS3, f"{z}NightTemp"),
            (CIRCUIT_BASS3, profile.heating_manual_temp_message(zone)),
            (CIRCUIT_BASS3, f"{z}QuickVetoTemp"),
            (CIRCUIT_BASS3, f"{z}OpMode"),
            (CIRCUIT_BASS3, f"{z}OpModeCooling"),
            (CIRCUIT_BASS3, f"{z}SFMode"),
            (CIRCUIT_BASS3, f"{z}Status"),
            (CIRCUIT_BASS3, f"{z}CoolingTemp"),
            (CIRCUIT_BASS3, f"{z}CoolingTempDesired"),
            (CIRCUIT_BASS3, f"{hc}PumpStatus"),
            (CIRCUIT_BASS3, f"{hc}ActualFlowTempDesired"),
            (CIRCUIT_BASS3, f"{hc}CoolingEnabled"),
            (CIRCUIT_BASS3, f"{hc}SummerTempLimit"),
            (CIRCUIT_BASS3, "CoolingReleaseStatus"),
            (CIRCUIT_BASS3, "CoolingOutsideTempThreshold"),
            (CIRCUIT_BASS3, "HolidayTemp"),
            (CIRCUIT_BASS3, profile.holiday_start_message),
            (CIRCUIT_BASS3, profile.holiday_end_message),
            (CIRCUIT_BASS3, "SystemOperatingState"),
            (CIRCUIT_BASS3, "DisplayedOutsideTemp"),
            (CIRCUIT_BASS3, "OutsideTempAvg"),
            (CIRCUIT_HMUX0, "HMUStatusCode"),
            (CIRCUIT_HMUX0, "PowerStatus"),
            (CIRCUIT_HMUX0, "StateCompressor"),
            (CIRCUIT_BROADCAST, "Outsidetemp"),
            (CIRCUIT_BROADCAST, "CoolingStatus"),
            (CIRCUIT_GLOBAL, "signal"),
            (CIRCUIT_GLOBAL, "running"),
            (CALC_CIRCUIT, "HolidayRemaining"),
        ]
        if zone == 1 or profile.multi_zone_humidity:
            subscriptions.append((CIRCUIT_BASS3, f"{z}RoomHumidity"))
        if profile.has_quick_veto_duration_register:
            subscriptions.extend(
                [
                    (CIRCUIT_BASS3, f"{z}QuickVetoDuration"),
                    (CIRCUIT_BASS3, f"{z}QuickVetoEndTime"),
                    (CIRCUIT_BASS3, f"{z}QuickVetoEndDate"),
                ]
            )
        if profile.has_heating_state_register:
            subscriptions.append((CIRCUIT_BASS3, f"{z}HeatingState"))
        if profile.has_cooling_date_lock:
            subscriptions.extend(
                [
                    (CIRCUIT_BASS3, "CoolingStartDate"),
                    (CIRCUIT_BASS3, "CoolingEndDate"),
                ]
            )
        if profile.has_manual_cooling_days:
            subscriptions.append((CIRCUIT_BASS3, "ManualCooling"))
        if profile.has_holiday_time_registers:
            subscriptions.extend(
                [
                    (CIRCUIT_BASS3, "HolidayStartTime"),
                    (CIRCUIT_BASS3, "HolidayEndTime"),
                ]
            )
        if profile.has_ventilation_boost:
            subscriptions.append((CALC_CIRCUIT, "VentilationBoostRemaining"))
        if zone == 1:
            subscriptions.extend(
                [
                    (CIRCUIT_NETX3, "RoomTempDial"),
                    (CIRCUIT_NETX3_ALT, "RoomTempDial"),
                    (CALC_CIRCUIT, "QuickVetoRemaining"),
                ]
            )
        else:
            subscriptions.append((CALC_CIRCUIT, f"Z{zone}QuickVetoRemaining"))

        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key=f"zone_{zone}_climate",
            subscriptions=list(dict.fromkeys(subscriptions)),
            unique_id_suffix=f"climate_zone_{zone}",
        )

        self._saved_heating_target: float = DEFAULT_COMFORT_TEMP
        self._saved_cooling_target: float = DEFAULT_COOLING_TEMP
        self._active_season: str = SEASON_HEATING
        self._pre_boost_hvac_mode: HVACMode | None = None
        self._pre_boost_preset_mode: str | None = None
        # True while a multi-step write sequence (mode/setpoint/preset) is in progress:
        # seasonal setpoint learning is paused so that intermediate optimistic states
        # are never erroneously memorized.
        self._transition_in_progress: bool = False
        self._transition_lock: asyncio.Lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Restore previous season targets across Home Assistant restarts."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state and last_state.attributes:
            saved_heat = last_state.attributes.get("saved_heating_target")
            if saved_heat is not None:
                try:
                    self._saved_heating_target = float(saved_heat)
                except (ValueError, TypeError):
                    pass
            saved_cool = last_state.attributes.get("saved_cooling_target")
            if saved_cool is not None:
                try:
                    self._saved_cooling_target = float(saved_cool)
                except (ValueError, TypeError):
                    pass
            saved_season = last_state.attributes.get("active_season")
            if saved_season in (SEASON_HEATING, SEASON_COOLING):
                self._active_season = saved_season

        # Retained MQTT payloads may already be in the coordinator: derive state now
        self._async_refresh_derived_state()

    # -------------------------------------------------------------------------
    # Derived State (updated only on coordinator data changes, never in getters)
    # -------------------------------------------------------------------------

    def _read_modes(self) -> tuple[str, str]:
        """Return (Z<n>OpModeCooling, Z<n>OpMode) normalized to lowercase."""
        cool_mode = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}OpModeCooling", "value")
            or ""
        ).lower()
        heat_mode = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}OpMode", "value") or ""
        ).lower()
        return cool_mode, heat_mode

    def _is_cooling_active(self) -> bool:
        """Return True if cooling mode is currently active for this zone."""
        if self._is_cooling_veto_active_for_zone():
            return True
        if self._is_heating_veto_active():
            return False
        if self._zone == 1:
            return self.coordinator.is_cooling_active()
        return self.coordinator.is_cooling_active(zone=self._zone)

    def _is_cooling_veto_active_for_zone(self) -> bool:
        """Return True if cooling quick veto is active for this zone."""
        if hasattr(self.coordinator, "is_cooling_quick_veto_active"):
            return self.coordinator.is_cooling_quick_veto_active(self._zone)
        return self._zone == 1 and bool(
            getattr(self.coordinator, "cooling_quick_veto_active", False)
        )

    def _get_cooling_veto_target_temp_for_zone(self) -> float | None:
        """Return active cooling quick veto target temperature for this zone."""
        if hasattr(self.coordinator, "get_cooling_quick_veto_target_temp"):
            return self.coordinator.get_cooling_quick_veto_target_temp(self._zone)
        return (
            getattr(self.coordinator, "cooling_quick_veto_target_temp", None)
            if self._zone == 1
            else None
        )

    def _get_pre_cooling_veto_temp_for_zone(self) -> float | None:
        """Return pre-veto cooling target temperature for this zone."""
        if hasattr(self.coordinator, "get_pre_cooling_veto_temp"):
            return self.coordinator.get_pre_cooling_veto_temp(self._zone)
        return (
            getattr(self.coordinator, "pre_cooling_veto_temp", None)
            if self._zone == 1
            else None
        )

    def _any_other_zone_cooling(self, *, ignore_manual_cooling: bool = False) -> bool:
        """Return True if another configured heating zone is currently in cooling mode."""
        total = getattr(self.coordinator, "heating_circuits", 1)
        for other_zone in range(1, total + 1):
            if other_zone == self._zone:
                continue
            if ignore_manual_cooling:
                other_hc_cool = (
                    self.coordinator.get_str(
                        CIRCUIT_BASS3, f"Hc{other_zone}CoolingEnabled", "value"
                    )
                    or ""
                ).lower()
                if other_hc_cool in ("off", "0", "no", "false"):
                    continue
                other_cool = (
                    self.coordinator.get_str(
                        CIRCUIT_BASS3, f"Z{other_zone}OpModeCooling", "value"
                    )
                    or ""
                ).lower()
                other_heat = (
                    self.coordinator.get_str(
                        CIRCUIT_BASS3, f"Z{other_zone}OpMode", "value"
                    )
                    or ""
                ).lower()
                if (
                    other_cool == "day"
                    or (other_cool in COOLING_ACTIVE_MODES and other_heat == "off")
                    or (
                        hasattr(self.coordinator, "is_cooling_quick_veto_active")
                        and self.coordinator.is_cooling_quick_veto_active(other_zone)
                    )
                ):
                    return True
            elif self.coordinator.is_cooling_active(zone=other_zone):
                return True
        return False

    def _is_heating_active(self) -> bool:
        """Return True if heating mode is currently active."""
        if self._is_cooling_active():
            return False
        _, heat_mode = self._read_modes()
        return heat_mode in HEATING_ACTIVE_MODES

    def _is_cooling_context(self) -> bool:
        """Return True if Zone 1 is in active cooling."""
        return self._is_cooling_active()

    @callback
    def _async_refresh_derived_state(self) -> None:
        """Update active season and seasonal setpoint memory from the latest bus data.

        - Season: cooling if cooling is active, heating if heating is active; if both
          are off, the last known season is kept (needed to restore the right setpoint
          when switching back on).
        - Setpoint memory: learns the cooling target from Z1CoolingManualTemp or Z1CoolingTempDesired
          (ignoring the 99.0 °C sentinel) and the heating target from Z1ActualRoomTempDesired or
          Z1ManualTemp (ignoring the 5.0 °C sentinel), so changes made from MiGo Link or
          MiPro Sense are kept cleanly decoupled.
        """
        if self._is_cooling_active():
            self._active_season = SEASON_COOLING
        elif self._is_heating_active():
            self._active_season = SEASON_HEATING

        if (
            self._transition_in_progress
            or self._is_cooling_veto_active_for_zone()
            or self._is_heating_veto_active()
            or self.preset_mode == PRESET_AWAY
        ):
            return

        profile = get_coordinator_profile(self.coordinator)
        if self._is_cooling_active():
            manual_c = self.coordinator.get_float(
                CIRCUIT_BASS3,
                profile.cooling_manual_temp_message(self._zone),
                "value",
            )
            if manual_c is not None and 10.0 <= manual_c <= 30.0:
                self._saved_cooling_target = manual_c
            else:
                val = self.coordinator.get_float(
                    CIRCUIT_BASS3, f"{self._z}CoolingTempDesired", "value"
                )
                if val is not None and val < SENTINEL_COOLING_THRESHOLD:
                    self._saved_cooling_target = val
        elif self._active_season == SEASON_HEATING:
            manual_temp = self.coordinator.get_float(
                CIRCUIT_BASS3,
                profile.heating_manual_temp_message(self._zone),
                "value",
            )
            if manual_temp is not None and manual_temp > SENTINEL_HEATING_THRESHOLD:
                self._saved_heating_target = manual_temp
            else:
                _, heat_mode = self._read_modes()
                if heat_mode != "night":
                    actual_desired = self.coordinator.get_float(
                        CIRCUIT_BASS3, f"{self._z}ActualRoomTempDesired", "value"
                    )
                    if (
                        actual_desired is not None
                        and actual_desired > SENTINEL_HEATING_THRESHOLD
                    ):
                        self._saved_heating_target = actual_desired

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh derived season/setpoint memory, then write the new HA state."""
        self._async_refresh_derived_state()
        if (
            not self._transition_in_progress
            and self._pre_boost_hvac_mode is not None
            and not self._is_heating_veto_active()
            and not self._is_cooling_veto_active_for_zone()
        ):
            self._pre_boost_hvac_mode = None
            self._pre_boost_preset_mode = None
        super()._handle_coordinator_update()

    async def _async_run_transition(
        self, sequence_factory: Callable[[], Awaitable[None]]
    ) -> None:
        """Run a multi-step eBUS write sequence serialized with setpoint learning paused."""
        async with self._transition_lock:
            self._transition_in_progress = True
            try:
                await sequence_factory()
            finally:
                self._transition_in_progress = False
                self._async_refresh_derived_state()
                self.async_write_ha_state()

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available HVAC modes."""
        return self._attr_hvac_modes

    @property
    def available(self) -> bool:
        """Return True if climate entity is operational on eBUS."""
        return self.coordinator.is_ebus_operational

    @property
    def min_temp(self) -> float:
        """Return the minimum temperature allowed (15.0 °C in cooling, 5.0 °C in heating or away mode)."""
        if self.preset_mode == PRESET_AWAY:
            return 5.0
        if self._is_cooling_context():
            return 15.0
        return 5.0

    # -------------------------------------------------------------------------
    # A) Current Room Temperature
    # -------------------------------------------------------------------------

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current room temperature (Zone 1 falls back to NETX3 RoomTempDial)."""
        temp = self.coordinator.get_float(CIRCUIT_BASS3, f"{self._z}RoomTemp", "value")
        if temp is not None:
            return round(temp, 2)

        if self._zone != 1:
            return None

        temp_dial = self.coordinator.get_float(CIRCUIT_NETX3, "RoomTempDial", "temp")
        if temp_dial is None:
            temp_dial = self.coordinator.get_float(
                CIRCUIT_NETX3_ALT, "RoomTempDial", "temp"
            )
        return round(temp_dial, 2) if temp_dial is not None else None

    @property
    def current_humidity(self) -> int | None:
        """Return the current relative room humidity (%) in this zone."""
        humidity = self.coordinator.get_float(
            CIRCUIT_BASS3, f"{self._z}RoomHumidity", "value"
        )
        if humidity is None or humidity <= 0.0 or humidity > 100.0:
            return None
        return round(humidity)

    # -------------------------------------------------------------------------
    # C) HVAC Mode State Machine
    # -------------------------------------------------------------------------

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode combining Z1OpMode and Z1OpModeCooling."""
        if self._is_cooling_active():
            return HVACMode.COOL
        if self._is_heating_active():
            return HVACMode.HEAT
        return HVACMode.OFF

    # -------------------------------------------------------------------------
    # Preset Modes
    # -------------------------------------------------------------------------

    @property
    def preset_mode(self) -> str:
        """Return the current preset mode."""
        profile = get_coordinator_profile(self.coordinator)
        z_status = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}Status", "value") or ""
        ).lower()
        if z_status == "holidayaway" or (
            not profile.has_holiday_time_registers
            and bool(
                self.coordinator.get_holiday_remaining_attributes().get("is_active")
            )
        ):
            return PRESET_AWAY

        sf_mode = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}SFMode", "value") or ""
        ).lower()
        if profile.has_ventilation_boost and (
            z_status == "ventilation" or sf_mode == "ventilation"
        ):
            return PRESET_VENTILATION

        if self._is_cooling_veto_active_for_zone():
            return PRESET_BOOST

        if sf_mode == "veto" or z_status == "veto":
            return PRESET_BOOST

        cool_mode, heat_mode = self._read_modes()
        active_op_mode = cool_mode if self._is_cooling_active() else heat_mode
        if active_op_mode == "night":
            return PRESET_ECO
        if active_op_mode == "day":
            return PRESET_MANUAL
        return PRESET_COMFORT

    # -------------------------------------------------------------------------
    # B) Anti-Sentinel Target Temperature Filter
    # -------------------------------------------------------------------------

    @property
    def native_target_temperature(self) -> float | None:
        """Return target temperature while filtering out 99.0 °C (cooling off) and 5.0 °C (heating off) sentinels."""
        if self.hvac_mode == HVACMode.OFF:
            return None

        current_preset = self.preset_mode
        if current_preset == PRESET_AWAY:
            holiday_temp = self.coordinator.get_float(
                CIRCUIT_BASS3, "HolidayTemp", "value"
            )
            if holiday_temp is not None and holiday_temp >= 5.0:
                return round(holiday_temp, 1)
            return DEFAULT_HOLIDAY_TEMP

        if current_preset == PRESET_VENTILATION:
            return None

        if self._is_cooling_veto_active_for_zone():
            veto_target = self._get_cooling_veto_target_temp_for_zone()
            if veto_target is not None:
                return veto_target

        profile = get_coordinator_profile(self.coordinator)
        if self._is_cooling_active():
            if (
                current_preset == PRESET_MANUAL
                and not profile.has_cooling_manual_temp_register
            ):
                manual_c = self.coordinator.get_float(
                    CIRCUIT_BASS3,
                    profile.cooling_manual_temp_message(self._zone),
                    "value",
                )
                if manual_c is not None and 10.0 <= manual_c <= 30.0:
                    return round(manual_c, 1)
            val = self.coordinator.get_float(
                CIRCUIT_BASS3, f"{self._z}CoolingTempDesired", "value"
            )
            if val is not None and val < SENTINEL_COOLING_THRESHOLD:
                return round(val, 1)
            if current_preset == PRESET_MANUAL:
                manual_c = self.coordinator.get_float(
                    CIRCUIT_BASS3,
                    profile.cooling_manual_temp_message(self._zone),
                    "value",
                )
                if manual_c is not None and 10.0 <= manual_c <= 30.0:
                    return round(manual_c, 1)
            if current_preset == PRESET_ECO:
                eco_c = self.coordinator.get_float(
                    CIRCUIT_BASS3, f"{self._z}CoolingTemp", "value"
                )
                if eco_c is not None and 10.0 <= eco_c <= 30.0:
                    return round(eco_c, 1)
            if current_preset == PRESET_COMFORT:
                # Outside cooling schedule slot: idle
                return None
            return self._saved_cooling_target

        # Heating context
        if current_preset == PRESET_BOOST:
            veto_temp = self.coordinator.get_float(
                CIRCUIT_BASS3, f"{self._z}QuickVetoTemp", "value"
            )
            if veto_temp is not None and veto_temp >= 5.0:
                return round(veto_temp, 1)
            return self._saved_heating_target

        if current_preset == PRESET_MANUAL:
            manual_temp = self.coordinator.get_float(
                CIRCUIT_BASS3,
                profile.heating_manual_temp_message(self._zone),
                "value",
            )
            if manual_temp is not None and manual_temp >= 5.0:
                return round(manual_temp, 1)
            return self._saved_heating_target

        if current_preset == PRESET_ECO:
            night_temp = self.coordinator.get_float(
                CIRCUIT_BASS3, f"{self._z}NightTemp", "value"
            )
            if night_temp is not None and night_temp >= 5.0:
                return round(night_temp, 1)
            return self._saved_heating_target

        # PRESET_COMFORT (Scheduled): prioritize real-time desired room temperature
        actual_desired = self.coordinator.get_float(
            CIRCUIT_BASS3, f"{self._z}ActualRoomTempDesired", "value"
        )
        if actual_desired is not None:
            if actual_desired > SENTINEL_HEATING_THRESHOLD:
                return round(actual_desired, 1)
            # Outside scheduled slot or setback off: return None so HA displays no target during night/idle
            return None

        # Fallback if Z<n>ActualRoomTempDesired not available on eBUS
        manual_temp = self.coordinator.get_float(
            CIRCUIT_BASS3,
            profile.heating_manual_temp_message(self._zone),
            "value",
        )
        return (
            round(manual_temp, 1)
            if manual_temp is not None and manual_temp > SENTINEL_HEATING_THRESHOLD
            else self._saved_heating_target
        )

    # -------------------------------------------------------------------------
    # E) Real-Time HVAC Action
    # -------------------------------------------------------------------------

    @property
    def hvac_action(self) -> HVACAction:
        """Return current real-time HVAC operational action."""
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF

        hmu_status = (
            self.coordinator.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status") or ""
        ).lower()
        sys_state = (
            self.coordinator.get_str(CIRCUIT_BASS3, "SystemOperatingState", "value")
            or ""
        ).lower()

        is_defrost = getattr(self.coordinator, "is_defrost_active", None)
        if is_defrost is True or (
            is_defrost is None and hmu_status in ("deicing", "deicing_active")
        ):
            return HVACAction.PREHEATING

        hc_pump = self.coordinator.get_int(
            CIRCUIT_BASS3, f"{self._hc}PumpStatus", "value"
        )
        hc_flow_desired = self.coordinator.get_float(
            CIRCUIT_BASS3, f"{self._hc}ActualFlowTempDesired", "value"
        )
        sys_heating = sys_state == "heating" or hmu_status in (
            "heat_compressor_active",
            "heat_immersion_active",
            "heat_immersion_heater_active",
        )
        sys_cooling = sys_state == "cooling" or hmu_status == "cool_compressor_active"

        if self._is_cooling_active():
            if sys_cooling and hc_pump != 0:
                return HVACAction.COOLING
            return HVACAction.IDLE

        # Decide active heating from this circuit's own pump status (and
        # calculated flow setpoint) when available, rather than Z{n}HeatingState
        # (which can stay 'on' while the circuit is idle) or system-wide state
        # alone (which over-reports when only another zone is being served).
        if hc_pump is not None:
            if hc_pump > 0:
                if (
                    hc_flow_desired is not None
                    and hc_flow_desired <= 0
                    and not sys_heating
                ):
                    return HVACAction.IDLE
                return HVACAction.HEATING
            return HVACAction.IDLE

        if hc_flow_desired is not None:
            if hc_flow_desired > 0 and sys_heating:
                return HVACAction.HEATING
            return HVACAction.IDLE

        if sys_heating:
            return HVACAction.HEATING

        return HVACAction.IDLE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extended diagnostic attributes for this climate zone."""
        profile = get_coordinator_profile(self.coordinator)
        z_low = self._z.lower()
        cooling_release = self.coordinator.get_str(
            CIRCUIT_BASS3, "CoolingReleaseStatus", "value"
        )
        z_demand = self.coordinator.get_str(
            CIRCUIT_BASS3, f"{self._z}HeatingState", "value"
        )
        raw_cooling_desired = self.coordinator.get_float(
            CIRCUIT_BASS3, f"{self._z}CoolingTempDesired", "value"
        )
        raw_cooling_manual = self.coordinator.get_float(
            CIRCUIT_BASS3, profile.cooling_manual_temp_message(self._zone), "value"
        )
        raw_heating_desired = self.coordinator.get_float(
            CIRCUIT_BASS3, f"{self._z}ActualRoomTempDesired", "value"
        )
        raw_heating_manual = self.coordinator.get_float(
            CIRCUIT_BASS3, profile.heating_manual_temp_message(self._zone), "value"
        )

        vent_attrs = self.coordinator.get_ventilation_remaining_attributes()
        holiday_attrs = self.coordinator.get_holiday_remaining_attributes()
        vent_rem_min = (
            vent_attrs.get("remaining_minutes") if vent_attrs.get("is_active") else None
        )
        holiday_rem_days = (
            holiday_attrs.get("days_remaining")
            if holiday_attrs.get("is_active")
            else None
        )

        if self._zone != 1:
            zone_veto_rem = self.coordinator.get_zone_quick_veto_remaining_minutes(
                self._zone
            )
            return {
                "zone": self._zone,
                "active_season": self._active_season,
                "saved_heating_target": self._saved_heating_target,
                "saved_cooling_target": self._saved_cooling_target,
                "defrost_active": bool(
                    getattr(self.coordinator, "is_defrost_active", False)
                ),
                "cooling_lock_released": cooling_release == "on",
                f"{z_low}_heating_demand": z_demand == "on",
                "quick_veto_remaining_minutes": (
                    zone_veto_rem if zone_veto_rem and zone_veto_rem > 0 else None
                ),
                "ventilation_remaining_minutes": vent_rem_min,
                "holiday_remaining_days": holiday_rem_days,
                f"raw_{z_low}_actual_room_temp_desired": raw_heating_desired,
                f"raw_{z_low}_cooling_temp_desired": raw_cooling_desired,
                f"raw_{z_low}_cooling_manual_temp": raw_cooling_manual,
                f"raw_{z_low}_manual_temp": raw_heating_manual,
            }

        cooling_veto_end = (
            self.coordinator._cooling_veto_end_time.isoformat()
            if self.coordinator._cooling_veto_end_time is not None
            else None
        )
        veto_attrs = self.coordinator.get_quick_veto_remaining_attributes()
        veto_rem_min = (
            veto_attrs.get("remaining_minutes") if veto_attrs.get("is_active") else None
        )

        active_preset = self.preset_mode
        active_preset_remaining: str | None = None
        if active_preset == PRESET_BOOST:
            active_preset_remaining = veto_attrs.get("remaining_formatted")
        elif active_preset == PRESET_VENTILATION:
            active_preset_remaining = vent_attrs.get("remaining_formatted")
        elif active_preset == PRESET_AWAY and holiday_attrs.get("is_active"):
            active_preset_remaining = holiday_attrs.get("remaining_formatted")

        return {
            "active_season": self._active_season,
            "active_preset_remaining": active_preset_remaining,
            "saved_heating_target": self._saved_heating_target,
            "saved_cooling_target": self._saved_cooling_target,
            "defrost_active": bool(
                getattr(self.coordinator, "is_defrost_active", False)
            ),
            "cooling_lock_released": cooling_release == "on",
            "z1_heating_demand": z_demand == "on",
            "cooling_quick_veto_active": self.coordinator.cooling_quick_veto_active,
            "cooling_quick_veto_remaining_minutes": self.coordinator.cooling_quick_veto_remaining_minutes,
            "cooling_quick_veto_end_time": cooling_veto_end,
            "quick_veto_remaining_minutes": veto_rem_min,
            "quick_veto_remaining_formatted": veto_attrs.get("remaining_formatted"),
            "quick_veto_end_time": veto_attrs.get("end_time"),
            "ventilation_remaining_minutes": vent_rem_min,
            "ventilation_remaining_formatted": vent_attrs.get("remaining_formatted"),
            "ventilation_end_time": vent_attrs.get("end_time"),
            "holiday_remaining_days": holiday_rem_days,
            "holiday_remaining_hours": holiday_attrs.get("remaining_hours"),
            "holiday_remaining_minutes": holiday_attrs.get("remaining_minutes"),
            "holiday_remaining_formatted": holiday_attrs.get("remaining_formatted"),
            "holiday_start_date": holiday_attrs.get("start_date"),
            "holiday_start_time": holiday_attrs.get("start_time"),
            "holiday_end_date": holiday_attrs.get("end_date"),
            "holiday_end_time": holiday_attrs.get("end_time"),
            "raw_z1_actual_room_temp_desired": raw_heating_desired,
            "raw_z1_cooling_temp_desired": raw_cooling_desired,
            "raw_z1_cooling_manual_temp": raw_cooling_manual,
            "raw_z1_manual_temp": raw_heating_manual,
        }

    # -------------------------------------------------------------------------
    # Commands: Set HVAC Mode, Temperature, Preset
    # -------------------------------------------------------------------------

    def _is_cooling_lock_currently_open(self) -> bool:
        """Return True if Cooling Lock 1 holds an active window covering today (or open-ended 99)."""
        end_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingEndDate")
        if not isinstance(end_msg, dict):
            return False
        end_year = end_msg.get("year")
        if not isinstance(end_year, int) or end_year == 19:
            return False
        if end_year == 99:
            return True
        end_month = end_msg.get("month")
        end_day = end_msg.get("day")
        if not isinstance(end_month, int) or not isinstance(end_day, int):
            return False
        try:
            end_dt = date(2000 + end_year, end_month, end_day)
        except ValueError:
            return False

        today = dt_util.now().date()
        if end_dt < today:
            return False

        start_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingStartDate")
        if isinstance(start_msg, dict):
            sy = start_msg.get("year")
            sm = start_msg.get("month")
            sd = start_msg.get("day")
            if isinstance(sy, int) and isinstance(sm, int) and isinstance(sd, int):
                try:
                    if date(2000 + sy, sm, sd) > today:
                        return False
                except ValueError:
                    return False
        return True

    async def _async_ensure_cooling_lock_open(self) -> None:
        """Open Lock 1 (custom period if pre-set or 01;01;26 to 01;01;99: indefinite) if supported."""
        profile = get_coordinator_profile(self.coordinator)
        if not profile.has_cooling_date_lock:
            return
        if not self.coordinator.auto_cooling_lock_bypass:
            return

        # If already open with active custom dates or open-ended 99, do not overwrite!
        if self._is_cooling_lock_currently_open():
            return

        start_date = self.coordinator.custom_cooling_start_date or "01;01;26"
        end_date = self.coordinator.custom_cooling_end_date or "01;01;99"

        start_ok = await self.coordinator.async_write_parameter(
            CIRCUIT_BASS3, "CoolingStartDate", start_date
        )
        await asyncio.sleep(0.5)
        end_ok = await self.coordinator.async_write_parameter(
            CIRCUIT_BASS3, "CoolingEndDate", end_date
        )
        if (
            start_ok is not False
            and end_ok is not False
            and hasattr(self.coordinator, "async_apply_optimistic_cooling_lock")
        ):
            self.coordinator.async_apply_optimistic_cooling_lock(start_date, end_date)
        await asyncio.sleep(0.5)

    async def _async_ensure_cooling_lock_closed(self) -> None:
        """Close Lock 1 (VRC 720) or reset ManualCooling=0 (VRC 700) when no other zone cools."""
        profile = get_coordinator_profile(self.coordinator)
        if profile.has_manual_cooling_days and not profile.has_cooling_date_lock:
            if self._any_other_zone_cooling(ignore_manual_cooling=True):
                return
            manual_days = self.coordinator.get_int(
                CIRCUIT_BASS3, "ManualCooling", "value"
            )
            if manual_days is not None and manual_days > 0:
                await async_write_parameter_or_raise(
                    self.coordinator, CIRCUIT_BASS3, "ManualCooling", 0
                )
                await asyncio.sleep(0.3)
            return

        if not profile.has_cooling_date_lock:
            return
        if not self.coordinator.auto_cooling_lock_bypass:
            return

        if self._any_other_zone_cooling():
            return

        # Avoid redundant writes if already closed
        start_year = self.coordinator.get_int(CIRCUIT_BASS3, "CoolingStartDate", "year")
        end_year = self.coordinator.get_int(CIRCUIT_BASS3, "CoolingEndDate", "year")
        if start_year == 19 and end_year == 19:
            return

        start_ok = await self.coordinator.async_write_parameter(
            CIRCUIT_BASS3, "CoolingStartDate", "01;01;19"
        )
        await asyncio.sleep(0.5)
        end_ok = await self.coordinator.async_write_parameter(
            CIRCUIT_BASS3, "CoolingEndDate", "01;01;19"
        )
        if (
            start_ok is not False
            and end_ok is not False
            and hasattr(self.coordinator, "async_apply_optimistic_cooling_lock")
        ):
            self.coordinator.async_apply_optimistic_cooling_lock("01;01;19", "01;01;19")
        await asyncio.sleep(0.5)

    def _is_ventilation_active(self) -> bool:
        """Return True if intensive ventilation boost is currently active."""
        profile = get_coordinator_profile(self.coordinator)
        if not profile.has_ventilation_boost:
            return False
        z_status = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}Status", "value") or ""
        ).lower()
        sf_mode = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}SFMode", "value") or ""
        ).lower()
        return z_status == "ventilation" or sf_mode == "ventilation"

    async def _async_clear_ventilation_if_active(self) -> None:
        """Cancel active intensive ventilation boost before changing mode or preset."""
        if self._is_ventilation_active():
            await self.coordinator.async_cancel_ventilation_boost()
            await asyncio.sleep(0.5)

    def _is_heating_veto_active(self) -> bool:
        """Return True if a heating quick veto is active on bus state or coordinator."""
        if hasattr(self.coordinator, "is_heating_quick_veto_active"):
            return self.coordinator.is_heating_quick_veto_active(self._zone)
        sf_mode = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}SFMode", "value") or ""
        ).lower()
        z_status = (
            self.coordinator.get_str(CIRCUIT_BASS3, f"{self._z}Status", "value") or ""
        ).lower()
        tracked = (
            self.coordinator.is_heating_veto_tracked(self._zone)
            if hasattr(self.coordinator, "is_heating_veto_tracked")
            else (
                self._zone == 1
                and getattr(self.coordinator, "_heating_veto_end_time", None)
                is not None
            )
        )
        return sf_mode == "veto" or z_status == "veto" or tracked

    async def _async_clear_active_vetos(
        self,
        *,
        restore_heating_opmode: bool,
        restore_cooling_opmode: bool,
        restore_cooling_temp: bool,
    ) -> bool:
        """Cancel any active or pending cooling/heating quick veto and reset boost memory."""
        pending_cv = (
            self.coordinator.is_pending_cooling_veto_restore(self._zone)
            if hasattr(self.coordinator, "is_pending_cooling_veto_restore")
            else (
                self._zone == 1
                and bool(
                    getattr(self.coordinator, "pending_cooling_veto_restore", False)
                )
            )
        )
        was_cooling_veto = self._is_cooling_veto_active_for_zone() or pending_cv
        if was_cooling_veto:
            if self._zone == 1:
                await self.coordinator.async_cancel_cooling_quick_veto(
                    restore=restore_cooling_opmode,
                    restore_temp=restore_cooling_temp,
                )
            else:
                await self.coordinator.async_cancel_cooling_quick_veto(
                    restore=restore_cooling_opmode,
                    restore_temp=restore_cooling_temp,
                    zone=self._zone,
                )

        pending_hv = (
            self.coordinator.is_pending_heating_veto_restore(self._zone)
            if hasattr(self.coordinator, "is_pending_heating_veto_restore")
            else (
                self._zone == 1
                and bool(
                    getattr(self.coordinator, "pending_heating_veto_restore", False)
                )
            )
        )
        if self._is_heating_veto_active():
            if self._zone == 1:
                await self.coordinator.async_cancel_quick_veto(
                    restore_opmode=restore_heating_opmode
                )
            else:
                await self.coordinator.async_cancel_zone_quick_veto(
                    zone=self._zone,
                    restore_opmode=restore_heating_opmode,
                )
            await asyncio.sleep(0.3)
        elif pending_hv:
            if restore_heating_opmode:
                if self._zone == 1:
                    await self.coordinator.async_cancel_quick_veto(restore_opmode=True)
                else:
                    await self.coordinator.async_cancel_zone_quick_veto(
                        zone=self._zone, restore_opmode=True
                    )
                await asyncio.sleep(0.3)
            elif hasattr(self.coordinator, "async_discard_pending_heating_restore"):
                if self._zone == 1:
                    await self.coordinator.async_discard_pending_heating_restore()
                else:
                    await self.coordinator.async_discard_pending_heating_restore(
                        zone=self._zone
                    )

        self._pre_boost_hvac_mode = None
        self._pre_boost_preset_mode = None
        return was_cooling_veto

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target HVAC mode with transparent Double-Lock and seasonal setpoint memory."""
        await self._async_run_transition(lambda: self._async_apply_hvac_mode(hvac_mode))

    async def _async_apply_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Write the eBUS sequence for a new HVAC mode (runs with learning paused).

        Note: Multi-step write sequences use 0.3s-0.5s pacing to allow the 2400-baud physical eBUS
        sufficient time to arbitrate collisions and let the MiPro Sense controller process state transitions.
        """
        profile = get_coordinator_profile(self.coordinator)
        if hvac_mode == HVACMode.OFF:
            await self._async_clear_ventilation_if_active()
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, f"{self._z}OpMode", "off"
            )
            await asyncio.sleep(0.5)
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, f"{self._z}OpModeCooling", "off"
            )
            await asyncio.sleep(0.5)
            # Automatic Lock 1 closure when turning off (if no other zone cools)
            await self._async_ensure_cooling_lock_closed()

            # Clear any active quick veto (OpMode is already forced to 'off')
            await self._async_clear_active_vetos(
                restore_heating_opmode=False,
                restore_cooling_opmode=False,
                restore_cooling_temp=False,
            )
            return

        if hvac_mode == HVACMode.HEAT:
            # Never carry active/stale vetos, ventilation, or holidayaway accidentally into HEAT
            await self._async_clear_ventilation_if_active()
            await self._async_clear_active_vetos(
                restore_heating_opmode=False,
                restore_cooling_opmode=False,
                restore_cooling_temp=True,
            )
            if self.preset_mode == PRESET_AWAY:
                await self.coordinator.async_cancel_holiday_mode()
                await asyncio.sleep(0.5)

            # Capture preset before turning off cooling so MANUAL/ECO survives COOL -> HEAT
            desired_preset = self.preset_mode

            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, f"{self._z}OpModeCooling", "off"
            )
            self._active_season = SEASON_HEATING
            await asyncio.sleep(0.5)
            # Ensure cooling calendar / manual cooling is cleared during heating season
            await self._async_ensure_cooling_lock_closed()

            target_opmode = (
                "day"
                if desired_preset == PRESET_MANUAL
                else ("night" if desired_preset == PRESET_ECO else "auto")
            )
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, f"{self._z}OpMode", target_opmode
            )

            if desired_preset == PRESET_MANUAL:
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self.coordinator,
                    CIRCUIT_BASS3,
                    profile.heating_manual_temp_message(self._zone),
                    self._saved_heating_target,
                )
            return

        if hvac_mode == HVACMode.COOL:
            if self.preset_mode == PRESET_AWAY:
                raise HomeAssistantError(
                    "Cannot activate cooling while Holiday / Away mode is active."
                )

            # Clear any active ventilation or quick veto before switching into COOL
            await self._async_clear_ventilation_if_active()
            await self._async_clear_active_vetos(
                restore_heating_opmode=False,
                restore_cooling_opmode=False,
                restore_cooling_temp=True,
            )

            # Capture preset before turning off heating so MANUAL/ECO survives HEAT -> COOL
            desired_preset = self.preset_mode

            # 1. Turn off heating
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, f"{self._z}OpMode", "off"
            )
            self._active_season = SEASON_COOLING
            await asyncio.sleep(0.5)
            # 2. Open Lock 1 automatically on VRC 720 (no-op on VRC 700)
            await self._async_ensure_cooling_lock_open()
            # 3. Set cooling mode (preserving preset or default to auto)
            target_opmode = (
                "day"
                if desired_preset == PRESET_MANUAL
                else (
                    "night"
                    if desired_preset == PRESET_ECO
                    and profile.has_cooling_manual_temp_register
                    else "auto"
                )
            )
            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                f"{self._z}OpModeCooling",
                target_opmode,
            )

            # 4. Auto-restore saved cooling setpoint (VRC 720 double-lock memory;
            #    VRC 700 keeps its persistent Z{n}CoolingTemp on the controller)
            if profile.has_cooling_manual_temp_register:
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self.coordinator,
                    CIRCUIT_BASS3,
                    profile.cooling_manual_temp_message(self._zone),
                    self._saved_cooling_target,
                )
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self.coordinator,
                    CIRCUIT_BASS3,
                    f"{self._z}CoolingTempDesired",
                    self._saved_cooling_target,
                )
            return

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature according to active mode and preset, updating seasonal memory."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        if isinstance(temperature, bool):
            raise HomeAssistantError("Invalid target temperature.")
        temp_float = float(temperature)
        if not math.isfinite(temp_float):
            raise HomeAssistantError("Invalid target temperature (must be finite).")
        temp_val = round(temp_float * 2.0) / 2.0
        max_temp = getattr(self, "max_temp", self._attr_max_temp)
        temp_val = max(self.min_temp, min(max_temp, temp_val))
        await self._async_run_transition(
            lambda: self._async_apply_temperature(temp_val)
        )

    async def _async_apply_temperature(self, temp_val: float) -> None:
        """Write the eBUS sequence for a new target temperature (runs with learning paused)."""
        if self.preset_mode == PRESET_VENTILATION:
            raise HomeAssistantError(
                "Cannot change target temperature while intensive ventilation boost is active."
            )

        if self.preset_mode == PRESET_AWAY:
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, "HolidayTemp", temp_val
            )
            return

        if self.hvac_mode == HVACMode.OFF:
            raise HomeAssistantError(
                "Cannot change target temperature while climate is off."
            )

        profile = get_coordinator_profile(self.coordinator)
        if self._is_cooling_active():
            if self._is_cooling_veto_active_for_zone():
                if self._zone == 1:
                    await self.coordinator.async_update_cooling_quick_veto_temperature(
                        temp_val
                    )
                else:
                    await self.coordinator.async_update_cooling_quick_veto_temperature(
                        temp_val, zone=self._zone
                    )
                return

            if not profile.has_cooling_manual_temp_register:
                # Single cooling setpoint register (VRC 700 Z{n}CoolingTemp) for both Auto and Day
                await async_write_parameter_or_raise(
                    self.coordinator,
                    CIRCUIT_BASS3,
                    profile.cooling_manual_temp_message(self._zone),
                    temp_val,
                )
                self._saved_cooling_target = temp_val
                if self.preset_mode == PRESET_COMFORT and hasattr(
                    self.coordinator, "_schedule_confirmation_get"
                ):
                    self.coordinator._schedule_confirmation_get(
                        CIRCUIT_BASS3,
                        f"{self._z}CoolingTempDesired",
                        key_circuit=CIRCUIT_BASS3.lower(),
                    )
                return

            cool_mode, _ = self._read_modes()
            if cool_mode == "auto":
                if self._pre_boost_hvac_mode is None:
                    self._pre_boost_hvac_mode = self.hvac_mode
                    self._pre_boost_preset_mode = PRESET_COMFORT
                if self._zone == 1:
                    await self.coordinator.async_set_cooling_quick_veto(
                        temperature=temp_val
                    )
                else:
                    await self.coordinator.async_set_cooling_quick_veto(
                        temperature=temp_val, zone=self._zone
                    )
                return

            target_cooling_msg = (
                f"{self._z}CoolingTemp"
                if self.preset_mode == PRESET_ECO
                else f"{self._z}CoolingManualTemp"
            )
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, target_cooling_msg, temp_val
            )
            await asyncio.sleep(0.3)
            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                f"{self._z}CoolingTempDesired",
                temp_val,
            )
            self._saved_cooling_target = temp_val
            return

        if self.preset_mode == PRESET_BOOST:
            prev_ha_temp: float | None = None
            if not profile.has_quick_veto_duration_register and hasattr(
                self.coordinator, "set_ha_quick_veto_target_temp_for_write"
            ):
                prev_ha_temp = self.coordinator.set_ha_quick_veto_target_temp_for_write(
                    self._zone, temp_val
                )
            try:
                await async_write_parameter_or_raise(
                    self.coordinator, CIRCUIT_BASS3, f"{self._z}QuickVetoTemp", temp_val
                )
            except Exception:
                if not profile.has_quick_veto_duration_register and hasattr(
                    self.coordinator, "restore_ha_quick_veto_target_temp"
                ):
                    self.coordinator.restore_ha_quick_veto_target_temp(
                        self._zone, prev_ha_temp
                    )
                raise
            if profile.has_quick_veto_duration_register:
                duration = self.coordinator.get_float(
                    CIRCUIT_BASS3, f"{self._z}QuickVetoDuration", "value"
                )
                if not duration or duration <= 0:
                    await asyncio.sleep(0.3)
                    await async_write_parameter_or_raise(
                        self.coordinator,
                        CIRCUIT_BASS3,
                        f"{self._z}QuickVetoDuration",
                        3.0,
                    )
            else:
                if hasattr(self.coordinator, "async_persist_ha_quick_veto_target_temp"):
                    await self.coordinator.async_persist_ha_quick_veto_target_temp(
                        self._zone, temp_val
                    )
                elif hasattr(self.coordinator, "update_ha_quick_veto_target_temp"):
                    self.coordinator.update_ha_quick_veto_target_temp(
                        self._zone, temp_val
                    )
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self.coordinator, CIRCUIT_BASS3, f"{self._z}SFMode", "veto"
                )
            return

        if self.preset_mode == PRESET_COMFORT and not self._is_cooling_active():
            if self._pre_boost_hvac_mode is None:
                self._pre_boost_hvac_mode = self.hvac_mode
                self._pre_boost_preset_mode = PRESET_COMFORT

            if self._zone == 1:
                await self.coordinator.async_set_quick_veto(temperature=temp_val)
            else:
                await self.coordinator.async_set_zone_quick_veto(
                    zone=self._zone, temperature=temp_val
                )
            return

        if self.preset_mode == PRESET_ECO:
            await async_write_parameter_or_raise(
                self.coordinator, CIRCUIT_BASS3, f"{self._z}NightTemp", temp_val
            )
            return

        # Heating manual / comfort: write to Z<n>ManualTemp (720) or Z<n>DayTemp (700)
        await async_write_parameter_or_raise(
            self.coordinator,
            CIRCUIT_BASS3,
            profile.heating_manual_temp_message(self._zone),
            temp_val,
        )
        self._saved_heating_target = temp_val

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set preset mode (comfort, manual, eco, boost, away, ventilation)."""
        if preset_mode not in self._attr_preset_modes:
            raise HomeAssistantError(f"Unsupported preset mode: {preset_mode}")
        await self._async_run_transition(
            lambda: self._async_apply_preset_mode(preset_mode)
        )

    async def _async_apply_preset_mode(self, preset_mode: str) -> None:
        """Write the eBUS sequence for a new preset (runs with learning paused)."""
        profile = get_coordinator_profile(self.coordinator)

        # If currently in holiday mode and switching to another preset, cancel holiday mode
        if self.preset_mode == PRESET_AWAY and preset_mode != PRESET_AWAY:
            await self.coordinator.async_cancel_holiday_mode()
            await asyncio.sleep(0.5)

        if preset_mode == PRESET_VENTILATION:
            await self._async_clear_active_vetos(
                restore_heating_opmode=True,
                restore_cooling_opmode=False,
                restore_cooling_temp=True,
            )
            await self.coordinator.async_activate_ventilation_boost()
            return

        # Cancel active intensive ventilation before applying any other preset
        await self._async_clear_ventilation_if_active()

        if preset_mode == PRESET_AWAY:
            await self._async_clear_active_vetos(
                restore_heating_opmode=True,
                restore_cooling_opmode=False,
                restore_cooling_temp=True,
            )
            await self.coordinator.async_activate_holiday_mode()
            return

        if preset_mode == PRESET_BOOST:
            current_preset = self.preset_mode
            if current_preset == PRESET_BOOST:
                return
            self._pre_boost_hvac_mode = self.hvac_mode
            self._pre_boost_preset_mode = current_preset

            hc_cooling_disabled = (
                self.coordinator.get_str(
                    CIRCUIT_BASS3, f"{self._hc}CoolingEnabled", "value"
                )
                or ""
            ).strip().lower() in ("off", "0", "no", "false")
            if self._is_cooling_active():
                if self._zone == 1:
                    await self.coordinator.async_set_cooling_quick_veto()
                else:
                    await self.coordinator.async_set_cooling_quick_veto(zone=self._zone)
            elif (
                self.hvac_mode == HVACMode.OFF
                and self._active_season == SEASON_COOLING
                and not hc_cooling_disabled
            ):
                await self._async_ensure_cooling_lock_open()
                if self._zone == 1:
                    await self.coordinator.async_set_cooling_quick_veto()
                else:
                    await self.coordinator.async_set_cooling_quick_veto(zone=self._zone)
            elif self._zone == 1:
                await self.coordinator.async_set_quick_veto()
            else:
                await self.coordinator.async_set_zone_quick_veto(zone=self._zone)
            return

        # Clear any active quick veto before applying the new preset
        pre_cool_temp = self._get_pre_cooling_veto_temp_for_zone()
        was_cooling_veto = await self._async_clear_active_vetos(
            restore_heating_opmode=False,
            restore_cooling_opmode=False,
            restore_cooling_temp=True,
        )

        in_cooling = self._is_cooling_active()

        if preset_mode == PRESET_ECO:
            eco_payload = (
                "auto"
                if in_cooling and not profile.has_cooling_manual_temp_register
                else "night"
            )
            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                f"{self._z}OpModeCooling" if in_cooling else f"{self._z}OpMode",
                eco_payload,
            )
            if (
                in_cooling
                and was_cooling_veto
                and hasattr(self.coordinator, "schedule_cooling_desired_refresh")
            ):
                if self._zone == 1:
                    self.coordinator.schedule_cooling_desired_refresh()
                else:
                    self.coordinator.schedule_cooling_desired_refresh(zone=self._zone)
        elif preset_mode == PRESET_MANUAL:
            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                f"{self._z}OpModeCooling" if in_cooling else f"{self._z}OpMode",
                "day",
            )
            if (
                in_cooling
                and was_cooling_veto
                and profile.has_cooling_manual_temp_register
            ):
                restore_desired = (
                    pre_cool_temp
                    if pre_cool_temp is not None
                    else self._saved_cooling_target
                )
                await asyncio.sleep(0.3)
                await async_write_parameter_or_raise(
                    self.coordinator,
                    CIRCUIT_BASS3,
                    f"{self._z}CoolingTempDesired",
                    restore_desired,
                )
        elif preset_mode == PRESET_COMFORT:
            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                f"{self._z}OpModeCooling" if in_cooling else f"{self._z}OpMode",
                "auto",
            )
            if (
                in_cooling
                and was_cooling_veto
                and hasattr(self.coordinator, "schedule_cooling_desired_refresh")
            ):
                if self._zone == 1:
                    self.coordinator.schedule_cooling_desired_refresh()
                else:
                    self.coordinator.schedule_cooling_desired_refresh(zone=self._zone)

    async def async_turn_on(self) -> None:
        """Turn the climate entity on (restores previous active season, defaulting to HEAT)."""
        target_mode = (
            HVACMode.COOL if self._active_season == SEASON_COOLING else HVACMode.HEAT
        )
        await self.async_set_hvac_mode(target_mode)

    async def async_turn_off(self) -> None:
        """Turn the climate entity off."""
        await self.async_set_hvac_mode(HVACMode.OFF)


class SaunierGeniaZone1Climate(SaunierGeniaZoneClimate):
    """Backward-compatible Zone 1 climate entity alias."""

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Zone 1 climate entity."""
        super().__init__(coordinator, zone=1)


# Backward compatibility for HA versions older than 2026.11
if not hasattr(ClimateEntity, "native_current_temperature"):
    SaunierGeniaZoneClimate.current_temperature = property(  # type: ignore[attr-defined]
        lambda self: self.native_current_temperature
    )
    SaunierGeniaZoneClimate.target_temperature = property(  # type: ignore[attr-defined]
        lambda self: self.native_target_temperature
    )
    SaunierGeniaZoneClimate._attr_temperature_unit = UnitOfTemperature.CELSIUS  # type: ignore[attr-defined]
