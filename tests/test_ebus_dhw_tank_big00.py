"""Unit tests for optional Vaillant uniSTOR exclusive (a2 / BIG00) eBUS DHW cylinder support."""

from __future__ import annotations

import json
import os
import sys
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.dirname(__file__))

import setup_mocks  # noqa: F401
from homeassistant.helpers import device_registry as dr_mod
from homeassistant.helpers import entity_registry as er_mod

from custom_components.arotherm_genia_ebusd import (
    _async_cleanup_unconfigured_hardware_registry,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BIG00,
    CONF_CONTROLLER_FAMILY,
    CONF_EBUSD_TCP_HOST,
    CONF_EBUSD_TCP_PORT,
    CONF_ENABLE_EBUSD_TCP,
    CONF_FALLBACK_POLL_INTERVAL,
    CONF_HAS_EBUS_DHW_TANK,
    CONF_HAS_MIGO_LINK,
    CONF_HAS_WIRELESS_ROOM_UNIT,
    CONF_HEATING_CIRCUITS,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MIXER_MODULE,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY,
    CONTROLLER_FAMILY_VRC700,
    CONTROLLER_FAMILY_VRC720,
    DEVICE_DHW_TANK,
    DOMAIN,
    ISSUE_OUTDATED_CONTROLLER_CSV,
    MANUFACTURER_VAILLANT,
    MIXER_MODULE_NONE,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.ebusd_tcp import parse_ebusd_info_hardware
from custom_components.arotherm_genia_ebusd.entity import build_device_info
from custom_components.arotherm_genia_ebusd.sensor import (
    SaunierGeniaSensor,
)
from custom_components.arotherm_genia_ebusd.sensor import (
    async_setup_entry as async_setup_sensors,
)
from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
    SENSOR_DESCRIPTIONS,
)


def _make_entry(
    *,
    entry_id: str = "big00_test",
    has_dhw_tank: bool = True,
    has_migo_link: bool = True,
    poll_outdoor_with_gw: bool = False,
    enable_tcp: bool = False,
    controller_family: str = CONTROLLER_FAMILY_VRC700,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.domain = DOMAIN
    entry.data = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A",
        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
        CONF_CONTROLLER_FAMILY: controller_family,
        CONF_HAS_WIRELESS_ROOM_UNIT: False,
        CONF_HAS_MIGO_LINK: has_migo_link,
        CONF_HEATING_CIRCUITS: 1,
        CONF_MIXER_MODULE: MIXER_MODULE_NONE,
        CONF_HAS_EBUS_DHW_TANK: has_dhw_tank,
    }
    entry.options = {
        CONF_ENABLE_EBUSD_TCP: enable_tcp,
        CONF_EBUSD_TCP_HOST: "127.0.0.1",
        CONF_EBUSD_TCP_PORT: 8888,
        CONF_FALLBACK_POLL_INTERVAL: 300,
        CONF_POLL_OUTDOOR_STATS_WITH_GATEWAY: poll_outdoor_with_gw,
    }
    return entry


class _FakeTcpStream:
    """Scripted eBUSd TCP reader/writer capturing commands sent by the coordinator."""

    def __init__(self, responses: dict[str, list[list[str]]]) -> None:
        self._responses = {k: list(v) for k, v in responses.items()}
        self._queue: list[bytes] = []
        self.commands: list[str] = []

    def write(self, data: bytes) -> None:
        cmd = data.decode("ascii").strip()
        self.commands.append(cmd)
        if cmd == "quit":
            return
        reply_list = self._responses.get(cmd)
        if reply_list:
            block = reply_list.pop(0)
            for line in block:
                self._queue.append(f"{line}\n".encode("ascii"))
            self._queue.append(b"\n")
        else:
            self._queue.append(b"\n")

    async def drain(self) -> None:
        return None

    async def readline(self) -> bytes:
        if not self._queue:
            return b""
        return self._queue.pop(0)

    def close(self) -> None:
        return None

    async def wait_closed(self) -> None:
        return None


class TestEbusDhwTankBig00(unittest.IsolatedAsyncioTestCase):
    """Test suite for opt-in Vaillant uniSTOR exclusive (a2 / BIG00) support."""

    def test_parse_ebusd_info_hardware_detects_big00_only_when_scanned(self) -> None:
        """parse_ebusd_info_hardware sets has_ebus_dhw_tank=True if a2/BIG00 is scanned, else None."""
        lines_with_a2 = [
            "signal: acquired",
            'address 08: slave #11, scanned "MF=Vaillant;ID=HMU00;SW=0901;HW=5103", loaded "vaillant/08.hmu.HW5103.csv"',
            'address 15: slave #2, scanned "MF=Vaillant;ID=70000;SW=0615;HW=6903", loaded "vaillant/15.700.csv"',
            'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603", loaded "vaillant/a2.big00.csv"',
        ]
        hw_with = parse_ebusd_info_hardware(lines_with_a2, ("127.0.0.1", 8888))
        self.assertIs(hw_with.has_ebus_dhw_tank, True)

        lines_without_a2 = lines_with_a2[:-1]
        hw_without = parse_ebusd_info_hardware(lines_without_a2, ("127.0.0.1", 8888))
        self.assertIsNone(hw_without.has_ebus_dhw_tank)

    async def test_sensor_gating_and_mqtt_decoding(self) -> None:
        """BIG00 sensors are created only when enabled and decode confirmed JSON payloads."""
        hass = MagicMock()
        entry_off = _make_entry(entry_id="tank_off", has_dhw_tank=False)
        coord_off = SaunierGeniaCoordinator(hass, entry_off)
        hass.data = {DOMAIN: {entry_off.entry_id: coord_off}}
        added_off: list[Any] = []
        await async_setup_sensors(hass, entry_off, added_off.extend)
        self.assertFalse(
            any(
                getattr(e.entity_description, "circuit", None) == CIRCUIT_BIG00
                for e in added_off
                if hasattr(e, "entity_description")
            )
        )

        entry_on = _make_entry(entry_id="tank_on", has_dhw_tank=True)
        coord_on = SaunierGeniaCoordinator(hass, entry_on)
        hass.data = {DOMAIN: {entry_on.entry_id: coord_on}}
        added_on: list[Any] = []
        await async_setup_sensors(hass, entry_on, added_on.extend)
        big00_entities = {
            e.entity_description.key: e
            for e in added_on
            if hasattr(e, "entity_description")
            and e.entity_description.circuit == CIRCUIT_BIG00
        }
        self.assertEqual(
            set(big00_entities.keys()),
            {"dhw_tank_temp_top", "dhw_tank_temp_bottom", "dhw_tank_energy_level"},
        )

        # Feed exact confirmed payloads from #39 / #725
        coord_on._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/big00/StorageTemps",
                payload=json.dumps(
                    {"top": {"value": 54.94}, "bottom": {"value": 53.0}}
                ),
                retain=False,
            )
        )
        coord_on._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/big00/EnergyLevel",
                payload=json.dumps({"level": {"value": 55}}),
                retain=False,
            )
        )
        self.assertAlmostEqual(big00_entities["dhw_tank_temp_top"].native_value, 54.94)
        self.assertAlmostEqual(
            big00_entities["dhw_tank_temp_bottom"].native_value, 53.0
        )
        self.assertEqual(big00_entities["dhw_tank_energy_level"].native_value, 55)

        dev_info = build_device_info(coord_on, DEVICE_DHW_TANK)
        name = dev_info.name if hasattr(dev_info, "name") else dev_info["name"]
        model = dev_info.model if hasattr(dev_info, "model") else dev_info["model"]
        self.assertEqual(name, "uniSTOR exclusive (DHW Cylinder)")
        self.assertIn("BIG00", str(model))

    async def test_gateway_mode_polls_only_big00_and_skips_fresh_values(self) -> None:
        """With has_migo_link=True and has_ebus_dhw_tank=True, fast poll queries only BIG00 and respects freshness."""
        hass = MagicMock()
        entry = _make_entry(
            entry_id="tank_gw",
            has_dhw_tank=True,
            has_migo_link=True,
            poll_outdoor_with_gw=False,
        )
        coord = SaunierGeniaCoordinator(hass, entry)

        with patch(
            "custom_components.arotherm_genia_ebusd.coordinator.async_track_time_interval",
            return_value=MagicMock(),
        ) as mock_track:
            coord.async_update_options()
            # Only fast timer scheduled (not hourly slow poll)
            self.assertEqual(mock_track.call_count, 1)
            self.assertIsNotNone(coord._fallback_poll_unsub)
            self.assertIsNone(coord._fallback_slow_poll_unsub)

        queued: list[list[tuple[str, str]]] = []

        async def _fake_queue(msgs: list[tuple[str, str]]) -> None:
            queued.append(list(msgs))

        with (
            patch.object(coord, "_async_force_poll_queue", side_effect=_fake_queue),
            patch.object(
                coord,
                "_schedule_background_task",
                side_effect=lambda coro, **_kw: (
                    hass.loop.create_task(coro) if False else coro
                ),
            ) as mock_sched,
        ):
            # Capture coroutine and run it directly
            scheduled_coros: list[Any] = []
            mock_sched.side_effect = lambda coro, **_kw: (
                scheduled_coros.append(coro) or MagicMock(done=lambda: True)
            )
            await coord._async_run_fallback_poll(MagicMock())
            self.assertEqual(len(scheduled_coros), 1)
            await scheduled_coros.pop()
            self.assertEqual(
                queued,
                [[(CIRCUIT_BIG00, "StorageTemps"), (CIRCUIT_BIG00, "EnergyLevel")]],
            )

            # Once fresh telemetry arrived, polling is skipped (e.g. local r9 active)
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/big00/StorageTemps",
                    payload=json.dumps(
                        {"top": {"value": 55.0}, "bottom": {"value": 52.0}}
                    ),
                    retain=False,
                )
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/big00/EnergyLevel",
                    payload=json.dumps({"level": {"value": 55}}),
                    retain=False,
                )
            )
            queued.clear()
            await coord._async_run_fallback_poll(MagicMock())
            self.assertEqual(scheduled_coros, [])
            self.assertEqual(queued, [])

    async def test_tcp_info_runs_targeted_scan_a2_with_cooldown_and_verifies_csv(
        self,
    ) -> None:
        """TCP info runs targeted `scan a2` after `scan: finished` when enabled, refreshes info, and hydrates BIG00."""
        hass = MagicMock()
        entry = _make_entry(entry_id="tank_tcp", has_dhw_tank=True, enable_tcp=True)
        coord = SaunierGeniaCoordinator(hass, entry)

        info_without_a2 = [
            "version: ebusd 26.1.26.1",
            "signal: acquired",
            "scan: finished",
            'address 15: slave #2, scanned "MF=Vaillant;ID=70000;SW=0615;HW=6903", loaded "vaillant/15.700.csv"',
        ]
        info_with_a2 = [
            *info_without_a2,
            'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603", loaded "vaillant/a2.big00.csv"',
        ]
        stream = _FakeTcpStream(
            {
                "info": [info_without_a2, info_with_a2],
                "scan a2": [["a2;Vaillant;BIG00;0008;5603"]],
                "find StorageTemps": [["big00 StorageTemps = 54.94;53.00"]],
                "find EnergyLevel": [["big00 EnergyLevel = 55"]],
                "find SystemOperatingState": [["700 SystemOperatingState = heating"]],
                "find Z1Status": [["700 Z1Status = auto"]],
                "find Hc3CircuitType": [["700 Hc3CircuitType = inactive"]],
                "find HwcEnabled": [["700 HwcEnabled = yes"]],
                "find -w -f HwcSFMode": [
                    ["w,700,HwcSFMode,,,15,b524,020101ff0d00,value,,UCH,,, "]
                ],
            }
        )

        scheduled: list[Any] = []
        with (
            patch.object(
                coord,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream, stream)),
            ),
            patch.object(
                coord, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ) as mock_serials,
            patch.object(
                coord,
                "_schedule_background_task",
                side_effect=lambda coro, **_kw: (
                    scheduled.append(coro) or MagicMock(done=lambda: True)
                ),
            ),
            patch.object(coord, "_async_set_repair_issue") as mock_repair,
        ):
            await coord._async_fetch_ebusd_tcp_info()
            for coro in scheduled:
                coro.close()

        self.assertIn("scan a2", stream.commands)
        self.assertEqual(stream.commands.count("info"), 2)
        self.assertEqual(coord.get_device_detected_id(DEVICE_DHW_TANK), "BIG00")
        self.assertEqual(coord.get_device_sw_version(DEVICE_DHW_TANK), "0008")
        self.assertEqual(coord.get_device_hw_version(DEVICE_DHW_TANK), "5603")
        # Must NOT request useless serial read on a2
        mock_serials.assert_awaited_once()
        scanned_arg = mock_serials.await_args.args[2]
        self.assertNotIn("a2", scanned_arg)
        # Immediate hydration scheduled for BIG00
        self.assertEqual(len(scheduled), 1)
        # No outdated CSV repair raised
        for call in mock_repair.call_args_list:
            if call.args and call.args[0] == ISSUE_OUTDATED_CONTROLLER_CSV:
                self.assertFalse(call.kwargs.get("active", True))

        # When disabled, TCP info must NEVER send `scan a2`
        entry_off = _make_entry(
            entry_id="tank_tcp_off", has_dhw_tank=False, enable_tcp=True
        )
        coord_off = SaunierGeniaCoordinator(hass, entry_off)
        stream_off = _FakeTcpStream({"info": [info_without_a2]})
        with (
            patch.object(
                coord_off,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_off, stream_off)),
            ),
            patch.object(coord_off, "_async_verify_csvs_via_tcp", new=AsyncMock()),
            patch.object(
                coord_off, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ),
        ):
            await coord_off._async_fetch_ebusd_tcp_info()
        self.assertNotIn("scan a2", stream_off.commands)

    async def test_repairs_trigger_and_clear_over_tcp_and_mqtt_only(self) -> None:
        """Missing a2.big00.csv raises Repair over TCP and MQTT-only (after scan.a2) and clears cleanly."""
        hass = MagicMock()
        entry_mqtt = _make_entry(
            entry_id="tank_mqtt_rep", has_dhw_tank=True, enable_tcp=False
        )
        coord = SaunierGeniaCoordinator(hass, entry_mqtt)

        with patch.object(coord, "_async_set_repair_issue") as mock_repair:
            # Before scan.a2 is seen, ERR: element not found does NOT trigger false Repair
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/big00/StorageTemps",
                    payload="ERR: element not found",
                    retain=False,
                )
            )
            for call in mock_repair.call_args_list:
                self.assertNotEqual(call.args[0], ISSUE_OUTDATED_CONTROLLER_CSV)

            # Once scan.a2 (BIG00) is known, ERR: element not found triggers Repair
            coord._async_apply_scan_device_info(
                "a2", detected_id="BIG00", detected_sw="0008", detected_hw="5603"
            )
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/big00/StorageTemps",
                    payload="ERR: element not found",
                    retain=False,
                )
            )
            mock_repair.assert_any_call(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)

            # Valid live telemetry clears the Repair
            mock_repair.reset_mock()
            coord._async_on_mqtt_message(
                MagicMock(
                    topic="ebusd/big00/StorageTemps",
                    payload=json.dumps(
                        {"top": {"value": 54.0}, "bottom": {"value": 51.0}}
                    ),
                    retain=False,
                )
            )
            mock_repair.assert_any_call(ISSUE_OUTDATED_CONTROLLER_CSV, active=False)

        # TCP path: missing a2.big00.csv triggers Repair, then loading it clears Repair
        entry_tcp = _make_entry(
            entry_id="tank_tcp_rep", has_dhw_tank=True, enable_tcp=True
        )
        coord_tcp = SaunierGeniaCoordinator(hass, entry_tcp)
        stream_missing = _FakeTcpStream(
            {
                "info": [
                    [
                        "version: ebusd 26.1.26.1",
                        "signal: acquired",
                        "scan: finished",
                        'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603"',
                    ]
                ]
            }
        )
        with (
            patch.object(
                coord_tcp,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_missing, stream_missing)),
            ),
            patch.object(
                coord_tcp, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ),
            patch.object(coord_tcp, "_async_set_repair_issue") as mock_tcp_rep,
        ):
            await coord_tcp._async_fetch_ebusd_tcp_info()
            mock_tcp_rep.assert_any_call(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)

        stream_loaded = _FakeTcpStream(
            {
                "info": [
                    [
                        "version: ebusd 26.1.26.1",
                        "signal: acquired",
                        "scan: finished",
                        'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603", loaded "vaillant/a2.big00.csv"',
                    ]
                ],
                "find StorageTemps": [["big00 StorageTemps = 54.94;53.00"]],
                "find EnergyLevel": [["big00 EnergyLevel = 55"]],
            }
        )
        with (
            patch.object(
                coord_tcp,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_loaded, stream_loaded)),
            ),
            patch.object(
                coord_tcp, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ),
            patch.object(coord_tcp, "_async_set_repair_issue") as mock_tcp_rep,
        ):
            await coord_tcp._async_fetch_ebusd_tcp_info()
            mock_tcp_rep.assert_any_call(ISSUE_OUTDATED_CONTROLLER_CSV, active=False)

    def test_cleanup_removes_big00_entities_and_device_when_disabled(self) -> None:
        """Reconfiguring has_ebus_dhw_tank from True to False cleans up big00 entities and device."""
        hass = MagicMock()
        entry = _make_entry(entry_id="tank_clean", has_dhw_tank=False)
        coord = SaunierGeniaCoordinator(hass, entry)

        fake_ent = MagicMock(
            entity_id="sensor.unistor_top",
            unique_id=f"{entry.entry_id}_big00_storagetemps_top",
        )
        ent_reg = MagicMock()
        dev_reg = MagicMock()
        fake_dev = MagicMock(id="dev_big00", name="uniSTOR exclusive (DHW Cylinder)")
        dev_reg.async_get_device_by_identifier = MagicMock(
            side_effect=lambda ident, _eid: (
                fake_dev
                if ident == (DOMAIN, f"{entry.entry_id}_{DEVICE_DHW_TANK}")
                else None
            )
        )

        with (
            patch.object(er_mod, "async_get", return_value=ent_reg),
            patch.object(
                er_mod, "async_entries_for_config_entry", return_value=[fake_ent]
            ),
            patch.object(dr_mod, "async_get", return_value=dev_reg),
        ):
            _async_cleanup_unconfigured_hardware_registry(hass, entry, coord)

        ent_reg.async_remove.assert_called_once_with("sensor.unistor_top")
        dev_reg.async_remove_device.assert_called_once_with("dev_big00")

    def test_cleanup_removes_wireless_entities_reparents_broadcast_and_removes_device(
        self,
    ) -> None:
        """Disabling has_wireless_room_unit removes 04_* entities and device while keeping broadcast entities on controller (#40)."""
        from custom_components.arotherm_genia_ebusd.const import (
            DEVICE_CLIMATE_CONTROLLER,
            DEVICE_WIRELESS_THERMOSTAT,
        )

        hass = MagicMock()
        entry = _make_entry(entry_id="wireless_clean", has_dhw_tank=False)
        entry.data["has_wireless_room_unit"] = False
        coord = SaunierGeniaCoordinator(hass, entry)

        dial_ent = MagicMock(
            entity_id="sensor.wireless_dial",
            unique_id=f"{entry.entry_id}_04_roomtempdial_temp",
            device_id="dev_wireless",
        )
        target_ent = MagicMock(
            entity_id="sensor.wireless_target",
            unique_id=f"{entry.entry_id}_04_roomtargettemp_temp",
            device_id="dev_wireless",
        )
        bc_temp_ent = MagicMock(
            entity_id="sensor.broadcast_outside_temp",
            unique_id=f"{entry.entry_id}_broadcast_outsidetemp_temp",
            device_id="dev_wireless",
        )
        bc_dt_ent = MagicMock(
            entity_id="sensor.broadcast_datetime",
            unique_id=f"{entry.entry_id}_broadcast_vdatetime_date;time",
            device_id="dev_wireless",
        )
        reg_entries = [dial_ent, target_ent, bc_temp_ent, bc_dt_ent]

        ent_reg = MagicMock()

        def _fake_remove(eid: str) -> None:
            reg_entries[:] = [e for e in reg_entries if e.entity_id != eid]

        ent_reg.async_remove = MagicMock(side_effect=_fake_remove)

        dev_reg = MagicMock()
        wireless_dev = MagicMock(
            id="dev_wireless", name="Communication Gateway (VR 921)"
        )
        ctrl_dev = MagicMock(id="dev_ctrl", name="sensoCOMFORT VRC 720")
        dev_reg.async_get_device_by_identifier = MagicMock(
            side_effect=lambda ident, _eid: (
                wireless_dev
                if ident == (DOMAIN, f"{entry.entry_id}_{DEVICE_WIRELESS_THERMOSTAT}")
                else (
                    ctrl_dev
                    if ident
                    == (DOMAIN, f"{entry.entry_id}_{DEVICE_CLIMATE_CONTROLLER}")
                    else None
                )
            )
        )

        with (
            patch.object(er_mod, "async_get", return_value=ent_reg),
            patch.object(
                er_mod,
                "async_entries_for_config_entry",
                side_effect=lambda *_: list(reg_entries),
            ),
            patch.object(dr_mod, "async_get", return_value=dev_reg),
        ):
            _async_cleanup_unconfigured_hardware_registry(hass, entry, coord)

        removed_eids = [c.args[0] for c in ent_reg.async_remove.call_args_list]
        self.assertEqual(
            removed_eids, ["sensor.wireless_dial", "sensor.wireless_target"]
        )
        reparented = [
            (c.args[0], c.kwargs.get("device_id"))
            for c in ent_reg.async_update_entity.call_args_list
        ]
        self.assertEqual(
            reparented,
            [
                ("sensor.broadcast_outside_temp", "dev_ctrl"),
                ("sensor.broadcast_datetime", "dev_ctrl"),
            ],
        )
        dev_reg.async_remove_device.assert_called_once_with("dev_wireless")

    def test_big00_sensor_descriptions_have_no_brand_in_keys(self) -> None:
        """Verify new BIG00 descriptions follow brand-agnostic key/translation_key rules."""
        big00_descs = [d for d in SENSOR_DESCRIPTIONS if d.circuit == CIRCUIT_BIG00]
        self.assertEqual(len(big00_descs), 3)
        for desc in big00_descs:
            self.assertNotIn("vaillant", desc.key.lower())
            self.assertNotIn("unistor", desc.key.lower())
            self.assertNotIn("saunier", desc.key.lower())
            self.assertTrue(desc.requires_ebus_dhw_tank)
            # Instantiate SaunierGeniaSensor to confirm unique_id prefix is big00_
            ent = SaunierGeniaSensor(
                SaunierGeniaCoordinator(MagicMock(), _make_entry()), desc
            )
            self.assertTrue(str(ent.unique_id).startswith("big00_test_big00_"))

    async def test_big00_partial_csv_repairs_do_not_flap_or_clear_falsely(self) -> None:
        """Partial BIG00 CSV must keep Repair active across MQTT, non-big00 TCP replies, and VRC 720 cycles."""
        hass = MagicMock()

        def _push_mqtt(
            coord: SaunierGeniaCoordinator,
            topic: str,
            payload: Any,
            *,
            retain: bool = False,
        ) -> None:
            msg = MagicMock()
            msg.topic = topic
            msg.payload = payload if isinstance(payload, str) else json.dumps(payload)
            msg.retain = retain
            coord._async_on_mqtt_message(msg)

        # 1. MQTT-only partial CSV: StorageTemps valid must NOT discard missing EnergyLevel marker
        entry_mqtt = _make_entry(
            entry_id="tank_partial_mqtt", has_dhw_tank=True, enable_tcp=False
        )
        coord_mqtt = SaunierGeniaCoordinator(hass, entry_mqtt)
        _push_mqtt(
            coord_mqtt,
            "ebusd/scan.a2",
            {"MF": {"value": "Vaillant"}, "ID": {"value": "BIG00"}},
        )
        with patch.object(coord_mqtt, "_async_set_repair_issue") as mock_rep:
            _push_mqtt(
                coord_mqtt,
                "ebusd/big00/EnergyLevel",
                "ERR: element not found",
                retain=False,
            )
            mock_rep.assert_called_with(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)
            mock_rep.reset_mock()

            # Valid StorageTemps arrives while EnergyLevel is still missing -> Repair must NOT clear
            _push_mqtt(
                coord_mqtt,
                "ebusd/big00/StorageTemps",
                {"temp_top": {"value": 54.0}, "temp_bottom": {"value": 51.0}},
                retain=False,
            )
            self.assertIn("big00_energylevel", coord_mqtt._missing_controller_registers)
            self.assertFalse(
                any(
                    c.args == (ISSUE_OUTDATED_CONTROLLER_CSV,)
                    and c.kwargs.get("active") is False
                    for c in mock_rep.call_args_list
                )
            )

            # Once EnergyLevel also arrives valid, Repair clears cleanly
            _push_mqtt(
                coord_mqtt,
                "ebusd/big00/EnergyLevel",
                {"level": {"value": 60}},
                retain=False,
            )
            self.assertEqual(coord_mqtt._missing_controller_registers, set())
            mock_rep.assert_called_with(ISSUE_OUTDATED_CONTROLLER_CSV, active=False)

        # 2. TCP find must verify circuit == big00 (non-big00 reply must keep Repair active)
        entry_tcp = _make_entry(
            entry_id="tank_partial_tcp",
            has_dhw_tank=True,
            enable_tcp=True,
            controller_family=CONTROLLER_FAMILY_VRC720,
        )
        coord_tcp = SaunierGeniaCoordinator(hass, entry_tcp)
        stream_wrong_circuit = _FakeTcpStream(
            {
                "info": [
                    [
                        "version: ebusd 26.1.26.1",
                        "signal: acquired",
                        "scan: finished",
                        'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603", loaded "vaillant/a2.big00.csv"',
                    ]
                ],
                "find StorageTemps": [["other StorageTemps = 54.0;51.0"]],
                "find EnergyLevel": [["big00 EnergyLevel = 55"]],
            }
        )
        with (
            patch.object(
                coord_tcp,
                "_async_open_tcp_connection",
                new=AsyncMock(
                    return_value=(stream_wrong_circuit, stream_wrong_circuit)
                ),
            ),
            patch.object(
                coord_tcp, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ),
            patch.object(coord_tcp, "_async_set_repair_issue") as mock_tcp_rep,
        ):
            await coord_tcp._async_fetch_ebusd_tcp_info()
            self.assertIn("big00_storagetemps", coord_tcp._missing_controller_registers)
            mock_tcp_rep.assert_any_call(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)

        # 3. VRC 720 controller verification cycle when a2 is absent must NOT wipe existing big00_* markers
        coord_tcp._last_big00_scan_mono = 10_000_000.0  # skip scan a2 in this cycle
        stream_ctrl_only = _FakeTcpStream(
            {
                "info": [
                    [
                        "version: ebusd 26.1.26.1",
                        "signal: acquired",
                        "scan: finished",
                        'address 15: slave, scanned "MF=Vaillant;ID=BASS3;SW=0708;HW=4304", loaded "vaillant/15.bass3.csv"',
                    ]
                ],
                "find Hc3CircuitType": [["bass3 Hc3CircuitType = inactive"]],
                "find -f Errorhistory": [
                    [
                        "r;u,bass3,Errorhistory,b503,0101,index,m,UCH,status,UCH,time,BTM,date,BDA:3,error,UIN"
                    ]
                ],
            }
        )
        with (
            patch.object(
                coord_tcp,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_ctrl_only, stream_ctrl_only)),
            ),
            patch.object(
                coord_tcp, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ),
            patch.object(coord_tcp, "_async_set_repair_issue") as mock_ctrl_rep,
        ):
            await coord_tcp._async_fetch_ebusd_tcp_info()
            self.assertIn("big00_storagetemps", coord_tcp._missing_controller_registers)
            self.assertFalse(
                any(
                    c.args == (ISSUE_OUTDATED_CONTROLLER_CSV,)
                    and c.kwargs.get("active") is False
                    for c in mock_ctrl_rep.call_args_list
                )
            )

    async def test_scan_a2_exponential_backoff_and_recovery_reset(self) -> None:
        """Repeated failed `scan a2` attempts back off progressively and reset once a2 reappears."""
        hass = MagicMock()
        entry = _make_entry(entry_id="tank_backoff", has_dhw_tank=True, enable_tcp=True)
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._big00_was_scanned = True  # previously seen, now disappeared

        info_without_a2 = [
            "version: ebusd 26.1.26.1",
            "signal: acquired",
            "scan: finished",
            'address 15: slave, scanned "MF=Vaillant;ID=70000;SW=0615;HW=6903", loaded "vaillant/15.700.csv"',
        ]

        async def _run_poll(now_mono: float, scan_reply: list[str]) -> _FakeTcpStream:
            stream = _FakeTcpStream(
                {
                    "info": [list(info_without_a2)],
                    "scan a2": [list(scan_reply)],
                }
            )
            with (
                patch(
                    "custom_components.arotherm_genia_ebusd.coordinator.time.monotonic",
                    return_value=now_mono,
                ),
                patch.object(
                    coord,
                    "_async_open_tcp_connection",
                    new=AsyncMock(return_value=(stream, stream)),
                ),
                patch.object(coord, "_async_verify_csvs_via_tcp", new=AsyncMock()),
                patch.object(
                    coord, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
                ),
            ):
                await coord._async_fetch_ebusd_tcp_info()
            return stream

        # Attempt 1 at t=1000 fails -> _big00_scan_failures = 1 (next cooldown = 120s)
        s1 = await _run_poll(1000.0, ["ERR: no signal"])
        self.assertIn("scan a2", s1.commands)
        self.assertEqual(coord._big00_scan_failures, 1)

        # At t=1060 (+60s < 120s): must NOT scan again
        s2 = await _run_poll(1060.0, ["ERR: no signal"])
        self.assertNotIn("scan a2", s2.commands)

        # At t=1125 (+125s >= 120s): Attempt 2 fails -> _big00_scan_failures = 2 (next cooldown = 300s)
        s3 = await _run_poll(1125.0, ["ERR: no signal"])
        self.assertIn("scan a2", s3.commands)
        self.assertEqual(coord._big00_scan_failures, 2)

        # At t=1300 (+175s < 300s): must NOT scan again
        s4 = await _run_poll(1300.0, ["ERR: no signal"])
        self.assertNotIn("scan a2", s4.commands)

        # When a2 reappears in info, failure counter resets cleanly to 0
        stream_back = _FakeTcpStream(
            {
                "info": [
                    [
                        *info_without_a2,
                        'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603", loaded "vaillant/a2.big00.csv"',
                    ]
                ]
            }
        )
        with (
            patch.object(
                coord,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_back, stream_back)),
            ),
            patch.object(coord, "_async_verify_csvs_via_tcp", new=AsyncMock()),
            patch.object(coord, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()),
        ):
            await coord._async_fetch_ebusd_tcp_info()
        self.assertEqual(coord._big00_scan_failures, 0)
        self.assertTrue(coord._big00_was_scanned)

    async def test_scan_a2_waits_for_async_csv_load_without_transient_repair(
        self,
    ) -> None:
        """Post-scan `info` retries wait for `loaded a2.big00.csv` to avoid transient Repairs."""
        hass = MagicMock()
        entry = _make_entry(
            entry_id="tank_async_load", has_dhw_tank=True, enable_tcp=True
        )
        coord = SaunierGeniaCoordinator(hass, entry)

        info_without_a2 = [
            "version: ebusd 26.1.26.1",
            "signal: acquired",
            "scan: finished",
            'address 15: slave #2, scanned "MF=Vaillant;ID=70000;SW=0615;HW=6903", loaded "vaillant/15.700.csv"',
        ]
        info_a2_loading = [
            *info_without_a2,
            'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603"',
        ]
        info_a2_loaded = [
            *info_without_a2,
            'address a2: slave, scanned "MF=Vaillant;ID=BIG00;SW=0008;HW=5603", loaded "vaillant/a2.big00.csv"',
        ]

        # 1. Delayed CSV load: 2 info responses without `loaded`, 3rd has `loaded` -> 0 Repair + hydration scheduled
        stream_delayed = _FakeTcpStream(
            {
                "info": [
                    info_without_a2,
                    info_a2_loading,
                    info_a2_loading,
                    info_a2_loaded,
                ],
                "scan a2": [["a2;Vaillant;BIG00;0008;5603"]],
                "find StorageTemps": [["big00 StorageTemps = 54.94;53.00"]],
                "find EnergyLevel": [["big00 EnergyLevel = 55"]],
                "find SystemOperatingState": [["700 SystemOperatingState = heating"]],
                "find Z1Status": [["700 Z1Status = auto"]],
                "find Hc3CircuitType": [["700 Hc3CircuitType = inactive"]],
                "find HwcEnabled": [["700 HwcEnabled = yes"]],
                "find -w -f HwcSFMode": [
                    ["w,700,HwcSFMode,,,15,b524,020101ff0d00,value,,UCH,,, "]
                ],
            }
        )
        scheduled: list[Any] = []
        with (
            patch.object(
                coord,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_delayed, stream_delayed)),
            ),
            patch.object(coord, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.BIG00_POST_SCAN_INFO_DELAY_SECONDS",
                0.0,
            ),
            patch.object(
                coord,
                "_schedule_background_task",
                side_effect=lambda coro, **_kw: (
                    scheduled.append(coro) or MagicMock(done=lambda: True)
                ),
            ),
            patch.object(coord, "_async_set_repair_issue") as mock_repair,
        ):
            await coord._async_fetch_ebusd_tcp_info()
            for coro in scheduled:
                coro.close()

        self.assertEqual(stream_delayed.commands.count("info"), 4)
        self.assertEqual(len(scheduled), 1)
        for call in mock_repair.call_args_list:
            if call.args and call.args[0] == ISSUE_OUTDATED_CONTROLLER_CSV:
                self.assertFalse(call.kwargs.get("active", True))

        # 2. Genuinely missing a2.big00.csv: stays unloaded across all retries -> Repair raised, no hydration spam
        coord_missing = SaunierGeniaCoordinator(hass, entry)
        stream_missing = _FakeTcpStream(
            {
                "info": [info_without_a2, info_a2_loading],
                "scan a2": [["a2;Vaillant;BIG00;0008;5603"]],
                "find SystemOperatingState": [["700 SystemOperatingState = heating"]],
                "find Z1Status": [["700 Z1Status = auto"]],
                "find Hc3CircuitType": [["700 Hc3CircuitType = inactive"]],
                "find HwcEnabled": [["700 HwcEnabled = yes"]],
                "find -w -f HwcSFMode": [
                    ["w,700,HwcSFMode,,,15,b524,020101ff0d00,value,,UCH,,, "]
                ],
            }
        )
        scheduled_missing: list[Any] = []
        with (
            patch.object(
                coord_missing,
                "_async_open_tcp_connection",
                new=AsyncMock(return_value=(stream_missing, stream_missing)),
            ),
            patch.object(
                coord_missing, "_async_fetch_scan_serials_via_tcp", new=AsyncMock()
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.BIG00_POST_SCAN_INFO_DELAY_SECONDS",
                0.0,
            ),
            patch.object(
                coord_missing,
                "_schedule_background_task",
                side_effect=lambda coro, **_kw: (
                    scheduled_missing.append(coro) or MagicMock(done=lambda: True)
                ),
            ),
            patch.object(coord_missing, "_async_set_repair_issue") as mock_rep_missing,
        ):
            await coord_missing._async_fetch_ebusd_tcp_info()
            for coro in scheduled_missing:
                coro.close()

        self.assertEqual(len(scheduled_missing), 0)
        self.assertTrue(
            any(
                call.args
                and call.args[0] == ISSUE_OUTDATED_CONTROLLER_CSV
                and call.kwargs.get("active") is True
                for call in mock_rep_missing.call_args_list
            )
        )
