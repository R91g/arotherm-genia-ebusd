"""Unit tests for Multi-Zone (Zones 1-3) and VR 71 / FM5 mixer module support."""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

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

    def test_zone_hvac_action_per_circuit_isolation_issue_42(self) -> None:
        """Issue #42: Zone 1 and Zone 2 hvac_action follow per-circuit pump/flow state, never Z*HeatingState."""
        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)
        z1 = SaunierGeniaZoneClimate(coord, zone=1)
        z2 = SaunierGeniaZoneClimate(coord, zone=2)

        # Subscriptions include Hc{n}PumpStatus and Hc{n}ActualFlowTempDesired
        self.assertIn((CIRCUIT_BASS3, "Hc1PumpStatus"), z1._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Hc1ActualFlowTempDesired"), z1._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Hc2PumpStatus"), z2._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Hc2ActualFlowTempDesired"), z2._subscriptions)

        # 1. Exact Issue #42 idle scenario: Z2HeatingState=on, but pump=0 & flow_desired=0
        coord._state[(CIRCUIT_BASS3, "z1opmode")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "z2opmode")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "z1heatingstate")] = {"value": "on"}
        coord._state[(CIRCUIT_BASS3, "z2heatingstate")] = {"value": "on"}
        coord._state[(CIRCUIT_BASS3, "hc1pumpstatus")] = {"value": 0}
        coord._state[(CIRCUIT_BASS3, "hc2pumpstatus")] = {"value": 0}
        coord._state[(CIRCUIT_BASS3, "hc1actualflowtempdesired")] = {"value": 0.0}
        coord._state[(CIRCUIT_BASS3, "hc2actualflowtempdesired")] = {"value": 0.0}
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "standby"}
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {"status": "standby"}
        self.assertEqual(z1.hvac_action, HVACAction.IDLE)
        self.assertEqual(z2.hvac_action, HVACAction.IDLE)

        # 2. Only Zone 2 is actively heating -> Zone 1 must stay IDLE (no leak from sys_state/HMU)
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "heating"}
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {
            "status": "heat_compressor_active"
        }
        coord._state[(CIRCUIT_BASS3, "hc2pumpstatus")] = {"value": 1}
        coord._state[(CIRCUIT_BASS3, "hc2actualflowtempdesired")] = {"value": 34.0}
        self.assertEqual(z1.hvac_action, HVACAction.IDLE)
        self.assertEqual(z2.hvac_action, HVACAction.HEATING)

        # 3. Only Zone 1 is actively heating (gigatexel 2-zone fixture) -> Zone 2 stays IDLE even with Z2HeatingState=on
        coord._state[(CIRCUIT_BASS3, "hc1pumpstatus")] = {"value": 1}
        coord._state[(CIRCUIT_BASS3, "hc1actualflowtempdesired")] = {"value": 27.3}
        coord._state[(CIRCUIT_BASS3, "hc2pumpstatus")] = {"value": 0}
        coord._state[(CIRCUIT_BASS3, "hc2actualflowtempdesired")] = {"value": 0.0}
        self.assertEqual(z1.hvac_action, HVACAction.HEATING)
        self.assertEqual(z2.hvac_action, HVACAction.IDLE)

        # 4. Buffer-tank heating: Zone 2 pump active with flow setpoint > 0 while outdoor unit is in standby/DHW
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "dhw"}
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {
            "status": "hwc_compressor_active"
        }
        coord._state[(CIRCUIT_BASS3, "hc1pumpstatus")] = {"value": 0}
        coord._state[(CIRCUIT_BASS3, "hc1actualflowtempdesired")] = {"value": 0.0}
        coord._state[(CIRCUIT_BASS3, "hc2pumpstatus")] = {"value": 1}
        coord._state[(CIRCUIT_BASS3, "hc2actualflowtempdesired")] = {"value": 35.0}
        self.assertEqual(z1.hvac_action, HVACAction.IDLE)
        self.assertEqual(z2.hvac_action, HVACAction.HEATING)

        # 5. Anti-seize pump exercise in standby: pump=1 but flow_desired=0 and sys_heating=False -> IDLE
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "standby"}
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {"status": "standby"}
        coord._state[(CIRCUIT_BASS3, "hc1pumpstatus")] = {"value": 1}
        coord._state[(CIRCUIT_BASS3, "hc1actualflowtempdesired")] = {"value": 0.0}
        self.assertEqual(z1.hvac_action, HVACAction.IDLE)

        # 6. Defrost active: active heating zone reports PREHEATING, OFF zone reports OFF
        coord._state[(CIRCUIT_BASS3, "z2opmode")] = {"value": "off"}
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {"status": "deicing_active"}
        self.assertEqual(z1.hvac_action, HVACAction.PREHEATING)
        self.assertEqual(z2.hvac_action, HVACAction.OFF)

        # 7. Cooling mode: per-zone pump gates COOLING vs IDLE
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {
            "status": "cool_compressor_active"
        }
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "cooling"}
        coord._state[(CIRCUIT_BASS3, "z1opmodecooling")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "z2opmodecooling")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "coolingreleasestatus")] = {"value": "on"}
        coord._state[(CIRCUIT_BASS3, "hc1pumpstatus")] = {"value": 1}
        coord._state[(CIRCUIT_BASS3, "hc2pumpstatus")] = {"value": 0}
        self.assertEqual(z1.hvac_action, HVACAction.COOLING)
        self.assertEqual(z2.hvac_action, HVACAction.IDLE)

        # 8. Unhydrated pump fallback: falls back to flow_desired > 0 + sys_heating, then sys_heating
        coord._state[(CIRCUIT_BASS3, "z1opmodecooling")] = {"value": "off"}
        coord._state[(CIRCUIT_BASS3, "z2opmodecooling")] = {"value": "off"}
        coord._state[(CIRCUIT_BASS3, "z2opmode")] = {"value": "auto"}
        coord._state[(CIRCUIT_BASS3, "systemoperatingstate")] = {"value": "heating"}
        coord._state[(CIRCUIT_HMUX0, "hmustatuscode")] = {
            "status": "heat_compressor_active"
        }
        coord._state.pop((CIRCUIT_BASS3, "hc1pumpstatus"), None)
        coord._state.pop((CIRCUIT_BASS3, "hc2pumpstatus"), None)
        coord._state[(CIRCUIT_BASS3, "hc1actualflowtempdesired")] = {"value": 31.0}
        coord._state[(CIRCUIT_BASS3, "hc2actualflowtempdesired")] = {"value": 0.0}
        self.assertEqual(z1.hvac_action, HVACAction.HEATING)
        self.assertEqual(z2.hvac_action, HVACAction.IDLE)
        coord._state.pop((CIRCUIT_BASS3, "hc2actualflowtempdesired"), None)
        self.assertEqual(z2.hvac_action, HVACAction.HEATING)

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
        self.assertIn("VR 71", dev_info.name or "")
        self.assertIn("26.vr_71", dev_info.model or "")
        self.assertEqual(dev_info.sw_version, "0201")
        self.assertEqual(dev_info.hw_version, "0503")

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

        # Modern 26.vr_71.csv PWM decoding for S12 & S13 (with connection_status attribute)
        coord._state[(CIRCUIT_VR71, "SensorData2")] = {
            "s8": 16.94,
            "s9": None,
            "s10": None,
            "s11": None,
            "status_12": "on",
            "s12": 100.0,
            "status_13": "off",
            "s13": 0.0,
        }
        s12_ent = SaunierGeniaSensor(coord, by_key["vr71_sensor_s12"])
        s13_ent = SaunierGeniaSensor(coord, by_key["vr71_sensor_sx"])
        self.assertEqual(s12_ent.native_value, 100.0)
        self.assertEqual(s12_ent.extra_state_attributes, {"connection_status": "on"})
        self.assertEqual(s13_ent.native_value, 0.0)
        self.assertEqual(s13_ent.extra_state_attributes, {"connection_status": "off"})

        # Unconfigured S12/S13 (0x80 -> not_configured on Config 3 VR 71) must return None
        coord._state[(CIRCUIT_VR71, "SensorData2")] = {
            "status_12": "not_configured",
            "s12": 100.0,
            "status_13": "not_configured",
            "s13": 0.0,
        }
        self.assertIsNone(s12_ent.native_value)
        self.assertIsNone(s13_ent.native_value)

        # Legacy misdecoded -895.81 value from old D2C CSV is filtered out cleanly
        coord._state[(CIRCUIT_VR71, "SensorData2")] = {"s12": -895.81, "sx": 8.0}
        self.assertIsNone(s12_ent.native_value)
        self.assertEqual(s13_ent.native_value, 8.0)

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
        fake_dev_reg.async_get_device_by_identifier = MagicMock(
            side_effect=lambda ident, _eid: (
                fake_mixer_dev
                if ident
                == (DOMAIN, f"{downscaled_entry.entry_id}_{DEVICE_MIXER_MODULE}")
                else None
            )
        )
        fake_dev_reg.async_get_device = MagicMock(return_value=None)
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
        fake_dev_reg.async_get_device_by_identifier.assert_any_call(
            (DOMAIN, f"{downscaled_entry.entry_id}_{DEVICE_MIXER_MODULE}"),
            downscaled_entry.entry_id,
        )
        fake_dev_reg.async_get_device.assert_not_called()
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

        # 3. VWZIO over MQTT-only: ERR: element not found on vwzio/LpcPowerLimit raises outdated_vwzio_csv
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_VWZIO,
            ISSUE_OUTDATED_VWZIO_CSV,
        )

        c_mz._async_check_csv_compatibility_on_message(
            CIRCUIT_VWZIO,
            "lpcpowerlimit",
            {"value": "ERR: element not found"},
            "ERR: element not found",
            is_retained=False,
        )
        c_mz._async_set_repair_issue.assert_called_with(
            ISSUE_OUTDATED_VWZIO_CSV, active=True
        )

    def test_secondary_quick_veto_end_time_date_in_slow_fallback_only(self) -> None:
        """Z2/Z3 QuickVetoEndTime and QuickVetoEndDate belong in slow fallback, matching Z1."""
        from custom_components.arotherm_genia_ebusd.const import (
            build_zone_fallback_fast_messages,
            build_zone_fallback_slow_messages,
        )

        for z in (2, 3):
            fast_z = build_zone_fallback_fast_messages(z)
            slow_z = build_zone_fallback_slow_messages(z)
            for suffix in ("QuickVetoEndTime", "QuickVetoEndDate"):
                entry = (CIRCUIT_BASS3, f"Z{z}{suffix}")
                self.assertNotIn(entry, fast_z)
                self.assertIn(entry, slow_z)

    def test_quick_veto_services_support_cooling_for_zones_2_and_3(self) -> None:
        """quick_veto and cancel_quick_veto services route cooling zones 2 and 3 to cooling veto."""
        from custom_components.arotherm_genia_ebusd import _async_register_services
        from custom_components.arotherm_genia_ebusd.const import (
            SERVICE_CANCEL_QUICK_VETO,
            SERVICE_QUICK_VETO,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=3, mixer_module=MIXER_MODULE_VR71)
            hass, coord = _make_hass_and_coord(entry)
            coord._last_mqtt_message_time = time.monotonic()

            registered: dict[str, Any] = {}
            hass.services.has_service = MagicMock(return_value=False)
            hass.services.async_register = MagicMock(
                side_effect=lambda _dom, name, handler, **_kw: registered.__setitem__(
                    name, handler
                )
            )
            hass.data = {DOMAIN: {entry.entry_id: coord}}
            _async_register_services(hass)

            # Configure Z2 and Z3 in active cooling mode
            coord._state[(CIRCUIT_BASS3, "coolingreleasestatus")] = {"value": "on"}
            for z in (2, 3):
                coord._state[(CIRCUIT_BASS3, f"z{z}opmodecooling")] = {"value": "auto"}
                coord._state[(CIRCUIT_BASS3, f"z{z}coolingmanualtemp")] = {
                    "value": 24.0
                }
                coord._state[(CIRCUIT_BASS3, f"z{z}coolingtempdesired")] = {
                    "value": 24.0
                }

            with (
                patch.object(
                    coord, "async_set_cooling_quick_veto", new_callable=AsyncMock
                ) as mock_set_cool,
                patch.object(
                    coord, "async_cancel_cooling_quick_veto", new_callable=AsyncMock
                ) as mock_cancel_cool,
            ):
                # quick_veto on zone 2 and zone 3 routes to cooling quick veto
                call_z2 = MagicMock(
                    data={"zone": 2, "temperature": 21.0, "duration": 2.0}
                )
                await registered[SERVICE_QUICK_VETO](call_z2)
                mock_set_cool.assert_awaited_once_with(
                    temperature=21.0, duration=2.0, zone=2
                )

                mock_set_cool.reset_mock()
                call_z3 = MagicMock(data={"zone": 3, "temperature": 20.5})
                await registered[SERVICE_QUICK_VETO](call_z3)
                mock_set_cool.assert_awaited_once_with(
                    temperature=20.5, duration=None, zone=3
                )

                # cancel_quick_veto on zone 2 when cooling veto is active
                coord._set_cv_end_time(2, datetime.now(UTC) + timedelta(hours=1))
                await registered[SERVICE_CANCEL_QUICK_VETO](MagicMock(data={"zone": 2}))
                mock_cancel_cool.assert_awaited_once_with(restore=True, zone=2)

                # cancel_quick_veto on zone 3 when cooling restore is pending
                mock_cancel_cool.reset_mock()
                coord._set_cv_pending_restore(3, True)
                await registered[SERVICE_CANCEL_QUICK_VETO](MagicMock(data={"zone": 3}))
                mock_cancel_cool.assert_awaited_once_with(restore=True, zone=3)

            await coord.async_unload()

        asyncio.run(_run())

    def test_write_parameter_false_heating_quick_veto_mid_sequence_and_restore(
        self,
    ) -> None:
        """async_write_parameter returning False aborts heating veto cleanly and defers restores."""
        from homeassistant.exceptions import HomeAssistantError

        async def _run() -> None:
            entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR70)
            _, coord = _make_hass_and_coord(entry)
            coord._last_mqtt_message_time = time.monotonic()
            coord._state[(CIRCUIT_BASS3, "z2opmode")] = {"value": "off"}
            coord._state[(CIRCUIT_BASS3, "z2sfmode")] = {"value": "auto"}

            # 1. Mid-sequence failure from 'off': Z2OpMode='auto' succeeds, Z2SFMode='veto' returns False,
            #    rollback Z2OpMode='off' succeeds -> zone not left ON, no active veto persisted.
            writes: list[tuple[str, Any]] = []

            async def _fail_sfmode_rollback_ok(
                _circuit: str, message: str, value: Any
            ) -> bool:
                writes.append((message, value))
                return message != "Z2SFMode"

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", side_effect=_fail_sfmode_rollback_ok
                ),
                patch.object(coord, "_arm_heating_veto_timer") as mock_arm,
                patch.object(
                    coord, "_async_save_heating_veto_state", new_callable=AsyncMock
                ) as mock_save,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_set_zone_quick_veto(2, temperature=22.0, duration=1.5)

            self.assertEqual(
                writes,
                [
                    ("Z2OpMode", "auto"),
                    ("Z2QuickVetoTemp", 22.0),
                    ("Z2QuickVetoDuration", 1.5),
                    ("Z2SFMode", "veto"),
                    ("Z2OpMode", "off"),
                ],
            )
            self.assertIsNone(coord._get_hv_end_time(2))
            self.assertFalse(coord.is_pending_heating_veto_restore(2))
            mock_arm.assert_not_called()
            mock_save.assert_not_called()

            # 2. Mid-sequence failure from 'off' where rollback Z2OpMode='off' ALSO returns False ->
            #    deferred restore is persisted so zone won't remain stuck 'auto'.
            async def _fail_sfmode_and_off(
                _circuit: str, message: str, value: Any
            ) -> bool:
                if message == "Z2SFMode":
                    return False
                return not (message == "Z2OpMode" and value == "off")

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", side_effect=_fail_sfmode_and_off
                ),
                patch.object(
                    coord, "_async_save_store", new_callable=AsyncMock
                ) as mock_save_store,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_set_zone_quick_veto(2, temperature=22.0, duration=1.5)

            self.assertTrue(coord.is_pending_heating_veto_restore(2))
            self.assertEqual(coord._get_hv_pre_opmode(2), "off")
            mock_save_store.assert_awaited()

            # 3. Cancel heating veto when Z2SFMode='auto' returns False -> keeps tracking, re-arms timer.
            coord._set_hv_pending_restore(2, False)
            coord._set_hv_pre_opmode(2, "off")
            coord._set_hv_end_time(2, datetime.now(UTC) + timedelta(hours=1))
            coord._state[(CIRCUIT_BASS3, "z2status")] = {"value": "veto"}

            with (
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                patch.object(coord, "_arm_heating_veto_timer") as mock_arm_cancel,
                patch.object(
                    coord, "_async_clear_store", new_callable=AsyncMock
                ) as mock_clear_store,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_cancel_zone_quick_veto(2)

            self.assertEqual(coord._get_hv_pre_opmode(2), "off")
            self.assertIsNotNone(coord._get_hv_end_time(2))
            self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z2Status", "value"), "veto")
            mock_arm_cancel.assert_called_once()
            mock_clear_store.assert_not_called()

            # 4. Cancel heating veto when Z2SFMode='auto' succeeds but Z2OpMode='off' returns False ->
            #    defers 'off' restore to Store instead of losing it.
            async def _cancel_ok_off_fail(
                _circuit: str, message: str, value: Any
            ) -> bool:
                return not (message == "Z2OpMode" and value == "off")

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", side_effect=_cancel_ok_off_fail
                ),
                patch.object(
                    coord, "_async_save_store", new_callable=AsyncMock
                ) as mock_save_cancel_defer,
                patch.object(
                    coord, "_async_clear_store", new_callable=AsyncMock
                ) as mock_clear_cancel,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_cancel_zone_quick_veto(2)

            self.assertTrue(coord.is_pending_heating_veto_restore(2))
            self.assertIsNone(coord._get_hv_end_time(2))
            mock_save_cancel_defer.assert_awaited_once()
            mock_clear_cancel.assert_not_called()

            # 5. _async_finish_heating_veto_off_restore when write returns False -> keeps pending restore.
            with (
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                patch.object(
                    coord, "_async_save_store", new_callable=AsyncMock
                ) as mock_save_restore,
                patch.object(
                    coord, "_async_clear_store", new_callable=AsyncMock
                ) as mock_clear_restore,
                self.assertRaises(HomeAssistantError),
            ):
                await coord._async_finish_heating_veto_off_restore("timeout", zone=2)

            self.assertTrue(coord.is_pending_heating_veto_restore(2))
            mock_save_restore.assert_awaited_once()
            mock_clear_restore.assert_not_called()

            await coord.async_unload()

        asyncio.run(_run())

    def test_write_parameter_false_cooling_veto_and_holiday_cancel(self) -> None:
        """async_write_parameter returning False fails loudly for cooling veto (Z2/Z3) and holiday cancel."""
        from homeassistant.exceptions import HomeAssistantError

        async def _run() -> None:
            entry = _make_entry(heating_circuits=3, mixer_module=MIXER_MODULE_VR71)
            _, coord = _make_hass_and_coord(entry)
            coord._last_mqtt_message_time = time.monotonic()

            coord._state[(CIRCUIT_BASS3, "z2opmodecooling")] = {"value": "auto"}
            coord._state[(CIRCUIT_BASS3, "z2coolingmanualtemp")] = {"value": 24.0}
            coord._state[(CIRCUIT_BASS3, "z2coolingtempdesired")] = {"value": 24.0}

            # 1. Mid-sequence failure in cooling veto activation on Z2:
            #    Z2OpModeCooling='day' succeeds, Z2CoolingTempDesired returns False -> rolls back to 'auto'.
            cool_writes: list[tuple[str, Any]] = []

            async def _fail_cool_desired(
                _circuit: str, message: str, value: Any
            ) -> bool:
                cool_writes.append((message, value))
                return message != "Z2CoolingTempDesired"

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", side_effect=_fail_cool_desired
                ),
                patch.object(
                    coord, "_async_save_cooling_veto_state", new_callable=AsyncMock
                ) as mock_save_cool,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_set_cooling_quick_veto(
                    temperature=21.0, duration=2.0, zone=2
                )

            self.assertFalse(coord.is_cooling_quick_veto_active(2))
            self.assertIn(("Z2OpModeCooling", "auto"), cool_writes)
            mock_save_cool.assert_not_called()

            # 2. Update temperature on active Z3 cooling veto when write returns False -> preserves old temp.
            coord._set_cv_end_time(3, datetime.now(UTC) + timedelta(hours=1))
            coord._set_cv_active_temp(3, 21.5)
            coord._set_cv_pre_opmode(3, "auto")
            coord._set_cv_pre_temp(3, 24.0)

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                patch.object(
                    coord, "_async_save_cooling_veto_state", new_callable=AsyncMock
                ) as mock_save_z3,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_update_cooling_quick_veto_temperature(20.0, zone=3)

            self.assertEqual(coord.get_cooling_quick_veto_target_temp(3), 21.5)
            mock_save_z3.assert_not_called()

            # 3. Cancel cooling veto restore=True on Z3 when bus write returns False -> defers restore.
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                patch.object(
                    coord, "_async_save_store", new_callable=AsyncMock
                ) as mock_save_defer,
                patch.object(
                    coord, "_async_clear_cooling_veto_store", new_callable=AsyncMock
                ) as mock_clear_cool,
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_cancel_cooling_quick_veto(restore=True, zone=3)

            self.assertTrue(coord.is_pending_cooling_veto_restore(3))
            mock_save_defer.assert_awaited_once()
            mock_clear_cool.assert_not_called()

            # 4. Cancel holiday mode when HolidayCancel returns False -> does NOT clear Z1/Z2 holidayaway.
            coord._state[(CIRCUIT_BASS3, "z1status")] = {"value": "holidayaway"}
            coord._state[(CIRCUIT_BASS3, "z2status")] = {"value": "holidayaway"}

            async def _fail_holiday_cancel(
                _circuit: str, message: str, _value: Any
            ) -> bool:
                return message != "HolidayCancel"

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", side_effect=_fail_holiday_cancel
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await coord.async_cancel_holiday_mode()

            self.assertEqual(
                coord.get_str(CIRCUIT_BASS3, "Z1Status", "value"), "holidayaway"
            )
            self.assertEqual(
                coord.get_str(CIRCUIT_BASS3, "Z2Status", "value"), "holidayaway"
            )

            await coord.async_unload()

        asyncio.run(_run())

    def test_write_parameter_false_number_select_switch_entities(self) -> None:
        """Number, Select, and Switch entities raise HomeAssistantError when write returns False."""
        from homeassistant.exceptions import HomeAssistantError

        from custom_components.arotherm_genia_ebusd.number import (
            NUMBER_DESCRIPTIONS,
            SaunierGeniaNumber,
        )
        from custom_components.arotherm_genia_ebusd.select import (
            SELECT_DESCRIPTIONS,
            SaunierGeniaSelect,
        )
        from custom_components.arotherm_genia_ebusd.switch import (
            STANDARD_SWITCH_DESCRIPTIONS,
            SaunierGeniaCoolingSeasonSwitch,
            SaunierGeniaStandardSwitch,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR70)
            _, coord = _make_hass_and_coord(entry)
            coord._last_mqtt_message_time = time.monotonic()

            # 1. Number: Z2QuickVetoDuration returns False -> raises and skips Z2SFMode re-trigger
            z2_dur_desc = next(
                d for d in NUMBER_DESCRIPTIONS if d.message == "Z2QuickVetoDuration"
            )
            num_ent = SaunierGeniaNumber(coord, z2_dur_desc)
            with (
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                patch.object(
                    coord, "async_confirm_heating_veto_active", new_callable=AsyncMock
                ) as mock_confirm,
                self.assertRaises(HomeAssistantError),
            ):
                await num_ent.async_set_native_value(3.0)
            mock_confirm.assert_not_called()

            # 2. Number: Z2QuickVetoDuration succeeds, but re-trigger Z2SFMode='veto' returns False ->
            #    raises and does NOT refresh heating veto duration.
            async def _dur_ok_sf_fail(_circuit: str, message: str, _value: Any) -> bool:
                return message != "Z2SFMode"

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", side_effect=_dur_ok_sf_fail
                ),
                patch.object(
                    coord,
                    "async_confirm_heating_veto_active",
                    AsyncMock(return_value=True),
                ),
                patch.object(
                    coord, "async_refresh_heating_veto_duration", new_callable=AsyncMock
                ) as mock_refresh,
                self.assertRaises(HomeAssistantError),
            ):
                await num_ent.async_set_native_value(3.0)
            mock_refresh.assert_not_called()

            # 3. Select: async_select_option raises on False
            z2_mode_desc = next(
                d for d in SELECT_DESCRIPTIONS if d.message == "Z2OpMode"
            )
            sel_ent = SaunierGeniaSelect(coord, z2_mode_desc)
            with (
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await sel_ent.async_select_option("auto")

            # 4. Standard switch: turn_on and turn_off raise on False
            sw_desc = next(
                d
                for d in STANDARD_SWITCH_DESCRIPTIONS
                if d.message == "Hc2DewPointMonitoring"
            )
            sw_ent = SaunierGeniaStandardSwitch(coord, sw_desc)
            with (
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await sw_ent.async_turn_on()
            with (
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await sw_ent.async_turn_off()

            # 5. Cooling lock switch: turn_on and turn_off raise on False
            lock_sw = SaunierGeniaCoolingSeasonSwitch(coord)
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await lock_sw.async_turn_on()
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(
                    coord, "async_write_parameter", AsyncMock(return_value=False)
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await lock_sw.async_turn_off()

            await coord.async_unload()

        asyncio.run(_run())

    def test_reconfigure_update_listener_reloads_on_data_change_only(self) -> None:
        """_async_update_listener reloads on entry.data changes (Reconfigure) without reload warning."""
        from custom_components.arotherm_genia_ebusd import _async_update_listener

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            hass, coord = _make_hass_and_coord(entry)
            hass.data = {DOMAIN: {entry.entry_id: coord}}
            hass.config_entries.async_reload = AsyncMock()
            scheduled: list[Any] = []

            def _capture_task(coro: Any) -> MagicMock:
                scheduled.append(coro)
                coro.close()
                return MagicMock()

            hass.async_create_task = MagicMock(side_effect=_capture_task)

            with (
                patch(
                    "custom_components.arotherm_genia_ebusd._async_sync_tcp_diagnostic_entities",
                    return_value=False,
                ),
                patch(
                    "custom_components.arotherm_genia_ebusd._async_sync_schedule_calendar_entities",
                    return_value=False,
                ),
            ):
                # 1. Pure live option change -> no reload scheduled
                entry.options = {"fallback_poll_interval": 240}
                await _async_update_listener(hass, entry)
                self.assertEqual(len(scheduled), 0)

                # 2. Reconfigure changed entry.data (heating_circuits 1 -> 2) -> reload scheduled
                entry.data = {**entry.data, CONF_HEATING_CIRCUITS: 2}
                await _async_update_listener(hass, entry)
                self.assertEqual(len(scheduled), 1)

            await coord.async_unload()

        asyncio.run(_run())

    def test_controller_device_model_refreshes_on_circuit_traffic_after_reload(
        self,
    ) -> None:
        """Traffic on ebusd/720/... updates Device Registry model from BASV3 to VRC 720 (72000)."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_720,
            CONF_MANUFACTURER,
            MANUFACTURER_VAILLANT,
        )

        entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
        entry.data = {**entry.data, CONF_MANUFACTURER: MANUFACTURER_VAILLANT}
        _, coord = _make_hass_and_coord(entry)
        self.assertEqual(coord.active_controller_circuit, "basv3")

        fake_dev = MagicMock(id="ctrl_dev_id", model="sensoCOMFORT VRC 720/3 (BASV3)")
        fake_dev_reg = MagicMock()
        fake_dev_reg.async_get_device_by_identifier = MagicMock(return_value=fake_dev)

        with patch(
            "homeassistant.helpers.device_registry.async_get",
            return_value=fake_dev_reg,
        ):
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/720/Z1RoomTemp",
                    payload=b'{"temp": {"value": 21.3}}',
                    retain=False,
                )
            )

        self.assertEqual(coord.active_controller_circuit, CIRCUIT_720)
        fake_dev_reg.async_update_device.assert_called_once_with(
            "ctrl_dev_id", model="sensoCOMFORT VRC 720 (72000)"
        )

    def test_invalid_position_suppressed_from_fallback_polls_and_self_heals(
        self,
    ) -> None:
        """ERR: invalid position suppresses repeated fallback polling; transient errors do not; valid telemetry self-heals."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_HMU,
            CIRCUIT_VWZIO,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=2, mixer_module=MIXER_MODULE_VR71)
            _, coord = _make_hass_and_coord(entry)

            # Simulate deterministic ERR: invalid position on older SW=0122 / SW=0607 firmware
            for topic in (
                "ebusd/720/Z1HeatingState",
                "ebusd/720/Z2HeatingState",
                "ebusd/hmu/PowerStatus",
                "ebusd/vwzio/RunStatsHeaterHc",
            ):
                coord._async_on_mqtt_message(
                    MagicMock(
                        topic=topic,
                        payload=b"ERR: invalid position",
                        retain=False,
                    )
                )

            # Transient timeout must NOT suppress polling
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/720/Z1RoomTemp",
                    payload=b"ERR: read timeout",
                    retain=False,
                )
            )

            requested: list[tuple[str, str]] = []

            async def _record_get(circuit: str, message: str) -> None:
                requested.append((circuit, message))

            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(coord, "async_request_get", side_effect=_record_get),
            ):
                await coord._async_force_poll_queue(
                    [
                        (CIRCUIT_BASS3, "Z1HeatingState"),
                        (CIRCUIT_BASS3, "Z2HeatingState"),
                        (CIRCUIT_HMU, "PowerStatus"),
                        (CIRCUIT_VWZIO, "RunStatsHeaterHc"),
                        (CIRCUIT_BASS3, "Z1RoomTemp"),
                    ]
                )

            self.assertEqual(requested, [(CIRCUIT_BASS3, "Z1RoomTemp")])

            # Self-healing: valid telemetry clears suppression
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/720/Z1HeatingState",
                    payload=b'{"value": {"value": "on"}}',
                    retain=False,
                )
            )
            requested.clear()
            with (
                patch("asyncio.sleep", new_callable=AsyncMock),
                patch.object(coord, "async_request_get", side_effect=_record_get),
            ):
                await coord._async_force_poll_queue([(CIRCUIT_BASS3, "Z1HeatingState")])
            self.assertEqual(requested, [(CIRCUIT_BASS3, "Z1HeatingState")])

            await coord.async_unload()

        asyncio.run(_run())

    def test_lpc_enwg_diagnostic_sensors(self) -> None:
        """LPC §14a EnWG sensors sum split outdoor+hydraulic limits, filter 655350 W sentinel, and poll range on demand."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS3,
            CIRCUIT_HMU,
            CIRCUIT_HMUX0,
            CIRCUIT_VWZIO,
        )
        from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            SENSOR_DESCRIPTIONS,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            _, coord = _make_hass_and_coord(entry)

            limit_desc = next(
                d for d in SENSOR_DESCRIPTIONS if d.key == "lpc_power_limit"
            )
            range_desc = next(
                d for d in SENSOR_DESCRIPTIONS if d.key == "lpc_nominal_max_power"
            )
            self.assertFalse(limit_desc.entity_registry_enabled_default)
            self.assertFalse(range_desc.entity_registry_enabled_default)

            limit_ent = SaunierGeniaSensor(coord, limit_desc)
            range_ent = SaunierGeniaSensor(coord, range_desc)

            # 1. Both devices hold 655350 W sentinel -> inactive (None) with lpc_active=False
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/LpcPowerLimit",
                    payload=b'{"value": {"value": 655350}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwzio/LpcPowerLimit",
                    payload=b'{"value": {"value": 655350}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/bass3/GatewayLpcSignal",
                    payload=b'{"value": {"value": "absent"}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwzio/LpcNominalPowerRange",
                    payload=b'{"min_power": {"value": 690}, "max_power": {"value": 2990}}',
                    retain=False,
                )
            )
            self.assertIsNone(limit_ent.native_value)
            limit_attrs = limit_ent.extra_state_attributes or {}
            self.assertFalse(limit_attrs["lpc_active"])
            self.assertIsNone(limit_attrs["outdoor_unit_limit_w"])
            self.assertIsNone(limit_attrs["hydraulic_interface_limit_w"])
            self.assertEqual(limit_attrs["outdoor_unit_raw_w"], 655350.0)
            self.assertEqual(limit_attrs["hydraulic_interface_raw_w"], 655350.0)
            self.assertEqual(limit_attrs["gateway_lpc_signal"], "absent")
            self.assertEqual(limit_attrs["nominal_min_power_w"], 690.0)
            self.assertEqual(limit_attrs["nominal_max_power_w"], 2990.0)

            self.assertEqual(range_ent.native_value, 2990.0)
            range_attrs = range_ent.extra_state_attributes or {}
            self.assertEqual(range_attrs["hydraulic_interface_nominal_max_w"], 2990.0)
            self.assertEqual(range_attrs["nominal_max_power_w"], 2990.0)

            # 2. Real Issue #30 scenario: 1500 W sent to 08 (hmu) + 0 W sent to 76 (vwzio) -> 1500 W total
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/LpcPowerLimit",
                    payload=b'{"value": {"value": 1500}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwzio/LpcPowerLimit",
                    payload=b'{"value": {"value": 0}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/bass3/GatewayLpcSignal",
                    payload=b'{"value": {"value": "present"}}',
                    retain=False,
                )
            )
            self.assertEqual(limit_ent.native_value, 1500.0)
            limit_attrs = limit_ent.extra_state_attributes or {}
            self.assertTrue(limit_attrs["lpc_active"])
            self.assertEqual(limit_attrs["outdoor_unit_limit_w"], 1500.0)
            self.assertEqual(limit_attrs["hydraulic_interface_limit_w"], 0.0)
            self.assertEqual(limit_attrs["gateway_lpc_signal"], "present")

            # 3. Active 4200 W split across outdoor (2990 W) + hydraulic backup heater (1210 W) -> 4200 W
            coord._state[(CIRCUIT_HMU, "LpcPowerLimit")] = {"value": 2990}
            coord._state[(CIRCUIT_VWZIO, "LpcPowerLimit")] = {"value": 1210}
            self.assertEqual(limit_ent.native_value, 4200.0)

            # 4. Active 0 W hard limit on both devices -> 0.0 W (NOT None!)
            coord._state[(CIRCUIT_HMU, "LpcPowerLimit")] = {"value": 0}
            coord._state[(CIRCUIT_VWZIO, "LpcPowerLimit")] = {"value": 0}
            self.assertEqual(limit_ent.native_value, 0.0)
            self.assertTrue((limit_ent.extra_state_attributes or {})["lpc_active"])

            # 5. Combined nominal max power when both outdoor and hydraulic report ranges
            coord._state[(CIRCUIT_HMU, "LpcNominalPowerRange")] = {
                "min_power": 500,
                "max_power": 2500,
            }
            self.assertEqual(range_ent.native_value, 5490.0)
            range_attrs = range_ent.extra_state_attributes or {}
            self.assertEqual(range_attrs["outdoor_unit_nominal_max_w"], 2500.0)
            self.assertEqual(range_attrs["hydraulic_interface_nominal_max_w"], 2990.0)
            self.assertEqual(range_attrs["nominal_min_power_w"], 1190.0)

            # 6. Single-device outdoor-only fallback when vwzio has no LpcPowerLimit
            coord._state.pop((CIRCUIT_VWZIO, "LpcPowerLimit"), None)
            coord._state[(CIRCUIT_HMU, "LpcPowerLimit")] = {"value": 3600}
            self.assertEqual(limit_ent.native_value, 3600.0)

            # 7. Subscription includes GatewayLpcSignal and enabling lpc_nominal_max_power polls both vwzio & outdoor
            self.assertIn((CIRCUIT_BASS3, "GatewayLpcSignal"), limit_ent._subscriptions)
            range_ent.hass = coord.hass
            with patch.object(
                coord, "async_register_optional_poll", return_value=MagicMock()
            ) as mock_opt:
                await range_ent.async_added_to_hass()
            mock_opt.assert_any_call(CIRCUIT_VWZIO, "LpcNominalPowerRange")
            mock_opt.assert_any_call(CIRCUIT_HMUX0, "LpcNominalPowerRange")
            self.assertEqual(mock_opt.call_count, 2)

            await coord.async_unload()

        asyncio.run(_run())

    def test_hmux0_ignores_stale_legacy_hmu_yield_fallback(self) -> None:
        """HMUX0 units must not fall back to coarse legacy hmu/Yield* kWh counters."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_HMU,
            CIRCUIT_HMUX0,
        )
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_env_yield_cool_wh,
            _get_env_yield_hc_wh,
            _get_env_yield_hwc_wh,
            _get_thermal_cool_wh,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            _, coord = _make_hass_and_coord(entry)

            # Stale retained MQTT messages from legacy 08.hmu.csv (whole kWh)
            coord._state[(CIRCUIT_HMU, "YieldHc")] = {"value": 764}
            coord._state[(CIRCUIT_HMU, "YieldHwc")] = {"value": 210}
            coord._state[(CIRCUIT_HMU, "YieldCooling")] = {"value": 55}

            # On HMUX0 without PrEnergy* yet: must return None (never leak coarse kWh)
            coord._active_outdoor_circuit = CIRCUIT_HMUX0
            self.assertIsNone(_get_env_yield_hc_wh(coord))
            self.assertIsNone(_get_env_yield_hwc_wh(coord))
            self.assertIsNone(_get_env_yield_cool_wh(coord))
            self.assertIsNone(_get_thermal_cool_wh(coord))

            # On legacy HMU: fallback continues to return kWh * 1000
            coord._active_outdoor_circuit = CIRCUIT_HMU
            self.assertEqual(_get_env_yield_hc_wh(coord), 764000.0)
            self.assertEqual(_get_env_yield_hwc_wh(coord), 210000.0)
            self.assertEqual(_get_env_yield_cool_wh(coord), 55000.0)
            self.assertEqual(_get_thermal_cool_wh(coord), 55000.0)

            await coord.async_unload()

        asyncio.run(_run())

    def test_vwz00_hydraulic_circuit_aliasing_resolution_and_tcp_scan(self) -> None:
        """ID=VWZ00 (76.vwz.csv) aliases ebusd/vwz/* to vwzio, resolves polls, and clears missing_custom_csv."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_BASS2,
            CIRCUIT_HMU,
            CIRCUIT_VWZ,
            CIRCUIT_VWZIO,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            _, coord = _make_hass_and_coord(entry)

            # 1. Hardware scan on address 76 with ID=VWZ00;SW=0522;HW=5103 switches active hydraulic circuit to vwz
            coord._async_apply_scan_device_info(
                "76",
                detected_id="VWZ00",
                detected_sw="0522",
                detected_hw="5103",
                payload_hint='MF=Vaillant;ID=VWZ00;SW=0522;HW=5103 loaded "vaillant/76.vwz.csv"',
            )
            self.assertEqual(coord.active_hydraulic_circuit, CIRCUIT_VWZ)
            self.assertEqual(coord.resolve_circuit(CIRCUIT_VWZIO), CIRCUIT_VWZ)
            self.assertEqual(coord.resolve_circuit("76"), CIRCUIT_VWZ)

            # 2. Incoming MQTT messages on ebusd/vwz/... mirror to CIRCUIT_VWZIO and clear missing_custom_csv
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/HMUStatusCode",
                    payload=b'{"status": {"value": "standby"}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/bass2/Z1RoomTemp",
                    payload=b'{"temp": {"value": 21.0}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwz/PowerStatus",
                    payload=b'{"status": {"value": "standby"}, "power": {"value": 12.5}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwz/Currenterror",
                    payload=b'{"error": {"value": "-"}}',
                    retain=False,
                )
            )
            self.assertEqual(coord.active_outdoor_circuit, CIRCUIT_HMU)
            self.assertEqual(coord.active_controller_circuit, CIRCUIT_BASS2)
            self.assertEqual(
                coord.get_float(CIRCUIT_VWZIO, "PowerStatus", "power"), 12.5
            )
            self.assertTrue(coord._has_all_required_csv_circuits())

            # 3. Hardware scan with VWZIO restores active_hydraulic_circuit back to vwzio
            coord._async_apply_scan_device_info(
                "76",
                detected_id="VWZIO",
                detected_sw="0500",
                detected_hw="0504",
            )
            self.assertEqual(coord.active_hydraulic_circuit, CIRCUIT_VWZIO)
            self.assertEqual(coord.resolve_circuit(CIRCUIT_VWZIO), CIRCUIT_VWZIO)

            await coord.async_unload()

        asyncio.run(_run())

    def test_hmu00_zero_thermal_derives_from_b516_env_yield_and_electric(self) -> None:
        """HMU00 SW=0522 (PrEnergyThermal*=0, PrEnergyEnvYield*>0) derives thermal Wh and COP/EER."""
        from custom_components.arotherm_genia_ebusd.const import (
            CALC_CIRCUIT,
            CALC_COOL_EER,
            CALC_GLOBAL_EFFICIENCY,
            CALC_HC_COP,
            CALC_HWC_COP,
        )
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_thermal_cool_wh,
            _get_thermal_hc_wh,
            _get_thermal_hwc_wh,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            _, coord = _make_hass_and_coord(entry)

            # Real GeniaAir Split 12 (HMU00 SW=0522 HW=5103 + VWZ00) telemetry
            for topic, payload in (
                ("ebusd/hmu/PrEnergyElectricHc", b'{"energy": {"value": 25851000}}'),
                ("ebusd/hmu/PrEnergyElectricHwc", b'{"energy": {"value": 4396000}}'),
                ("ebusd/hmu/PrEnergyElectricCool", b'{"energy": {"value": 7807000}}'),
                ("ebusd/hmu/PrEnergyThermalHc", b'{"energy": {"value": 0}}'),
                ("ebusd/hmu/PrEnergyThermalHwc", b'{"energy": {"value": 0}}'),
                ("ebusd/hmu/PrEnergyThermalCool", b'{"energy": {"value": 0}}'),
                ("ebusd/hmu/PrEnergyEnvYieldHc", b'{"energy": {"value": 78115000}}'),
                ("ebusd/hmu/PrEnergyEnvYieldHwc", b'{"energy": {"value": 7680000}}'),
                ("ebusd/hmu/PrEnergyEnvYieldCool", b'{"energy": {"value": 34024000}}'),
                ("ebusd/vwz/PrEnergyElectricHc", b'{"energy": {"value": 0}}'),
                ("ebusd/vwz/PrEnergyElectricHwc", b'{"energy": {"value": 0}}'),
                ("ebusd/vwz/PrEnergyThermalHc", b'{"energy": {"value": 0}}'),
                ("ebusd/vwz/PrEnergyThermalHwc", b'{"energy": {"value": 0}}'),
            ):
                coord._async_on_mqtt_message(
                    MagicMock(topic=topic, payload=payload, retain=False)
                )

            self.assertEqual(_get_thermal_hc_wh(coord), 103966000.0)
            self.assertEqual(_get_thermal_hwc_wh(coord), 12076000.0)
            self.assertEqual(_get_thermal_cool_wh(coord), 34024000.0)
            self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_HC_COP, "value"), 4.02)
            self.assertEqual(coord.get_float(CALC_CIRCUIT, CALC_HWC_COP, "value"), 2.75)
            self.assertEqual(
                coord.get_float(CALC_CIRCUIT, CALC_COOL_EER, "value"), 4.36
            )
            self.assertEqual(
                coord.get_float(CALC_CIRCUIT, CALC_GLOBAL_EFFICIENCY, "value"), 3.94
            )

            # Positive direct PrEnergyThermalHc still takes precedence on HMUX0/modern HMU
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/PrEnergyThermalHc",
                    payload=b'{"energy": {"value": 99000000}}',
                    retain=False,
                )
            )
            self.assertEqual(_get_thermal_hc_wh(coord), 99000000.0)

            await coord.async_unload()

        asyncio.run(_run())

    def test_vwz_late_detection_triggers_missing_hydraulic_rehydration(self) -> None:
        """Switching active hydraulic circuit vwzio -> vwz after initial hydration re-polls missing registers."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_VWZ,
            CIRCUIT_VWZIO,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            _, coord = _make_hass_and_coord(entry)

            # Before initial hydration starts, switching vwzio -> vwz must NOT start an early hydration task
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwz/SecondaryCircuitStatus",
                    payload=b'{"0": {"value": 0}, "1": {"value": 1}}',
                    retain=False,
                )
            )
            self.assertEqual(coord.active_hydraulic_circuit, CIRCUIT_VWZ)
            self.assertIsNone(coord._hydration_task)
            await coord.async_unload()

            # After initial hydration already finished while circuit was still default vwzio,
            # receiving a vwz MQTT message must re-hydrate missing hydraulic registers (e.g. Currenterror,
            # RunStatsHwcValveSwitches) while skipping already-cached messages.
            hass2, coord2 = _make_hass_and_coord(entry)
            hass2.async_create_background_task = MagicMock(
                side_effect=lambda coro, name=None: asyncio.create_task(coro)
            )
            coord2._initial_hydration_started = True
            scheduled_queues: list[list[tuple[str, str]]] = []

            async def _fake_run_queue(messages: list[tuple[str, str]]) -> None:
                scheduled_queues.append(list(messages))

            coord2._async_run_hydration_queue = _fake_run_queue  # type: ignore[method-assign]

            # Stay on default vwzio -> no extra re-hydration
            coord2._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwzio/SecondaryCircuitStatus",
                    payload=b'{"0": {"value": 0}}',
                    retain=False,
                )
            )
            self.assertEqual(coord2.active_hydraulic_circuit, CIRCUIT_VWZIO)
            self.assertEqual(scheduled_queues, [])

            # First frame on ebusd/vwz/PrEnergyElectricHc transitions vwzio -> vwz
            coord2._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwz/PrEnergyElectricHc",
                    payload=b'{"energy": {"value": 114000}}',
                    retain=False,
                )
            )
            self.assertEqual(coord2.active_hydraulic_circuit, CIRCUIT_VWZ)
            self.assertIsNotNone(coord2._hydration_task)
            await coord2._hydration_task  # type: ignore[misc]
            self.assertEqual(len(scheduled_queues), 1)
            queued = scheduled_queues[0]
            self.assertIn((CIRCUIT_VWZ, "Currenterror"), queued)
            self.assertIn((CIRCUIT_VWZ, "RunStatsHwcValveSwitches"), queued)
            # Message that triggered the transition is already cached -> not re-polled
            self.assertNotIn((CIRCUIT_VWZ, "PrEnergyElectricHc"), queued)
            # Zero-regression check: subsequent vwz frames do not trigger duplicate re-hydration
            coord2._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/vwz/PrEnergyElectricHwc",
                    payload=b'{"energy": {"value": 0}}',
                    retain=False,
                )
            )
            self.assertEqual(len(scheduled_queues), 1)

            # Same behavior when detected via TCP scan.76 while a hydration queue is already active
            _, coord3 = _make_hass_and_coord(entry)
            coord3._initial_hydration_started = True
            coord3._pending_hydration = [(CIRCUIT_VWZIO, "PrEnergyElectricHc")]
            fake_running_task = MagicMock()
            fake_running_task.done.return_value = False
            coord3._hydration_task = fake_running_task
            coord3._async_apply_scan_device_info(
                "76",
                detected_id="VWZ00",
                detected_sw="0522",
                detected_hw="5103",
                payload_hint='MF=Vaillant;ID=VWZ00;SW=0522;HW=5103 loaded "vaillant/76.vwz.csv"',
            )
            self.assertEqual(coord3.active_hydraulic_circuit, CIRCUIT_VWZ)
            self.assertIn((CIRCUIT_VWZ, "Currenterror"), coord3._pending_hydration)
            self.assertIn(
                (CIRCUIT_VWZ, "RunStatsHwcValveSwitches"), coord3._pending_hydration
            )
            # Already pending on vwzio -> not duplicated
            self.assertNotIn(
                (CIRCUIT_VWZ, "PrEnergyElectricHc"), coord3._pending_hydration
            )
            coord3._hydration_task = None

            await coord2.async_unload()
            await coord3.async_unload()

        asyncio.run(_run())

    def test_opt_in_outdoor_stats_polling_with_gateway_and_hmu_counter_shadowing(
        self,
    ) -> None:
        """Issue #32: opt-in gateway outdoor/hydraulic polling skips controller/r9 msgs, and HMU counters don't shadow."""
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_HMU,
            CIRCUIT_VWZIO,
            CONF_HAS_MIGO_LINK,
            CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY,
        )
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_compressor_hours,
            _get_compressor_starts,
        )

        async def _run() -> None:
            # 1. Default (opt-in OFF) with cloud gateway present -> zero fallback polling
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            entry.data[CONF_HAS_MIGO_LINK] = True
            entry.options = {CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY: False}
            hass, coord = _make_hass_and_coord(entry)
            coord._active_outdoor_circuit = CIRCUIT_HMU
            coord._outdoor_b516_energy_detected = True

            polled_calls: list[tuple[list[tuple[str, str]], bool]] = []

            async def _fake_force_poll(
                messages: list[tuple[str, str]], *, expand_timer_slots: bool = False
            ) -> None:
                polled_calls.append((list(messages), expand_timer_slots))

            coord._async_force_poll_queue = _fake_force_poll  # type: ignore[method-assign]
            hass.async_create_background_task = MagicMock(
                side_effect=lambda coro, name=None: asyncio.create_task(coro)
            )

            with patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_track_time_interval"
            ) as mock_track:
                coord.async_update_options()
                mock_track.assert_not_called()

            await coord._async_run_fallback_poll(datetime.now(UTC))
            await coord._async_run_fallback_slow_poll(datetime.now(UTC))
            self.assertEqual(polled_calls, [])

            # 2. Opt-in ON with cloud gateway present -> supplementary outdoor + hydraulic polling only
            entry.options = {CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY: True}
            with patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_track_time_interval",
                return_value=MagicMock(),
            ) as mock_track:
                coord.async_update_options()
                self.assertEqual(mock_track.call_count, 2)

            await coord._async_run_fallback_poll(datetime.now(UTC))
            self.assertIsNotNone(coord._hydration_task)
            await coord._hydration_task  # type: ignore[misc]
            self.assertEqual(len(polled_calls), 1)
            fast_msgs, fast_expand = polled_calls[0]
            self.assertFalse(fast_expand)
            # Polls missing outdoor/refrigerant/energy registers
            self.assertIn((CIRCUIT_HMU, "RunDataFan1Speed"), fast_msgs)
            self.assertIn((CIRCUIT_HMU, "RunDataFlowTempDesired"), fast_msgs)
            self.assertIn((CIRCUIT_HMU, "RunDataEEVPositionAbs"), fast_msgs)
            self.assertIn((CIRCUIT_HMU, "RunDataEvaporationTemp"), fast_msgs)
            self.assertIn((CIRCUIT_HMU, "SubcoolingTemp"), fast_msgs)
            self.assertIn((CIRCUIT_HMU, "PrEnergyElectricHc"), fast_msgs)
            self.assertIn((CIRCUIT_VWZIO, "PrEnergyElectricHc"), fast_msgs)
            # Never polls controller registers or eBUSd r1/r2/r9 registers in supplementary mode
            self.assertFalse(any(c == CIRCUIT_BASS3 for c, _ in fast_msgs))
            self.assertNotIn((CIRCUIT_HMU, "RunDataFlowTemp"), fast_msgs)
            self.assertNotIn((CIRCUIT_HMU, "YieldHc"), fast_msgs)

            await coord._async_run_fallback_slow_poll(datetime.now(UTC))
            self.assertIsNotNone(coord._hydration_task)
            await coord._hydration_task  # type: ignore[misc]
            self.assertEqual(len(polled_calls), 2)
            slow_msgs, slow_expand = polled_calls[1]
            self.assertFalse(slow_expand)
            self.assertIn((CIRCUIT_HMU, "RunStatsCompressorStarts"), slow_msgs)
            self.assertIn((CIRCUIT_HMU, "RunStatsCompressorHours"), slow_msgs)
            self.assertNotIn((CIRCUIT_HMU, "RunDataEEVPositionAbs"), slow_msgs)
            self.assertIn((CIRCUIT_VWZIO, "Currenterror"), slow_msgs)
            self.assertFalse(any(c == CIRCUIT_BASS3 for c, _ in slow_msgs))
            self.assertNotIn((CIRCUIT_HMU, "CompressorHours"), slow_msgs)

            # 3. HMU00 monotonic counter shadowing fix: stale startup RunStats* must not shadow live r9 Compressor*
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/RunStatsCompressorStarts",
                    payload=b'{"value": {"value": 1210}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/CompressorStarts",
                    payload=b'{"value": {"value": 1213}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/RunStatsCompressorHours",
                    payload=b'{"value": {"value": 5272}}',
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/CompressorHours",
                    payload=b'{"value": {"value": 5387}}',
                    retain=False,
                )
            )
            self.assertEqual(_get_compressor_starts(coord), 1213)
            self.assertEqual(_get_compressor_hours(coord), 5387)

            await coord.async_unload()

        asyncio.run(_run())

    def test_issue37_energy_integral_freshness_and_mode_compressor_stats(self) -> None:
        """Issue #37: Fresher live EnergyIntegral beats stale RunDataEnergyIntegral, HMUX0 polls target flow/EEV, and mode compressor stats never shadow."""
        from datetime import UTC, datetime

        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_HMU,
            CIRCUIT_HMUX0,
            CONF_HAS_MIGO_LINK,
            CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY,
        )
        from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
            _get_compressor_cool_hours,
            _get_compressor_cool_starts,
            _get_compressor_hc_hours,
            _get_compressor_hc_starts,
            _get_compressor_hwc_hours,
            _get_compressor_hwc_starts,
            _get_energy_integral,
        )

        async def _run() -> None:
            entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_NONE)
            entry.data[CONF_HAS_MIGO_LINK] = True
            entry.options = {CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY: True}
            hass, coord = _make_hass_and_coord(entry)
            coord._active_outdoor_circuit = CIRCUIT_HMU

            # 1. Retained stale RunDataEnergyIntegral (-179) vs live r9 EnergyIntegral (-92)
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/hmu/RunDataEnergyIntegral",
                    payload=b'{"value": {"value": -179}}',
                    retain=True,
                )
            )
            self.assertEqual(_get_energy_integral(coord), -179)

            with patch(
                "custom_components.arotherm_genia_ebusd.coordinator.time.time",
                return_value=1000.0,
            ):
                coord._async_on_mqtt_message(
                    MagicMock(
                        topic="ebusd/hmu/EnergyIntegral",
                        payload=b'{"value": {"value": -92}}',
                        retain=False,
                    )
                )
            self.assertEqual(_get_energy_integral(coord), -92)

            # 2. Without --mqttretain: one-shot startup hydration RunDataEnergyIntegral (-84)
            # at t=1100 followed by live r9 EnergyIntegral (-83) at t=1400 -> must report -83
            with patch(
                "custom_components.arotherm_genia_ebusd.coordinator.time.time",
                return_value=1100.0,
            ):
                coord._async_on_mqtt_message(
                    MagicMock(
                        topic="ebusd/hmu/RunDataEnergyIntegral",
                        payload=b'{"value": {"value": -84}}',
                        retain=False,
                    )
                )
            self.assertEqual(_get_energy_integral(coord), -84)

            with patch(
                "custom_components.arotherm_genia_ebusd.coordinator.time.time",
                return_value=1400.0,
            ):
                coord._async_on_mqtt_message(
                    MagicMock(
                        topic="ebusd/hmu/EnergyIntegral",
                        payload=b'{"value": {"value": -83}}',
                        retain=False,
                    )
                )
            self.assertEqual(_get_energy_integral(coord), -83)

            # 3. Mode-specific compressor runtime & starts: stale retained RunStatsCompressor*
            # must never shadow higher live Compressor* counters on HMU00 (drag0n141 dump values)
            for topic, payload, retain in (
                (
                    "ebusd/hmu/RunStatsCompressorHc",
                    b'{"runtime": {"value": 230257}, "cycles": {"value": 842}}',
                    True,
                ),
                (
                    "ebusd/hmu/CompressorHc",
                    b'{"runtime": {"value": 312714}, "cycles": {"value": 1049}}',
                    False,
                ),
                (
                    "ebusd/hmu/RunStatsCompressorHwc",
                    b'{"runtime": {"value": 11758}, "cycles": {"value": 10}}',
                    True,
                ),
                (
                    "ebusd/hmu/CompressorHwc",
                    b'{"runtime": {"value": 22001}, "cycles": {"value": 159}}',
                    False,
                ),
                (
                    "ebusd/hmu/RunStatsCompressorCool",
                    b'{"runtime": {"value": 60}, "cycles": {"value": 1}}',
                    True,
                ),
                (
                    "ebusd/hmu/CompressorCool",
                    b'{"runtime": {"value": 180}, "cycles": {"value": 4}}',
                    False,
                ),
            ):
                coord._async_on_mqtt_message(
                    MagicMock(topic=topic, payload=payload, retain=retain)
                )

            self.assertEqual(_get_compressor_hc_hours(coord), 5211.9)
            self.assertEqual(_get_compressor_hc_starts(coord), 1049)
            self.assertEqual(_get_compressor_hwc_hours(coord), 366.7)
            self.assertEqual(_get_compressor_hwc_starts(coord), 159)
            self.assertEqual(_get_compressor_cool_hours(coord), 3.0)
            self.assertEqual(_get_compressor_cool_starts(coord), 4)

            # 4. HMUX0 supplementary gateway mode also polls RunDataFlowTempDesired & RunDataEEVPositionAbs
            coord._active_outdoor_circuit = CIRCUIT_HMUX0
            polled: list[list[tuple[str, str]]] = []

            async def _fake_poll(
                messages: list[tuple[str, str]], *, expand_timer_slots: bool = False
            ) -> None:
                polled.append(list(messages))

            coord._async_force_poll_queue = _fake_poll  # type: ignore[method-assign]
            hass.async_create_background_task = MagicMock(
                side_effect=lambda coro, name=None: asyncio.create_task(coro)
            )
            await coord._async_run_fallback_poll(datetime.now(UTC))
            self.assertIsNotNone(coord._hydration_task)
            await coord._hydration_task  # type: ignore[misc]
            self.assertEqual(len(polled), 1)
            self.assertIn((CIRCUIT_HMUX0, "RunDataFlowTempDesired"), polled[0])
            self.assertIn((CIRCUIT_HMUX0, "RunDataEEVPositionAbs"), polled[0])

            await coord.async_unload()

        asyncio.run(_run())

    def test_issue38_vr70_vr71_mc_operation_pump_field_and_vwz_ai_model(self) -> None:
        """Issue #38: McXOperation maps master byte 3 to pump (not slave status), and VWZ AI is listed."""
        from custom_components.arotherm_genia_ebusd.binary_sensor import (
            _check_vr70_mc1_pump,
            _make_vr71_mc_pump_checker,
        )
        from custom_components.arotherm_genia_ebusd.const import (
            CIRCUIT_VR70,
            CIRCUIT_VR71,
            INDOOR_MODEL_SPECS,
            INDOOR_MODELS_VAILLANT,
        )

        # 1. VWZ AI present in Vaillant indoor model list & specs
        self.assertIn("VWZ AI", INDOOR_MODELS_VAILLANT)
        self.assertIn("VWZ AI", INDOOR_MODEL_SPECS)

        # 2. 26.vr_71.csv and 52.vr_70.csv put pump on master byte 3 and status on slave byte 1
        for csv_name, expected_msgs in (
            ("26.vr_71.csv", ("Mc1Operation", "Mc2Operation", "Mc3Operation")),
            ("52.vr_70.csv", ("Mc1Operation", "Mc2Operation")),
        ):
            csv_text = (CSV_DIR / csv_name).read_text(encoding="utf-8")
            for msg_name in expected_msgs:
                line = next(
                    (
                        ln
                        for ln in csv_text.splitlines()
                        if ln.startswith(f"uw,,,{msg_name},")
                    ),
                    None,
                )
                self.assertIsNotNone(line, f"{msg_name} missing in {csv_name}")
                assert line is not None
                self.assertIn(
                    ",pump,,UCH,0=off;1=on;2=cooling;4=keep_operable,",
                    line,
                )
                self.assertIn(",status,s,UCH,0=off;1=on,", line)

        # 3. Pump binary sensor checker: OFF when master pump=off even if slave status=on; ON for on/cooling
        entry = _make_entry(heating_circuits=1, mixer_module=MIXER_MODULE_VR71)
        _hass, coord = _make_hass_and_coord(entry)
        mc1_vr71 = _make_vr71_mc_pump_checker(1)

        coord._state[(CIRCUIT_VR71, "Mc1Operation")] = {
            "pump": "off",
            "flowtempdesired": 0.0,
            "status": "on",
            "mixer": -100,
        }
        self.assertFalse(mc1_vr71(coord))

        coord._state[(CIRCUIT_VR71, "Mc1Operation")]["pump"] = "on"
        self.assertTrue(mc1_vr71(coord))

        coord._state[(CIRCUIT_VR71, "Mc1Operation")]["pump"] = "cooling"
        self.assertTrue(mc1_vr71(coord))

        coord._state[(CIRCUIT_VR71, "Mc1Operation")]["pump"] = "keep_operable"
        self.assertFalse(mc1_vr71(coord))

        coord._state[(CIRCUIT_VR70, "Mc1Operation")] = {
            "pump": "off",
            "flowtempdesired": 0.0,
            "status": "on",
            "mixer": -100,
        }
        self.assertFalse(_check_vr70_mc1_pump(coord))
        coord._state[(CIRCUIT_VR70, "Mc1Operation")]["pump"] = "cooling"
        self.assertTrue(_check_vr70_mc1_pump(coord))


if __name__ == "__main__":
    unittest.main()
