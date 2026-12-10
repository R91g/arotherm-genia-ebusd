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

    def test_vr71_disconnected_ntc_probes_and_numeric_sensor_fallback(self) -> None:
        """Disconnected VR 71 NTC probes ('cutoff', '-', 'null', rail sentinels) return None, never raw strings."""
        from custom_components.arotherm_genia_ebusd.const import CIRCUIT_GLOBAL
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)

        by_key = {d.key: d for d in SENSOR_DESCRIPTIONS}
        coord._state[(CIRCUIT_VR71, "SensorData1")] = {
            "s1": 48.5,
            "s2": "cutoff",
            "s3": "-",
            "s4": None,
            "s5": "85.0;cutoff",
            "s6": "41.25;ok",
            "s7": -60.0,
        }
        coord._state[(CIRCUIT_VR71, "SensorData2")] = {
            "s8": 32.1,
            "s9": "circuit",
            "s10": "null",
            "s11": 180.0,
            "s12": 29.0,
            "s12_status": "cutoff",
            "sx": -2048.0,
        }

        self.assertEqual(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s1"]).native_value, 48.5
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s2"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s3"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s4"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s5"]).native_value
        )
        self.assertEqual(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s6"]).native_value, 41.25
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s7"]).native_value
        )
        self.assertEqual(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s8"]).native_value, 32.1
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s9"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s10"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s11"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_s12"]).native_value
        )
        self.assertIsNone(
            SaunierGeniaSensor(coord, by_key["vr71_sensor_sx"]).native_value
        )

        # Generic numeric sensors without value_fn must also return None instead of raw string
        for invalid_raw in ("cutoff", "-", "null"):
            coord._state[(CIRCUIT_BASS3, "Hc2FlowTemp")] = {"value": invalid_raw}
            self.assertIsNone(
                SaunierGeniaSensor(coord, by_key["hc2_flow_temp"]).native_value
            )
            coord._state[(CIRCUIT_BASS3, "Hc2HeatCurveAdaption")] = {
                "value": invalid_raw
            }
            self.assertIsNone(
                SaunierGeniaSensor(
                    coord, by_key["hc2_heat_curve_adaptation"]
                ).native_value
            )

        # Plain non-numeric diagnostic string sensors continue returning raw string
        coord._state[(CIRCUIT_GLOBAL, "version")] = {"value": "ebusd 26.1"}
        self.assertEqual(
            SaunierGeniaSensor(coord, by_key["ebusd_version"]).native_value,
            "ebusd 26.1",
        )

    def test_zone2_and_zone3_heating_quick_veto_restores_off_on_cancel_and_expiry(
        self,
    ) -> None:
        """Z2/Z3 heating Quick Veto started from 'off' restores Z{n}OpMode='off' on cancel and hardware expiry."""
        entry = _make_entry(heating_circuits=3, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)
        coord.async_write_parameter = AsyncMock(return_value=True)
        coord._async_save_store = AsyncMock()  # type: ignore[method-assign]
        coord._async_clear_store = AsyncMock()  # type: ignore[method-assign]

        # 1. Zone 2 starts from Z2OpMode='off', cancels explicitly -> restores Z2OpMode='off'
        coord._state[(CIRCUIT_BASS3, "Z2OpMode")] = {"value": "off"}
        coord._state[(CIRCUIT_BASS3, "Z2ManualTemp")] = {"value": 21.0}
        coord._state[(CIRCUIT_BASS3, "Z2Status")] = {"value": "off"}
        asyncio.run(coord.async_set_zone_quick_veto(zone=2, duration=1.5))

        writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertEqual(
            writes,
            [
                ("Z2OpMode", "auto"),
                ("Z2QuickVetoTemp", 21.0),
                ("Z2QuickVetoDuration", 1.5),
                ("Z2SFMode", "veto"),
            ],
        )
        self.assertEqual(coord._z_pre_veto_opmode[2], "off")
        self.assertIsNotNone(coord._z_heating_veto_end_time[2])
        coord._async_save_store.assert_awaited_once()

        coord._state[(CIRCUIT_BASS3, "Z2Status")] = {"value": "veto"}
        coord.async_write_parameter.reset_mock()
        asyncio.run(coord.async_cancel_zone_quick_veto(zone=2))
        cancel_writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertEqual(cancel_writes, [("Z2SFMode", "auto"), ("Z2OpMode", "off")])
        self.assertIsNone(coord._z_pre_veto_opmode[2])
        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z2Status", "value"), "off")

        # 2. Zone 3 starts from Z3OpMode='off', hardware countdown expires (Z3SFMode -> 'auto') -> restores Z3OpMode='off'
        coord._state[(CIRCUIT_BASS3, "Z3OpMode")] = {"value": "off"}
        coord._state[(CIRCUIT_BASS3, "Z3ManualTemp")] = {"value": 20.5}
        asyncio.run(
            coord.async_set_zone_quick_veto(zone=3, temperature=22.0, duration=1.0)
        )
        self.assertEqual(coord._z_pre_veto_opmode[3], "off")

        coord.async_write_parameter.reset_mock()
        coord._state[(CIRCUIT_BASS3, "Z3OpMode")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "Z3Status")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "Z3SFMode")] = {"value": "auto"}

        scheduled_coros: list[Any] = []
        coord.hass.async_create_task = MagicMock(
            side_effect=lambda coro: scheduled_coros.append(coro)
        )
        coord._async_check_quick_veto_restoration(trigger_msg="z3sfmode", zone=3)
        for coro in scheduled_coros:
            asyncio.run(coro)

        exp_writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertEqual(exp_writes, [("Z3OpMode", "off")])
        self.assertIsNone(coord._z_pre_veto_opmode[3])
        asyncio.run(coord.async_unload())

    def test_zone2_cooling_quick_veto_preset_boost_auto_temp_and_hc_cooling_guard(
        self,
    ) -> None:
        """Zone 2 PRESET_BOOST and auto setpoint adjustment use cooling Quick Veto; Hc2CoolingEnabled='off' blocks cooling."""
        from custom_components.arotherm_genia_ebusd.const import (
            PRESET_BOOST,
            PRESET_COMFORT,
        )

        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)
        coord.async_write_parameter = AsyncMock(return_value=True)
        coord._async_save_store = AsyncMock()  # type: ignore[method-assign]
        coord._async_clear_store = AsyncMock()  # type: ignore[method-assign]

        # Hc2CoolingEnabled='off' prevents radiator circuit from showing active cooling
        coord._state[(CIRCUIT_BASS3, "Z2OpMode")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "Z2OpModeCooling")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "CoolingReleaseStatus")] = {"value": "on"}
        coord._state[(CIRCUIT_BASS3, "Hc2CoolingEnabled")] = {"value": "off"}
        self.assertFalse(coord.is_cooling_active(zone=2))

        # Enable cooling on Hc2 -> Zone 2 is actively cooling in scheduled ('auto') mode
        coord._state[(CIRCUIT_BASS3, "Hc2CoolingEnabled")] = {"value": "on"}
        coord._state[(CIRCUIT_BASS3, "Z2CoolingManualTemp")] = {"value": 24.0}
        coord._state[(CIRCUIT_BASS3, "Z2CoolingTempDesired")] = {"value": 24.0}
        coord._state[(CIRCUIT_BASS3, "Z2QuickVetoDuration")] = {"value": 2.0}
        self.assertTrue(coord.is_cooling_active(zone=2))

        z2 = SaunierGeniaZoneClimate(coord, zone=2)
        z2.async_write_ha_state = MagicMock()
        self.assertEqual(z2.hvac_mode, HVACMode.COOL)
        self.assertEqual(z2.preset_mode, PRESET_COMFORT)

        # 1. Activating PRESET_BOOST in cooling triggers Z2 cooling quick veto (24.0 - 2.0 = 22.0), NOT Z2SFMode=veto!
        asyncio.run(z2.async_set_preset_mode(PRESET_BOOST))
        boost_writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertIn(("Z2OpModeCooling", "day"), boost_writes)
        self.assertIn(("Z2CoolingManualTemp", 22.0), boost_writes)
        self.assertIn(("Z2CoolingTempDesired", 22.0), boost_writes)
        self.assertNotIn(("Z2SFMode", "veto"), boost_writes)
        self.assertTrue(coord.is_cooling_quick_veto_active(2))
        self.assertFalse(coord.is_cooling_quick_veto_active(1))
        self.assertEqual(z2.preset_mode, PRESET_BOOST)
        self.assertEqual(z2.native_target_temperature, 22.0)
        self.assertGreater(coord.get_zone_quick_veto_remaining_minutes(2) or 0, 100)

        # 2. Returning to PRESET_COMFORT cancels Z2 cooling quick veto and restores Z2CoolingManualTemp=24.0
        coord._state[(CIRCUIT_BASS3, "Z2OpModeCooling")] = {"value": "day"}
        coord.async_write_parameter.reset_mock()
        asyncio.run(z2.async_set_preset_mode(PRESET_COMFORT))
        restore_writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertIn(("Z2CoolingManualTemp", 24.0), restore_writes)
        self.assertIn(("Z2OpModeCooling", "auto"), restore_writes)
        self.assertFalse(coord.is_cooling_quick_veto_active(2))

        # 3. Adjusting temperature in scheduled ('auto') cooling starts Z2 cooling quick veto
        coord._state[(CIRCUIT_BASS3, "Z2OpModeCooling")] = {"value": "auto"}
        coord.async_write_parameter.reset_mock()
        asyncio.run(z2.async_set_temperature(temperature=21.5))
        temp_writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertIn(("Z2OpModeCooling", "day"), temp_writes)
        self.assertIn(("Z2CoolingManualTemp", 21.5), temp_writes)
        self.assertIn(("Z2CoolingTempDesired", 21.5), temp_writes)
        self.assertTrue(coord.is_cooling_quick_veto_active(2))
        asyncio.run(coord.async_unload())

    def test_z2_and_z3_quick_veto_duration_number_retriggers_active_veto(self) -> None:
        """Changing Z2/Z3QuickVetoDuration during an active veto re-triggers Z{n}SFMode='veto' or refreshes cooling veto."""
        entry = _make_entry(heating_circuits=3, mixer_module=MIXER_MODULE_VR71)
        hass, coord = _make_hass_and_coord(entry)
        coord.async_write_parameter = AsyncMock(return_value=True)
        coord._async_save_store = AsyncMock()  # type: ignore[method-assign]
        coord._async_clear_store = AsyncMock()  # type: ignore[method-assign]

        numbers: list[Any] = []
        asyncio.run(async_setup_numbers(hass, entry, numbers.extend))
        z2_dur = next(
            n
            for n in numbers
            if getattr(n.entity_description, "message", "") == "Z2QuickVetoDuration"
        )
        z3_dur = next(
            n
            for n in numbers
            if getattr(n.entity_description, "message", "") == "Z3QuickVetoDuration"
        )

        # Active heating veto on Z2 -> re-writes Z2SFMode="veto" and updates Z2 deadline
        import time

        coord._state[(CIRCUIT_BASS3, "Z2SFMode")] = {"value": "veto"}
        coord._message_timestamps[(CIRCUIT_BASS3.lower(), "z2sfmode")] = time.time()
        asyncio.run(z2_dur.async_set_native_value(4.0))
        writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertEqual(writes, [("Z2QuickVetoDuration", 4.0), ("Z2SFMode", "veto")])
        self.assertEqual(coord._z_last_heating_veto_duration[2], 4.0)

        # Active cooling veto on Z3 -> re-applies cooling veto with updated duration
        coord._state[(CIRCUIT_BASS3, "Z3OpModeCooling")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "Z3CoolingManualTemp")] = {"value": 24.0}
        asyncio.run(
            coord.async_set_cooling_quick_veto(temperature=21.0, duration=1.0, zone=3)
        )
        coord.async_write_parameter.reset_mock()
        asyncio.run(z3_dur.async_set_native_value(3.5))
        cv_writes = [
            (c.args[1], c.args[2]) for c in coord.async_write_parameter.await_args_list
        ]
        self.assertIn(("Z3QuickVetoDuration", 3.5), cv_writes)
        self.assertIn(("Z3CoolingManualTemp", 21.0), cv_writes)
        asyncio.run(coord.async_unload())

    def test_dynamic_global_sensor_subscriptions_and_secondary_sensors(self) -> None:
        """Global cooling/vwzio sensors scale subscriptions with heating_circuits; Hc{n}Status & Z{n}RoomZoneMapping work."""
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        by_key = {d.key: d for d in SENSOR_DESCRIPTIONS}

        # 1 zone: strictly Z1OpModeCooling and Hc1PumpStatus
        e1 = _make_entry(heating_circuits=1)
        _, c1 = _make_hass_and_coord(e1)
        cool_s1 = SaunierGeniaSensor(c1, by_key["cooling_duration_remaining"])
        vwz_s1 = SaunierGeniaSensor(c1, by_key["vwzio_secondary_circuit_status"])
        self.assertIn((CIRCUIT_BASS3, "Z1OpModeCooling"), cool_s1._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Z2OpModeCooling"), cool_s1._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Hc1PumpStatus"), vwz_s1._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Hc2PumpStatus"), vwz_s1._subscriptions)

        # 3 zones: subscribes Z1..Z3OpModeCooling and Hc1..Hc3PumpStatus
        e3 = _make_entry(heating_circuits=3)
        _, c3 = _make_hass_and_coord(e3)
        cool_s3 = SaunierGeniaSensor(c3, by_key["cooling_duration_remaining"])
        vwz_s3 = SaunierGeniaSensor(c3, by_key["vwzio_secondary_circuit_status"])
        for z in (1, 2, 3):
            self.assertIn((CIRCUIT_BASS3, f"Z{z}OpModeCooling"), cool_s3._subscriptions)
            self.assertIn((CIRCUIT_BASS3, f"Hc{z}PumpStatus"), vwz_s3._subscriptions)

        c3._state[(CIRCUIT_BASS3, "Hc1PumpStatus")] = {"value": 0}
        c3._state[(CIRCUIT_BASS3, "Hc2PumpStatus")] = {"value": 1}
        self.assertEqual(vwz_s3.native_value, "heating")

        # Secondary diagnostic sensors: Hc2Status and Z2RoomZoneMapping
        c3._state[(CIRCUIT_BASS3, "Hc2Status")] = {"value": 4}
        c3._state[(CIRCUIT_BASS3, "Z2RoomZoneMapping")] = {"value": "VR91_1"}
        c3._state[(CIRCUIT_BASS3, "Z3RoomZoneMapping")] = {"value": "0"}
        self.assertEqual(SaunierGeniaSensor(c3, by_key["hc2_status"]).native_value, 4)
        self.assertEqual(
            SaunierGeniaSensor(c3, by_key["z2_room_zone_mapping"]).native_value,
            "vr91_1",
        )
        self.assertEqual(
            SaunierGeniaSensor(c3, by_key["z3_room_zone_mapping"]).native_value, "none"
        )

    def test_reconfigure_no_silent_multizone_tcp_non_zone_filter_and_registry_cleanup(
        self,
    ) -> None:
        """Reconfigure keeps v1.4.1 single-zone defaults without bus reads; TCP ignores hwc/pool; downscaling cleans registry."""
        from unittest.mock import patch

        from custom_components.arotherm_genia_ebusd import (
            _async_cleanup_unconfigured_hardware_registry,
        )
        from custom_components.arotherm_genia_ebusd.config_flow import (
            SaunierGeniaConfigFlow,
        )
        from custom_components.arotherm_genia_ebusd.ebusd_tcp import (
            _async_probe_active_heating_circuits,
            _is_circuit_type_active,
        )

        # 1. TCP circuit type detection counts ONLY mixer/fixed (1/2), not hwc/returnincr/pool (3/4/5)
        for non_zone in ("inactive", "0", "hwc", "3", "returnincr", "4", "pool", "5"):
            self.assertIs(_is_circuit_type_active(non_zone), False)
        for real_zone in ("mixer", "1", "fixed", "2", "mixer;0"):
            self.assertIs(_is_circuit_type_active(real_zone), True)

        # Hc2=inactive + Hc3=mixer -> 3 circuits; Hc2=hwc + Hc3=pool -> 1 circuit
        with patch(
            "custom_components.arotherm_genia_ebusd.ebusd_tcp._async_tcp_read_single_line",
            new=AsyncMock(side_effect=["inactive", "mixer"]),
        ):
            self.assertEqual(
                asyncio.run(
                    _async_probe_active_heating_circuits(MagicMock(), MagicMock(), 1.0)
                ),
                3,
            )
        with patch(
            "custom_components.arotherm_genia_ebusd.ebusd_tcp._async_tcp_read_single_line",
            new=AsyncMock(side_effect=["hwc", "pool"]),
        ):
            self.assertEqual(
                asyncio.run(
                    _async_probe_active_heating_circuits(MagicMock(), MagicMock(), 1.0)
                ),
                1,
            )

        # 2. Reconfigure on a v1.4.1 entry (no CONF_HEATING_CIRCUITS, CONF_HAS_VR70=False) defaults to 1 & none with zero probes
        legacy_entry = MagicMock()
        legacy_entry.data = {
            CONF_MQTT_PREFIX: "ebusd",
            CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
            "outdoor_model": "aroTHERM plus VWL 75/6 A 230V",
            "indoor_model": "uniTOWER plus VIH QW 190/6 E",
            CONF_HAS_VR70: False,
        }
        legacy_entry.options = {}
        flow = SaunierGeniaConfigFlow()
        flow.hass = MagicMock()
        flow._manufacturer = MANUFACTURER_VAILLANT
        flow._get_reconfigure_entry = MagicMock(return_value=legacy_entry)
        with patch.object(
            flow, "_async_detect_bus_hardware_once", new=AsyncMock()
        ) as mock_probe:
            form = asyncio.run(flow.async_step_reconfigure_models())
            mock_probe.assert_not_awaited()
            defaults = {k.schema: k.default for k in form["data_schema"].schema}
            self.assertEqual(defaults[CONF_HEATING_CIRCUITS], "1")
            self.assertEqual(defaults[CONF_MIXER_MODULE], MIXER_MODULE_NONE)

        # 3. Registry cleanup removes Z2/Z3/VR71 entities and mixer device when downscaled to 1 zone + none
        downscaled_entry = _make_entry(
            heating_circuits=1, mixer_module=MIXER_MODULE_NONE
        )
        hass, coord = _make_hass_and_coord(downscaled_entry)
        e_z1 = MagicMock(
            entity_id="climate.zone_1",
            unique_id=f"{downscaled_entry.entry_id}_climate_zone_1",
        )
        e_z2 = MagicMock(
            entity_id="climate.zone_2",
            unique_id=f"{downscaled_entry.entry_id}_climate_zone_2",
        )
        e_hc2 = MagicMock(
            entity_id="sensor.hc2_flow",
            unique_id=f"{downscaled_entry.entry_id}_bass3_hc2flowtemp_value",
        )
        e_vr71 = MagicMock(
            entity_id="sensor.vr71_s1",
            unique_id=f"{downscaled_entry.entry_id}_vr_71_sensordata1_s1",
        )
        fake_ent_reg = MagicMock()
        fake_dev_reg = MagicMock()
        fake_mixer_dev = MagicMock(id="dev_mixer_123", name="VR 71")
        fake_dev_reg.async_get_device = MagicMock(return_value=fake_mixer_dev)
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.er.async_get",
                return_value=fake_ent_reg,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.er.async_entries_for_config_entry",
                return_value=[e_z1, e_z2, e_hc2, e_vr71],
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.dr.async_get",
                return_value=fake_dev_reg,
            ),
        ):
            _async_cleanup_unconfigured_hardware_registry(hass, downscaled_entry, coord)
        removed_eids = [c.args[0] for c in fake_ent_reg.async_remove.call_args_list]
        self.assertEqual(
            removed_eids,
            ["climate.zone_2", "sensor.hc2_flow", "sensor.vr71_s1"],
        )
        fake_dev_reg.async_remove_device.assert_called_once_with("dev_mixer_123")

    def test_outdated_csv_detection_covers_vr71_and_mqtt_multizone(self) -> None:
        """Outdated CSV repair triggers for 1-zone + VR 71 and MQTT-only Hc2CircuitType missing element errors."""
        from custom_components.arotherm_genia_ebusd.const import (
            ISSUE_OUTDATED_CONTROLLER_CSV,
        )

        # 1. Single-zone + VR 71 over MQTT: ERR: element not found on vr_71/SensorData1 raises repair issue
        e_vr71 = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_VR71)
        _, c_vr71 = _make_hass_and_coord(e_vr71)
        c_vr71._async_set_repair_issue = MagicMock()  # type: ignore[method-assign]
        c_vr71._async_check_csv_compatibility_on_message(
            CIRCUIT_VR71,
            "sensordata1",
            {"value": "ERR: element not found"},
            "ERR: element not found",
            is_retained=False,
        )
        c_vr71._async_set_repair_issue.assert_called_with(
            ISSUE_OUTDATED_CONTROLLER_CSV, active=True
        )

        # 2. Multi-zone over MQTT-only (no TCP): ERR: element not found on bass3/Hc2CircuitType raises repair issue
        e_mz = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_NONE)
        _, c_mz = _make_hass_and_coord(e_mz)
        c_mz._async_set_repair_issue = MagicMock()  # type: ignore[method-assign]
        c_mz._async_check_csv_compatibility_on_message(
            CIRCUIT_BASS3,
            "hc2circuittype",
            {"value": "ERR: element not found"},
            "ERR: element not found",
            is_retained=False,
        )
        c_mz._async_set_repair_issue.assert_called_with(
            ISSUE_OUTDATED_CONTROLLER_CSV, active=True
        )


if __name__ == "__main__":
    unittest.main()
