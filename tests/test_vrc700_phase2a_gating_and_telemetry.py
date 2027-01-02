"""Unit tests for Phase 2A VRC 700 entity gating, registry sync, telemetry, pressure fallback, and timer write blocks."""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.components.climate import HVACMode
from homeassistant.helpers import entity_registry as er_mod
from homeassistant.util import dt as dt_util

from custom_components.arotherm_genia_ebusd import (
    _async_cleanup_deprecated_entities,
    _async_register_services,
    _async_sync_profile_entities,
    _async_sync_schedule_calendar_entities,
    binary_sensor,
    button,
    calendar,
    climate,
    number,
    select,
    sensor,
    switch,
    water_heater,
)
from custom_components.arotherm_genia_ebusd import (
    datetime as dt_plat,
)
from custom_components.arotherm_genia_ebusd import (
    time as time_plat,
)
from custom_components.arotherm_genia_ebusd.binary_sensor import (
    BINARY_SENSOR_DESCRIPTIONS,
    SaunierGeniaBinarySensor,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BASS3,
    CIRCUIT_HMU,
    CIRCUIT_HMUX0,
    CIRCUIT_VWZIO,
    CONF_CONTROLLER_FAMILY,
    CONF_ENABLE_EBUSD_TCP,
    CONF_ENABLE_SCHEDULE_CALENDARS,
    CONF_HAS_MIGO_LINK,
    CONF_HAS_WIRELESS_ROOM_UNIT,
    CONF_HEATING_CIRCUITS,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MIXER_MODULE,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONTROLLER_FAMILY_VRC700,
    CONTROLLER_FAMILY_VRC720,
    DOMAIN,
    MANUFACTURER_VAILLANT,
    MIXER_MODULE_NONE,
    MIXER_MODULE_VR70,
    MIXER_MODULE_VR71,
    OUTDOOR_CIRCUITS,
    PRESET_COMFORT,
    PRESET_MANUAL,
    PRESET_VENTILATION,
    SERVICE_SET_WEEKLY_TIMER,
    SERVICE_WRITE_PARAMETER,
)
from custom_components.arotherm_genia_ebusd.controller_profiles import (
    VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES,
    VRC700_PROFILE,
    VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES,
    VRC720_PROFILE,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
    SENSOR_DESCRIPTIONS,
)
from custom_components.arotherm_genia_ebusd.time_programs import (
    async_handle_write_time_program,
)

GOLDEN_VRC700_INVENTORY_PATH = os.path.join(
    os.path.dirname(__file__), "fixtures", "golden_vrc700_inventory.json"
)
GOLDEN_VRC720_INVENTORY_PATH = os.path.join(
    os.path.dirname(__file__), "fixtures", "golden_vrc720_inventory.json"
)
FIXTURE_29_PATH = os.path.join(
    os.path.dirname(__file__),
    "fixtures",
    "community",
    "vaillant_vrc700_sw0110_vr70_2zone.json",
)

_PLATFORM_MODULES: dict[str, Any] = {
    "climate": climate,
    "water_heater": water_heater,
    "sensor": sensor,
    "binary_sensor": binary_sensor,
    "number": number,
    "select": select,
    "switch": switch,
    "datetime": dt_plat,
    "time": time_plat,
    "button": button,
    "calendar": calendar,
}


def _make_entry(
    *,
    entry_id: str = "golden700",
    family: str = CONTROLLER_FAMILY_VRC700,
    zones: int = 1,
    mixer: str = MIXER_MODULE_NONE,
    has_wireless: bool = True,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.data = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
        CONF_CONTROLLER_FAMILY: family,
        CONF_HAS_WIRELESS_ROOM_UNIT: has_wireless,
        CONF_HAS_MIGO_LINK: True,
        CONF_HEATING_CIRCUITS: zones,
        CONF_MIXER_MODULE: mixer,
    }
    entry.options = {
        CONF_ENABLE_EBUSD_TCP: True,
        CONF_ENABLE_SCHEDULE_CALENDARS: True,
    }
    return entry


def _make_reg_entry(
    entity_id: str,
    unique_id: str,
    disabled_by: Any = None,
) -> MagicMock:
    reg = MagicMock()
    reg.entity_id = entity_id
    reg.unique_id = unique_id
    reg.disabled_by = disabled_by
    reg.disabled = disabled_by is not None
    return reg


def _load_json_fixture(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


class TestVrc700Phase2AGatingAndTelemetry(unittest.IsolatedAsyncioTestCase):
    """Comprehensive Phase 2A test suite for VRC 700 gating, registry sync, and read telemetry."""

    async def test_vrc700_unique_id_inventory_all_platforms_zones_and_zero_duplicates(
        self,
    ) -> None:
        """Verify exact VRC 700 unique_id inventory across all 11 platforms for Z1..Z3 with zero duplicates."""
        expected_700 = _load_json_fixture(GOLDEN_VRC700_INVENTORY_PATH)
        expected_720 = _load_json_fixture(GOLDEN_VRC720_INVENTORY_PATH)

        configs = [
            ("z1_none", 1, MIXER_MODULE_NONE),
            ("z2_none", 2, MIXER_MODULE_NONE),
            ("z2_vr70", 2, MIXER_MODULE_VR70),
            ("z3_vr71", 3, MIXER_MODULE_VR71),
        ]

        for label, zones, mixer in configs:
            with self.subTest(config=label):
                hass = MagicMock()
                entry = _make_entry(
                    entry_id="golden700",
                    family=CONTROLLER_FAMILY_VRC700,
                    zones=zones,
                    mixer=mixer,
                )
                coord = SaunierGeniaCoordinator(hass, entry)
                hass.data = {DOMAIN: {entry.entry_id: coord}}

                all_cross_platform_uids: list[str] = []
                all_720_uids: list[str] = []

                for platform_name, mod in _PLATFORM_MODULES.items():
                    added: list[Any] = []
                    await mod.async_setup_entry(
                        hass,
                        entry,
                        lambda ents, _target=added, **kw: _target.extend(ents),
                    )
                    actual_uids = [e.unique_id for e in added]
                    self.assertEqual(
                        len(actual_uids),
                        len(set(actual_uids)),
                        f"Duplicate unique_id in VRC 700 {platform_name} ({label})",
                    )
                    actual_suffixes = sorted(
                        uid.removeprefix("golden700_") for uid in actual_uids
                    )
                    self.assertEqual(
                        actual_suffixes,
                        expected_700[label][platform_name],
                        f"VRC 700 unique_id drift in {platform_name} ({label})",
                    )
                    all_cross_platform_uids.extend(actual_suffixes)
                    all_720_uids.extend(expected_720[label][platform_name])

                # Zero duplicates across ALL 11 platforms combined
                self.assertEqual(
                    len(all_cross_platform_uids),
                    len(set(all_cross_platform_uids)),
                    f"Cross-platform duplicate unique_id in VRC 700 ({label})",
                )

                # Verify exact excluded 720-only entities and added 700-only entities
                set_700 = set(all_cross_platform_uids)
                set_720 = set(all_720_uids)
                omitted_in_700 = set_720 - set_700
                added_in_700 = set_700 - set_720

                # Every omitted entity belongs to VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES
                self.assertTrue(
                    omitted_in_700.issubset(VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES)
                )
                # Every added entity belongs to VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES
                self.assertTrue(
                    added_in_700.issubset(VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES)
                )
                if zones == 3:
                    self.assertEqual(
                        omitted_in_700, VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES
                    )
                    self.assertEqual(added_in_700, VRC700_EXCLUSIVE_UNIQUE_ID_SUFFIXES)

                # Z{n}CoolingTemp must appear ONCE per active zone (no duplicate)
                for z in range(1, zones + 1):
                    self.assertEqual(
                        expected_700[label]["number"].count(
                            f"number_bass3_z{z}coolingtemp_value"
                        ),
                        1,
                    )
                    self.assertIn(
                        f"number_700_z{z}daytemp_value",
                        expected_700[label]["number"],
                    )
                    self.assertNotIn(
                        f"number_bass3_z{z}manualtemp_value",
                        expected_700[label]["number"],
                    )
                    self.assertNotIn(
                        f"number_bass3_z{z}coolingmanualtemp_value",
                        expected_700[label]["number"],
                    )
                    self.assertNotIn(
                        f"number_bass3_z{z}quickvetoduration_value",
                        expected_700[label]["number"],
                    )
                self.assertIn(
                    "number_700_manualcooling_value",
                    expected_700[label]["number"],
                )

    async def test_vrc700_number_bounds_and_climate_presets(self) -> None:
        """VRC 700 overrides NightTemp max=30.0, DewPointOffset min=-10.0, and omits ventilation preset."""
        hass = MagicMock()
        entry_700 = _make_entry(family=CONTROLLER_FAMILY_VRC700, zones=2)
        coord_700 = SaunierGeniaCoordinator(hass, entry_700)
        hass.data = {DOMAIN: {entry_700.entry_id: coord_700}}

        nums_700: list[Any] = []
        await number.async_setup_entry(hass, entry_700, nums_700.extend)
        by_key_700 = {
            e.entity_description.key: e
            for e in nums_700
            if hasattr(e, "entity_description")
        }

        self.assertEqual(by_key_700["z1_night_temp"].native_max_value, 30.0)
        self.assertEqual(by_key_700["z2_night_temp"].native_max_value, 30.0)
        self.assertEqual(by_key_700["hc1_dew_point_offset"].native_min_value, -10.0)
        self.assertEqual(by_key_700["hc2_dew_point_offset"].native_min_value, -10.0)
        self.assertEqual(by_key_700["manual_cooling_days"].native_min_value, 0)
        self.assertEqual(by_key_700["manual_cooling_days"].native_max_value, 99)
        self.assertEqual(
            by_key_700["z1_day_temp"].unique_id,
            f"{entry_700.entry_id}_number_700_z1daytemp_value",
        )
        self.assertEqual(
            by_key_700["manual_cooling_days"].unique_id,
            f"{entry_700.entry_id}_number_700_manualcooling_value",
        )

        # VRC 720 preserves original bounds (25.0 and -5.0)
        entry_720 = _make_entry(
            entry_id="golden720", family=CONTROLLER_FAMILY_VRC720, zones=2
        )
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        hass.data[DOMAIN][entry_720.entry_id] = coord_720
        nums_720: list[Any] = []
        await number.async_setup_entry(hass, entry_720, nums_720.extend)
        by_key_720 = {
            e.entity_description.key: e
            for e in nums_720
            if hasattr(e, "entity_description")
        }
        self.assertEqual(by_key_720["z1_night_temp"].native_max_value, 25.0)
        self.assertEqual(by_key_720["hc1_dew_point_offset"].native_min_value, -5.0)

        # Climate preset_modes omits PRESET_VENTILATION on 700, keeps it on 720
        clim_700 = climate.SaunierGeniaZone1Climate(coord_700)
        self.assertNotIn(PRESET_VENTILATION, clim_700._attr_preset_modes)
        clim_720 = climate.SaunierGeniaZone1Climate(coord_720)
        self.assertIn(PRESET_VENTILATION, clim_720._attr_preset_modes)

    def test_sync_profile_entities_720_to_700_and_700_to_720_preserves_user_disabled(
        self,
    ) -> None:
        """Reconfiguring 720 <-> 700 disables inactive-family entities and re-enables only INTEGRATION-disabled ones."""
        hass = MagicMock()
        ent_reg = MagicMock()
        entry_id = "reconf_entry"

        # Build representative registry entries covering:
        # - 720-exclusive enabled, 720-exclusive USER-disabled, 720-exclusive INTEGRATION-disabled
        # - 700-exclusive INTEGRATION-disabled, 700-exclusive USER-disabled (active family!), 700-exclusive enabled
        # - shared entity (must never be touched)
        e_720_vent = _make_reg_entry(
            "switch.vent_boost",
            f"{entry_id}_switch_bass3_ventilation_boost",
            disabled_by=None,
        )
        e_720_cool_sw = _make_reg_entry(
            "switch.cool_season",
            f"{entry_id}_switch_bass3_coolinglock1_season",
            disabled_by=er_mod.RegistryEntryDisabler.USER,
        )
        e_720_manual = _make_reg_entry(
            "number.z1_manual",
            f"{entry_id}_number_bass3_z1manualtemp_value",
            disabled_by=None,
        )
        e_720_cal_z1 = _make_reg_entry(
            "calendar.z1_schedule",
            f"{entry_id}_calendar_z1timer",
            disabled_by=er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        e_720_cal_circ_default_off = _make_reg_entry(
            "calendar.circ_schedule",
            f"{entry_id}_calendar_circulationtimer",
            disabled_by=er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        e_720_cal_hwc_user = _make_reg_entry(
            "calendar.hwc_schedule",
            f"{entry_id}_calendar_hwctimer",
            disabled_by=er_mod.RegistryEntryDisabler.USER,
        )
        e_720_weekly_sensor = _make_reg_entry(
            "sensor.z1_weekly_schedule",
            f"{entry_id}_bass3_z1timer_weekly_schedule",
            disabled_by=er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        e_720_weekly_sensor_user = _make_reg_entry(
            "sensor.hwc_weekly_schedule",
            f"{entry_id}_bass3_hwctimer_weekly_schedule",
            disabled_by=er_mod.RegistryEntryDisabler.USER,
        )
        e_700_day = _make_reg_entry(
            "number.z1_day",
            f"{entry_id}_number_700_z1daytemp_value",
            disabled_by=er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        e_700_manual_cool_user = _make_reg_entry(
            "number.manual_cooling_days",
            f"{entry_id}_number_700_manualcooling_value",
            disabled_by=er_mod.RegistryEntryDisabler.USER,
        )
        e_shared = _make_reg_entry(
            "sensor.water_pressure",
            f"{entry_id}_bass3_waterpressure_press",
            disabled_by=None,
        )

        entries_list = [
            e_720_vent,
            e_720_cool_sw,
            e_720_manual,
            e_720_cal_z1,
            e_720_cal_circ_default_off,
            e_720_cal_hwc_user,
            e_720_weekly_sensor,
            e_720_weekly_sensor_user,
            e_700_day,
            e_700_manual_cool_user,
            e_shared,
        ]
        by_eid = {e.entity_id: e for e in entries_list}

        def _apply_update(eid: str, *, disabled_by: Any = None) -> None:
            by_eid[eid].disabled_by = disabled_by
            by_eid[eid].disabled = disabled_by is not None

        ent_reg.async_update_entity.side_effect = _apply_update

        entry_700 = _make_entry(entry_id=entry_id, family=CONTROLLER_FAMILY_VRC700)
        with (
            patch.object(er_mod, "async_get", return_value=ent_reg),
            patch.object(
                er_mod, "async_entries_for_config_entry", return_value=entries_list
            ),
        ):
            # 1. Switch 720 -> 700 (also simulates beta.1 -> beta.2 reopening INTEGRATION-disabled schedules)
            changed = _async_sync_profile_entities(hass, entry_700, VRC700_PROFILE)
            self.assertTrue(changed)

            # 720-exclusive enabled -> INTEGRATION-disabled
            self.assertEqual(
                e_720_vent.disabled_by, er_mod.RegistryEntryDisabler.INTEGRATION
            )
            self.assertEqual(
                e_720_manual.disabled_by, er_mod.RegistryEntryDisabler.INTEGRATION
            )
            # Phase 3: weekly calendars & summary sensors disabled by beta.1 (INTEGRATION) are re-enabled on VRC 700!
            self.assertIsNone(e_720_cal_z1.disabled_by)
            self.assertIsNone(e_720_weekly_sensor.disabled_by)
            # Default-disabled calendar (circulation) remains INTEGRATION-disabled
            self.assertEqual(
                e_720_cal_circ_default_off.disabled_by,
                er_mod.RegistryEntryDisabler.INTEGRATION,
            )
            # USER-disabled calendar & weekly sensor are NEVER touched!
            self.assertEqual(
                e_720_cal_hwc_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            self.assertEqual(
                e_720_weekly_sensor_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # _async_sync_schedule_calendar_entities keeps default-enabled calendar enabled on VRC 700
            _async_sync_schedule_calendar_entities(
                hass, entry_700, reload_on_change=False
            )
            self.assertIsNone(e_720_cal_z1.disabled_by)
            self.assertEqual(
                e_720_cal_hwc_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # 720-exclusive USER-disabled -> untouched (still USER!)
            self.assertEqual(
                e_720_cool_sw.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # 700-exclusive INTEGRATION-disabled -> re-enabled!
            self.assertIsNone(e_700_day.disabled_by)
            # 700-exclusive USER-disabled (active family!) -> NEVER touched!
            self.assertEqual(
                e_700_manual_cool_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # Shared entity -> untouched
            self.assertIsNone(e_shared.disabled_by)

            # 2. Switch back 700 -> 720 (plus mark e_720_manual as USER-disabled to verify active-family USER guard)
            e_720_manual.disabled_by = er_mod.RegistryEntryDisabler.USER
            entry_720 = _make_entry(entry_id=entry_id, family=CONTROLLER_FAMILY_VRC720)
            ent_reg.async_update_entity.reset_mock()

            changed_back = _async_sync_profile_entities(hass, entry_720, VRC720_PROFILE)
            self.assertTrue(changed_back)

            # 720-exclusive previously INTEGRATION-disabled -> re-enabled
            self.assertIsNone(e_720_vent.disabled_by)
            self.assertIsNone(e_720_cal_z1.disabled_by)
            self.assertIsNone(e_720_weekly_sensor.disabled_by)
            # Default-disabled calendar (circulation) remains INTEGRATION-disabled on 720
            self.assertEqual(
                e_720_cal_circ_default_off.disabled_by,
                er_mod.RegistryEntryDisabler.INTEGRATION,
            )
            # USER-disabled calendar & weekly sensor remain USER-disabled
            self.assertEqual(
                e_720_cal_hwc_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            self.assertEqual(
                e_720_weekly_sensor_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # 720-exclusive USER-disabled -> NEVER touched on active family!
            self.assertEqual(
                e_720_cool_sw.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            self.assertEqual(
                e_720_manual.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # 700-exclusive enabled -> INTEGRATION-disabled
            self.assertEqual(
                e_700_day.disabled_by, er_mod.RegistryEntryDisabler.INTEGRATION
            )
            # 700-exclusive USER-disabled -> still USER (never overwritten to INTEGRATION!)
            self.assertEqual(
                e_700_manual_cool_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            # Shared -> untouched
            self.assertIsNone(e_shared.disabled_by)

    def test_deprecated_cleanup_never_purges_vrc700_day_temp_entities(self) -> None:
        """Anti-purge guard protects VRC 700 Z{1..3}DayTemp in both VRC 700 and after switching 700 -> 720."""
        hass = MagicMock()
        ent_reg = MagicMock()
        entry_id = "guard_entry"

        vrc700_z1_day = _make_reg_entry(
            "number.mipro_zone_1_day_setpoint",
            f"{entry_id}_number_700_z1daytemp_value",
        )
        vrc700_z2_day = _make_reg_entry(
            "number.mipro_zone_2_day_setpoint",
            f"{entry_id}_number_700_z2daytemp_value",
        )
        vrc700_z1_es_suffix = _make_reg_entry(
            "number.mipro_consigna_dia_zona_1",
            f"{entry_id}_number_700_z1daytemp_value",
        )
        legacy_720_day = _make_reg_entry(
            "number.mipro_sense_zone_1_day_setpoint",
            f"{entry_id}_number_bass3_z1daytemp_value",
        )

        # Case A: VRC 700 entry -> NONE of the VRC 700 Z{n}DayTemp entities are purged
        entry_700 = _make_entry(entry_id=entry_id, family=CONTROLLER_FAMILY_VRC700)
        with (
            patch.object(er_mod, "async_get", return_value=ent_reg),
            patch.object(
                er_mod,
                "async_entries_for_config_entry",
                return_value=[vrc700_z1_day, vrc700_z2_day, vrc700_z1_es_suffix],
            ),
        ):
            _async_cleanup_deprecated_entities(hass, entry_700)
            ent_reg.async_remove.assert_not_called()

        # Case B: After reconfiguring 700 -> 720 -> VRC 700 Z{n}DayTemp STILL not purged
        # (so _async_sync_profile_entities can reversibly disable it), while legacy bass3 Z1DayTemp IS purged
        entry_720 = _make_entry(entry_id=entry_id, family=CONTROLLER_FAMILY_VRC720)
        with (
            patch.object(er_mod, "async_get", return_value=ent_reg),
            patch.object(
                er_mod,
                "async_entries_for_config_entry",
                return_value=[vrc700_z1_day, vrc700_z2_day, legacy_720_day],
            ),
        ):
            _async_cleanup_deprecated_entities(hass, entry_720)
            ent_reg.async_remove.assert_called_once_with(
                "number.mipro_sense_zone_1_day_setpoint"
            )

    def test_water_pressure_fallback_chain_with_null_water_pressure_and_fixture_29(
        self,
    ) -> None:
        """WaterPressure=null falls back through FlowPressure -> RunDataWaterPressure -> Status07.pressure."""
        with open(FIXTURE_29_PATH, encoding="utf-8") as fp:
            data = json.load(fp)

        hass = MagicMock()
        entry = _make_entry(
            entry_id=data["entry_id"],
            family=CONTROLLER_FAMILY_VRC700,
            zones=2,
            mixer=MIXER_MODULE_VR70,
        )
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000000000.0

        # Hydrate BOTH 700 and hmu payloads from real #29 fixture
        for circuit_name in ("700", "hmu"):
            for msg_name, payload in data["values"][circuit_name].items():
                mqtt_msg = MagicMock()
                mqtt_msg.topic = f"ebusd/{circuit_name}/{msg_name}"
                mqtt_msg.payload = json.dumps(payload)
                mqtt_msg.retain = False
                coord._async_on_mqtt_message(mqtt_msg)

        wp_desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "water_pressure")
        health_desc = next(
            d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "system_health_alert"
        )
        wp_sensor = SaunierGeniaSensor(coord, wp_desc)
        health_sensor = SaunierGeniaBinarySensor(coord, health_desc)

        # 1. Fixture #29 has 700/WaterPressure=null, no FlowPressure, hmu/RunDataWaterPressure=1.24459 -> 1.24 bar
        self.assertIsNone(coord.get_float(CIRCUIT_BASS3, "WaterPressure", "value"))
        self.assertAlmostEqual(wp_sensor.native_value, 1.24)
        self.assertEqual(
            health_sensor.extra_state_attributes["water_pressure_bar"], 1.24
        )
        self.assertFalse(health_sensor.is_on)

        # 2. Remove RunDataWaterPressure -> falls back to hmu/Status07.pressure = 1.2 bar
        for c in OUTDOOR_CIRCUITS:
            coord._state.pop((c, "RunDataWaterPressure"), None)
        self.assertAlmostEqual(wp_sensor.native_value, 1.2)
        self.assertEqual(
            health_sensor.extra_state_attributes["water_pressure_bar"], 1.2
        )

        # 3. Low Status07.pressure triggers system_health_alert low_water_pressure
        for c in OUTDOOR_CIRCUITS:
            coord._state[(c, "Status07")] = {"pressure": 0.6}
        self.assertAlmostEqual(wp_sensor.native_value, 0.6)
        self.assertTrue(health_sensor.is_on)
        self.assertIn(
            "low_water_pressure", health_sensor.extra_state_attributes["alerts"]
        )

        # 4. FlowPressure takes priority over RunDataWaterPressure and Status07
        coord._state[(CIRCUIT_HMUX0, "RunDataWaterPressure")] = {"value": 1.24}
        coord._state[(CIRCUIT_HMU, "RunDataWaterPressure")] = {"value": 1.24}
        coord._state[(CIRCUIT_HMUX0, "FlowPressure")] = {"value": 1.45}
        coord._state[(CIRCUIT_HMU, "FlowPressure")] = {"value": 1.45}
        self.assertAlmostEqual(wp_sensor.native_value, 1.45)

        # 5. Controller WaterPressure.value takes top priority over all HMU fallbacks
        coord._state[(CIRCUIT_BASS3, "WaterPressure")] = {"value": 1.65}
        coord._state[("700", "WaterPressure")] = {"value": 1.65}
        self.assertAlmostEqual(wp_sensor.native_value, 1.65)

        # 6. VWZIO fallback chain when controller and outdoor pressure registers are absent/null
        for c in (CIRCUIT_BASS3, "700", *OUTDOOR_CIRCUITS):
            coord._state.pop((c, "WaterPressure"), None)
            coord._state.pop((c, "FlowPressure"), None)
            coord._state.pop((c, "RunDataWaterPressure"), None)
            coord._state.pop((c, "Status07"), None)

        # 6a. 76/StationState.pressure
        coord._state[(CIRCUIT_VWZIO, "StationState")] = {"pressure": 1.3}
        self.assertAlmostEqual(wp_sensor.native_value, 1.3)
        self.assertEqual(
            health_sensor.extra_state_attributes["water_pressure_bar"], 1.3
        )

        # 6b. 76/SecondaryCircuitStatus.pressure takes priority over StationState
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {"pressure": 1.8}
        self.assertAlmostEqual(wp_sensor.native_value, 1.8)

        # 6c. 76/RunDataWaterPressure takes priority over SecondaryCircuitStatus
        coord._state[(CIRCUIT_VWZIO, "RunDataWaterPressure")] = {"value": 1.797}
        self.assertAlmostEqual(wp_sensor.native_value, 1.8)
        coord._state[(CIRCUIT_VWZIO, "RunDataWaterPressure")] = {"value": 0.65}
        self.assertAlmostEqual(wp_sensor.native_value, 0.65)
        self.assertTrue(health_sensor.is_on)
        self.assertIn(
            "low_water_pressure", health_sensor.extra_state_attributes["alerts"]
        )

        # 6d. Outdoor 08/RunDataWaterPressure stays hydrated and in hourly slow poll
        from custom_components.arotherm_genia_ebusd.const import (
            ESSENTIAL_HYDRATION_MESSAGES,
            FALLBACK_SLOW_OUTDOOR_COMMON_MESSAGES,
        )

        self.assertIn(
            (CIRCUIT_HMUX0, "RunDataWaterPressure"), ESSENTIAL_HYDRATION_MESSAGES
        )
        self.assertIn("RunDataWaterPressure", FALLBACK_SLOW_OUTDOOR_COMMON_MESSAGES)
        for msg_name in (
            "RunDataWaterPressure",
            "SecondaryCircuitStatus",
            "StationState",
        ):
            self.assertIn((CIRCUIT_VWZIO, msg_name), wp_sensor._subscriptions)
            self.assertIn((CIRCUIT_VWZIO, msg_name), health_sensor._subscriptions)

    def test_vrc700_full_read_telemetry_entities(self) -> None:
        """Verify SystemOperatingState, Z{n}Status, CoolingTempDesired, TimeSlotActive, DayTemp, ManualCooling, HolidayPeriod."""
        hass = MagicMock()
        entry = _make_entry(
            entry_id="vrc700_telem",
            family=CONTROLLER_FAMILY_VRC700,
            zones=2,
            has_wireless=True,
        )
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000000000.0

        def push_700(name: str, payload: dict[str, Any]) -> None:
            msg = MagicMock()
            msg.topic = f"ebusd/700/{name}"
            msg.payload = json.dumps(payload)
            msg.retain = False
            coord._async_on_mqtt_message(msg)

        push_700("SystemOperatingState", {"value": "heating"})
        push_700("Z1Status", {"value": "auto"})
        push_700("Z2Status", {"value": "veto"})
        push_700("Z1TimeSlotActive", {"value": "yes"})
        push_700("Z2TimeSlotActive", {"value": "no"})
        push_700("Z1CoolingTimeSlotActive", {"value": "no"})
        push_700("Z1DayTemp", {"value": 22.5})
        push_700("Z2DayTemp", {"value": 21.0})
        push_700("Z1CoolingTemp", {"value": 24.0})
        push_700("Z1CoolingTempDesired", {"value": 99.0})
        push_700("Z1OpMode", {"value": "day"})
        push_700("Z1OpModeCooling", {"value": "off"})
        push_700("ManualCooling", {"value": 3})

        s_by_key = {d.key: d for d in SENSOR_DESCRIPTIONS}
        b_by_key = {d.key: d for d in BINARY_SENSOR_DESCRIPTIONS}
        n_by_key = {d.key: d for d in number.NUMBER_DESCRIPTIONS}

        self.assertEqual(
            SaunierGeniaSensor(coord, s_by_key["system_operating_state"]).native_value,
            "heating",
        )
        self.assertEqual(
            SaunierGeniaSensor(coord, s_by_key["z1_status"]).native_value, "auto"
        )
        self.assertEqual(
            SaunierGeniaSensor(coord, s_by_key["z2_status"]).native_value, "veto"
        )
        self.assertTrue(
            SaunierGeniaBinarySensor(coord, b_by_key["z1_time_slot_active"]).is_on
        )
        self.assertFalse(
            SaunierGeniaBinarySensor(coord, b_by_key["z2_time_slot_active"]).is_on
        )
        self.assertFalse(
            SaunierGeniaBinarySensor(
                coord, b_by_key["z1_cooling_time_slot_active"]
            ).is_on
        )

        # DayTemp number and wireless_room_target_temp both read Z1DayTemp
        self.assertEqual(
            number.SaunierGeniaNumber(coord, n_by_key["z1_day_temp"]).native_value,
            22.5,
        )
        self.assertEqual(
            number.SaunierGeniaNumber(coord, n_by_key["z2_day_temp"]).native_value,
            21.0,
        )
        self.assertEqual(
            SaunierGeniaSensor(
                coord, s_by_key["wireless_room_target_temp"]
            ).native_value,
            22.5,
        )

        # ManualCooling drives manual_cooling_days and cooling_duration_remaining
        self.assertEqual(
            number.SaunierGeniaNumber(
                coord, n_by_key["manual_cooling_days"]
            ).native_value,
            3.0,
        )
        self.assertEqual(
            SaunierGeniaSensor(
                coord, s_by_key["cooling_duration_remaining"]
            ).native_value,
            3,
        )

        # Climate read telemetry: Z1OpModeCooling=off keeps HEAT even with ManualCooling > 0 (P1-3);
        # enabling Z1OpModeCooling=auto switches to COOL when not actively heating, and
        # CoolingTempDesired=99.0 is filtered to None in auto.
        push_700("SystemOperatingState", {"value": "standby"})
        clim1 = climate.SaunierGeniaZone1Climate(coord)
        self.assertEqual(clim1.hvac_mode, HVACMode.HEAT)

        push_700("Z1OpModeCooling", {"value": "auto"})
        self.assertEqual(clim1.hvac_mode, HVACMode.COOL)
        self.assertEqual(clim1.preset_mode, PRESET_COMFORT)
        self.assertIsNone(clim1.native_target_temperature)  # 99.0 °C sentinel filtered

        push_700("Z1CoolingTempDesired", {"value": 23.5})
        self.assertEqual(clim1.native_target_temperature, 23.5)

        # Disable ManualCooling -> back to HEAT + PRESET_MANUAL reading Z1DayTemp=22.5
        push_700("ManualCooling", {"value": 0})
        self.assertEqual(
            SaunierGeniaSensor(
                coord, s_by_key["cooling_duration_remaining"]
            ).native_value,
            0,
        )
        self.assertEqual(clim1.hvac_mode, HVACMode.HEAT)
        self.assertEqual(clim1.preset_mode, PRESET_MANUAL)
        self.assertEqual(clim1.native_target_temperature, 22.5)

        # HolidayStartPeriod / HolidayEndPeriod read telemetry
        hol_sw = switch.SaunierGeniaHolidayModeSwitch(coord)
        hol_start = dt_plat.SaunierGeniaHolidayStartDateTime(coord)
        hol_end = dt_plat.SaunierGeniaHolidayEndDateTime(coord)
        hol_rem = SaunierGeniaSensor(coord, s_by_key["holiday_duration_remaining"])

        # Factory 01.01.2014 and NETX2 01.01.2015 both treated as inactive
        for sentinel in ("01.01.2014", "01.01.2015"):
            push_700("HolidayStartPeriod", {"value": sentinel})
            push_700("HolidayEndPeriod", {"value": sentinel})
            self.assertFalse(hol_sw.is_on)
            self.assertIsNone(hol_start.native_value)
            self.assertIsNone(hol_end.native_value)
            self.assertEqual(hol_rem.native_value, 0)

        # Expired past date (< today) treated as inactive
        past = (dt_util.now() - timedelta(days=10)).strftime("%d.%m.%Y")
        push_700("HolidayStartPeriod", {"value": past})
        push_700("HolidayEndPeriod", {"value": past})
        self.assertFalse(hol_sw.is_on)
        self.assertIsNone(hol_start.native_value)
        self.assertIsNone(hol_end.native_value)
        self.assertEqual(hol_rem.native_value, 0)

        # Active future range
        today = dt_util.now().date()
        future_end = today + timedelta(days=5)
        push_700("HolidayStartPeriod", {"value": today.strftime("%d.%m.%Y")})
        push_700("HolidayEndPeriod", {"value": future_end.strftime("%d.%m.%Y")})
        self.assertTrue(hol_sw.is_on)
        self.assertIsInstance(hol_start.native_value, datetime)
        self.assertIsInstance(hol_end.native_value, datetime)
        self.assertEqual(hol_rem.native_value, 5)

        # Open-ended 01.01.2099
        push_700("HolidayEndPeriod", {"value": "01.01.2099"})
        self.assertTrue(hol_sw.is_on)
        self.assertIsNone(hol_rem.native_value)
        self.assertTrue(hol_rem.extra_state_attributes["is_open_ended"])

    async def test_vrc700_allows_cctimer_and_noisereductiontimer_writes_on_all_paths(
        self,
    ) -> None:
        """Phase 4: VRC 700 unlocks CcTimer and NoiseReductionTimer writes across all write paths (instance 0x00 verified on hardware)."""
        hass = MagicMock()
        hass.auth = None
        registered_services: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: (
                registered_services.__setitem__(name, handler)
            )
        )

        entry_700 = _make_entry(entry_id="vrc700_ok", family=CONTROLLER_FAMILY_VRC700)
        coord_700 = SaunierGeniaCoordinator(hass, entry_700)
        coord_700._last_telemetry_time = 1000000000.0

        entry_720 = _make_entry(entry_id="vrc720_ok", family=CONTROLLER_FAMILY_VRC720)
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        coord_720._last_telemetry_time = 1000000000.0

        hass.data = {
            DOMAIN: {
                entry_700.entry_id: coord_700,
                entry_720.entry_id: coord_720,
            }
        }
        _async_register_services(hass)

        published_topics: list[tuple[str, str]] = []
        last_written: dict[str, str] = {}

        async def _fake_publish(
            _hass: Any, topic: str, payload: str, **_kw: Any
        ) -> None:
            published_topics.append((topic, payload))
            parts = topic.split("/")
            if len(parts) >= 4 and parts[3] == "set":
                last_written[parts[2]] = payload
            elif len(parts) >= 4 and parts[3] == "get":
                msg_name = parts[2]
                stored = last_written.get(msg_name, "06:00;22:00;-:-;-:-;-:-;-:-")
                tokens = stored.split(";")
                coord_700._async_on_mqtt_message(
                    MagicMock(
                        topic=f"ebusd/700/{msg_name}",
                        payload=json.dumps({str(i): t for i, t in enumerate(tokens)}),
                        retain=False,
                    )
                )

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                new=AsyncMock(side_effect=_fake_publish),
            ),
            patch.object(
                coord_700, "_async_write_via_tcp", new=AsyncMock(return_value=None)
            ),
            patch.object(
                coord_720, "_async_write_via_tcp", new=AsyncMock(return_value=None)
            ),
        ):
            # 1. Direct coordinator.async_write_parameter allowed on 700, bass3
            ok_cc = await coord_700.async_write_parameter(
                "700", "CcTimer_Monday", "06:00;22:00;-:-;-:-;-:-;-:-"
            )
            ok_nr = await coord_700.async_write_parameter(
                "bass3", "NoiseReductionTimer_Tuesday", "06:00;22:00;-:-;-:-;-:-;-:-"
            )
            self.assertTrue(ok_cc)
            self.assertTrue(ok_nr)
            self.assertIn(
                ("ebusd/700/CcTimer_Monday/set", "06:00;22:00;-:-;-:-;-:-;-:-"),
                published_topics,
            )
            self.assertIn(
                (
                    "ebusd/700/NoiseReductionTimer_Tuesday/set",
                    "06:00;22:00;-:-;-:-;-:-;-:-",
                ),
                published_topics,
            )

            # 2. Generic write_parameter service allowed on VRC 700
            write_param_handler = registered_services[SERVICE_WRITE_PARAMETER]
            for circ, reg in (
                ("700", "CcTimer_Wednesday"),
                ("bass3", "NoiseReductionTimer_Thursday"),
            ):
                call = MagicMock()
                call.context = None
                call.data = {
                    "circuit": circ,
                    "name": reg,
                    "value": "06:00;22:00;-:-;-:-;-:-;-:-",
                    "entry_id": entry_700.entry_id,
                }
                await write_param_handler(call)

            # 3. write_time_program allowed for circulation / silent on VRC 700
            for prog, wire in (
                ("CirculationTimer", "CcTimer_Monday"),
                ("CcTimer", "CcTimer_Monday"),
                ("SilentTimer", "NoiseReductionTimer_Monday"),
                ("NoiseReductionTimer", "NoiseReductionTimer_Monday"),
            ):
                res = await async_handle_write_time_program(
                    hass,
                    prog,
                    ["monday"],
                    [{"start": "12:00", "end": "12:10"}],
                    entry_id=entry_700.entry_id,
                )
                self.assertEqual(
                    res["days"]["monday"], [{"start": "12:00", "end": "12:10"}]
                )
                self.assertIn(
                    (f"ebusd/700/{wire}/set", "12:00;12:10;-:-;-:-;-:-;-:-"),
                    published_topics,
                )

            # 4. set_weekly_timer allowed for circulation / silent on VRC 700
            set_timer_handler = registered_services[SERVICE_SET_WEEKLY_TIMER]
            for ctype, wire in (
                ("circulation", "CcTimer_Friday"),
                ("silent", "NoiseReductionTimer_Friday"),
            ):
                call = MagicMock()
                call.context = None
                call.data = {
                    "circuit_type": ctype,
                    "day": "Friday",
                    "action": "set",
                    "slot": 1,
                    "start_time": "06:00",
                    "end_time": "22:00",
                    "reset_remaining": True,
                    "entry_id": entry_700.entry_id,
                }
                await set_timer_handler(call)
                self.assertIn(
                    (f"ebusd/700/{wire}/set", "06:00;22:00;-:-;-:-;-:-;-:-"),
                    published_topics,
                )

            # 5. VRC 720 writes to CirculationTimer/SilentTimer remain completely allowed
            ok_720 = await coord_720.async_write_parameter(
                CIRCUIT_BASS3, "CirculationTimer_Monday", "1;06;00;22;00"
            )
            self.assertTrue(ok_720)

    def test_multi_relay_setting_supports_not_connected_cool_and_numeric_fallback(
        self,
    ) -> None:
        """MultiRelaySetting decodes enum strings (0..5) and raw numeric codes from older CSVs."""
        hass = MagicMock()
        entry = _make_entry(entry_id="relay_700", family=CONTROLLER_FAMILY_VRC700)
        coord = SaunierGeniaCoordinator(hass, entry)
        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "multi_relay_setting")
        sensor = SaunierGeniaSensor(coord, desc)

        for raw_val, expected in (
            ("circulation", "circulation"),
            ("not_connected", "not_connected"),
            ("cool", "cool"),
            ("4", "not_connected"),
            (4, "not_connected"),
            ("5", "cool"),
            ("0", "circulation"),
            ("99", None),
        ):
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/700/MultiRelaySetting",
                    payload=json.dumps({"value": raw_val}),
                    retain=False,
                )
            )
            self.assertEqual(sensor.native_value, expected, f"raw={raw_val!r}")

    async def test_vrc700_prenergysum_alias_optional_poll_and_default_disabled_sync(
        self,
    ) -> None:
        """VRC 700 aliases PrEnergySum -> PrEnergySumTotal, polls PrEnergySum, and keeps 720 energy sensors default-disabled."""
        from custom_components.arotherm_genia_ebusd.controller_profiles import (
            VRC720_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES,
        )

        hass = MagicMock()
        entry_700 = _make_entry(entry_id="energy_700", family=CONTROLLER_FAMILY_VRC700)
        coord_700 = SaunierGeniaCoordinator(hass, entry_700)
        hass.data = {DOMAIN: {entry_700.entry_id: coord_700}}

        # Incoming ebusd/700/PrEnergySum aliases into logical PrEnergySumTotal
        coord_700._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/700/PrEnergySum",
                payload=json.dumps({"value": 7482}),
                retain=False,
            )
        )
        desc_total = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "bass3_energy_total"
        )
        ent_700 = SaunierGeniaSensor(coord_700, desc_total)
        ent_700.hass = hass
        ent_700.async_on_remove = MagicMock()
        self.assertEqual(ent_700.native_value, 7482)

        with patch.object(
            coord_700, "async_register_optional_poll", return_value=MagicMock()
        ) as reg_700:
            await ent_700.async_added_to_hass()
            reg_700.assert_called_once_with(CIRCUIT_BASS3, "PrEnergySum")

        # VRC 720 still polls PrEnergySumTotal directly
        entry_720 = _make_entry(entry_id="energy_720", family=CONTROLLER_FAMILY_VRC720)
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        ent_720 = SaunierGeniaSensor(coord_720, desc_total)
        ent_720.hass = hass
        ent_720.async_on_remove = MagicMock()
        with patch.object(
            coord_720, "async_register_optional_poll", return_value=MagicMock()
        ) as reg_720:
            await ent_720.async_added_to_hass()
            reg_720.assert_called_once_with(CIRCUIT_BASS3, "PrEnergySumTotal")

        # Registry sync: switching 720 -> 700 disables active 720 energy sensors,
        # while restarting or switching 700 -> 720 never auto-enables default-disabled ones.
        sample_suffix = next(iter(sorted(VRC720_DEFAULT_DISABLED_EXCLUSIVE_SUFFIXES)))
        active_720_energy = _make_reg_entry(
            "sensor.energy_hc_year",
            f"{entry_700.entry_id}_{sample_suffix}",
            disabled_by=None,
        )
        default_disabled_720_energy = _make_reg_entry(
            "sensor.yield_this_year",
            f"{entry_700.entry_id}_bass3_yieldthisyear_value",
            disabled_by=er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        mock_reg = MagicMock()
        with (
            patch.object(er_mod, "async_get", return_value=mock_reg),
            patch.object(
                er_mod,
                "async_entries_for_config_entry",
                return_value=[active_720_energy, default_disabled_720_energy],
            ),
        ):
            changed_to_700 = _async_sync_profile_entities(
                hass, entry_700, VRC700_PROFILE
            )
            self.assertTrue(changed_to_700)
            mock_reg.async_update_entity.assert_called_once_with(
                "sensor.energy_hc_year",
                disabled_by=er_mod.RegistryEntryDisabler.INTEGRATION,
            )

            mock_reg.async_update_entity.reset_mock()
            active_720_energy.disabled_by = er_mod.RegistryEntryDisabler.INTEGRATION
            changed_to_720 = _async_sync_profile_entities(
                hass, entry_700, VRC720_PROFILE
            )
            self.assertFalse(changed_to_720)
            mock_reg.async_update_entity.assert_not_called()

    async def test_vrc700_zero_residual_720_only_subscriptions_across_all_platforms(
        self,
    ) -> None:
        """No VRC 700 entity across all 11 platforms may register a dead 720-only subscription."""
        from custom_components.arotherm_genia_ebusd.controller_profiles import (
            VRC720_ONLY_REGISTERS,
        )

        hass = MagicMock()
        entry = _make_entry(
            entry_id="sub_audit_700",
            family=CONTROLLER_FAMILY_VRC700,
            zones=3,
            mixer=MIXER_MODULE_VR71,
            has_wireless=True,
        )
        coord = SaunierGeniaCoordinator(hass, entry)
        hass.data = {DOMAIN: {entry.entry_id: coord}}

        allowed_aliases = set(VRC700_PROFILE.scoped_message_aliases.values())
        by_uid: dict[str, Any] = {}
        violations: list[tuple[str, str, str]] = []

        for platform_name, mod in _PLATFORM_MODULES.items():
            added: list[Any] = []
            await mod.async_setup_entry(hass, entry, added.extend)
            for entity in added:
                by_uid[entity.unique_id] = entity
                for circ, msg in getattr(entity, "_subscriptions", []):
                    if (
                        circ == CIRCUIT_BASS3
                        and msg in VRC720_ONLY_REGISTERS
                        and msg not in allowed_aliases
                    ):
                        violations.append((platform_name, entity.unique_id, msg))

        self.assertEqual(violations, [])

        # Spot-check that refactored sensors kept exact unique_ids and subscribed to 700 registers
        wireless = by_uid[f"{entry.entry_id}_04_roomtargettemp_temp"]
        self.assertEqual(wireless._subscriptions, [(CIRCUIT_BASS3, "Z1DayTemp")])

        holiday = by_uid[f"{entry.entry_id}_bass3_holidayenddate_day"]
        self.assertIn((CIRCUIT_BASS3, "HolidayStartPeriod"), holiday._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "HolidayEndPeriod"), holiday._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "HolidayEndDate"), holiday._subscriptions)

        cooling = by_uid[f"{entry.entry_id}_bass3_coolingenddate_day"]
        self.assertIn((CIRCUIT_BASS3, "ManualCooling"), cooling._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "CoolingEndDate"), cooling._subscriptions)

        z2_qv = by_uid[f"{entry.entry_id}_bass3_z2quickvetoendtime_value"]
        self.assertIn((CIRCUIT_BASS3, "Z2CoolingTemp"), z2_qv._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Z2QuickVetoEndTime"), z2_qv._subscriptions)

        clim2 = by_uid[f"{entry.entry_id}_climate_zone_2"]
        self.assertNotIn((CIRCUIT_BASS3, "Z2RoomHumidity"), clim2._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "CoolingTimer_Monday"), clim2._subscriptions)

    async def test_b7s00_mipro_r_detection_routing_and_optional_diagnostics(
        self,
    ) -> None:
        """Verify B7S00 (Saunier Duval MiPro R) auto-detection, MQTT routing, HwcEnabled, and optional outdoor polls."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_B7S,
            MANUFACTURER_SAUNIER_DUVAL,
        )
        from custom_components.arotherm_genia_ebusd.ebusd_tcp import (
            parse_ebusd_info_hardware,
        )

        # 1. eBUSd TCP info auto-detects B7S00 as Saunier Duval + VRC700 family
        detected = parse_ebusd_info_hardware(
            [
                "version: ebusd 26.1",
                "signal: acquired",
                'address 15: slave #2, scanned "MF=Vaillant;ID=B7S00;SW=0422;HW=5503", loaded "vaillant/15.b7s.csv"',
            ],
            ("127.0.0.1", 8888),
        )
        self.assertEqual(detected.controller_family, CONTROLLER_FAMILY_VRC700)
        self.assertEqual(detected.manufacturer, MANUFACTURER_SAUNIER_DUVAL)

        # 2. MQTT topics on circuit 'b7s' route cleanly into VRC 700 coordinator and HwcEnabled binary sensor
        hass = MagicMock()
        entry = _make_entry(entry_id="b7s_test", family=CONTROLLER_FAMILY_VRC700)
        coord = SaunierGeniaCoordinator(hass, entry)
        hass.data = {DOMAIN: {entry.entry_id: coord}}

        coord._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/b7s/HwcEnabled",
                payload=json.dumps({"value": "yes"}),
                retain=False,
            )
        )
        self.assertEqual(coord.active_controller_circuit, CIRCUIT_B7S)

        hwc_desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "hwc_enabled")
        hwc_ent = SaunierGeniaBinarySensor(coord, hwc_desc)
        hwc_ent.hass = hass
        hwc_ent.async_on_remove = MagicMock()
        self.assertTrue(hwc_ent.is_on)
        self.assertFalse(hwc_ent.entity_description.entity_registry_enabled_default)
        with patch.object(
            coord, "async_register_optional_poll", return_value=MagicMock()
        ) as reg_slow:
            await hwc_ent.async_added_to_hass()
            reg_slow.assert_called_once_with(CIRCUIT_BASS3, "HwcEnabled")

        # 3. SubcoolingTargetTemp translates dynamically to RunDataSubcoolingTarget on HMU,
        # while RunDataSuperheatTarget stays allowed on HMU and BuildingPumpModulation stays HMUX0-only
        coord._active_outdoor_circuit = CIRCUIT_HMU
        self.assertFalse(
            coord._is_unsupported_optional_outdoor_message(
                CIRCUIT_HMUX0, "RunDataSuperheatTarget"
            )
        )
        self.assertFalse(
            coord._is_unsupported_optional_outdoor_message(
                CIRCUIT_HMUX0, "SubcoolingTargetTemp"
            )
        )
        self.assertTrue(
            coord._is_unsupported_optional_outdoor_message(
                CIRCUIT_HMUX0, "BuildingPumpModulation"
            )
        )
        coord._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/hmu/RunDataSubcoolingTarget",
                payload=json.dumps({"value": 4.5}),
                retain=False,
            )
        )
        sub_desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "subcooling_target")
        sub_ent = SaunierGeniaSensor(coord, sub_desc)
        sub_ent.hass = hass
        sub_ent.async_on_remove = MagicMock()
        self.assertEqual(sub_ent.native_value, 4.5)
        self.assertFalse(sub_ent.entity_description.entity_registry_enabled_default)
        with patch.object(
            coord, "async_register_optional_live_poll", return_value=MagicMock()
        ) as reg_live:
            await sub_ent.async_added_to_hass()
            reg_live.assert_called_once_with(CIRCUIT_HMUX0, "SubcoolingTargetTemp")

        with patch(
            "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
            new_callable=AsyncMock,
        ) as mock_get_pub:
            await coord.async_request_get(CIRCUIT_HMUX0, "SubcoolingTargetTemp")
            mock_get_pub.assert_awaited_once_with(
                hass,
                "ebusd/hmu/RunDataSubcoolingTarget/get",
                "",
                qos=0,
                retain=False,
            )

        # 4. RunDataHwcOperationMode passive alias feeds HwcOperatingMode cleanly
        coord._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/hmu/RunDataHwcOperationMode",
                payload=json.dumps({"value": "balance"}),
                retain=False,
            )
        )
        self.assertEqual(
            coord.get_str(CIRCUIT_HMUX0, "HwcOperatingMode", "value"), "balance"
        )

    async def test_b7s00_cold_start_retained_scan15_model_hydration_and_defaults(
        self,
    ) -> None:
        """Verify B7S00 cold-start retained/scan.15 routing, matches_scan_id, MiPro R label, HMU hydration filter, and 8 default-disabled entities."""
        from homeassistant.const import EntityCategory

        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_700,
            CIRCUIT_B7S,
            ISSUE_CONTROLLER_FAMILY_MISMATCH,
        )

        # 1. matches_scan_id("B7S00") works symmetrically in both controller profiles
        self.assertTrue(VRC700_PROFILE.matches_scan_id("B7S00"))
        self.assertTrue(VRC700_PROFILE.matches_scan_id("b7s00"))
        self.assertFalse(VRC720_PROFILE.matches_scan_id("B7S00"))
        self.assertFalse(VRC720_PROFILE.matches_scan_id("b7s00"))

        # 2. Cold start with retained b7s/* sets active circuit to 'b7s' (while retained ERR does not)
        hass = MagicMock()
        entry_err = _make_entry(
            entry_id="b7s_ret_err",
            family=CONTROLLER_FAMILY_VRC700,
        )
        coord_err = SaunierGeniaCoordinator(hass, entry_err)
        self.assertEqual(coord_err.active_controller_circuit, CIRCUIT_700)
        coord_err._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/b7s/SystemOperatingState",
                payload="ERR: element not found",
                retain=True,
            )
        )
        self.assertEqual(coord_err.active_controller_circuit, CIRCUIT_700)

        entry_cold = _make_entry(
            entry_id="b7s_cold",
            family=CONTROLLER_FAMILY_VRC700,
        )
        coord_cold = SaunierGeniaCoordinator(hass, entry_cold)
        coord_cold._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/b7s/SystemOperatingState",
                payload=json.dumps({"value": "heating"}),
                retain=True,
            )
        )
        self.assertEqual(coord_cold.active_controller_circuit, CIRCUIT_B7S)
        self.assertEqual(coord_cold.resolve_circuit(CIRCUIT_BASS3), CIRCUIT_B7S)
        self.assertEqual(
            VRC700_PROFILE.format_device_model(
                coord_cold.active_controller_circuit, is_vaillant=False
            ),
            "MiPro R (B7S00)",
        )
        with patch(
            "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
            new_callable=AsyncMock,
        ) as mock_pub:
            await coord_cold.async_request_get(CIRCUIT_BASS3, "Z1RoomTemp")
            mock_pub.assert_awaited_once_with(
                hass, "ebusd/b7s/Z1RoomTemp/get", "", qos=0, retain=False
            )

        # 3. scan.15 B7S00 sets active circuit to 'b7s' on VRC 700 (both structured and hint-only)
        #    and raises controller_family_mismatch Repair on VRC 720
        entry_scan700 = _make_entry(
            entry_id="b7s_scan700",
            family=CONTROLLER_FAMILY_VRC700,
        )
        coord_scan700 = SaunierGeniaCoordinator(hass, entry_scan700)
        coord_scan700._async_apply_scan_device_info(
            "15",
            detected_id="",
            detected_sw="0422",
            detected_hw="5503",
            payload_hint="Vaillant;B7S00;0422;5503",
            is_retained=False,
        )
        self.assertEqual(coord_scan700.active_controller_circuit, CIRCUIT_B7S)
        self.assertNotIn(
            ISSUE_CONTROLLER_FAMILY_MISMATCH, coord_scan700._active_repair_issues
        )
        self.assertEqual(
            VRC700_PROFILE.format_device_model(
                coord_scan700.active_controller_circuit, is_vaillant=False
            ),
            "MiPro R (B7S00)",
        )

        entry_scan720 = _make_entry(
            entry_id="b7s_scan720",
            family=CONTROLLER_FAMILY_VRC720,
        )
        coord_scan720 = SaunierGeniaCoordinator(hass, entry_scan720)
        coord_scan720._async_apply_scan_device_info(
            "15",
            detected_id="B7S00",
            detected_sw="0422",
            detected_hw="5503",
            is_retained=False,
        )
        self.assertIn(
            ISSUE_CONTROLLER_FAMILY_MISMATCH, coord_scan720._active_repair_issues
        )

        # 4. Initial hydration respects HMUX0-only filter on HMU (BuildingPumpModulation & RunDataScop*)
        coord_hmu = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="hmu_hyd", family=CONTROLLER_FAMILY_VRC720)
        )
        coord_hmu._active_outdoor_circuit = CIRCUIT_HMU
        coord_hmu._optional_live_poll_counts[
            (CIRCUIT_HMUX0, "BuildingPumpModulation")
        ] = 1
        coord_hmu._optional_live_poll_counts[
            (CIRCUIT_HMUX0, "RunDataSuperheatTarget")
        ] = 1
        coord_hmu._optional_poll_counts[(CIRCUIT_HMUX0, "RunDataScopHcMonth")] = 1
        coord_hmu._optional_poll_counts[
            (CIRCUIT_HMUX0, "RunDataInverterCurrentLimit")
        ] = 1

        queued_hydration: list[tuple[str, str]] = []

        def _capture_bg(coro: Any, name: str = "") -> MagicMock:
            coro.close()
            task = MagicMock()
            task.done.return_value = True
            return task

        hass.async_create_background_task = MagicMock(side_effect=_capture_bg)
        with patch.object(
            coord_hmu,
            "_async_run_hydration_queue",
            new=MagicMock(
                side_effect=lambda items: (
                    queued_hydration.extend(items),
                    MagicMock(close=MagicMock()),
                )[1]
            ),
        ):
            coord_hmu._async_start_initial_hydration(MagicMock())

        queued_msgs = {m for _c, m in queued_hydration}
        self.assertNotIn("BuildingPumpModulation", queued_msgs)
        self.assertNotIn("RunDataScopHcMonth", queued_msgs)
        self.assertIn("RunDataSuperheatTarget", queued_msgs)
        self.assertIn("RunDataInverterCurrentLimit", queued_msgs)

        # Late HMU switch also purges HMUX0-only optional messages from _pending_hydration
        coord_late = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="hmu_late", family=CONTROLLER_FAMILY_VRC720)
        )
        coord_late._pending_hydration = [
            (CIRCUIT_HMUX0, "BuildingPumpModulation"),
            (CIRCUIT_HMUX0, "RunDataScopHcTotal"),
            (CIRCUIT_HMUX0, "RunDataSuperheatTarget"),
        ]
        coord_late._async_on_outdoor_circuit_changed(CIRCUIT_HMU)
        pending_msgs = {m for _c, m in coord_late._pending_hydration}
        self.assertNotIn("BuildingPumpModulation", pending_msgs)
        self.assertNotIn("RunDataScopHcTotal", pending_msgs)
        self.assertIn("RunDataSuperheatTarget", pending_msgs)

        # 5. All 8 new diagnostic entities MUST have entity_registry_enabled_default=False & DIAGNOSTIC
        sensor_by_key = {d.key: d for d in SENSOR_DESCRIPTIONS}
        for key in (
            "superheat_target",
            "subcooling_target",
            "inverter_current_limit",
            "stats_crank_case_heater_hours",
            "stats_crank_case_heater_switches",
            "stats_compressor_safety_relay_hours",
            "stats_compressor_safety_relay_switches",
        ):
            desc = sensor_by_key[key]
            self.assertFalse(
                desc.entity_registry_enabled_default,
                f"Expected {key} to be disabled by default",
            )
            self.assertEqual(
                desc.entity_category,
                EntityCategory.DIAGNOSTIC,
                f"Expected {key} to be DIAGNOSTIC",
            )

        hwc_desc = next(d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "hwc_enabled")
        self.assertFalse(hwc_desc.entity_registry_enabled_default)
        self.assertEqual(hwc_desc.entity_category, EntityCategory.DIAGNOSTIC)


if __name__ == "__main__":
    unittest.main()
