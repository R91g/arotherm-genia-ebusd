"""Unit tests for Multi-Zone (Zones 1-3) and VR 71 / FM5 mixer module support."""

from __future__ import annotations

import asyncio
import os
import re
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.components.climate import HVACAction, HVACMode

from custom_components.arotherm_genia_ebusd.binary_sensor import (
    _check_active_fault,
    _evaluate_system_health,
)
from custom_components.arotherm_genia_ebusd.binary_sensor import (
    async_setup_entry as async_setup_binary_sensors,
)
from custom_components.arotherm_genia_ebusd.calendar import (
    async_setup_entry as async_setup_calendars,
)
from custom_components.arotherm_genia_ebusd.climate import (
    SaunierGeniaZoneClimate,
)
from custom_components.arotherm_genia_ebusd.climate import (
    async_setup_entry as async_setup_climate,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BASS3,
    CIRCUIT_HMUX0,
    CIRCUIT_NETX3,
    CIRCUIT_VR71,
    CONF_HAS_VR70,
    CONF_HEATING_CIRCUITS,
    CONF_MANUFACTURER,
    CONF_MIXER_MODULE,
    CONF_MQTT_PREFIX,
    DEVICE_MIXER_MODULE,
    DOMAIN,
    MANUFACTURER_VAILLANT,
    MIXER_MODULE_NONE,
    MIXER_MODULE_VR70,
    MIXER_MODULE_VR71,
    resolve_heating_circuits,
    resolve_mixer_module,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.ebusd_tcp import parse_ebusd_info_hardware
from custom_components.arotherm_genia_ebusd.entity import build_device_info
from custom_components.arotherm_genia_ebusd.number import (
    async_setup_entry as async_setup_numbers,
)
from custom_components.arotherm_genia_ebusd.select import (
    async_setup_entry as async_setup_selects,
)
from custom_components.arotherm_genia_ebusd.sensor import (
    async_setup_entry as async_setup_sensors,
)
from custom_components.arotherm_genia_ebusd.switch import (
    async_setup_entry as async_setup_switches,
)
from custom_components.arotherm_genia_ebusd.time_programs import (
    async_handle_read_time_program,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CSV_DIR = REPO_ROOT / "ebusd-configuration" / "vaillant"


def _make_entry(
    *,
    heating_circuits: int = 1,
    mixer_module: str | None = None,
    has_vr70: bool | None = None,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "test_entry_mz"
    data: dict[str, Any] = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
        CONF_HEATING_CIRCUITS: heating_circuits,
    }
    if mixer_module is not None:
        data[CONF_MIXER_MODULE] = mixer_module
    if has_vr70 is not None:
        data[CONF_HAS_VR70] = has_vr70
    entry.data = data
    entry.options = {}
    return entry


def _make_hass_and_coord(entry: MagicMock) -> tuple[MagicMock, SaunierGeniaCoordinator]:
    hass = MagicMock()
    hass.data = {}
    hass.async_create_background_task = MagicMock(
        side_effect=lambda coro, name=None: coro.close()
    )
    coord = SaunierGeniaCoordinator(hass, entry)
    coord._state[(CIRCUIT_HMUX0, "status01")] = {"temp1": 35.0}
    hass.data[DOMAIN] = {entry.entry_id: coord}
    return hass, coord


class TestMultiZoneAndVr71(unittest.TestCase):
    """Verify multi-zone (1-3 circuits), VR 71 support, and zero single-zone regression."""

    def test_config_resolvers_and_legacy_vr70_migration(self) -> None:
        """Legacy has_vr70=True migrates transparently to vr_70; invalid inputs fall back safely."""
        self.assertEqual(resolve_mixer_module({}), MIXER_MODULE_NONE)
        self.assertEqual(resolve_mixer_module({CONF_HAS_VR70: True}), MIXER_MODULE_VR70)
        self.assertEqual(
            resolve_mixer_module(
                {CONF_HAS_VR70: True, CONF_MIXER_MODULE: MIXER_MODULE_VR71}
            ),
            MIXER_MODULE_VR71,
        )
        self.assertEqual(resolve_heating_circuits({}), 1)
        self.assertEqual(resolve_heating_circuits({CONF_HEATING_CIRCUITS: "2"}), 2)
        self.assertEqual(resolve_heating_circuits({CONF_HEATING_CIRCUITS: 3}), 3)
        self.assertEqual(resolve_heating_circuits({CONF_HEATING_CIRCUITS: 99}), 1)
        self.assertEqual(resolve_heating_circuits({CONF_HEATING_CIRCUITS: True}), 1)

    def test_single_zone_has_zero_secondary_entities_and_zero_z2_hydration(
        self,
    ) -> None:
        """heating_circuits=1, mixer_module=none must create zero Z2/Z3/VR70/VR71 entities or /get traffic."""
        entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
        hass, coord = _make_hass_and_coord(entry)

        added: dict[str, list[Any]] = {}
        for name, setup_fn in [
            ("climate", async_setup_climate),
            ("select", async_setup_selects),
            ("switch", async_setup_switches),
            ("number", async_setup_numbers),
            ("sensor", async_setup_sensors),
            ("binary_sensor", async_setup_binary_sensors),
            ("calendar", async_setup_calendars),
        ]:
            bucket: list[Any] = []
            asyncio.run(setup_fn(hass, entry, bucket.extend))
            added[name] = bucket

        self.assertEqual(len(added["climate"]), 1)
        self.assertEqual(len(added["calendar"]), 5)
        for platform_name, entities in added.items():
            for ent in entities:
                uid = str(getattr(ent, "unique_id", "")).lower()
                self.assertNotIn(
                    "zone_2", uid, f"Unexpected Z2 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "zone_3", uid, f"Unexpected Z3 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "hc2", uid, f"Unexpected HC2 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "hc3", uid, f"Unexpected HC3 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "z2", uid, f"Unexpected Z2 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "z3", uid, f"Unexpected Z3 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "vr_70", uid, f"Unexpected VR70 entity in {platform_name}: {uid}"
                )
                self.assertNotIn(
                    "vr_71", uid, f"Unexpected VR71 entity in {platform_name}: {uid}"
                )

        # Verify initial hydration queue never includes Z2/Z3/VR71 when heating_circuits=1
        queued: list[tuple[str, str]] = []
        coord._async_run_hydration_queue = MagicMock(  # type: ignore[method-assign]
            side_effect=lambda msgs: (queued.extend(msgs), AsyncMock()())[1]
        )
        coord._async_start_initial_hydration(MagicMock())
        for circuit, msg in queued:
            self.assertNotEqual(circuit, CIRCUIT_VR71)
            self.assertFalse(
                msg.startswith(("Z2", "Z3", "Hc2", "Hc3")),
                f"Single-zone hydration must never queue {circuit}/{msg}",
            )

    def test_multi_zone_2_and_3_entity_gating_and_hydration(self) -> None:
        """Enabling 2 or 3 heating circuits creates matching Zone 2/3 entities and queues their hydration."""
        for zones, expected_climates, expected_calendars in ((2, 2, 7), (3, 3, 9)):
            entry = _make_entry(heating_circuits=zones, mixer_module=MIXER_MODULE_VR71)
            hass, coord = _make_hass_and_coord(entry)

            climates: list[Any] = []
            calendars: list[Any] = []
            sensors: list[Any] = []
            binaries: list[Any] = []
            asyncio.run(async_setup_climate(hass, entry, climates.extend))
            asyncio.run(async_setup_calendars(hass, entry, calendars.extend))
            asyncio.run(async_setup_sensors(hass, entry, sensors.extend))
            asyncio.run(async_setup_binary_sensors(hass, entry, binaries.extend))

            self.assertEqual(len(climates), expected_climates)
            self.assertEqual(len(calendars), expected_calendars)

            sensor_uids = {str(s.unique_id) for s in sensors}
            self.assertIn(f"{entry.entry_id}_bass3_hc2flowtemp_value", sensor_uids)
            self.assertIn(f"{entry.entry_id}_vr_71_sensordata1_s1", sensor_uids)
            self.assertIn(f"{entry.entry_id}_vr_71_currenterror_error", sensor_uids)
            if zones == 2:
                self.assertNotIn(
                    f"{entry.entry_id}_bass3_hc3flowtemp_value", sensor_uids
                )
            else:
                self.assertIn(f"{entry.entry_id}_bass3_hc3flowtemp_value", sensor_uids)

            bin_uids = {str(b.unique_id) for b in binaries}
            self.assertIn(f"{entry.entry_id}_binary_vr_71_mc1operation_pump", bin_uids)
            self.assertIn(f"{entry.entry_id}_binary_vr_71_mc3operation_pump", bin_uids)
            self.assertIn(
                f"{entry.entry_id}_binary_bass3_hc2pumpstatus_value", bin_uids
            )

            queued: list[tuple[str, str]] = []
            coord._async_run_hydration_queue = MagicMock(  # type: ignore[method-assign]
                side_effect=lambda msgs, q=queued: (q.extend(msgs), AsyncMock()())[1]
            )
            coord._async_start_initial_hydration(MagicMock())
            self.assertIn((CIRCUIT_BASS3, "Hc2CircuitType"), queued)
            self.assertIn((CIRCUIT_BASS3, "Z2Timer_Slots"), queued)
            self.assertIn((CIRCUIT_VR71, "SensorData1"), queued)
            self.assertIn((CIRCUIT_VR71, "SensorData2"), queued)
            if zones == 2:
                self.assertNotIn((CIRCUIT_BASS3, "Hc3CircuitType"), queued)
            else:
                self.assertIn((CIRCUIT_BASS3, "Hc3CircuitType"), queued)

    def test_zone2_climate_decoupling_cooling_lock_and_quick_veto(self) -> None:
        """Zone 2 does not leak Z1 NETX3 temp, keeps Lock 1 open while Z1 cools, and writes Z2 quick veto."""
        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)
        coord.async_write_parameter = AsyncMock(return_value=True)

        # NETX3 has Zone 1 room temp, Z2RoomTemp is absent (weather-compensated zone)
        coord._state[(CIRCUIT_NETX3, "roomtempdial")] = {"temp": 21.5}
        coord._state[(CIRCUIT_BASS3, "z1opmodecooling")] = {"value": "day"}
        coord._state[(CIRCUIT_BASS3, "z2opmode")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "z2heatingstate")] = {"value": "off"}
        coord._state[(CIRCUIT_BASS3, "hc2pumpstatus")] = {"value": 0}
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "heating"}
        coord._state[(CIRCUIT_BASS3, "coolingstartdate")] = {
            "day": 1,
            "month": 1,
            "year": 26,
        }
        coord._state[(CIRCUIT_BASS3, "coolingenddate")] = {
            "day": 1,
            "month": 1,
            "year": 99,
        }

        z2 = SaunierGeniaZoneClimate(coord, zone=2)
        z2.async_write_ha_state = MagicMock()
        self.assertIsNone(z2.native_current_temperature)
        self.assertEqual(z2.hvac_mode, HVACMode.HEAT)
        self.assertEqual(z2.hvac_action, HVACAction.IDLE)

        # Turning Zone 2 OFF must NOT close global Cooling Lock 1 while Zone 1 is cooling!
        asyncio.run(z2.async_set_hvac_mode(HVACMode.OFF))
        written_msgs = [
            call.args[1] for call in coord.async_write_parameter.await_args_list
        ]
        self.assertIn("Z2OpMode", written_msgs)
        self.assertIn("Z2OpModeCooling", written_msgs)
        self.assertNotIn("CoolingStartDate", written_msgs)
        self.assertNotIn("CoolingEndDate", written_msgs)

        # Zone 2 Quick Veto writes Z2QuickVetoTemp, Z2QuickVetoDuration, and Z2SFMode=veto
        coord.async_write_parameter.reset_mock()
        asyncio.run(
            coord.async_set_zone_quick_veto(zone=2, temperature=22.5, duration=2.0)
        )
        writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertIn(("Z2QuickVetoTemp", 22.5), writes)
        self.assertIn(("Z2QuickVetoDuration", 2.0), writes)
        self.assertIn(("Z2SFMode", "veto"), writes)

    def test_bushvin_vr71_info_detection_device_info_and_fault_propagation(
        self,
    ) -> None:
        """Real Issue #27 ebusctl info detects VR_71 on address 26, DeviceInfo, and faults."""
        bushvin_info = [
            "version: ebusd 26.1.26.1",
            "signal: acquired",
            'address 08: slave #11, scanned "MF=Vaillant;ID=HMUX0;SW=0502;HW=0504", loaded "vaillant/08.hmux0.csv"',
            'address 15: slave #2, scanned "MF=Vaillant;ID=BASV3;SW=0708;HW=4304", loaded "vaillant/15.basv3.csv"',
            'address 26: slave, scanned "MF=Vaillant;ID=VR_71;SW=0201;HW=0503", loaded "vaillant/26.vr_71.csv"',
            'address 76: slave #9, scanned "MF=Vaillant;ID=VWZIO;SW=0502;HW=0504", loaded "vaillant/76.vwzio.HW0504.csv"',
        ]
        hw = parse_ebusd_info_hardware(bushvin_info, ("ebus.home", 8888))
        self.assertEqual(hw.manufacturer, MANUFACTURER_VAILLANT)
        self.assertFalse(hw.has_vr70)
        self.assertTrue(hw.has_vr71)
        self.assertEqual(hw.mixer_module, MIXER_MODULE_VR71)

        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)
        coord._async_apply_scan_device_info(
            "26", detected_id="VR_71", detected_sw="0201", detected_hw="0503"
        )
        dev_info = build_device_info(coord, DEVICE_MIXER_MODULE)
        self.assertIn("VR 71", dev_info["name"])
        self.assertIn("26.vr_71", dev_info["model"])
        self.assertEqual(dev_info["sw_version"], "0201")
        self.assertEqual(dev_info["hw_version"], "0503")

        # VR 71 Currenterror propagates into active_fault and system_health_alert
        coord._state[(CIRCUIT_VR71, "currenterror")] = {"error": "42"}
        self.assertTrue(_check_active_fault(coord))
        alert, attrs = _evaluate_system_health(coord)
        self.assertTrue(alert)
        self.assertIn("mixer_module_fault", attrs["alerts"])
        self.assertEqual(attrs["mixer_module_error"], "42")

    def test_z2_time_program_enabled_when_multi_zone_active(self) -> None:
        """read_time_program reads Z2Timer when heating_circuits >= 2."""
        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        hass, coord = _make_hass_and_coord(entry)
        coord._state[(CIRCUIT_BASS3, "z2timer_slots")] = {
            "mon": 1,
            "tue": 0,
            "wed": 0,
            "thu": 0,
            "fri": 0,
            "sat": 0,
            "sun": 0,
        }
        coord._state[(CIRCUIT_BASS3, "z2timer_monday")] = {
            "from_hour": 7,
            "from_min": 0,
            "to_hour": 22,
            "to_min": 0,
            "temp": 20.5,
        }
        res = asyncio.run(async_handle_read_time_program(hass, "Z2Timer"))
        self.assertEqual(res["program"], "Z2Timer")
        self.assertTrue(res["temperature"])
        self.assertEqual(len(res["days"]["monday"]), 1)
        self.assertEqual(res["days"]["monday"][0]["temperature"], 20.5)

    def test_secondary_zone_csv_registers_have_zero_auto_polling(self) -> None:
        """All Hc2/Hc3/Z2/Z3/26.vr_71 definitions must use r;u / u / uw / w with zero poll priorities."""
        text = (CSV_DIR / "15.basv3.csv").read_text(encoding="utf-8")
        for line in text.splitlines():
            if not line or line.startswith(("#", "*", "type,")):
                continue
            parts = line.split(",")
            if len(parts) < 4:
                continue
            msg_type, name = parts[0].strip(), parts[3].strip()
            if name.startswith(("Hc2", "Hc3", "Z2", "Z3")):
                self.assertIsNone(
                    re.match(r"^r[1-9]", msg_type),
                    f"Secondary zone register {name} must not have auto-polling priority ({msg_type})",
                )

        vr71_text = (CSV_DIR / "26.vr_71.csv").read_text(encoding="utf-8")
        self.assertIn("r;u,,,SensorData1,", vr71_text)
        self.assertIn("r;u,,,SensorData2,", vr71_text)
        self.assertIn("uw,,,Mc3Operation,", vr71_text)
        for line in vr71_text.splitlines():
            if line and not line.startswith(("#", "*", "type,")):
                self.assertIsNone(re.match(r"^r[1-9]", line.split(",")[0].strip()))


if __name__ == "__main__":
    unittest.main()
