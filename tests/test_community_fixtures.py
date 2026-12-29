"""Unit tests verifying community-contributed installation dump fixtures.

Validates that real-world eBUS telemetry snapshots from diverse heat pump families
(Saunier Duval GeniaAir Max, Vaillant aroTHERM plus, aroTHERM Split, CTLV2, CTLV3)
can rehydrate the coordinator, compute thermodynamics, and drive all entities without errors.
"""

from __future__ import annotations

import glob
import json
import os
import sys
import unittest
from typing import Any
from unittest.mock import MagicMock, patch

# Add tests directory to sys.path if running as standalone module
TESTS_DIR = os.path.dirname(__file__)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import setup_mocks  # noqa: F401
from homeassistant.components.climate import HVACMode

from custom_components.arotherm_genia_ebusd.climate import SaunierGeniaZone1Climate
from custom_components.arotherm_genia_ebusd.const import (
    CALC_CIRCUIT,
    CALC_DELTA_T,
    CALC_THERMAL_POWER,
    CONF_CONTROLLER_FAMILY,
    CONF_HEATING_CIRCUITS,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MIXER_MODULE,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONTROLLER_CIRCUITS,
    DEFAULT_CONTROLLER_FAMILY,
    DOMAIN,
    MESSAGE_ALIASES,
    OUTDOOR_CIRCUITS,
    PRESET_COMFORT,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
    SENSOR_DESCRIPTIONS,
)
from custom_components.arotherm_genia_ebusd.water_heater import SaunierGeniaWaterHeater


class TestCommunityFixtures(unittest.TestCase):
    """Test suite validating community fixtures across diverse hardware setups."""

    def setUp(self) -> None:
        """Set up test environment and find community fixtures."""
        self.hass = MagicMock()
        self.fixtures_dir = os.path.join(
            os.path.dirname(__file__), "fixtures", "community"
        )
        self.fixture_files = sorted(
            glob.glob(os.path.join(self.fixtures_dir, "*.json"))
        )

    def test_fixtures_directory_contains_data(self) -> None:
        """Verify at least one community fixture exists in tests/fixtures/community/."""
        self.assertTrue(
            os.path.isdir(self.fixtures_dir), "Community fixtures directory missing."
        )
        self.assertGreater(
            len(self.fixture_files),
            0,
            "No community fixtures found in tests/fixtures/community/.",
        )

    def test_all_community_fixtures_rehydrate_and_drive_entities(self) -> None:
        """Rehydrate coordinator from each community fixture and verify entity stability."""
        for fixture_path in self.fixture_files:
            fixture_name = os.path.basename(fixture_path)
            with self.subTest(fixture=fixture_name):
                with open(fixture_path, "r", encoding="utf-8") as fp:
                    data: dict[str, Any] = json.load(fp)

                # 1. Verify schema of fixture
                self.assertEqual(data.get("domain"), DOMAIN)
                self.assertIn("entry_id", data)
                self.assertIn("active_outdoor_circuit", data)
                self.assertIn("active_controller_circuit", data)
                self.assertIn("values", data)
                self.assertIsInstance(data["values"], dict)

                # 2. Build mock ConfigEntry
                entry = MagicMock()
                entry.entry_id = data["entry_id"]
                entry.data = {
                    CONF_MQTT_PREFIX: data.get("mqtt_prefix", "ebusd"),
                    CONF_MANUFACTURER: data.get("manufacturer", "Saunier Duval"),
                    CONF_OUTDOOR_MODEL: data.get("outdoor_model", "GeniaAir Max 15"),
                    CONF_INDOOR_MODEL: data.get("indoor_model", "MiPro Sense"),
                    CONF_CONTROLLER_FAMILY: data.get(
                        "controller_family", DEFAULT_CONTROLLER_FAMILY
                    ),
                }
                if "heating_circuits" in data:
                    entry.data[CONF_HEATING_CIRCUITS] = data["heating_circuits"]
                if "mixer_module" in data:
                    entry.data[CONF_MIXER_MODULE] = data["mixer_module"]
                entry.options = {}

                # 3. Create coordinator and hydrate _state
                coord = SaunierGeniaCoordinator(self.hass, entry)
                coord._active_outdoor_circuit = data["active_outdoor_circuit"]
                coord._active_controller_circuit = data["active_controller_circuit"]

                for circuit, messages in data["values"].items():
                    c_key = circuit.lower()
                    target_circuits = [c_key]
                    if c_key in coord.controller_circuits:
                        target_circuits = list(coord._controller_state_targets)
                    elif c_key in OUTDOOR_CIRCUITS:
                        target_circuits = list(OUTDOOR_CIRCUITS)

                    for msg_name, payload in messages.items():
                        alias = coord.controller_profile.resolve_scoped_alias(
                            c_key, msg_name.lower()
                        ) or MESSAGE_ALIASES.get(msg_name.lower())
                        for circ in target_circuits:
                            coord._canonical_names[(circ, msg_name.lower())] = msg_name
                            coord._state[(circ, msg_name)] = payload
                            if alias and alias != msg_name:
                                coord._canonical_names[(circ, alias.lower())] = alias
                                coord._state[(circ, alias)] = payload

                coord._last_telemetry_time = 1000000000.0

                with patch("time.monotonic", return_value=1000000000.0):
                    # 4. Trigger thermodynamic recalculation
                    coord._async_recalculate_thermodynamics()

                    # 5. Assert eBUS operational status
                    self.assertTrue(
                        coord.is_ebus_operational,
                        f"Fixture '{fixture_name}' failed is_ebus_operational check.",
                    )

                    # 6. Verify circuit resolution matches or normalizes correctly
                    self.assertEqual(
                        coord.resolve_circuit(data["active_outdoor_circuit"]),
                        data["active_outdoor_circuit"],
                    )
                    self.assertEqual(
                        coord.resolve_circuit(data["active_controller_circuit"]),
                        data["active_controller_circuit"],
                    )

                    # 7. Check thermodynamic calculations if primary temps exist
                    delta_t = coord.get_float(CALC_CIRCUIT, CALC_DELTA_T)
                    if delta_t is not None:
                        self.assertIsInstance(delta_t, float)
                        thermal_power = coord.get_float(
                            CALC_CIRCUIT, CALC_THERMAL_POWER
                        )
                        self.assertIsNotNone(thermal_power)

                    # 8. Instantiate Climate and Water Heater entities and verify properties
                    climate = SaunierGeniaZone1Climate(coord)
                    self.assertTrue(climate.available)
                    if climate.target_temperature is not None:
                        self.assertIsInstance(climate.target_temperature, float)
                    self.assertIsNotNone(climate.hvac_mode)
                    if fixture_name == "saunier_geniaair_max_heating.json":
                        self.assertEqual(climate.current_humidity, 67)
                    elif fixture_name == "saunier_geniaair_max_acs.json":
                        self.assertEqual(climate.current_humidity, 64)
                    elif fixture_name == "saunier_geniaair_max_standby.json":
                        self.assertEqual(climate.current_humidity, 66)
                    elif fixture_name == "vaillant_arotherm_plus_basv3.json":
                        self.assertEqual(climate.current_humidity, 63)
                    elif fixture_name == "vaillant_arotherm_plus_ctlv3_lassal.json":
                        self.assertEqual(coord.active_controller_circuit, "ctlv3")
                        self.assertEqual(coord.active_outdoor_circuit, "hmux0")
                    elif (
                        fixture_name
                        == "vaillant_arotherm_plus_55_6_meh97_6_vr70_rmalbrecht.json"
                    ):
                        self.assertEqual(coord.active_controller_circuit, "ctlv2")
                        self.assertEqual(coord.active_outdoor_circuit, "hmu")
                        self.assertEqual(climate.current_humidity, 34)
                    elif (
                        fixture_name
                        == "vaillant_arotherm_plus_75_6_meh97_6_ctlv3_drag0n141.json"
                    ):
                        self.assertEqual(coord.active_controller_circuit, "ctlv3")
                        self.assertEqual(coord.active_outdoor_circuit, "hmu")
                        self.assertEqual(climate.current_humidity, 24)
                    elif (
                        fixture_name
                        == "vaillant_arotherm_plus_75_6_meh97_6_ctlv3_drag0n141_issue37.json"
                    ):
                        self.assertEqual(coord.active_controller_circuit, "ctlv3")
                        self.assertEqual(coord.active_outdoor_circuit, "hmu")
                        self.assertEqual(climate.current_humidity, 28)

                    water_heater = SaunierGeniaWaterHeater(coord)
                    self.assertTrue(water_heater.available)
                    if water_heater.target_temperature is not None:
                        self.assertIsInstance(water_heater.target_temperature, float)
                    self.assertIsNotNone(water_heater.current_operation)

    def test_lassal_ctlv3_hmux0_fixture_telemetry(self) -> None:
        """Verify specialized sensors, dual-fan telemetry and COP from Dominique (Lassal) dump."""
        fixture_path = os.path.join(
            self.fixtures_dir, "vaillant_arotherm_plus_ctlv3_lassal.json"
        )
        self.assertTrue(os.path.isfile(fixture_path))
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: data.get("mqtt_prefix", "ebusd"),
            CONF_MANUFACTURER: "Vaillant",
            CONF_OUTDOOR_MODEL: data.get("outdoor_model"),
            CONF_INDOOR_MODEL: data.get("indoor_model"),
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = data["active_outdoor_circuit"]
        coord._active_controller_circuit = data["active_controller_circuit"]

        for circuit, messages in data["values"].items():
            c_key = circuit.lower()
            for msg_name, payload in messages.items():
                coord._canonical_names[(c_key, msg_name.lower())] = msg_name
                coord._state[(c_key, msg_name)] = payload

        coord._last_telemetry_time = 1000000000.0

        # Assert hardware identification
        self.assertEqual(coord.active_controller_circuit, "ctlv3")
        self.assertEqual(coord.active_outdoor_circuit, "hmux0")
        self.assertEqual(coord.outdoor_model, "aroTHERM plus VWL 105/8.1 A 400V")
        self.assertEqual(coord.indoor_model, "VWZ MEH 97/7")

        # Verify dual fan metrics in hmux0
        fan1_hours = coord.get_float("hmux0", "RunStatsFan1Hours")
        fan2_hours = coord.get_float("hmux0", "RunStatsFan2Hours")
        self.assertEqual(fan1_hours, 1342.0)
        self.assertEqual(fan2_hours, 1342.0)

        # Verify dual fan start counts, cooling hours, maintenance date, and SystemFlowTemp
        from datetime import date

        fan1_starts_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "stats_fan1_starts"
        )
        fan2_starts_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "stats_fan2_starts"
        )
        tray_heater_switches_desc = next(
            d
            for d in SENSOR_DESCRIPTIONS
            if d.key == "stats_condensate_tray_heater_switches"
        )
        cooling_hours_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "stats_cooling_hours"
        )
        maint_date_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "maintenance_date"
        )
        sys_flow_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "system_flow_temp"
        )

        s_fan1_starts = SaunierGeniaSensor(coord, fan1_starts_desc)
        s_fan2_starts = SaunierGeniaSensor(coord, fan2_starts_desc)
        s_tray_switches = SaunierGeniaSensor(coord, tray_heater_switches_desc)

        self.assertEqual(s_fan1_starts.native_value, 1092)
        self.assertEqual(s_fan2_starts.native_value, 1092)
        # Legacy RunStatsDeiceStarts (0x0be4) in older fixture falls back seamlessly
        self.assertEqual(s_tray_switches.native_value, 29)
        self.assertEqual(SaunierGeniaSensor(coord, cooling_hours_desc).native_value, 2)
        self.assertEqual(
            SaunierGeniaSensor(coord, maint_date_desc).native_value, date(2027, 1, 29)
        )
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, sys_flow_desc).native_value, 31.5
        )

        # Verify energy registers and heating seasonal COP
        elec_hc = coord.get_float("hmux0", "PrEnergyElectricHc")
        thermal_hc = coord.get_float("hmux0", "PrEnergyThermalHc")
        self.assertEqual(elec_hc, 1539400.0)
        self.assertEqual(thermal_hc, 5447760.0)
        self.assertGreater(thermal_hc / elec_hc, 3.5)

        # Verify weekly timer slots exist in CTLV3
        z1_slots = coord.get_message("ctlv3", "Z1Timer_Slots")
        self.assertIsNotNone(z1_slots)
        hwc_slots = coord.get_message("ctlv3", "HwcTimer_Slots")
        self.assertIsNotNone(hwc_slots)

        # Verify climate entity properties on Lassal's controller (Issue #7)
        climate = SaunierGeniaZone1Climate(coord)
        self.assertEqual(climate.hvac_mode, HVACMode.HEAT)
        self.assertEqual(climate.preset_mode, PRESET_COMFORT)
        self.assertIsNone(
            climate.target_temperature
        )  # Idle at night (0 °C reported by eBUS)

        # When active daytime slot is simulated (e.g. 21.0 °C), target_temperature reports 21.0
        coord._state[("ctlv3", "Z1ActualRoomTempDesired")] = {"value": 21.0}
        self.assertEqual(climate.target_temperature, 21.0)

    def test_rmalbrecht_hw5103_meh97_6_vr70_fixture_telemetry(self) -> None:
        """Verify HMU00 HW=5103 b516 Wh, VWZ MEH 97/6, VR 70 solar, CTLV2, and NETX2 from Issue #15."""
        from custom_components.arotherm_genia_ebusd.const import (
            CALC_HC_COP,
            CALC_HEATING_TOTAL_ENERGY,
            CONF_HAS_MIGO_LINK,
            CONF_HAS_VR70,
            CONF_HAS_WIRELESS_ROOM_UNIT,
            MANUFACTURER_VAILLANT,
        )
        from custom_components.arotherm_genia_ebusd.ebusd_tcp import (
            parse_ebusd_info_hardware,
        )
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_subcooling,
        )

        fixture_path = os.path.join(
            self.fixtures_dir,
            "vaillant_arotherm_plus_55_6_meh97_6_vr70_rmalbrecht.json",
        )
        self.assertTrue(os.path.isfile(fixture_path))
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        # 1. Verify ebusctl info hardware auto-detection (HMU00 + CTLV2 + VR_70 + VWZIO + NETX2)
        hw = parse_ebusd_info_hardware(
            ["signal: acquired", *data["ebusd_info"]], ("127.0.0.1", 8888)
        )
        self.assertEqual(hw.manufacturer, MANUFACTURER_VAILLANT)
        self.assertTrue(hw.has_vr70)
        self.assertTrue(hw.has_migo_link)
        self.assertFalse(hw.has_wireless_room_unit)

        # 2. Hydrate coordinator with VWZ MEH 97/6 + aroTHERM plus VWL 55/6 A 230V
        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: data.get("mqtt_prefix", "ebusd"),
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_HAS_VR70: True,
            CONF_HAS_MIGO_LINK: True,
            CONF_HAS_WIRELESS_ROOM_UNIT: False,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = data["active_outdoor_circuit"]
        coord._active_controller_circuit = data["active_controller_circuit"]

        for circuit, messages in data["values"].items():
            c_key = circuit.lower()
            target_circuits = [c_key]
            if c_key in CONTROLLER_CIRCUITS:
                target_circuits = list(CONTROLLER_CIRCUITS)
            elif c_key in OUTDOOR_CIRCUITS:
                target_circuits = list(OUTDOOR_CIRCUITS)
            for msg_name, payload in messages.items():
                for circ in target_circuits:
                    coord._canonical_names[(circ, msg_name.lower())] = msg_name
                    coord._state[(circ, msg_name)] = payload

        coord._last_telemetry_time = 1000000000.0
        coord._async_recalculate_thermodynamics()

        # 3. Verify hardware models and HMU00 HW=5103 b516 Wh precision energy + COP
        self.assertEqual(coord.outdoor_model, "aroTHERM plus VWL 55/6 A 230V")
        self.assertEqual(coord.indoor_model, "VWZ MEH 97/6")
        self.assertAlmostEqual(
            coord.get_float(CALC_CIRCUIT, CALC_HEATING_TOTAL_ENERGY) or 0.0,
            3668790.0 + 92606.6,
            places=1,
        )
        # (19,514,300.0 + 92,606.6) / (3,668,790.0 + 92,606.6) = 5.21
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_HC_COP), 5.21)

        # 4. Verify HW=5103 refrigerant circuit & VWZ MEH 97/6 backup heater diagnostics
        self.assertEqual(_get_subcooling(coord), -15.55)
        self.assertEqual(coord.get_float("vwzio", "RunStatsAuxHeaterSwitches"), 1188.0)
        self.assertEqual(coord.get_float("vwzio", "RunStatsBackupHeaterHours"), 484.0)
        self.assertEqual(coord.get_float("vwzio", "RunStatsHeaterEnergy"), 1241.0)
        self.assertEqual(coord.get_float("vwzio", "RunStatsHwcValveSwitches"), 3265.0)
        self.assertEqual(coord.get_float("vwzio", "RunDataBackupHeaterMaxPower"), 3.0)

        # 5. Verify VR 70 solar thermal & DHW probes (S1, S2, S5, S6 connected; S3, S4 absent)
        vr70_s1 = next(d for d in SENSOR_DESCRIPTIONS if d.key == "vr70_sensor_s1")
        vr70_s3 = next(d for d in SENSOR_DESCRIPTIONS if d.key == "vr70_sensor_s3")
        vr70_s6 = next(d for d in SENSOR_DESCRIPTIONS if d.key == "vr70_sensor_s6")
        self.assertEqual(SaunierGeniaSensor(coord, vr70_s1).native_value, 14.69)
        self.assertIsNone(SaunierGeniaSensor(coord, vr70_s3).native_value)
        self.assertEqual(SaunierGeniaSensor(coord, vr70_s6).native_value, 18.62)

    def test_drag0n141_arotherm_plus_75_6_ctlv3_fixture_telemetry(self) -> None:
        """Verify HMU00 SW=0905, CTLV3 SW=0808, VWZ MEH 97/6, and active heating telemetry from Issue #32."""
        from custom_components.arotherm_genia_ebusd.const import (
            CALC_GLOBAL_EFFICIENCY,
            CALC_HC_COP,
            CALC_HWC_COP,
            CALC_LIVE_COP,
            CONF_HAS_MIGO_LINK,
            MANUFACTURER_VAILLANT,
        )

        fixture_path = os.path.join(
            self.fixtures_dir,
            "vaillant_arotherm_plus_75_6_meh97_6_ctlv3_drag0n141.json",
        )
        self.assertTrue(os.path.isfile(fixture_path))
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: data.get("mqtt_prefix", "ebusd"),
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_HAS_MIGO_LINK: True,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = data["active_outdoor_circuit"]
        coord._active_controller_circuit = data["active_controller_circuit"]

        for circuit, messages in data["values"].items():
            c_key = circuit.lower()
            target_circuits = [c_key]
            if c_key in CONTROLLER_CIRCUITS:
                target_circuits = list(CONTROLLER_CIRCUITS)
            elif c_key in OUTDOOR_CIRCUITS:
                target_circuits = list(OUTDOOR_CIRCUITS)
            for msg_name, payload in messages.items():
                for circ in target_circuits:
                    coord._canonical_names[(circ, msg_name.lower())] = msg_name
                    coord._state[(circ, msg_name)] = payload

        coord._last_telemetry_time = 1000000000.0
        coord._async_recalculate_thermodynamics()

        self.assertEqual(coord.outdoor_model, "aroTHERM plus VWL 75/6 A 230V")
        self.assertEqual(coord.indoor_model, "VWZ MEH 97/6")
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_DELTA_T), 3.26)
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_THERMAL_POWER), 3988.5)
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_LIVE_COP), 5.5)
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_HC_COP), 4.07)
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_HWC_COP), 3.47)
        self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_GLOBAL_EFFICIENCY), 4.02)

        starts_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "stats_compressor_starts"
        )
        hours_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "stats_compressor_hours"
        )
        scop_hc_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "hw_scop_hc_month"
        )
        scop_hwc_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "hw_scop_hwc_month"
        )
        self.assertEqual(SaunierGeniaSensor(coord, starts_desc).native_value, 1213)
        self.assertEqual(SaunierGeniaSensor(coord, hours_desc).native_value, 5387)
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, scop_hc_desc).native_value, 4.8
        )
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, scop_hwc_desc).native_value, 3.1
        )

    def test_rama1981_vrc700_sw0110_vr70_2zone_fixture(self) -> None:
        """Verify Issue #29 real VRC 700/2 (SW=0110) 2-zone + VR 70 + HMU00 SW=0902 fixture."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            CONF_HAS_MIGO_LINK,
            CONTROLLER_FAMILY_VRC700,
            MANUFACTURER_VAILLANT,
            MIXER_MODULE_VR70,
        )
        from custom_components.arotherm_genia_ebusd.ebusd_tcp import (
            parse_ebusd_info_hardware,
        )

        fixture_path = os.path.join(
            self.fixtures_dir, "vaillant_vrc700_sw0110_vr70_2zone.json"
        )
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        self.assertTrue(data.get("composite"))
        self.assertIn("provenance", data)
        self.assertIn("sqlite_bus_log", data["provenance"])

        hw = parse_ebusd_info_hardware(
            ["signal: acquired", *data["ebusd_info"]], ("127.0.0.1", 8888)
        )
        self.assertEqual(hw.controller_family, CONTROLLER_FAMILY_VRC700)
        self.assertEqual(hw.manufacturer, MANUFACTURER_VAILLANT)
        self.assertTrue(hw.has_vr70)
        self.assertTrue(hw.has_migo_link)
        self.assertEqual(hw.mixer_module, MIXER_MODULE_VR70)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
            CONF_HEATING_CIRCUITS: 2,
            CONF_MIXER_MODULE: MIXER_MODULE_VR70,
            CONF_HAS_MIGO_LINK: True,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        self.assertTrue(coord.controller_profile.is_vrc700)
        self.assertEqual(coord.active_controller_circuit, "700")
        self.assertEqual(coord.resolve_circuit(CIRCUIT_BASS3), "700")

        for msg_name, payload in data["values"]["700"].items():
            mqtt_msg = MagicMock()
            mqtt_msg.topic = f"ebusd/700/{msg_name}"
            mqtt_msg.payload = json.dumps(payload)
            mqtt_msg.retain = False
            coord._async_on_mqtt_message(mqtt_msg)

        # Scoped alias 700/RoomHumidity -> Z1RoomHumidity works cleanly
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1RoomHumidity"), 46.0)
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.0)
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z2DayTemp"), 22.0)
        self.assertEqual(
            coord.get_str(CIRCUIT_BASS3, "SystemOperatingState"), "heating"
        )
        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z1Status"), "auto")
        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z2Status"), "auto")

        # Verify WaterPressure=null falls back cleanly to outdoor FlowPressure when present
        wp_desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "water_pressure")
        wp_sensor = SaunierGeniaSensor(coord, wp_desc)
        self.assertIsNone(coord.get_float(CIRCUIT_BASS3, "WaterPressure", "press"))
        self.assertIsNone(wp_sensor.native_value)
        coord._state[("hmux0", "FlowPressure")] = {"value": 1.24}
        self.assertAlmostEqual(wp_sensor.native_value, 1.24)

    def test_tobiaszj_vrc700_sw0615_upstream_csv_fixture(self) -> None:
        """Verify Issue #10 real VRC 700/6 (SW=0615) 1-zone upstream 15.700.csv fixture."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            CONTROLLER_FAMILY_VRC700,
            MANUFACTURER_VAILLANT,
        )
        from custom_components.arotherm_genia_ebusd.ebusd_tcp import (
            parse_ebusd_info_hardware,
        )

        fixture_path = os.path.join(
            self.fixtures_dir, "vaillant_vrc700_sw0615_hmu00_1zone_upstream_csv.json"
        )
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        hw = parse_ebusd_info_hardware(
            ["signal: acquired", *data["ebusd_info"]], ("127.0.0.1", 8888)
        )
        self.assertEqual(hw.controller_family, CONTROLLER_FAMILY_VRC700)
        self.assertEqual(hw.manufacturer, MANUFACTURER_VAILLANT)
        self.assertTrue(hw.has_migo_link)
        self.assertFalse(hw.has_vr70)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
            CONF_HEATING_CIRCUITS: 1,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        for msg_name, payload in data["values"]["700"].items():
            mqtt_msg = MagicMock()
            mqtt_msg.topic = f"ebusd/700/{msg_name}"
            mqtt_msg.payload = json.dumps(payload)
            mqtt_msg.retain = False
            coord._async_on_mqtt_message(mqtt_msg)

        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.0)
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "WaterPressure", "press"), 1.2)
        self.assertEqual(
            coord.get_message(CIRCUIT_BASS3, "Z1CoolingTimer_Monday"),
            {
                "0": "00:00",
                "1": "07:00",
                "2": "21:00",
                "3": "-:-",
                "4": "-:-",
                "5": "-:-",
            },
        )

    def test_drag0n141_issue37_fixture_stale_shadowing_and_telemetry(self) -> None:
        """Verify Issue #37 real dump resolves live EnergyIntegral and mode Compressor* over stale RunData/RunStats*."""
        from custom_components.arotherm_genia_ebusd.const import (
            CONF_HAS_MIGO_LINK,
            MANUFACTURER_VAILLANT,
        )

        fixture_path = os.path.join(
            self.fixtures_dir,
            "vaillant_arotherm_plus_75_6_meh97_6_ctlv3_drag0n141_issue37.json",
        )
        self.assertTrue(os.path.isfile(fixture_path))
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: data.get("mqtt_prefix", "ebusd"),
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_HAS_MIGO_LINK: True,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = data["active_outdoor_circuit"]
        coord._active_controller_circuit = data["active_controller_circuit"]

        for circuit, messages in data["values"].items():
            c_key = circuit.lower()
            target_circuits = [c_key]
            if c_key in CONTROLLER_CIRCUITS:
                target_circuits = list(CONTROLLER_CIRCUITS)
            elif c_key in OUTDOOR_CIRCUITS:
                target_circuits = list(OUTDOOR_CIRCUITS)
            for msg_name, payload in messages.items():
                for circ in target_circuits:
                    coord._canonical_names[(circ, msg_name.lower())] = msg_name
                    coord._state[(circ, msg_name)] = payload

        coord._last_telemetry_time = 1000000000.0
        coord._async_recalculate_thermodynamics()

        def _val(key: str) -> Any:
            desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == key)
            return SaunierGeniaSensor(coord, desc).native_value

        # EnergyIntegral (-83, r9;u) wins over stale RunDataEnergyIntegral (-84) on HMU00
        self.assertEqual(_val("energy_integral"), -83)
        # Target flow & EEV position read cleanly from the dump
        self.assertEqual(_val("compressor_flow_temp_desired"), 29.5)
        self.assertEqual(_val("eev_position_abs"), 101)
        # Monotonic total & per-mode compressor counters ignore stale retained RunStats*
        self.assertEqual(_val("stats_compressor_hours"), 5572)
        self.assertEqual(_val("stats_compressor_starts"), 1232)
        self.assertEqual(_val("stats_compressor_hc_hours"), 5211.9)
        self.assertEqual(_val("stats_compressor_hc_starts"), 1049)
        self.assertEqual(_val("stats_compressor_hwc_hours"), 366.7)
        self.assertEqual(_val("stats_compressor_hwc_starts"), 159)

    def test_mxh1098_issue38_vwz_ai_vr71_hmu_sw0607_fixture(self) -> None:
        """Verify Issue #38 real VWZ AI (HW=0103) + VR 71 + HMU00 SW=0607 + CTLV2 fixture."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_VR71,
            MANUFACTURER_VAILLANT,
            MIXER_MODULE_VR71,
        )

        fixture_path = os.path.join(
            self.fixtures_dir,
            "vaillant_arotherm_plus_75_6_vwz_ai_vr71_ctlv2_mxh1098.json",
        )
        self.assertTrue(os.path.isfile(fixture_path))
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_MIXER_MODULE: MIXER_MODULE_VR71,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        coord._active_outdoor_circuit = data["active_outdoor_circuit"]
        coord._active_controller_circuit = data["active_controller_circuit"]
        coord._record_detected_outdoor_sw("0607")
        self.assertFalse(coord._is_hmu_flow_pressure_supported())

        for circuit, messages in data["values"].items():
            c_key = circuit.lower()
            target_circuits = [c_key]
            if c_key in CONTROLLER_CIRCUITS:
                target_circuits = list(CONTROLLER_CIRCUITS)
            elif c_key in OUTDOOR_CIRCUITS:
                target_circuits = list(OUTDOOR_CIRCUITS)
            for msg_name, payload in messages.items():
                for circ in target_circuits:
                    coord._canonical_names[(circ, msg_name.lower())] = msg_name
                    coord._state[(circ, msg_name)] = payload

        coord._last_telemetry_time = 1000000000.0
        coord._async_recalculate_thermodynamics()

        def _val(key: str) -> Any:
            desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == key)
            return SaunierGeniaSensor(coord, desc).native_value

        self.assertEqual(coord.get_float(CIRCUIT_VR71, "SensorData1", "s1"), 37.5)
        self.assertIsNone(coord.get_float(CIRCUIT_VR71, "SensorData1", "s4"))
        self.assertEqual(coord.get_float(CIRCUIT_VR71, "Mc3Operation", "mixer"), -100.0)
        self.assertAlmostEqual(_val("calculated_hc_cop"), 4.21, places=2)
        self.assertAlmostEqual(_val("calculated_live_cop"), 5.02, places=2)

        # Issue #38: All 4 hardware SCOP sensors populate on HMU00 (monthly via Cop*Month, total via CopHc/CopHwc)
        self.assertEqual(_val("hw_scop_hc_month"), 2.9)
        self.assertEqual(_val("hw_scop_hwc_month"), 2.7)
        self.assertEqual(_val("hw_scop_hc_total"), 4.0)
        self.assertEqual(_val("hw_scop_hwc_total"), 3.2)

        # Late HMU switch queues enabled optional HMU registers (CopHcMonth/CopHwcMonth) immediately
        from unittest.mock import patch as _patch

        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_HMU,
            CIRCUIT_HMUX0,
        )

        coord_late = SaunierGeniaCoordinator(self.hass, entry)
        coord_late._initial_hydration_started = True
        coord_late._optional_poll_counts[(CIRCUIT_HMUX0, "RunDataScopHcMonth")] = 1
        coord_late._optional_poll_counts[(CIRCUIT_HMUX0, "CopHcMonth")] = 1
        coord_late._optional_poll_counts[(CIRCUIT_HMUX0, "CopHwcMonth")] = 1
        queued_late: list[tuple[str, str]] = []

        def _capture_bg(coro: Any, name: str = "") -> MagicMock:
            coro.close()
            t = MagicMock()
            t.done.return_value = True
            return t

        self.hass.async_create_background_task = MagicMock(side_effect=_capture_bg)
        with _patch.object(
            coord_late,
            "_async_run_hydration_queue",
            new=MagicMock(
                side_effect=lambda items: (
                    queued_late.extend(items),
                    MagicMock(close=MagicMock()),
                )[1]
            ),
        ):
            coord_late._active_outdoor_circuit = CIRCUIT_HMU
            coord_late._async_on_outdoor_circuit_changed(CIRCUIT_HMU)
        queued_names = {m for _c, m in queued_late}
        self.assertIn("CopHcMonth", queued_names)
        self.assertIn("CopHwcMonth", queued_names)
        self.assertNotIn("RunDataScopHcMonth", queued_names)

        # Issue #38: German translation for primary_circulation_pump (StatusCirPump / b5 12 00)
        de_path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "custom_components",
            "arotherm_genia_ebusd",
            "translations",
            "de.json",
        )
        with open(de_path, "r", encoding="utf-8") as fp_de:
            de_trans = json.load(fp_de)
        self.assertEqual(
            de_trans["entity"]["binary_sensor"]["primary_circulation_pump"]["name"],
            "Zirkulationspumpe",
        )

    def test_gigatexel_issue34_vr71_vr92_2zone_fixture(self) -> None:
        """Verify Issue #34 real 2-zone CTLV2 + VR 71 + VR 92 (Zone 2) + HMU00 SW=0905 fixture."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            MANUFACTURER_VAILLANT,
            MIXER_MODULE_VR71,
        )

        fixture_path = os.path.join(
            self.fixtures_dir,
            "vaillant_arotherm_plus_75_6_vr71_vr92_2zone_ctlv2_gigatexel.json",
        )
        self.assertTrue(os.path.isfile(fixture_path))
        with open(fixture_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_HEATING_CIRCUITS: 2,
            CONF_MIXER_MODULE: MIXER_MODULE_VR71,
        }
        entry.options = {}

        coord = SaunierGeniaCoordinator(self.hass, entry)
        for msg_name, payload in data["values"]["ctlv2"].items():
            for circ in CONTROLLER_CIRCUITS:
                coord._canonical_names[(circ, msg_name.lower())] = msg_name
                coord._state[(circ, msg_name)] = payload

        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z2RoomZoneMapping"), "VR91_2")
        self.assertAlmostEqual(
            coord.get_float(CIRCUIT_BASS3, "Z2RoomTemp") or 0.0, 19.2875, places=4
        )
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z2RoomHumidity"), 53.0)

    def test_xuniverse_and_rama1981_beta1_vrc700_fixtures(self) -> None:
        """Verify Issue #29 real beta.1 VRC 700/6 (SW=0614, HMU00 SW=0904) and VRC 700/2 (SW=0110) dumps."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            CIRCUIT_HMU,
            CONTROLLER_FAMILY_VRC700,
            MANUFACTURER_VAILLANT,
        )

        # 1. @xUniverse: VRC 700/6 SW=0614 + HMU00 SW=0904 (FlowPressure supported)
        xu_path = os.path.join(
            self.fixtures_dir, "vaillant_vrc700_sw0614_hmu00_sw0904_xuniverse.json"
        )
        with open(xu_path, "r", encoding="utf-8") as fp:
            xu_data = json.load(fp)
        entry_xu = MagicMock()
        entry_xu.entry_id = xu_data["entry_id"]
        entry_xu.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: xu_data["outdoor_model"],
            CONF_INDOOR_MODEL: xu_data["indoor_model"],
            CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
        }
        entry_xu.options = {}
        coord_xu = SaunierGeniaCoordinator(self.hass, entry_xu)
        coord_xu._record_detected_outdoor_sw("0904")
        self.assertTrue(coord_xu._is_hmu_flow_pressure_supported())
        for msg_name, payload in xu_data["values"]["700"].items():
            for circ in coord_xu._controller_state_targets:
                coord_xu._canonical_names[(circ, msg_name.lower())] = msg_name
                coord_xu._state[(circ, msg_name)] = payload
        for msg_name, payload in xu_data["values"]["hmu"].items():
            for circ in OUTDOOR_CIRCUITS:
                coord_xu._canonical_names[(circ, msg_name.lower())] = msg_name
                coord_xu._state[(circ, msg_name)] = payload
        self.assertEqual(coord_xu.get_float(CIRCUIT_BASS3, "Z1RoomHumidity"), 32.0)
        self.assertEqual(coord_xu.get_float(CIRCUIT_HMU, "FlowPressure"), 1.61)

        # 2. @rama1981 beta.1 live dump with our 15.700.csv
        r_path = os.path.join(
            self.fixtures_dir,
            "vaillant_vrc700_sw0110_vr70_2zone_rama1981_beta1.json",
        )
        with open(r_path, "r", encoding="utf-8") as fp:
            r_data = json.load(fp)
        entry_r = MagicMock()
        entry_r.entry_id = r_data["entry_id"]
        entry_r.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: r_data["outdoor_model"],
            CONF_INDOOR_MODEL: r_data["indoor_model"],
            CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
            CONF_HEATING_CIRCUITS: 2,
        }
        entry_r.options = {}
        coord_r = SaunierGeniaCoordinator(self.hass, entry_r)
        for msg_name, payload in r_data["values"]["700"].items():
            for circ in coord_r._controller_state_targets:
                coord_r._canonical_names[(circ, msg_name.lower())] = msg_name
                coord_r._state[(circ, msg_name)] = payload
        self.assertEqual(
            coord_r.get_str(CIRCUIT_BASS3, "SystemOperatingState"), "heating"
        )
        self.assertEqual(coord_r.get_str(CIRCUIT_BASS3, "Z1Status"), "auto")
        self.assertEqual(coord_r.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.5)

    def test_netx2_gateway_device_name_and_registry_update(self) -> None:
        """Detected NETX2 (VR 921) displays as Communication Gateway instead of Wireless Thermostat RF."""
        from unittest.mock import patch

        from homeassistant.helpers import device_registry as dr_mod

        from custom_components.arotherm_genia_ebusd.const import (
            CONF_HAS_WIRELESS_ROOM_UNIT,
            DEVICE_WIRELESS_THERMOSTAT,
            MANUFACTURER_SAUNIER_DUVAL,
            MANUFACTURER_VAILLANT,
        )
        from custom_components.arotherm_genia_ebusd.entity import build_device_info

        for mfr, expected_name in (
            (MANUFACTURER_VAILLANT, "Communication Gateway (VR 921)"),
            (MANUFACTURER_SAUNIER_DUVAL, "Communication Gateway (NETX2)"),
        ):
            entry = MagicMock()
            entry.entry_id = f"netx2_{mfr.lower().replace(' ', '_')}"
            entry.data = {
                CONF_MQTT_PREFIX: "ebusd",
                CONF_MANUFACTURER: mfr,
                CONF_HAS_WIRELESS_ROOM_UNIT: True,
            }
            entry.options = {}
            coord = SaunierGeniaCoordinator(self.hass, entry)

            # Before NETX2 detection -> Wireless Thermostat RF name
            info_default = build_device_info(coord, DEVICE_WIRELESS_THERMOSTAT)
            self.assertIn("Wireless Thermostat", getattr(info_default, "name", ""))

            # Once NETX2 is detected -> Communication Gateway name & model
            coord._device_versions[DEVICE_WIRELESS_THERMOSTAT] = {
                "id": "NETX2",
                "sw": "4040",
                "hw": "5703",
            }
            info_netx2 = build_device_info(coord, DEVICE_WIRELESS_THERMOSTAT)
            self.assertEqual(getattr(info_netx2, "name", None), expected_name)
            self.assertEqual(
                getattr(info_netx2, "model", None),
                "Communication Gateway NETX2 (VR 921)",
            )

            # Runtime Device Registry update updates both model and name
            fake_dev = MagicMock(
                id="dev_netx2", name="sensoCOMFORT Wireless Thermostat RF"
            )
            dev_reg = MagicMock()
            dev_reg.async_get_device_by_identifier.return_value = fake_dev
            with patch.object(dr_mod, "async_get", return_value=dev_reg):
                coord._async_update_device_registry(DEVICE_WIRELESS_THERMOSTAT)
            dev_reg.async_update_device.assert_called_once_with(
                "dev_netx2",
                sw_version="4040",
                hw_version="5703",
                model="Communication Gateway NETX2 (VR 921)",
                name=expected_name,
            )

    def test_christianforstner_hmux0_vr71_big00_fixture(self) -> None:
        """Verify Vaillant aroTHERM plus 75/8.1 (HMUX0) + VWZ MEH 97/7 + VR 71 + BIG00 (#41)."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BIG00,
            CIRCUIT_HMUX0,
            CIRCUIT_VR71,
            CONF_HAS_EBUS_DHW_TANK,
            CONF_HAS_WIRELESS_ROOM_UNIT,
            CONF_MIXER_MODULE,
            MANUFACTURER_VAILLANT,
            MIXER_MODULE_VR71,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        fixture_path = os.path.join(
            os.path.dirname(__file__),
            "fixtures",
            "community",
            "vaillant_arotherm_plus_75_8_1_meh97_7_vr71_big00_ctlv3_christianforstner.json",
        )
        with open(fixture_path, encoding="utf-8") as fp:
            data = json.load(fp)

        entry = MagicMock()
        entry.entry_id = data["entry_id"]
        entry.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            CONF_OUTDOOR_MODEL: data["outdoor_model"],
            CONF_INDOOR_MODEL: data["indoor_model"],
            CONF_HEATING_CIRCUITS: data["heating_circuits"],
            CONF_MIXER_MODULE: MIXER_MODULE_VR71,
            CONF_HAS_WIRELESS_ROOM_UNIT: True,
            CONF_HAS_EBUS_DHW_TANK: True,
        }
        entry.options = {}
        coord = SaunierGeniaCoordinator(self.hass, entry)

        for circ, msgs in data["values"].items():
            for msg_name, payload in msgs.items():
                coord._canonical_names[(circ, msg_name.lower())] = msg_name
                coord._state[(circ, msg_name)] = payload
                if circ == "ctlv3":
                    for target in coord._controller_state_targets:
                        coord._canonical_names[(target, msg_name.lower())] = msg_name
                        coord._state[(target, msg_name)] = payload

        by_key = {d.key: d for d in SENSOR_DESCRIPTIONS}

        # Outdoor HMUX0 + BIG00 DHW tank telemetry
        self.assertEqual(
            coord.get_str(CIRCUIT_HMUX0, "HMUStatusCode", "status"),
            "hwc_compressor_active",
        )
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, by_key["dhw_tank_temp_top"]).native_value, 38.81
        )
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, by_key["dhw_tank_temp_bottom"]).native_value,
            19.31,
        )
        self.assertEqual(
            SaunierGeniaSensor(coord, by_key["dhw_tank_energy_level"]).native_value, 24
        )
        self.assertEqual(coord.get_float(CIRCUIT_BIG00, "StorageTemps", "top"), 38.81)

        # VR 71 S8 decodes cleanly while pre-PWM S12 (-895.81) is safely filtered out
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s8"]).native_value, 16.56
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s12"]).native_value
        )
        self.assertEqual(coord.get_float(CIRCUIT_VR71, "SensorData2", "s8"), 16.56)


if __name__ == "__main__":
    unittest.main()
