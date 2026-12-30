"""Unit tests for sensor registry, entity descriptions, and unique ID integrity."""

import json
import os
import sys
import unittest
from collections import Counter

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401

from custom_components.arotherm_genia_ebusd.binary_sensor import (
    BINARY_SENSOR_DESCRIPTIONS,
)
from custom_components.arotherm_genia_ebusd.const import (
    CALC_CIRCUIT,
    CIRCUIT_BASS3,
    CIRCUIT_BIG00,
    CIRCUIT_BROADCAST,
    CIRCUIT_GLOBAL,
    CIRCUIT_HMU,
    CIRCUIT_HMUX0,
    CIRCUIT_NETX3,
    CIRCUIT_NETX3_ALT,
    CIRCUIT_VR70,
    CIRCUIT_VR71,
    CIRCUIT_VWZIO,
    DEPRECATED_UNIQUE_ID_SUFFIXES,
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_DHW_TANK,
    DEVICE_HYDRAULIC_INTERFACE,
    DEVICE_MIXER_MODULE,
    DEVICE_OUTDOOR_UNIT,
    DEVICE_WIRELESS_THERMOSTAT,
    HMUX0_ONLY_SENSOR_UNIQUE_ID_SUFFIXES,
)
from custom_components.arotherm_genia_ebusd.number import NUMBER_DESCRIPTIONS
from custom_components.arotherm_genia_ebusd.select import SELECT_DESCRIPTIONS
from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
    SECONDARY_WEEKLY_SCHEDULE_SENSORS,
    SENSOR_DESCRIPTIONS,
    WEEKLY_SCHEDULE_SENSORS,
    _get_electric_power,
    _get_vwzio_secondary_hwc_status,
    _get_z1_actual_desired_filtered,
    _get_z1_room_humidity,
)
from custom_components.arotherm_genia_ebusd.switch import STANDARD_SWITCH_DESCRIPTIONS


class TestSensorRegistry(unittest.TestCase):
    """Test entity description catalog, circuits, and unique ID generation."""

    def setUp(self) -> None:
        """Set up valid circuits and devices sets."""
        self.valid_circuits = {
            CIRCUIT_HMUX0,
            CIRCUIT_BASS3,
            CIRCUIT_VWZIO,
            CIRCUIT_VR70,
            CIRCUIT_VR71,
            CIRCUIT_BIG00,
            CIRCUIT_NETX3,
            CIRCUIT_NETX3_ALT,
            CIRCUIT_BROADCAST,
            CIRCUIT_GLOBAL,
            CALC_CIRCUIT,
        }
        self.valid_devices = {
            DEVICE_OUTDOOR_UNIT,
            DEVICE_CLIMATE_CONTROLLER,
            DEVICE_HYDRAULIC_INTERFACE,
            DEVICE_MIXER_MODULE,
            DEVICE_DHW_TANK,
            DEVICE_WIRELESS_THERMOSTAT,
        }

    def test_sensors_validity(self) -> None:
        """Verify all telemetry sensors have valid circuits, messages, and fields."""
        self.assertGreater(len(SENSOR_DESCRIPTIONS), 80)
        uids = []
        for desc in SENSOR_DESCRIPTIONS:
            self.assertIn(desc.circuit, self.valid_circuits)
            self.assertIn(desc.device_key, self.valid_devices)
            self.assertTrue(bool(desc.message), f"Empty message in {desc.key}")
            self.assertTrue(bool(desc.field), f"Empty field in {desc.key}")

            # Check unique_id suffix
            c = desc.circuit.lower()
            m = desc.message.lower()
            f = desc.field.lower()
            uid = desc.unique_id_suffix or f"{c}_{m}_{f}"
            uids.append(uid)

        # Check for duplicate unique_id suffixes among standard sensors
        counter = Counter(uids)
        duplicates = {k: v for k, v in counter.items() if v > 1}
        self.assertEqual(
            duplicates, {}, f"Duplicate sensor unique_ids found: {duplicates}"
        )

    def test_wireless_room_target_is_stable_mirror_of_z1manualtemp(self) -> None:
        """The thermostat target sensor mirrors Z1ManualTemp and keeps its legacy unique_id."""
        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "wireless_room_target_temp"
        )
        self.assertEqual(desc.message, "Z1ManualTemp")
        self.assertIsNone(desc.fallback_message)
        self.assertEqual(desc.unique_id_suffix, "04_roomtargettemp_temp")

    def test_primary_flow_rate_field_alignment_and_unique_id(self) -> None:
        """Primary flow rate aligns with upstream 08.hmux0.csv ('value') while preserving legacy fallback and unique_id."""
        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "primary_flow_rate")
        self.assertEqual(desc.message, "RunDataFlowRate")
        self.assertEqual(desc.field, "value")
        self.assertEqual(desc.fallback_field, "flow_rate")
        self.assertEqual(desc.unique_id_suffix, "hmux0_rundataflowrate_value")

    def test_aux_heater_switches_alignment_and_unique_id(self) -> None:
        """Auxiliary heater switches aligns with upstream RunStatsAuxHeaterSwitches while preserving legacy unique_id."""
        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "stats_hc_starts")
        self.assertEqual(desc.message, "RunStatsAuxHeaterSwitches")
        self.assertEqual(desc.fallback_message, "RunStatsAuxHeaterSwitches")
        self.assertEqual(desc.unique_id_suffix, "hmux0_runstatshcstarts_value")

    def test_electric_power_consumption_alignment_and_unique_id(self) -> None:
        """Electric power consumption prioritizes RunDataElectricPowerConsumption while preserving legacy unique_id."""
        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "electric_power_consumption"
        )
        self.assertEqual(desc.message, "RunDataElectricPowerConsumption")
        self.assertEqual(desc.field, "power")
        self.assertEqual(desc.fallback_message, "PowerStatus")
        self.assertEqual(desc.fallback_field, "power")
        self.assertEqual(
            desc.unique_id_suffix, "hmux0_rundataelectricpowerconsumption_power"
        )
        self.assertIsNotNone(desc.value_fn)

        from unittest.mock import MagicMock

        coord = MagicMock()
        coord.active_outdoor_circuit = CIRCUIT_HMUX0

        # Case 1: Neither exists -> returns None
        coord.get_instantaneous_electric_power.return_value = None
        self.assertIsNone(_get_electric_power(coord))

        # Case 2: Only PowerStatus exists -> returns fallback
        coord.get_instantaneous_electric_power.return_value = 456.7
        self.assertEqual(_get_electric_power(coord), 456.7)

        # Case 3: Both exist -> RunDataElectricPowerConsumption (active high-frequency r1) MUST take precedence
        coord.get_instantaneous_electric_power.return_value = 123.4
        self.assertEqual(_get_electric_power(coord), 123.4)

    def test_binary_sensors_validity(self) -> None:
        """Verify binary sensors have valid circuits and unique ID suffixes."""
        self.assertGreaterEqual(len(BINARY_SENSOR_DESCRIPTIONS), 8)
        uids = []
        for desc in BINARY_SENSOR_DESCRIPTIONS:
            self.assertIn(desc.circuit, self.valid_circuits)
            self.assertIn(desc.device_key, self.valid_devices)
            self.assertIsNotNone(desc.is_on_fn)
            uid = f"binary_{desc.circuit.lower()}_{desc.message.lower()}_{desc.field.lower()}"
            uids.append(uid)

        counter = Counter(uids)
        duplicates = {k: v for k, v in counter.items() if v > 1}
        self.assertEqual(
            duplicates, {}, f"Duplicate binary_sensor unique_ids: {duplicates}"
        )

    def test_numbers_validity(self) -> None:
        """Verify number entities have valid min/max/step values and unique IDs."""
        self.assertGreaterEqual(len(NUMBER_DESCRIPTIONS), 10)
        uids = []
        for desc in NUMBER_DESCRIPTIONS:
            self.assertIn(desc.circuit, self.valid_circuits)
            self.assertIsNotNone(desc.native_min_value)
            self.assertIsNotNone(desc.native_max_value)
            self.assertGreater(desc.native_max_value, desc.native_min_value)
            self.assertIsNotNone(desc.native_step)
            uid = (
                desc.unique_id_suffix
                or f"number_{desc.circuit.lower()}_{desc.message.lower()}_{desc.field.lower()}"
            )
            uids.append(uid)

        counter = Counter(uids)
        duplicates = {k: v for k, v in counter.items() if v > 1}
        self.assertEqual(duplicates, {}, f"Duplicate number unique_ids: {duplicates}")

    def test_selects_validity(self) -> None:
        """Verify select entities have non-empty option lists."""
        self.assertGreaterEqual(len(SELECT_DESCRIPTIONS), 4)
        uids = []
        for desc in SELECT_DESCRIPTIONS:
            self.assertIn(desc.circuit, self.valid_circuits)
            self.assertTrue(bool(desc.options))
            uid = f"select_{desc.circuit.lower()}_{desc.message.lower()}_{desc.field.lower()}"
            uids.append(uid)

        # Ensure z1_op_mode_cooling includes 'night' for ECO preset alignment
        z1_cooling = next(
            d for d in SELECT_DESCRIPTIONS if d.key == "z1_op_mode_cooling"
        )
        self.assertEqual(
            z1_cooling.options,
            ["off", "auto", "day", "night"],
            "z1_op_mode_cooling must include 'night' option",
        )

        counter = Counter(uids)
        duplicates = {k: v for k, v in counter.items() if v > 1}
        self.assertEqual(duplicates, {}, f"Duplicate select unique_ids: {duplicates}")

    def test_switches_validity(self) -> None:
        """Verify standard switches have payloads and unique IDs."""
        self.assertGreaterEqual(len(STANDARD_SWITCH_DESCRIPTIONS), 3)
        uids = []
        for desc in STANDARD_SWITCH_DESCRIPTIONS:
            self.assertIn(desc.circuit, self.valid_circuits)
            self.assertTrue(bool(desc.payload_on))
            self.assertTrue(bool(desc.payload_off))
            uid = f"switch_{desc.circuit.lower()}_{desc.message.lower()}_{desc.field.lower()}"
            uids.append(uid)

        counter = Counter(uids)
        duplicates = {k: v for k, v in counter.items() if v > 1}
        self.assertEqual(duplicates, {}, f"Duplicate switch unique_ids: {duplicates}")

    def test_brand_neutrality_in_all_entity_keys(self) -> None:
        """Verify zero brand names ('saunier', 'vaillant') exist in any key or translation_key."""
        all_descriptions = [
            *SENSOR_DESCRIPTIONS,
            *BINARY_SENSOR_DESCRIPTIONS,
            *NUMBER_DESCRIPTIONS,
            *SELECT_DESCRIPTIONS,
            *STANDARD_SWITCH_DESCRIPTIONS,
        ]

        forbidden = ["saunier", "vaillant"]
        for desc in all_descriptions:
            key_lower = desc.key.lower()
            tkey_lower = (desc.translation_key or "").lower()
            for brand in forbidden:
                self.assertNotIn(
                    brand,
                    key_lower,
                    f"Forbidden brand '{brand}' found in entity key '{desc.key}'",
                )
                self.assertNotIn(
                    brand,
                    tkey_lower,
                    f"Forbidden brand '{brand}' found in translation_key '{desc.translation_key}'",
                )

    def test_sensor_translations_and_deprecated_non_overlap(self) -> None:
        """Verify every sensor translation_key exists in strings/en/es and deprecated IDs do not collide."""
        root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        comp_dir = os.path.join(root_dir, "custom_components", "arotherm_genia_ebusd")
        with open(os.path.join(comp_dir, "strings.json"), encoding="utf-8") as fp:
            strings = json.load(fp)
        with open(
            os.path.join(comp_dir, "translations", "en.json"), encoding="utf-8"
        ) as fp:
            en = json.load(fp)
        with open(
            os.path.join(comp_dir, "translations", "es.json"), encoding="utf-8"
        ) as fp:
            es = json.load(fp)

        self.assertEqual(strings, en, "strings.json and translations/en.json diverged")

        sensor_keys_strings = set(strings["entity"]["sensor"].keys())
        sensor_keys_es = set(es["entity"]["sensor"].keys())
        self.assertEqual(sensor_keys_strings, sensor_keys_es)

        expected_sensor_tkeys = (
            {desc.translation_key or desc.key for desc in SENSOR_DESCRIPTIONS}
            | {tkey for tkey, _ in WEEKLY_SCHEDULE_SENSORS}
            | {tkey for tkey, _, _ in SECONDARY_WEEKLY_SCHEDULE_SENSORS}
        )
        self.assertEqual(expected_sensor_tkeys, sensor_keys_strings)

        active_uids = {
            d.unique_id_suffix
            or f"{d.circuit.lower()}_{d.message.lower()}_{d.field.lower()}"
            for d in SENSOR_DESCRIPTIONS
        } | {
            f"binary_{d.circuit.lower()}_{d.message.lower()}_{d.field.lower()}"
            for d in BINARY_SENSOR_DESCRIPTIONS
        }
        overlap = active_uids & set(DEPRECATED_UNIQUE_ID_SUFFIXES)
        self.assertEqual(
            overlap, set(), f"Active unique_id overlaps deprecated list: {overlap}"
        )
        for v140_deprecated in (
            "hmux0_runstatsimmersionheaterhours_value",
            "hmux0_runstatsimmersionheaterstarts_value",
            "hmux0_runstatshwcstarts_value",
            "hmux0_runstatsdeicehours_value",
            "hmux0_runstatsdeicestarts_value",
            "number_bass3_dewpointoffset_value",
        ):
            self.assertIn(v140_deprecated, DEPRECATED_UNIQUE_ID_SUFFIXES)

    def test_hmux0_only_sensor_unique_id_suffixes_match_descriptions(self) -> None:
        """Verify HMUX0_ONLY_SENSOR_UNIQUE_ID_SUFFIXES matches exactly the 3 hmux0_only descriptions."""
        hmux0_only_descs = [d for d in SENSOR_DESCRIPTIONS if d.hmux0_only]
        self.assertEqual(
            {d.key for d in hmux0_only_descs},
            {
                "energy_electric_cool",
                "energy_electric_hc_outdoor",
                "energy_electric_hwc_outdoor",
            },
        )
        computed_suffixes = {
            d.unique_id_suffix
            or f"{d.circuit.lower()}_{d.message.lower()}_{d.field.lower()}"
            for d in hmux0_only_descs
        }
        self.assertEqual(computed_suffixes, set(HMUX0_ONLY_SENSOR_UNIQUE_ID_SUFFIXES))

    def test_quick_veto_remaining_time_sensor_description(self) -> None:
        """Verify unified quick_veto_remaining_time sensor definition and subscriptions."""
        from unittest.mock import MagicMock

        from homeassistant.components.sensor import (
            SensorDeviceClass,
            SensorStateClass,
        )
        from homeassistant.const import UnitOfTime

        from custom_components.arotherm_genia_ebusd.const import (
            CALC_CIRCUIT,
            CIRCUIT_BASS3,
            DEVICE_CLIMATE_CONTROLLER,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor

        descs = [d for d in SENSOR_DESCRIPTIONS if d.key == "quick_veto_remaining_time"]
        self.assertEqual(len(descs), 1)
        desc = descs[0]
        self.assertEqual(desc.device_key, DEVICE_CLIMATE_CONTROLLER)
        self.assertEqual(desc.circuit, CALC_CIRCUIT)
        self.assertEqual(desc.device_class, SensorDeviceClass.DURATION)
        self.assertEqual(desc.state_class, SensorStateClass.MEASUREMENT)
        self.assertEqual(desc.native_unit_of_measurement, UnitOfTime.MINUTES)

        mock_coord = MagicMock()
        mock_coord.entry_id = "test_entry"
        mock_coord.get_quick_veto_remaining_minutes.return_value = 45
        mock_coord.get_quick_veto_remaining_attributes.return_value = {
            "is_active": True,
            "veto_type": "cooling",
            "end_time": "2026-11-15T20:00:00",
            "target_temperature": 19.0,
            "remaining_minutes": 45,
        }
        sensor_ent = SaunierGeniaSensor(mock_coord, desc)
        self.assertEqual(sensor_ent.native_value, 45)
        self.assertEqual(sensor_ent.native_unit_of_measurement, UnitOfTime.MINUTES)
        self.assertEqual(
            sensor_ent.extra_state_attributes,
            {
                "is_active": True,
                "veto_type": "cooling",
                "end_time": "2026-11-15T20:00:00",
                "target_temperature": 19.0,
                "remaining_minutes": 45,
            },
        )
        self.assertIn((CALC_CIRCUIT, "QuickVetoRemaining"), sensor_ent._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Z1SFMode"), sensor_ent._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Z1OpModeCooling"), sensor_ent._subscriptions)

    def test_z1_room_humidity_sensor_and_bounds(self) -> None:
        """Verify z1_room_humidity sensor description and physical bounds filter."""
        from unittest.mock import MagicMock

        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "z1_room_humidity")
        self.assertEqual(desc.device_key, DEVICE_CLIMATE_CONTROLLER)
        self.assertEqual(desc.circuit, CIRCUIT_BASS3)
        self.assertEqual(desc.message, "Z1RoomHumidity")
        self.assertEqual(desc.field, "value")

        coord = MagicMock()
        coord.get_float.return_value = 66.24
        self.assertEqual(_get_z1_room_humidity(coord), 66.2)

        for invalid in (None, 0.0, -1.0, 100.5, 255.0):
            coord.get_float.return_value = invalid
            self.assertIsNone(_get_z1_room_humidity(coord))

    def test_subcooling_sensor_subscriptions_and_value(self) -> None:
        """Verify subcooling sensor subscribes to condensation and condensate temperatures."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor

        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "subcooling")
        mock_coord = MagicMock()
        mock_coord.entry.entry_id = "test_entry"
        mock_coord.get_float.side_effect = lambda c, m, _f: {
            (CIRCUIT_HMUX0, "RunDataCondensationTemp"): 42.5,
            (CIRCUIT_HMUX0, "RunDataCondensateTemp"): 37.2,
        }.get((c, m))

        sensor_ent = SaunierGeniaSensor(mock_coord, desc)
        for expected_sub in (
            (CIRCUIT_HMUX0, "RunDataCondensationTemp"),
            (CIRCUIT_HMUX0, "RunDataCondensateTemp"),
            (CIRCUIT_HMU, "RunDataCondensationTemp"),
            (CIRCUIT_HMU, "RunDataCondensateTemp"),
        ):
            self.assertIn(expected_sub, sensor_ent._subscriptions)
        self.assertEqual(sensor_ent.native_value, 5.3)

    def test_vwzio_secondary_hwc_and_z1_desired_sentinel_filters(self) -> None:
        """Verify vwzio_secondary_circuit_hwc subscriptions/parsing and Z1 5°C sentinel filtering."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor

        hwc_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "vwzio_secondary_circuit_hwc"
        )
        mock_coord = MagicMock()
        mock_coord.entry.entry_id = "test_entry"
        hwc_ent = SaunierGeniaSensor(mock_coord, hwc_desc)
        self.assertIn((CIRCUIT_VWZIO, "Status01"), hwc_ent._subscriptions)

        mock_coord.get_str.side_effect = lambda _c, m, _f: {
            "Status01": None,
            "SecondaryCircuitStatusHwc": "00 00",
        }.get(m)
        self.assertEqual(_get_vwzio_secondary_hwc_status(mock_coord), "standby")

        mock_coord.get_str.side_effect = lambda _c, m, _f: {
            "Status01": None,
            "SecondaryCircuitStatusHwc": "standby",
        }.get(m)
        self.assertEqual(_get_vwzio_secondary_hwc_status(mock_coord), "standby")

        mock_coord.get_str.side_effect = lambda _c, m, _f: {
            "Status01": None,
            "SecondaryCircuitStatusHwc": "ERR: element not found",
        }.get(m)
        self.assertIsNone(_get_vwzio_secondary_hwc_status(mock_coord))

        mock_coord.get_str.side_effect = lambda _c, m, _f: {
            "Status01": None,
            "SecondaryCircuitStatusHwc": "20 00",
        }.get(m)
        self.assertEqual(_get_vwzio_secondary_hwc_status(mock_coord), "dhw")

        # Z1ActualRoomTempDesired sentinel checks
        coord_z1 = MagicMock()
        coord_z1.get_float.side_effect = lambda _c, m, _f: (
            5.0 if m == "Z1ActualRoomTempDesired" else 21.5
        )
        coord_z1.get_str.return_value = "auto"
        self.assertIsNone(_get_z1_actual_desired_filtered(coord_z1))

        coord_z1.get_str.return_value = "day"
        self.assertEqual(_get_z1_actual_desired_filtered(coord_z1), 5.0)

        coord_z1.get_str.return_value = "off"
        self.assertIsNone(_get_z1_actual_desired_filtered(coord_z1))

    def test_vwzio_secondary_status_unhydrated_and_subscriptions(self) -> None:
        """vwzio_secondary_circuit_status returns None when unhydrated and subscribes Hc1PumpStatus."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_vwzio_secondary_status,
        )

        coord = MagicMock()
        coord.entry.entry_id = "test_entry"
        coord.get_str.return_value = None
        coord.get_int.return_value = None
        self.assertIsNone(_get_vwzio_secondary_status(coord))
        self.assertIsNone(_get_vwzio_secondary_hwc_status(coord))

        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "vwzio_secondary_circuit_status"
        )
        ent = SaunierGeniaSensor(coord, desc)
        self.assertIn((CIRCUIT_BASS3, "Hc1PumpStatus"), ent._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "CoolingReleaseStatus"), ent._subscriptions)

    def test_stats_hwc_valve_switches_has_vwzio_and_legacy_fallback(self) -> None:
        """stats_hwc_valve_switches reads 0x0bc1 from hmux0/vwzio with legacy RunStatsHwcStarts fallback."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor

        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "stats_hwc_valve_switches"
        )
        self.assertEqual(desc.fallback_circuit, CIRCUIT_VWZIO)
        self.assertEqual(desc.fallback_message, "RunStatsHwcValveSwitches")
        self.assertEqual(desc.fallback_field, "value")

        mock_coord = MagicMock()
        mock_coord.entry.entry_id = "test_entry"
        mock_coord.get_int.side_effect = lambda c, m, _f: (
            42 if (c == CIRCUIT_VWZIO and m == "RunStatsHwcValveSwitches") else None
        )
        sensor_ent = SaunierGeniaSensor(mock_coord, desc)
        self.assertIn(
            (CIRCUIT_VWZIO, "RunStatsHwcValveSwitches"), sensor_ent._subscriptions
        )
        self.assertIn((CIRCUIT_VWZIO, "RunStatsHwcStarts"), sensor_ent._subscriptions)
        self.assertEqual(sensor_ent.native_value, 42)

        # Legacy CSV fallback (RunStatsHwcStarts)
        mock_coord.get_int.side_effect = lambda c, m, _f: (
            167 if (c == CIRCUIT_VWZIO and m == "RunStatsHwcStarts") else None
        )
        self.assertEqual(sensor_ent.native_value, 167)

    def test_energy_integration_active_includes_defrost_mode_4(self) -> None:
        """PowerStatus mode 4 (defrost) keeps energy_integration_active True."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            _check_energy_integration,
        )

        mock_coord = MagicMock()
        for val, expected in (
            ("standby", False),
            ("0", False),
            ("heating", True),
            ("hwc", True),
            ("cooling", True),
            ("defrost", True),
            ("4", True),
        ):
            mock_coord.get_str.return_value = val
            self.assertEqual(_check_energy_integration(mock_coord), expected)

    def test_stats_sensors_are_diagnostic_and_hc1_pump_is_primary(self) -> None:
        """Verify all stats_* counters use EntityCategory.DIAGNOSTIC while hc1_pump_status is a primary binary_sensor (#38)."""
        from unittest.mock import MagicMock

        from homeassistant.components.binary_sensor import BinarySensorDeviceClass
        from homeassistant.const import EntityCategory

        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            BINARY_SENSOR_DESCRIPTIONS,
        )

        stats_descs = [d for d in SENSOR_DESCRIPTIONS if d.key.startswith("stats_")]
        self.assertEqual(len(stats_descs), 32)
        for desc in stats_descs:
            self.assertEqual(
                desc.entity_category,
                EntityCategory.DIAGNOSTIC,
                f"Expected {desc.key} to have EntityCategory.DIAGNOSTIC",
            )

        self.assertFalse(any(d.key == "hc1_pump_status" for d in SENSOR_DESCRIPTIONS))
        self.assertIn("bass3_hc1pumpstatus_value", DEPRECATED_UNIQUE_ID_SUFFIXES)

        hc1_pump = next(
            d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "hc1_pump_status"
        )
        self.assertIsNone(hc1_pump.entity_category)
        self.assertEqual(hc1_pump.device_class, BinarySensorDeviceClass.RUNNING)
        self.assertEqual(hc1_pump.message, "Hc1PumpStatus")

        coord = MagicMock()
        coord.get_str.return_value = "1"
        self.assertIs(hc1_pump.is_on_fn(coord), True)
        coord.get_str.return_value = "0"
        self.assertIs(hc1_pump.is_on_fn(coord), False)
        coord.get_str.return_value = None
        self.assertIsNone(hc1_pump.is_on_fn(coord))

    def test_delta_sensors_use_celsius_and_temperature_delta(self) -> None:
        """Verify temperature-delta sensors use UnitOfTemperature.CELSIUS instead of legacy K."""
        from homeassistant.components.sensor import SensorDeviceClass
        from homeassistant.const import UnitOfTemperature

        expected_delta_keys = {"calculated_delta_t", "superheat", "subcooling"}
        expected_dc = getattr(SensorDeviceClass, "TEMPERATURE_DELTA", None)
        found = set()
        for desc in SENSOR_DESCRIPTIONS:
            self.assertNotEqual(
                desc.native_unit_of_measurement,
                "K",
                f"Unexpected legacy Kelvin unit on {desc.key}",
            )
            if desc.key in expected_delta_keys:
                found.add(desc.key)
                self.assertEqual(
                    desc.native_unit_of_measurement, UnitOfTemperature.CELSIUS
                )
                self.assertEqual(desc.device_class, expected_dc)
        self.assertEqual(found, expected_delta_keys)

    def test_dew_point_and_additional_csv_entities_registered(self) -> None:
        """Verify newly added documented CSV sensors, binary sensors, numbers, and switches."""
        from custom_components.arotherm_genia_ebusd.const import (
            ESSENTIAL_HYDRATION_MESSAGES,
            OUTDOOR_B516_ENERGY_MESSAGES,
        )

        sensor_keys = {d.key for d in SENSOR_DESCRIPTIONS}
        self.assertTrue(
            {
                "energy_env_yield_cool",
                "hc1_circuit_type",
                "hc1_heat_curve_adaptation",
                "hc1_mixer_movement",
                "multi_relay_setting",
                "multi_input_setting",
            }.issubset(sensor_keys)
        )
        self.assertIn("PrEnergyEnvYieldCool", OUTDOOR_B516_ENERGY_MESSAGES)

        binary_keys = {d.key for d in BINARY_SENSOR_DESCRIPTIONS}
        self.assertTrue({"maintenance_due", "app_session_status"}.issubset(binary_keys))

        app_desc = next(
            d for d in BINARY_SENSOR_DESCRIPTIONS if d.key == "app_session_status"
        )
        self.assertIsNotNone(app_desc.attr_fn)
        assert app_desc.attr_fn is not None
        from unittest.mock import MagicMock

        gw_coord = MagicMock()
        gw_coord.get_str.side_effect = lambda _c, m, _f: (
            "absent" if m == "GatewayLpcSignal" else None
        )
        self.assertTrue(app_desc.is_on_fn(gw_coord))
        self.assertEqual(app_desc.attr_fn(gw_coord), {"lpc_signal": "absent"})

        gw_coord.get_str.side_effect = lambda _c, m, _f: (
            "present" if m == "GatewayLpcSignal" else None
        )
        self.assertTrue(app_desc.is_on_fn(gw_coord))
        self.assertEqual(app_desc.attr_fn(gw_coord), {"lpc_signal": "present"})

        gw_coord.get_str.side_effect = lambda _c, m, _f: None
        self.assertIsNone(app_desc.is_on_fn(gw_coord))
        self.assertIsNone(app_desc.attr_fn(gw_coord))

        number_keys = {d.key for d in NUMBER_DESCRIPTIONS}
        self.assertTrue(
            {
                "hc1_dew_point_offset",
                "cooling_outside_temp_threshold",
                "offset_outside_temp",
                "continuous_heating_threshold",
                "frost_override_time",
            }.issubset(number_keys)
        )

        switch_keys = {d.key for d in STANDARD_SWITCH_DESCRIPTIONS}
        self.assertIn("dew_point_monitoring", switch_keys)

        hydrated_msgs = {m for _c, m in ESSENTIAL_HYDRATION_MESSAGES}
        self.assertTrue(
            {
                "DewPointMonitoring",
                "Hc1CoolingEnabled",
                "Hc1DewPointOffset",
                "Z1TimeSlotActive",
                "Z1CoolingTimeSlotActive",
                "Z1QuickVetoEndTime",
                "Z1QuickVetoEndDate",
                "CoolingOutsideTempThreshold",
                "OffsetOutsideTemp",
                "ContinuosHeating",
                "FrostOverRideTime",
                "MultiRelaySetting",
                "MultiInputSetting",
                "MaintenanceDue",
                "Hc1CircuitType",
                "Hc1MixerMovement",
                "Hc1HeatCurveAdaption",
                "PrEnergyEnvYieldCool",
            }.issubset(hydrated_msgs)
        )

    def test_venting_pumpstate_subcooling_and_bass3_entities(self) -> None:
        """Verify venting pumpstate mapping, direct SubcoolingTemp priority, and new BASS3 entities."""
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock

        from homeassistant.util import dt as dt_util

        from custom_components.arotherm_genia_ebusd.const import (
            VWZIO_SECONDARY_STATUS_OPTIONS,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_subcooling,
            _get_vwzio_secondary_status,
        )

        # 1. pumpstate 8 / venting mapped in both secondary status helpers and options
        self.assertIn("venting", VWZIO_SECONDARY_STATUS_OPTIONS)
        mock_coord = MagicMock()
        mock_coord.get_str.side_effect = lambda _c, m, _f: (
            "venting" if m == "Status01" else None
        )
        self.assertEqual(_get_vwzio_secondary_status(mock_coord), "venting")
        self.assertEqual(_get_vwzio_secondary_hwc_status(mock_coord), "standby")

        mock_coord.get_str.side_effect = lambda _c, m, _f: (
            "8" if m == "Status01" else None
        )
        self.assertEqual(_get_vwzio_secondary_status(mock_coord), "venting")
        self.assertEqual(_get_vwzio_secondary_hwc_status(mock_coord), "standby")

        # 2. Subcooling prefers direct D.375 SubcoolingTemp when present
        sub_coord = MagicMock()
        sub_coord.entry.entry_id = "test_entry"
        sub_coord.get_float.side_effect = lambda c, m, _f: {
            (CIRCUIT_HMUX0, "SubcoolingTemp"): 6.25,
            (CIRCUIT_HMUX0, "RunDataCondensationTemp"): 42.5,
            (CIRCUIT_HMUX0, "RunDataCondensateTemp"): 37.2,
        }.get((c, m))
        self.assertEqual(_get_subcooling(sub_coord), 6.25)

        sub_desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "subcooling")
        sub_ent = SaunierGeniaSensor(sub_coord, sub_desc)
        self.assertIn((CIRCUIT_HMUX0, "SubcoolingTemp"), sub_ent._subscriptions)
        self.assertIn((CIRCUIT_HMU, "SubcoolingTemp"), sub_ent._subscriptions)

        # 3. New BASS3 binary sensors, switch, and number registered
        binary_by_key = {d.key: d for d in BINARY_SENSOR_DESCRIPTIONS}
        self.assertIn("z1_time_slot_active", binary_by_key)
        self.assertIn("z1_cooling_time_slot_active", binary_by_key)
        self.assertFalse(
            binary_by_key["z1_cooling_time_slot_active"].entity_registry_enabled_default
        )

        slot_coord = MagicMock()
        slot_coord.get_str.return_value = "yes"
        self.assertTrue(binary_by_key["z1_time_slot_active"].is_on_fn(slot_coord))
        slot_coord.get_str.return_value = "no"
        self.assertFalse(
            binary_by_key["z1_cooling_time_slot_active"].is_on_fn(slot_coord)
        )

        switch_keys = {d.key for d in STANDARD_SWITCH_DESCRIPTIONS}
        self.assertIn("hc1_cooling_enabled", switch_keys)
        number_keys = {d.key for d in NUMBER_DESCRIPTIONS}
        self.assertIn("hc1_dew_point_offset", number_keys)

        # 4. Hardware Z1QuickVetoEndDate + Z1QuickVetoEndTime parsed when veto active
        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_veto_hw"
        entry.data = {}
        coord = SaunierGeniaCoordinator(hass, entry)
        future_dt = datetime.now(tz=dt_util.get_default_time_zone()) + timedelta(
            minutes=45
        )
        coord._state[(CIRCUIT_BASS3, "Z1SFMode")] = {"value": "veto"}
        coord._state[(CIRCUIT_BASS3, "Z1QuickVetoTemp")] = {"value": 23.0}
        coord._state[(CIRCUIT_BASS3, "Z1QuickVetoEndDate")] = {
            "value": future_dt.strftime("%d.%m.%Y")
        }
        coord._state[(CIRCUIT_BASS3, "Z1QuickVetoEndTime")] = {
            "value": future_dt.strftime("%H:%M:%S")
        }
        rem = coord.get_quick_veto_remaining_minutes()
        attrs = coord.get_quick_veto_remaining_attributes()
        self.assertIsNotNone(rem)
        assert rem is not None
        self.assertGreaterEqual(rem, 44)
        self.assertLessEqual(rem, 46)
        self.assertTrue(attrs["is_active"])
        self.assertIsNotNone(attrs["end_time"])

        # Placeholder date (year 2019, observed on BASS3 when idle) is ignored cleanly
        coord._state[(CIRCUIT_BASS3, "Z1QuickVetoEndDate")] = {"value": "01.01.2019"}
        self.assertIsNone(coord.get_quick_veto_remaining_minutes())

        # 5. Unified active_fault binary sensor aggregates Currenterror across boards
        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            SaunierGeniaBinarySensor,
        )

        fault_desc = binary_by_key["active_fault"]
        fault_ent = SaunierGeniaBinarySensor(coord, fault_desc)
        self.assertIn((CIRCUIT_HMUX0, "Currenterror"), fault_ent._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Currenterror"), fault_ent._subscriptions)
        self.assertIn((CIRCUIT_VWZIO, "Currenterror"), fault_ent._subscriptions)
        self.assertIsNone(fault_ent.is_on)

        coord._state[(CIRCUIT_HMUX0, "Currenterror")] = {"error": "-"}
        coord._state[(CIRCUIT_BASS3, "Currenterror")] = {"error": "0"}
        coord._state[(CIRCUIT_VWZIO, "Currenterror")] = {"error": "-"}
        self.assertFalse(fault_ent.is_on)
        self.assertEqual(
            fault_ent.extra_state_attributes,
            {
                "outdoor_unit": "OK",
                "climate_controller": "OK",
                "hydraulic_interface": "OK",
            },
        )

        coord._state[(CIRCUIT_HMUX0, "Currenterror")] = {"error": "733"}
        self.assertTrue(fault_ent.is_on)
        self.assertEqual(
            fault_ent.extra_state_attributes,
            {
                "outdoor_unit": "733",
                "climate_controller": "OK",
                "hydraulic_interface": "OK",
            },
        )

    def test_system_health_alert_and_hmu_fault_status_codes(self) -> None:
        """Verify active_fault HMUStatusCode fault detection and aggregated system_health_alert."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            SaunierGeniaBinarySensor,
        )
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_GLOBAL,
            CIRCUIT_HMU,
            HMU_FAULT_STATUS_CODES,
            HMU_STATUS_CODES,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )

        # Every fault status code must be a valid member of HMU_STATUS_CODES
        self.assertTrue(HMU_FAULT_STATUS_CODES.issubset(set(HMU_STATUS_CODES)))

        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_health_alert"
        entry.data = {}
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)

        binary_by_key = {d.key: d for d in BINARY_SENSOR_DESCRIPTIONS}
        fault_ent = SaunierGeniaBinarySensor(coord, binary_by_key["active_fault"])
        health_ent = SaunierGeniaBinarySensor(
            coord, binary_by_key["system_health_alert"]
        )

        # Subscriptions cover Currenterror, HMUStatusCode, WaterPressure/FlowPressure, and eBUS status
        self.assertIn((CIRCUIT_HMUX0, "HMUStatusCode"), fault_ent._subscriptions)
        for required_sub in (
            (CIRCUIT_HMUX0, "Currenterror"),
            (CIRCUIT_HMUX0, "HMUStatusCode"),
            (CIRCUIT_HMU, "FlowPressure"),
            (CIRCUIT_BASS3, "Currenterror"),
            (CIRCUIT_BASS3, "WaterPressure"),
            (CIRCUIT_VWZIO, "Currenterror"),
            (CIRCUIT_GLOBAL, "running"),
            (CIRCUIT_GLOBAL, "signal"),
        ):
            self.assertIn(required_sub, health_ent._subscriptions)

        # Unhydrated state returns None (no false startup alert)
        self.assertIsNone(fault_ent.is_on)
        self.assertIsNone(health_ent.is_on)

        # Healthy state
        coord._state[(CIRCUIT_GLOBAL, "running")] = {"value": "true"}
        coord._state[(CIRCUIT_GLOBAL, "signal")] = {"value": "true"}
        coord._state[(CIRCUIT_HMUX0, "Currenterror")] = {"error": "-"}
        coord._state[(CIRCUIT_BASS3, "Currenterror")] = {"error": "0"}
        coord._state[(CIRCUIT_VWZIO, "Currenterror")] = {"error": "-"}
        coord._state[(CIRCUIT_HMUX0, "HMUStatusCode")] = {"status": "standby"}
        coord._state[(CIRCUIT_BASS3, "WaterPressure")] = {"press": 1.5}
        self.assertFalse(fault_ent.is_on)
        self.assertFalse(health_ent.is_on)
        attrs = health_ent.extra_state_attributes
        self.assertIsNotNone(attrs)
        assert attrs is not None
        self.assertEqual(attrs["alerts"], [])
        self.assertEqual(attrs["alert_count"], 0)
        self.assertTrue(attrs["ebus_operational"])
        self.assertEqual(attrs["water_pressure_bar"], 1.5)

        # Transient ambient statuses (wind / current limit) do NOT trigger faults
        for non_fault in ("fan1_wind", "fan2_wind", "current_limt_active"):
            coord._state[(CIRCUIT_HMUX0, "HMUStatusCode")] = {"status": non_fault}
            self.assertFalse(fault_ent.is_on)
            self.assertFalse(health_ent.is_on)

        # Genuine HMUStatusCode fault triggers BOTH active_fault and system_health_alert
        coord._state[(CIRCUIT_HMUX0, "HMUStatusCode")] = {
            "status": "building_circuit_flow_too_low"
        }
        self.assertTrue(fault_ent.is_on)
        self.assertEqual(
            (fault_ent.extra_state_attributes or {}).get("hmu_fault_status"),
            "building_circuit_flow_too_low",
        )
        self.assertTrue(health_ent.is_on)
        self.assertIn(
            "hmu_status_fault", (health_ent.extra_state_attributes or {})["alerts"]
        )

        # Restore HMU status; test low & high water pressure (including FlowPressure fallback)
        coord._state[(CIRCUIT_HMUX0, "HMUStatusCode")] = {"status": "standby"}
        coord._state[(CIRCUIT_BASS3, "WaterPressure")] = {"press": 0.7}
        self.assertFalse(fault_ent.is_on)
        self.assertTrue(health_ent.is_on)
        self.assertEqual(
            (health_ent.extra_state_attributes or {})["alerts"],
            ["low_water_pressure"],
        )

        coord._state.pop((CIRCUIT_BASS3, "WaterPressure"))
        coord._state[(CIRCUIT_HMUX0, "FlowPressure")] = {"value": 2.9}
        self.assertTrue(health_ent.is_on)
        self.assertEqual(
            (health_ent.extra_state_attributes or {})["alerts"],
            ["high_water_pressure"],
        )

        # Restore pressure; test eBUS offline detection with debounce grace period
        import time

        from custom_components.arotherm_genia_ebusd.const import (
            EBUS_OFFLINE_ALERT_DEBOUNCE_SECONDS,
            EBUSD_TRAFFIC_TIMEOUT_SECONDS,
        )

        coord._state[(CIRCUIT_HMUX0, "FlowPressure")] = {"value": 1.6}
        coord._state[(CIRCUIT_GLOBAL, "signal")] = {"value": "false"}
        # Transient micro-drop (< debounce): no alert yet, but ebus_operational is False
        self.assertFalse(health_ent.is_on)
        self.assertEqual((health_ent.extra_state_attributes or {})["alerts"], [])
        self.assertFalse((health_ent.extra_state_attributes or {})["ebus_operational"])
        self.assertIsNotNone(coord._ebus_offline_since)

        # Brief recovery within debounce clears timer without ever firing alert
        coord._state[(CIRCUIT_GLOBAL, "signal")] = {"value": "true"}
        self.assertFalse(health_ent.is_on)
        self.assertIsNone(coord._ebus_offline_since)
        self.assertTrue((health_ent.extra_state_attributes or {})["ebus_operational"])

        # Real hardware fault still alerts immediately even during eBUS offline grace period
        coord._state[(CIRCUIT_GLOBAL, "signal")] = {"value": "false"}
        coord._state[(CIRCUIT_HMUX0, "Currenterror")] = {"error": "F.75"}
        self.assertTrue(health_ent.is_on)
        self.assertEqual(
            (health_ent.extra_state_attributes or {})["alerts"],
            ["outdoor_fault"],
        )
        coord._state[(CIRCUIT_HMUX0, "Currenterror")] = {"error": "-"}

        # Persistent offline (>= debounce) raises ebus_offline alert
        coord._ebus_offline_since = (
            time.monotonic() - EBUS_OFFLINE_ALERT_DEBOUNCE_SECONDS - 1.0
        )
        self.assertTrue(health_ent.is_on)
        self.assertEqual(
            (health_ent.extra_state_attributes or {})["alerts"],
            ["ebus_offline"],
        )
        self.assertFalse((health_ent.extra_state_attributes or {})["ebus_operational"])

        # Total-silence timeout (> EBUSD_TRAFFIC_TIMEOUT_SECONDS) alerts immediately without extra debounce
        coord._state[(CIRCUIT_GLOBAL, "signal")] = {"value": "true"}
        self.assertFalse(health_ent.is_on)
        coord._last_telemetry_time = (
            time.monotonic() - EBUSD_TRAFFIC_TIMEOUT_SECONDS - 5.0
        )
        self.assertTrue(health_ent.is_on)
        self.assertEqual(
            (health_ent.extra_state_attributes or {})["alerts"],
            ["ebus_offline"],
        )

    def test_official_automation_blueprints_integrity(self) -> None:
        """Verify official Home Assistant blueprints declare valid metadata and matching !input refs."""
        import re
        from pathlib import Path

        repo_root = Path(__file__).resolve().parent.parent
        bp_dir = repo_root / "blueprints" / "automation"
        expected_files = {
            "ebusd_csv_auto_update.yaml",
            "ebus_watchdog_recovery.yaml",
            "system_health_alerts.yaml",
            "pv_surplus_dhw_boost.yaml",
        }
        actual_files = {p.name for p in bp_dir.glob("*.yaml")}
        self.assertEqual(actual_files, expected_files)

        for filename in sorted(expected_files):
            path = bp_dir / filename
            raw = path.read_bytes()
            self.assertNotIn(
                b"\r\n", raw, f"Blueprint {filename} must use Unix LF line endings"
            )
            text = raw.decode("utf-8")
            self.assertIn("domain: automation", text)
            self.assertIn(
                f"source_url: https://github.com/R91g/arotherm-genia-ebusd/blob/main/blueprints/automation/{filename}",
                text,
            )

            # Extract declared inputs under blueprint -> input: (4-space indented keys)
            input_block = re.search(
                r"^  input:\n((?:    .*\n|\n)+?)(?=^\S)", text, re.MULTILINE
            )
            self.assertIsNotNone(input_block, f"Missing input block in {filename}")
            assert input_block is not None
            declared_inputs = set(
                re.findall(
                    r"^    ([a-zA-Z0-9_]+):$", input_block.group(1), re.MULTILINE
                )
            )
            referenced_inputs = set(re.findall(r"!input\s+([a-zA-Z0-9_]+)", text))
            self.assertTrue(
                referenced_inputs.issubset(declared_inputs),
                f"{filename} references undeclared !input(s): {referenced_inputs - declared_inputs}",
            )

    def test_vr70_optional_device_gating_and_telemetry(self) -> None:
        """Verify optional VR 70 device/entities are gated by has_vr70 and decode SensorData/Mc1/Currenterror."""
        import asyncio
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            SaunierGeniaBinarySensor,
        )
        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            async_setup_entry as async_setup_binary_sensors,
        )
        from custom_components.arotherm_genia_ebusd.const import (
            CONF_HAS_VR70,
            DOMAIN,
            MANUFACTURER_VAILLANT,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.entity import build_device_info
        from custom_components.arotherm_genia_ebusd.sensor import (
            SaunierGeniaSensor,
        )
        from custom_components.arotherm_genia_ebusd.sensor import (
            async_setup_entry as async_setup_sensors,
        )

        def _make_coord(
            has_vr70: bool,
        ) -> tuple[MagicMock, MagicMock, SaunierGeniaCoordinator]:
            hass = MagicMock()
            entry = MagicMock()
            entry.entry_id = f"vr70_test_{has_vr70}"
            entry.data = {
                "mqtt_prefix": "ebusd",
                "manufacturer": MANUFACTURER_VAILLANT,
                CONF_HAS_VR70: has_vr70,
            }
            entry.options = {}
            coord = SaunierGeniaCoordinator(hass, entry)
            hass.data = {DOMAIN: {entry.entry_id: coord}}
            return hass, entry, coord

        # 1. Disabled by default: zero VR 70 sensors or binary sensors created
        hass_off, entry_off, _ = _make_coord(False)
        sensors_off: list = []
        bins_off: list = []
        asyncio.run(async_setup_sensors(hass_off, entry_off, sensors_off.extend))
        asyncio.run(async_setup_binary_sensors(hass_off, entry_off, bins_off.extend))
        self.assertFalse(
            any(
                isinstance(e, SaunierGeniaSensor)
                and e.entity_description.device_key == DEVICE_MIXER_MODULE
                for e in sensors_off
            )
        )
        self.assertFalse(
            any(
                isinstance(e, SaunierGeniaBinarySensor)
                and e.entity_description.device_key == DEVICE_MIXER_MODULE
                for e in bins_off
            )
        )

        # 2. Enabled: all 11 VR 70 sensors + 2 VR 70 binary sensors created on DEVICE_MIXER_MODULE
        hass_on, entry_on, coord = _make_coord(True)
        sensors_on: list = []
        bins_on: list = []
        asyncio.run(async_setup_sensors(hass_on, entry_on, sensors_on.extend))
        asyncio.run(async_setup_binary_sensors(hass_on, entry_on, bins_on.extend))

        vr70_sensors = {
            e.entity_description.key: e
            for e in sensors_on
            if isinstance(e, SaunierGeniaSensor)
            and e.entity_description.device_key == DEVICE_MIXER_MODULE
        }
        vr70_bins = {
            e.entity_description.key: e
            for e in bins_on
            if isinstance(e, SaunierGeniaBinarySensor)
            and e.entity_description.device_key == DEVICE_MIXER_MODULE
        }
        self.assertEqual(len(vr70_sensors), 11)
        self.assertEqual(len(vr70_bins), 2)
        self.assertFalse(
            vr70_sensors[
                "vr70_mc2_flow_temp_desired"
            ].entity_description.entity_registry_enabled_default
        )
        self.assertFalse(
            vr70_sensors[
                "vr70_mc2_mixer_position"
            ].entity_description.entity_registry_enabled_default
        )
        self.assertFalse(
            vr70_bins[
                "vr70_mc2_pump"
            ].entity_description.entity_registry_enabled_default
        )

        # 3. Verify DeviceInfo for VR 70
        dev_info = build_device_info(coord, DEVICE_MIXER_MODULE)
        self.assertEqual(dev_info.name, "VR 70 (Mixer / Expansion Module)")
        self.assertIn("52.vr_70", dev_info.model or "")

        # 4. Feed live solar/mixer telemetry matching @rmalbrecht's VR 70 + MC1
        coord._state[(CIRCUIT_VR70, "SensorData")] = {
            "s1": 50.4,
            "s2": 12.8,
            "s5": -3.3,
            "s6": 18.8,
        }
        coord._state[(CIRCUIT_VR70, "Mc1Operation")] = {
            "status": "on",
            "flowtempdesired": 35.5,
            "pump": "on",
            "mixer": 42,
        }
        coord._state[(CIRCUIT_VR70, "Currenterror")] = {"error": "-"}

        self.assertEqual(vr70_sensors["vr70_sensor_s1"].native_value, 50.4)
        self.assertEqual(vr70_sensors["vr70_sensor_s2"].native_value, 12.8)
        self.assertIsNone(vr70_sensors["vr70_sensor_s3"].native_value)
        self.assertEqual(vr70_sensors["vr70_sensor_s5"].native_value, -3.3)
        self.assertEqual(vr70_sensors["vr70_sensor_s6"].native_value, 18.8)
        self.assertEqual(vr70_sensors["vr70_mc1_flow_temp_desired"].native_value, 35.5)
        self.assertEqual(vr70_sensors["vr70_mc1_mixer_position"].native_value, 42)
        self.assertEqual(vr70_sensors["vr70_current_error"].native_value, "OK")
        self.assertTrue(vr70_bins["vr70_mc1_pump"].is_on)

        # 5. VR 70 fault propagates to active_fault and system_health_alert
        fault_ent = next(
            e for e in bins_on if e.entity_description.key == "active_fault"
        )
        health_ent = next(
            e for e in bins_on if e.entity_description.key == "system_health_alert"
        )
        self.assertFalse(fault_ent.is_on)
        coord._state[(CIRCUIT_VR70, "Currenterror")] = {"error": 42}
        self.assertEqual(vr70_sensors["vr70_current_error"].native_value, "42")
        self.assertTrue(fault_ent.is_on)
        self.assertEqual(
            (fault_ent.extra_state_attributes or {}).get("mixer_module"), "42"
        )
        self.assertTrue(health_ent.is_on)
        self.assertIn(
            "mixer_module_fault", (health_ent.extra_state_attributes or {})["alerts"]
        )

    def test_sg_ready_status_sensor_modern_and_legacy_hex_fallback(self) -> None:
        """Verify passive SG Ready / EVU sensor from 76.vwzio b5 12 0f and legacy HEX:7 fallback."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            CIRCUIT_VWZIO,
            DEVICE_HYDRAULIC_INTERFACE,
            SG_READY_STATUS_OPTIONS,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "sg_ready_status")
        self.assertEqual(desc.device_key, DEVICE_HYDRAULIC_INTERFACE)
        self.assertEqual(desc.options, SG_READY_STATUS_OPTIONS)

        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_sg_ready"
        entry.data = {}
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)
        sensor = SaunierGeniaSensor(coord, desc)

        self.assertIsNone(sensor.native_value)

        # 1. Modern decoded 76.vwzio.csv SecondaryCircuitStatus.sg_ready_status (all 4 states)
        coord._state[(CIRCUIT_BASS3, "MultiInputSetting")] = {"value": "photovoltaic"}
        expected_cases = [
            ("normal", "normal", 2, False, False),
            ("pv_boost", "pv_boost", 3, True, False),
            ("evu_lock", "evu_lock", 1, False, True),
            ("evu_lock_pv_boost", "evu_lock_pv_boost", 4, True, True),
            ("1", "pv_boost", 3, True, False),
            ("2", "evu_lock", 1, False, True),
        ]
        for raw_val, expected_state, bwp_state, me_on, evu_on in expected_cases:
            coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
                "sg_ready_status": raw_val
            }
            self.assertEqual(sensor.native_value, expected_state)
            attrs = sensor.extra_state_attributes or {}
            self.assertEqual(attrs["sg_ready_state"], bwp_state)
            self.assertEqual(attrs["me_pv_contact"], me_on)
            self.assertEqual(attrs["evu_lock_contact"], evu_on)
            self.assertEqual(attrs["multi_input_setting"], "photovoltaic")

        # 2. Legacy HEX:7 fallback (pre-v1.4.1 76.vwzio.csv without sg_ready_status field)
        coord._state.clear()
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatusStandby")] = {
            "status": "00 80 02 4a 03 0e ff"
        }
        self.assertEqual(sensor.native_value, "evu_lock")
        attrs = sensor.extra_state_attributes or {}
        self.assertEqual(attrs["sg_ready_state"], 1)
        self.assertFalse(attrs["me_pv_contact"])
        self.assertTrue(attrs["evu_lock_contact"])

        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
            "status": "00 80 03 9d 02 0e ff"
        }
        coord._message_timestamps[(CIRCUIT_VWZIO, "secondarycircuitstatus")] = 200.0
        coord._message_timestamps[(CIRCUIT_VWZIO, "secondarycircuitstatusstandby")] = (
            100.0
        )
        self.assertEqual(sensor.native_value, "evu_lock_pv_boost")
        self.assertEqual((sensor.extra_state_attributes or {})["sg_ready_state"], 4)

    def test_optional_eu_data_act_sensors_register_optional_polling(self) -> None:
        """Verify disabled-by-default EU Data Act sensors register on-demand polling when enabled."""
        import asyncio
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_HMUX0,
            CIRCUIT_VWZIO,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_opt_eu_data_act"
        entry.data = {}
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)
        descs = {d.key: d for d in SENSOR_DESCRIPTIONS}

        for key, expected_msg in (
            ("hw_scop_hc_month", "RunDataScopHcMonth"),
            ("hw_scop_hc_total", "RunDataScopHcTotal"),
            ("hw_scop_hwc_month", "RunDataScopHwcMonth"),
            ("hw_scop_hwc_total", "RunDataScopHwcTotal"),
        ):
            ent = SaunierGeniaSensor(coord, descs[key])
            ent.hass = hass
            asyncio.run(ent.async_added_to_hass())
            self.assertIn((CIRCUIT_HMUX0, expected_msg), coord._optional_poll_counts)

        # Monthly SCOP sensors also register their HMU00 Cop*Month fallback and filter by active circuit
        self.assertIn((CIRCUIT_HMUX0, "CopHcMonth"), coord._optional_poll_counts)
        self.assertIn((CIRCUIT_HMUX0, "CopHwcMonth"), coord._optional_poll_counts)
        coord._active_outdoor_circuit = CIRCUIT_HMUX0
        self.assertFalse(
            coord._is_unsupported_optional_outdoor_message(
                CIRCUIT_HMUX0, "RunDataScopHcMonth"
            )
        )
        self.assertTrue(
            coord._is_unsupported_optional_outdoor_message(CIRCUIT_HMUX0, "CopHcMonth")
        )
        coord._active_outdoor_circuit = "hmu"
        self.assertTrue(
            coord._is_unsupported_optional_outdoor_message(
                CIRCUIT_HMUX0, "RunDataScopHcMonth"
            )
        )
        self.assertFalse(
            coord._is_unsupported_optional_outdoor_message(CIRCUIT_HMUX0, "CopHcMonth")
        )

        backup_ent = SaunierGeniaSensor(coord, descs["backup_heater_power"])
        backup_ent.hass = hass
        asyncio.run(backup_ent.async_added_to_hass())
        self.assertIn(
            (CIRCUIT_VWZIO, "RunDataBackupHeaterPower"),
            coord._optional_live_poll_counts,
        )

        # Disabled-by-default GlobalSystemOff switch also registers 6h optional polling when enabled
        from custom_components.arotherm_genia_ebusd.const import CIRCUIT_BASS3
        from custom_components.arotherm_genia_ebusd.switch import (
            STANDARD_SWITCH_DESCRIPTIONS,
            SaunierGeniaStandardSwitch,
        )

        gso_desc = next(
            d for d in STANDARD_SWITCH_DESCRIPTIONS if d.key == "global_system_off"
        )
        gso_ent = SaunierGeniaStandardSwitch(coord, gso_desc)
        gso_ent.hass = hass
        asyncio.run(gso_ent.async_added_to_hass())
        self.assertIn((CIRCUIT_BASS3, "GlobalSystemOff"), coord._optional_poll_counts)

    def test_cooling_hours_maintenance_date_scop_fallback_and_safety_binary_sensors(
        self,
    ) -> None:
        """Verify stats_cooling_hours, maintenance_date, HMU CopHcMonth/CopHwcMonth fallback, four_way_valve, and high_pressure_cutout."""
        from datetime import date
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            BINARY_SENSOR_DESCRIPTIONS,
            SaunierGeniaBinarySensor,
        )
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            CIRCUIT_HMUX0,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_diag_entities"
        entry.data = {}
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)

        descs = {d.key: d for d in SENSOR_DESCRIPTIONS}
        bdescs = {d.key: d for d in BINARY_SENSOR_DESCRIPTIONS}

        # 1. stats_cooling_hours (integer diagnostic counter)
        coord._state[(CIRCUIT_HMUX0, "RunStatsCoolingHours")] = {"value": 246}
        self.assertEqual(
            SaunierGeniaSensor(coord, descs["stats_cooling_hours"]).native_value, 246
        )

        # 2. hw_scop_hc_month & hw_scop_hwc_month fall back to CopHcMonth / CopHwcMonth on HMU00
        coord._state[(CIRCUIT_HMUX0, "CopHcMonth")] = {"value": 5.3}
        coord._state[(CIRCUIT_HMUX0, "CopHwcMonth")] = {"value": 2.8}
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, descs["hw_scop_hc_month"]).native_value, 5.3
        )
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, descs["hw_scop_hwc_month"]).native_value, 2.8
        )
        # Primary RunDataScop* takes precedence when present
        coord._state[(CIRCUIT_HMUX0, "RunDataScopHcMonth")] = {"value": 4.9}
        self.assertAlmostEqual(
            SaunierGeniaSensor(coord, descs["hw_scop_hc_month"]).native_value, 4.9
        )

        # 3. maintenance_date parsing (DD.MM.YYYY, YYYY-MM-DD, invalid) + maintenance_due attribute
        coord._state[(CIRCUIT_BASS3, "MaintenanceDate")] = {"value": "29.01.2027"}
        coord._state[(CIRCUIT_BASS3, "MaintenanceDue")] = {"value": "no"}
        maint_sensor = SaunierGeniaSensor(coord, descs["maintenance_date"])
        self.assertEqual(maint_sensor.native_value, date(2027, 1, 29))
        maint_bin = SaunierGeniaBinarySensor(coord, bdescs["maintenance_due"])
        self.assertFalse(maint_bin.is_on)
        self.assertEqual(
            maint_bin.extra_state_attributes, {"next_maintenance_date": "29.01.2027"}
        )

        coord._state[(CIRCUIT_BASS3, "MaintenanceDate")] = {"value": "2028-03-15"}
        self.assertEqual(maint_sensor.native_value, date(2028, 3, 15))
        coord._state[(CIRCUIT_BASS3, "MaintenanceDate")] = {"value": "00.00.0000"}
        self.assertIsNone(maint_sensor.native_value)

        # 4. four_way_valve binary sensor
        valve_bin = SaunierGeniaBinarySensor(coord, bdescs["four_way_valve"])
        self.assertIsNone(valve_bin.is_on)
        coord._state[(CIRCUIT_HMUX0, "RunDataFourWayValve")] = {"value": "off"}
        self.assertFalse(valve_bin.is_on)
        coord._state[(CIRCUIT_HMUX0, "RunDataFourWayValve")] = {"value": "on"}
        self.assertTrue(valve_bin.is_on)

        # 5. high_pressure_cutout binary sensor (NC polarity: 1/yes = closed/OK -> False; 0/no = open/Problem -> True)
        hp_bin = SaunierGeniaBinarySensor(coord, bdescs["high_pressure_cutout"])
        self.assertIsNone(hp_bin.is_on)
        coord._state[(CIRCUIT_HMUX0, "RunDataHighPressureSwitch")] = {"value": "yes"}
        self.assertFalse(hp_bin.is_on)
        coord._state[(CIRCUIT_HMUX0, "RunDataHighPressureSwitch")] = {"value": 1}
        self.assertFalse(hp_bin.is_on)
        coord._state[(CIRCUIT_HMUX0, "RunDataHighPressureSwitch")] = {"value": "no"}
        self.assertTrue(hp_bin.is_on)
        coord._state[(CIRCUIT_HMUX0, "RunDataHighPressureSwitch")] = {"value": 0}
        self.assertTrue(hp_bin.is_on)

        # 6. outside_temp_avg uses broadcast/OutsideTempAvg (b516/04) as passive fallback
        #    and prioritizes bass3/OutsideTempAvg when present
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BROADCAST,
            HMU_STATUS_CODES,
        )

        self.assertIn("current_limit_active", HMU_STATUS_CODES)
        self.assertIn("current_limt_active", HMU_STATUS_CODES)

        avg_sensor = SaunierGeniaSensor(coord, descs["outside_temp_avg"])
        self.assertIn((CIRCUIT_BROADCAST, "OutsideTempAvg"), avg_sensor._subscriptions)
        self.assertIsNone(avg_sensor.native_value)
        coord._state[(CIRCUIT_BROADCAST, "OutsideTempAvg")] = {"temp": 8.4}
        self.assertEqual(avg_sensor.native_value, 8.4)
        coord._state[(CIRCUIT_BASS3, "OutsideTempAvg")] = {"value": 9.1}
        self.assertEqual(avg_sensor.native_value, 9.1)

    def test_vwzio_secondary_circuit_decoded_pump_and_valve_modes(self) -> None:
        """Verify decoded SecondaryCircuitStatus pump_mode/valve_mode overrides Status01 off."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            BINARY_SENSOR_DESCRIPTIONS,
            SaunierGeniaBinarySensor,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor

        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_vwzio_secondary_decoded"
        entry.data = {}
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)

        descs = {d.key: d for d in SENSOR_DESCRIPTIONS}
        bdescs = {d.key: d for d in BINARY_SENSOR_DESCRIPTIONS}

        status_ent = SaunierGeniaSensor(coord, descs["vwzio_secondary_circuit_status"])
        hwc_ent = SaunierGeniaSensor(coord, descs["vwzio_secondary_circuit_hwc"])
        pump_bin = SaunierGeniaBinarySensor(coord, bdescs["vwzio_secondary_pump"])
        valve_bin = SaunierGeniaBinarySensor(coord, bdescs["vwzio_hwc_valve"])

        # Subscriptions include SecondaryCircuitStatus on all four entities
        self.assertIn(
            (CIRCUIT_VWZIO, "SecondaryCircuitStatus"), status_ent._subscriptions
        )
        self.assertIn((CIRCUIT_VWZIO, "SecondaryCircuitStatus"), hwc_ent._subscriptions)
        self.assertIn(
            (CIRCUIT_VWZIO, "SecondaryCircuitStatus"), pump_bin._subscriptions
        )
        self.assertIn(
            (CIRCUIT_VWZIO, "SecondaryCircuitStatus"), valve_bin._subscriptions
        )

        # Unhydrated returns None for the two new binary sensors
        self.assertIsNone(pump_bin.is_on)
        self.assertIsNone(valve_bin.is_on)

        # Real VWZIO hardware always reports Status01.pumpstate == "off"
        coord._state[(CIRCUIT_VWZIO, "Status01")] = {"pumpstate": "off"}

        # 1. Standby (pump_mode=0, valve_mode=1)
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
            "pump_mode": 0,
            "valve_mode": 1,
        }
        self.assertEqual(status_ent.native_value, "standby")
        self.assertEqual(hwc_ent.native_value, "standby")
        self.assertFalse(pump_bin.is_on)
        self.assertFalse(valve_bin.is_on)
        self.assertEqual(
            pump_bin.extra_state_attributes,
            {"pump_mode": 0, "dhw_circulation_pump_active": False},
        )
        self.assertEqual(
            valve_bin.extra_state_attributes,
            {"valve_mode": 1, "valve_position": "heating"},
        )

        # 2. DHW circulation pump only (pump_mode=2 -> bit0=0, bit1=1, valve_mode=1)
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
            "pump_mode": 2,
            "valve_mode": 1,
        }
        self.assertEqual(status_ent.native_value, "standby")
        self.assertEqual(hwc_ent.native_value, "standby")
        self.assertFalse(pump_bin.is_on)
        self.assertFalse(valve_bin.is_on)
        self.assertTrue(
            (pump_bin.extra_state_attributes or {})["dhw_circulation_pump_active"]
        )

        # 3. Secondary pump active in heating (pump_mode=1, valve_mode=1)
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
            "pump_mode": 1,
            "valve_mode": 1,
        }
        self.assertEqual(status_ent.native_value, "heating")
        self.assertEqual(hwc_ent.native_value, "standby")
        self.assertTrue(pump_bin.is_on)
        self.assertFalse(valve_bin.is_on)
        attrs = status_ent.extra_state_attributes or {}
        self.assertEqual(attrs["pump_mode"], 1)
        self.assertEqual(attrs["valve_mode"], 1)
        self.assertTrue(attrs["secondary_pump_active"])
        self.assertFalse(attrs["dhw_circulation_pump_active"])
        self.assertEqual(attrs["valve_position"], "heating")

        # 4a. Regression #40: CoolingReleaseStatus='on' in winter with heating active
        #     must stay 'heating' (never falsely report 'cooling').
        coord._state[(CIRCUIT_BASS3, "CoolingReleaseStatus")] = {"value": "on"}
        coord._state[(CIRCUIT_BASS3, "Z1OpModeCooling")] = {"value": "off"}
        coord._state[(CIRCUIT_BASS3, "SystemOperatingState")] = {"value": "heating"}
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
            "pump_mode": 3,
            "valve_mode": 1,
        }
        self.assertEqual(status_ent.native_value, "heating")
        self.assertTrue(pump_bin.is_on)
        self.assertTrue(
            (status_ent.extra_state_attributes or {})["dhw_circulation_pump_active"]
        )

        # 4b. Active summer cooling (SystemOperatingState='cooling' or broadcast CoolingStatus='on')
        coord._state[(CIRCUIT_BASS3, "SystemOperatingState")] = {"value": "cooling"}
        self.assertEqual(status_ent.native_value, "cooling")
        coord._state.pop((CIRCUIT_BASS3, "SystemOperatingState"), None)
        coord._state[("broadcast", "CoolingStatus")] = {"status": "on"}
        self.assertEqual(status_ent.native_value, "cooling")
        coord._state.pop(("broadcast", "CoolingStatus"), None)

        # 5. DHW 3-way diverter valve active (pump_mode=2, valve_mode=2)
        coord._state[(CIRCUIT_BASS3, "CoolingReleaseStatus")] = {"value": "off"}
        coord._state[(CIRCUIT_VWZIO, "SecondaryCircuitStatus")] = {
            "pump_mode": 2,
            "valve_mode": 2,
        }
        self.assertEqual(status_ent.native_value, "dhw")
        self.assertEqual(hwc_ent.native_value, "dhw")
        self.assertFalse(pump_bin.is_on)
        self.assertTrue(valve_bin.is_on)
        self.assertEqual(
            valve_bin.extra_state_attributes,
            {"valve_mode": 2, "valve_position": "dhw"},
        )
        self.assertEqual(
            (hwc_ent.extra_state_attributes or {})["valve_position"], "dhw"
        )

    def test_issue41_low_pressure_and_hmu_status_s91_s278(self) -> None:
        """Verify refrigerant_low_pressure optional sensor and S.91/S.278 status codes."""
        from unittest.mock import MagicMock

        from custom_components.arotherm_genia_ebusd.const import (
            HMU_FAULT_STATUS_CODES,
            HMU_STATUS_CODES,
            OPTIONAL_OUTDOOR_LIVE_MESSAGES,
        )
        from custom_components.arotherm_genia_ebusd.coordinator import (
            SaunierGeniaCoordinator,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor

        self.assertIn("service_message_demo_mode", HMU_STATUS_CODES)
        self.assertNotIn("service_message_demo_mode", HMU_FAULT_STATUS_CODES)
        self.assertIn("building_circuit_flow_temp_too_high", HMU_STATUS_CODES)
        self.assertIn("building_circuit_flow_temp_too_high", HMU_FAULT_STATUS_CODES)
        self.assertIn("RunDataLowPressure", OPTIONAL_OUTDOOR_LIVE_MESSAGES)

        desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "refrigerant_low_pressure"
        )
        self.assertFalse(desc.entity_registry_enabled_default)
        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_low_pressure"
        entry.data = {}
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)
        ent = SaunierGeniaSensor(coord, desc)
        self.assertIsNone(ent.native_value)
        coord._state[(CIRCUIT_HMUX0, "RunDataLowPressure")] = {"value": 4.60}
        self.assertAlmostEqual(ent.native_value, 4.60)


if __name__ == "__main__":
    unittest.main()
