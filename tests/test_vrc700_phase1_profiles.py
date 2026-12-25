"""Unit tests for Phase 1 VRC 700 controller profile architecture, isolation, ConfigFlow, and Repairs."""

from __future__ import annotations

import csv
import os
import sys
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401

from custom_components.arotherm_genia_ebusd.config_flow import SaunierGeniaConfigFlow
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_700,
    CIRCUIT_B7S,
    CIRCUIT_BASS3,
    CONF_CONTROLLER_FAMILY,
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
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_HYDRAULIC_INTERFACE,
    ISSUE_CONTROLLER_FAMILY_MISMATCH,
    ISSUE_OUTDATED_CONTROLLER_CSV,
    MANUFACTURER_SAUNIER_DUVAL,
    MANUFACTURER_VAILLANT,
    MIXER_MODULE_NONE,
    MIXER_MODULE_VR70,
)
from custom_components.arotherm_genia_ebusd.controller_profiles import (
    VRC700_PROFILE,
    VRC720_ONLY_REGISTERS,
    VRC720_PROFILE,
    ControllerFamily,
    get_controller_profile,
    get_controller_profile_from_data,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.ebusd_tcp import (
    EbusdBusHardware,
    parse_ebusd_info_hardware,
)
from custom_components.arotherm_genia_ebusd.entity import build_device_info


def _make_entry(
    *,
    family: str | None = CONTROLLER_FAMILY_VRC700,
    manufacturer: str = MANUFACTURER_VAILLANT,
    zones: int = 1,
    has_migo_link: bool = False,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = f"test_{family or 'default'}"
    data: dict[str, Any] = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: manufacturer,
        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
        CONF_HAS_WIRELESS_ROOM_UNIT: False,
        CONF_HAS_MIGO_LINK: has_migo_link,
        CONF_HEATING_CIRCUITS: zones,
        CONF_MIXER_MODULE: MIXER_MODULE_NONE,
    }
    if family is not None:
        data[CONF_CONTROLLER_FAMILY] = family
    entry.data = data
    entry.options = {}
    return entry


class TestVrc700Phase1Profiles(unittest.IsolatedAsyncioTestCase):
    """Verify Phase 1 profile abstraction, strict isolation, ConfigFlow, DeviceInfo, and Repairs."""

    def test_profile_resolution_and_backwards_compatibility(self) -> None:
        """Missing CONF_CONTROLLER_FAMILY defaults to VRC 720; explicit 'vrc700' selects VRC 700."""
        self.assertIs(get_controller_profile(None), VRC720_PROFILE)
        self.assertIs(get_controller_profile("unknown"), VRC720_PROFILE)
        self.assertIs(get_controller_profile(CONTROLLER_FAMILY_VRC720), VRC720_PROFILE)
        self.assertIs(get_controller_profile(CONTROLLER_FAMILY_VRC700), VRC700_PROFILE)
        self.assertIs(get_controller_profile(ControllerFamily.VRC700), VRC700_PROFILE)
        self.assertIs(get_controller_profile_from_data({}), VRC720_PROFILE)
        self.assertIs(
            get_controller_profile_from_data(
                {CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700}
            ),
            VRC700_PROFILE,
        )

    def test_vrc700_queues_have_zero_720_only_registers_and_exist_in_csv(self) -> None:
        """Strict empty intersection between ALL VRC 700 queues and VRC720_ONLY_REGISTERS."""
        csv_path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__),
                "..",
                "ebusd-configuration",
                "vaillant",
                "15.700.csv",
            )
        )
        csv_names: set[str] = set()
        with open(csv_path, "r", encoding="utf-8") as fp:
            for row in csv.reader(fp):
                if not row or row[0].startswith(("#", "*")) or row[0] == "type":
                    continue
                if len(row) >= 4 and row[3]:
                    csv_names.add(row[3].strip())

        all_vrc700_msgs: set[str] = (
            set(VRC700_PROFILE.optional_controller_energy_messages)
            | set(VRC700_PROFILE.optional_controller_slow_messages)
            | set(VRC700_PROFILE.optional_controller_live_messages)
        )
        for zones in (1, 2, 3):
            hyd = {m for _c, m in VRC700_PROFILE.controller_hydration_messages(zones)}
            fast = {
                m for _c, m in VRC700_PROFILE.controller_fallback_fast_messages(zones)
            }
            slow = {
                m for _c, m in VRC700_PROFILE.controller_fallback_slow_messages(zones)
            }
            timers = {m for _c, m in VRC700_PROFILE.timer_hydration_messages(zones)}

            # Single-zone VRC 700 must never leak Z2/Z3/Hc2/Hc3 messages
            if zones == 1:
                for m in hyd | fast | slow | timers:
                    self.assertFalse(
                        m.startswith(("Z2", "Z3", "Hc2", "Hc3")),
                        f"Single-zone VRC 700 queue leaked {m}",
                    )
            self.assertTrue(fast.isdisjoint(slow))
            all_vrc700_msgs |= hyd | fast | slow | timers

        # Independent minimal 720-only denylist (not imported from production)
        independent_720_only = {
            "Z1ManualTemp",
            "Z2ManualTemp",
            "Z3ManualTemp",
            "Z1CoolingManualTemp",
            "Z2CoolingManualTemp",
            "Z3CoolingManualTemp",
            "Z1QuickVetoDuration",
            "Z1QuickVetoEndTime",
            "Z1QuickVetoEndDate",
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
            "HwcTimer_Slots",
            "CoolingTimer_Slots",
            "CirculationTimer_Slots",
            "SilentTimer_Slots",
            "PrEnergySumTotal",
        }
        self.assertEqual(
            all_vrc700_msgs & independent_720_only,
            set(),
            f"VRC 700 queues leaked independent 720-only registers: {all_vrc700_msgs & independent_720_only}",
        )

        # Strict empty intersection with production VRC 720-only registers
        overlap = all_vrc700_msgs & VRC720_ONLY_REGISTERS
        self.assertEqual(
            overlap,
            set(),
            f"VRC 700 polling queues contain VRC 720-only registers: {overlap}",
        )

        # Every polled VRC 700 message must exist in 15.700.csv
        missing_in_csv = all_vrc700_msgs - csv_names
        self.assertEqual(
            missing_in_csv,
            set(),
            f"VRC 700 polling queues reference registers missing from 15.700.csv: {missing_in_csv}",
        )

    def test_strict_mqtt_isolation_between_vrc720_and_vrc700(self) -> None:
        """VRC 720 ignores 700/* traffic; VRC 700 ignores bass3/* traffic and aliases RoomHumidity only on 700."""
        hass = MagicMock()

        # 1. VRC 720 entry ignores ebusd/700/* completely
        coord720 = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC720)
        )
        msg_700 = MagicMock()
        msg_700.topic = "ebusd/700/RoomHumidity"
        msg_700.payload = '{"value": {"value": 46.0}}'
        msg_700.retain = False
        coord720._async_on_mqtt_message(msg_700)

        self.assertNotEqual(coord720.active_controller_circuit, CIRCUIT_700)
        self.assertNotIn((CIRCUIT_BASS3, "RoomHumidity"), coord720._state)
        self.assertNotIn((CIRCUIT_BASS3, "Z1RoomHumidity"), coord720._state)
        self.assertNotIn((CIRCUIT_700, "Z1RoomHumidity"), coord720._state)

        # Even if bass3/RoomHumidity arrives on VRC 720, scoped alias must NOT fire
        msg_720_rh = MagicMock()
        msg_720_rh.topic = "ebusd/bass3/RoomHumidity"
        msg_720_rh.payload = '{"value": {"value": 55.0}}'
        msg_720_rh.retain = False
        coord720._async_on_mqtt_message(msg_720_rh)
        self.assertNotIn((CIRCUIT_BASS3, "Z1RoomHumidity"), coord720._state)

        # 2. VRC 700 entry ignores bass3/* and ctlv3/* traffic, accepts 700/*, mirrors to bass3
        coord700 = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC700)
        )
        self.assertEqual(coord700.controller_circuits, (CIRCUIT_700, CIRCUIT_B7S))
        self.assertEqual(coord700.active_controller_circuit, CIRCUIT_700)
        self.assertEqual(coord700.resolve_circuit(CIRCUIT_BASS3), CIRCUIT_700)
        self.assertEqual(coord700.resolve_circuit("15"), CIRCUIT_700)

        msg_ctlv3 = MagicMock()
        msg_ctlv3.topic = "ebusd/ctlv3/Z1ManualTemp"
        msg_ctlv3.payload = '{"value": {"value": 21.0}}'
        msg_ctlv3.retain = False
        coord700._async_on_mqtt_message(msg_ctlv3)
        self.assertEqual(coord700.active_controller_circuit, CIRCUIT_700)
        self.assertNotIn((CIRCUIT_700, "Z1ManualTemp"), coord700._state)
        self.assertNotIn((CIRCUIT_BASS3, "Z1ManualTemp"), coord700._state)

        # Live 700/RoomHumidity updates both 700 and logical bass3 as Z1RoomHumidity
        coord700._async_on_mqtt_message(msg_700)
        self.assertEqual(coord700.get_float(CIRCUIT_BASS3, "Z1RoomHumidity"), 46.0)
        self.assertEqual(coord700.get_float(CIRCUIT_700, "Z1RoomHumidity"), 46.0)
        self.assertEqual(coord700.get_float(CIRCUIT_BASS3, "RoomHumidity"), 46.0)

    async def test_vrc700_mqtt_subscriptions_and_writes_route_to_700(self) -> None:
        """VRC 700 subscribes to 700/# (not bass3/#) and writes logical bass3 params to 700/*/set."""
        hass = MagicMock()
        coord700 = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC700)
        )
        subscribed_topics: list[str] = []

        async def _fake_sub(_hass: Any, topic: str, _cb: Any, **_kw: Any) -> MagicMock:
            subscribed_topics.append(topic)
            return MagicMock()

        published: list[tuple[str, str]] = []

        async def _fake_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            published.append((topic, payload))

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_subscribe",
                side_effect=_fake_sub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_track_time_interval",
                return_value=MagicMock(),
            ),
        ):
            await coord700.async_setup()
            self.assertIn("ebusd/700/#", subscribed_topics)
            self.assertNotIn("ebusd/bass3/#", subscribed_topics)
            self.assertNotIn("ebusd/ctlv3/#", subscribed_topics)

            ok = await coord700.async_write_parameter(CIRCUIT_BASS3, "Z1DayTemp", 22.5)
            self.assertTrue(ok)
            self.assertIn(("ebusd/700/Z1DayTemp/set", "22.5"), published)
            self.assertEqual(coord700.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.5)
            self.assertEqual(coord700.get_float(CIRCUIT_700, "Z1DayTemp"), 22.5)

    def test_scan15_mismatch_never_mutates_profile_live_and_raises_repair(self) -> None:
        """Cross-family scan.15 raises controller_family_mismatch Repair without mutating profile or DeviceInfo."""
        hass = MagicMock()

        # 1. Retained scan.15 with mismatched ID must NOT raise Repair or overwrite SW/HW/serial
        coord720 = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC720)
        )
        initial_circuit = coord720.active_controller_circuit
        initial_sw = coord720.get_device_sw_version(DEVICE_CLIMATE_CONTROLLER)
        initial_hw = coord720.get_device_hw_version(DEVICE_CLIMATE_CONTROLLER)

        retained_scan = MagicMock()
        retained_scan.topic = "ebusd/scan.15"
        retained_scan.payload = "Vaillant;70000;0110;2103"
        retained_scan.retain = True
        with patch.object(coord720, "_async_update_device_registry") as mock_dev_upd:
            coord720._async_on_mqtt_message(retained_scan)
            mock_dev_upd.assert_not_called()

        self.assertNotIn(
            ISSUE_CONTROLLER_FAMILY_MISMATCH, coord720._active_repair_issues
        )
        self.assertEqual(coord720.active_controller_circuit, initial_circuit)
        self.assertEqual(
            coord720.get_device_sw_version(DEVICE_CLIMATE_CONTROLLER), initial_sw
        )
        self.assertEqual(
            coord720.get_device_hw_version(DEVICE_CLIMATE_CONTROLLER), initial_hw
        )

        # 2. Live scan.15 reporting ID=70000 on VRC 720 -> stays VRC 720, raises Repair, does NOT overwrite SW/HW
        with patch.object(coord720, "_async_update_device_registry") as mock_dev_upd:
            coord720._async_apply_scan_device_info(
                "15", detected_id="70000", detected_sw="0110", detected_hw="2103"
            )
            mock_dev_upd.assert_not_called()
        self.assertFalse(coord720.controller_profile.is_vrc700)
        self.assertEqual(coord720.active_controller_circuit, initial_circuit)
        self.assertEqual(
            coord720.get_device_sw_version(DEVICE_CLIMATE_CONTROLLER), initial_sw
        )
        self.assertEqual(
            coord720.get_device_hw_version(DEVICE_CLIMATE_CONTROLLER), initial_hw
        )
        self.assertIn(ISSUE_CONTROLLER_FAMILY_MISMATCH, coord720._active_repair_issues)

        # 3. Retained scan.15 on VRC 700 must NOT populate SW/HW until live/TCP confirmation
        coord700 = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC700)
        )
        retained_match = MagicMock()
        retained_match.topic = "ebusd/scan.15"
        retained_match.payload = "Vaillant;70000;0615;6903"
        retained_match.retain = True
        coord700._async_on_mqtt_message(retained_match)
        self.assertIsNone(coord700.get_device_sw_version(DEVICE_CLIMATE_CONTROLLER))
        self.assertIsNone(coord700.get_device_hw_version(DEVICE_CLIMATE_CONTROLLER))

        # 4. Live scan.15 reporting ID=CTLV3 on VRC 700 -> stays VRC 700, raises Repair, keeps SW/HW None
        coord700._async_apply_scan_device_info(
            "15", detected_id="CTLV3", detected_sw="0808", detected_hw="8004"
        )
        self.assertTrue(coord700.controller_profile.is_vrc700)
        self.assertEqual(coord700.active_controller_circuit, CIRCUIT_700)
        self.assertIsNone(coord700.get_device_sw_version(DEVICE_CLIMATE_CONTROLLER))
        self.assertIsNone(coord700.get_device_hw_version(DEVICE_CLIMATE_CONTROLLER))
        self.assertIn(ISSUE_CONTROLLER_FAMILY_MISMATCH, coord700._active_repair_issues)

        # 5. Live/TCP matching scan.15 clears mismatch Repair and updates SW/HW
        coord700._async_apply_scan_device_info(
            "15", detected_id="70000", detected_sw="0615", detected_hw="6903"
        )
        self.assertNotIn(
            ISSUE_CONTROLLER_FAMILY_MISMATCH, coord700._active_repair_issues
        )
        self.assertEqual(
            coord700.get_device_sw_version(DEVICE_CLIMATE_CONTROLLER), "0615"
        )
        self.assertEqual(
            coord700.get_device_hw_version(DEVICE_CLIMATE_CONTROLLER), "6903"
        )

    async def test_vrc700_external_quick_veto_uses_6h_profile_duration_and_never_invents_unseen_start(
        self,
    ) -> None:
        """External VRC 700 quick veto tracks 6.0h on observed transition, and returns None when start was unseen."""
        hass = MagicMock()

        # Case A: Veto already active on cold start (no auto -> veto transition observed)
        coord_unseen = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC700)
        )
        msg_veto_initial = MagicMock()
        msg_veto_initial.topic = "ebusd/700/Z1SFMode"
        msg_veto_initial.payload = '{"value": {"value": "veto"}}'
        msg_veto_initial.retain = False
        coord_unseen._async_on_mqtt_message(msg_veto_initial)

        self.assertIsNone(coord_unseen.get_quick_veto_remaining_minutes())
        attrs_unseen = coord_unseen.get_quick_veto_remaining_attributes()
        self.assertTrue(attrs_unseen["is_active"])
        self.assertIsNone(attrs_unseen["end_time"])
        self.assertIsNone(attrs_unseen["remaining_minutes"])

        # Case B: Observed live auto -> veto transition uses 6.0h profile default (not 3.0h VRC 720 default)
        hass_obs = MagicMock()
        hass_obs.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord_obs = SaunierGeniaCoordinator(
            hass_obs, _make_entry(family=CONTROLLER_FAMILY_VRC700)
        )
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch.object(
                coord_obs,
                "_async_save_heating_veto_state",
                new=AsyncMock(),
            ),
        ):
            msg_auto = MagicMock()
            msg_auto.topic = "ebusd/700/Z1SFMode"
            msg_auto.payload = '{"value": {"value": "auto"}}'
            msg_auto.retain = False
            coord_obs._async_on_mqtt_message(msg_auto)

            msg_veto = MagicMock()
            msg_veto.topic = "ebusd/700/Z1SFMode"
            msg_veto.payload = '{"value": {"value": "veto"}}'
            msg_veto.retain = False
            coord_obs._async_on_mqtt_message(msg_veto)

        rem = coord_obs.get_quick_veto_remaining_minutes()
        self.assertIsNotNone(rem)
        assert rem is not None
        self.assertGreaterEqual(rem, 355)
        self.assertLessEqual(rem, 360)
        self.assertEqual(coord_obs._get_hv_last_duration(1), 6.0)

    async def test_vrc700_repairs_never_pop_z1daytemp_and_verify_hwcsfmode_ff(
        self,
    ) -> None:
        """VRC 700 preserves Z1DayTemp and verifies SystemOperatingState/Z1Status/Hc3CircuitType/HwcSFMode 01ff."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(
            hass, _make_entry(family=CONTROLLER_FAMILY_VRC700)
        )

        # 1. Live 700/Z1DayTemp must NOT trigger outdated controller CSV Repair
        msg = MagicMock()
        msg.topic = "ebusd/700/Z1DayTemp"
        msg.payload = '{"value": {"value": 22.0}}'
        msg.retain = False
        coord._async_on_mqtt_message(msg)
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.0)

        # 2. ERR: invalid position on SystemOperatingState must NOT trigger Repair (only element not found does)
        msg_inv = MagicMock()
        msg_inv.topic = "ebusd/700/SystemOperatingState"
        msg_inv.payload = "ERR: invalid position"
        msg_inv.retain = False
        coord._async_on_mqtt_message(msg_inv)
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

        # 3. ERR: element not found on SystemOperatingState triggers Repair;
        #    a RETAINED valid value must NOT clear the marker/Repair; only a LIVE value clears it.
        msg_missing = MagicMock()
        msg_missing.topic = "ebusd/700/SystemOperatingState"
        msg_missing.payload = "ERR: element not found"
        msg_missing.retain = False
        coord._async_on_mqtt_message(msg_missing)
        self.assertIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

        msg_ok_retained = MagicMock()
        msg_ok_retained.topic = "ebusd/700/SystemOperatingState"
        msg_ok_retained.payload = '{"value": {"value": "heating"}}'
        msg_ok_retained.retain = True
        coord._async_on_mqtt_message(msg_ok_retained)
        self.assertIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
        self.assertIn("systemoperatingstate", coord._missing_controller_registers)

        msg_ok = MagicMock()
        msg_ok.topic = "ebusd/700/SystemOperatingState"
        msg_ok.payload = '{"value": {"value": "heating"}}'
        msg_ok.retain = False
        coord._async_on_mqtt_message(msg_ok)
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
        self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.0)

        # 4. TCP verification rejects upstream w,,,HwcSFMode (020101000d00) and accepts 020101ff0d00 without popping Z1DayTemp
        sent_cmds: list[str] = []
        writer = MagicMock()
        writer.write = MagicMock(
            side_effect=lambda data: sent_cmds.append(data.decode("ascii").strip())
        )
        writer.drain = AsyncMock()
        reader = MagicMock()

        hwc_write_id = "020101000d00"
        has_hwc_enabled = True

        async def _fake_read(_reader: Any, timeout: float = 2.0) -> list[str]:
            cmd = sent_cmds[-1]
            if cmd == "find SystemOperatingState":
                return ["700 SystemOperatingState = heating"]
            if cmd == "find Z1Status":
                return ["700 Z1Status = auto"]
            if cmd == "find Hc3CircuitType":
                return ["700 Hc3CircuitType = inactive"]
            if cmd == "find HwcEnabled":
                return (
                    ["700 HwcEnabled = yes"]
                    if has_hwc_enabled
                    else ["ERR: element not found"]
                )
            if cmd == "find -f HwcSFMode":
                # Real ebusd omits write-only ('w') definitions unless -w is passed
                return [
                    "u,700,HwcSFMode,hwc SF mode,,15,b524,020001000d00,...",
                    "r,700,HwcSFMode,hwc SF mode,,15,b524,020001000d00,...",
                ]
            if cmd == "find -w -f HwcSFMode":
                return [
                    f"w,700,HwcSFMode,hwc SF mode,,15,b524,{hwc_write_id},...",
                ]
            return []

        devices = [{"address": "15", "id": "70000", "csv": "vaillant/15.700.csv"}]
        with patch.object(coord, "_async_read_tcp_block", side_effect=_fake_read):
            await coord._async_verify_csvs_via_tcp(reader, writer, devices)
            self.assertIn("find -w -f HwcSFMode", sent_cmds)
            self.assertIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
            self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.0)

            hwc_write_id = "020101ff0d00"
            has_hwc_enabled = False
            await coord._async_verify_csvs_via_tcp(reader, writer, devices)
            self.assertIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

            has_hwc_enabled = True
            await coord._async_verify_csvs_via_tcp(reader, writer, devices)
            self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
            # Z1DayTemp MUST remain intact in VRC 700 state!
            self.assertEqual(coord.get_float(CIRCUIT_BASS3, "Z1DayTemp"), 22.0)

        # 5. MQTT-only check: missing HwcEnabled raises and clears controller repair on VRC 700 / B7S00
        err_hwc = MagicMock()
        err_hwc.topic = "ebusd/b7s/HwcEnabled"
        err_hwc.payload = "ERR: element not found"
        err_hwc.retain = False
        coord._async_on_mqtt_message(err_hwc)
        self.assertIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

        ok_hwc = MagicMock()
        ok_hwc.topic = "ebusd/b7s/HwcEnabled"
        ok_hwc.payload = '{"value": {"value": "yes"}}'
        ok_hwc.retain = False
        coord._async_on_mqtt_message(ok_hwc)
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

    async def test_config_flow_and_reconfigure_keep_controller_family_separate_from_indoor_model(
        self,
    ) -> None:
        """CONF_CONTROLLER_FAMILY is auto-prefilled from TCP probe and stored separately from CONF_INDOOR_MODEL."""
        flow = SaunierGeniaConfigFlow()
        flow.hass = MagicMock()
        flow._mqtt_prefix = "ebusd"
        flow._manufacturer = MANUFACTURER_VAILLANT
        flow._bus_hardware_probed = True
        flow._bus_hardware = EbusdBusHardware(
            endpoint=("127.0.0.1", 8888),
            has_migo_link=True,
            has_wireless_room_unit=False,
            has_vr70=True,
            mixer_module=MIXER_MODULE_VR70,
            heating_circuits=2,
            controller_family=CONTROLLER_FAMILY_VRC700,
        )

        # Initial models form pre-fills controller_family='vrc700' and keeps indoor_model as hydraulic module
        form = await flow.async_step_models(None)
        schema_keys = {
            k.schema: (k.default() if callable(k.default) else k.default)
            for k in form["data_schema"].schema
        }
        self.assertEqual(schema_keys[CONF_CONTROLLER_FAMILY], CONTROLLER_FAMILY_VRC700)
        self.assertEqual(schema_keys[CONF_INDOOR_MODEL], "VWZ MEH 97/7")

        # Submitting models stores both keys independently
        with patch.object(
            flow, "async_step_ebusd_tcp", new=AsyncMock(return_value={"type": "form"})
        ):
            await flow.async_step_models(
                {
                    CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
                    CONF_INDOOR_MODEL: "VWZ MEH 97/6",
                    CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
                    CONF_HAS_WIRELESS_ROOM_UNIT: False,
                    CONF_HAS_MIGO_LINK: True,
                    CONF_HEATING_CIRCUITS: "2",
                    CONF_MIXER_MODULE: MIXER_MODULE_VR70,
                }
            )
        self.assertEqual(
            flow._models_data[CONF_CONTROLLER_FAMILY], CONTROLLER_FAMILY_VRC700
        )
        self.assertEqual(flow._models_data[CONF_INDOOR_MODEL], "VWZ MEH 97/6")

        # ReconfigureFlow keeps existing controller_family default and allows switching without touching indoor_model
        reconf_entry = _make_entry(
            family=CONTROLLER_FAMILY_VRC720, manufacturer=MANUFACTURER_VAILLANT
        )
        reconf_flow = SaunierGeniaConfigFlow()
        reconf_flow.hass = MagicMock()
        reconf_flow._manufacturer = MANUFACTURER_VAILLANT
        with patch.object(
            reconf_flow,
            "_get_reconfigure_entry",
            return_value=reconf_entry,
            create=True,
        ):
            r_form = await reconf_flow.async_step_reconfigure_models(None)
            r_defaults = {
                k.schema: (k.default() if callable(k.default) else k.default)
                for k in r_form["data_schema"].schema
            }
            self.assertEqual(
                r_defaults[CONF_CONTROLLER_FAMILY], CONTROLLER_FAMILY_VRC720
            )
            self.assertEqual(r_defaults[CONF_INDOOR_MODEL], "VWZ MEH 97/6")
            with patch.object(
                reconf_flow,
                "async_step_reconfigure_ebusd_tcp",
                new=AsyncMock(return_value={"type": "form"}),
            ):
                await reconf_flow.async_step_reconfigure_models(
                    {
                        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
                        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
                        CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
                        CONF_HAS_WIRELESS_ROOM_UNIT: False,
                        CONF_HAS_MIGO_LINK: True,
                        CONF_HEATING_CIRCUITS: "1",
                        CONF_MIXER_MODULE: MIXER_MODULE_NONE,
                    }
                )
            self.assertEqual(
                reconf_flow._models_data[CONF_CONTROLLER_FAMILY],
                CONTROLLER_FAMILY_VRC700,
            )
            self.assertEqual(
                reconf_flow._models_data[CONF_INDOOR_MODEL], "VWZ MEH 97/6"
            )

    def test_device_info_uses_controller_profile_without_affecting_hydraulic_device(
        self,
    ) -> None:
        """build_device_info renders VRC 700 / MiPro controller names while keeping hydraulic DeviceInfo intact."""
        hass = MagicMock()

        c_vaillant = SaunierGeniaCoordinator(
            hass,
            _make_entry(
                family=CONTROLLER_FAMILY_VRC700, manufacturer=MANUFACTURER_VAILLANT
            ),
        )
        info_v = build_device_info(c_vaillant, DEVICE_CLIMATE_CONTROLLER)
        hyd_v = build_device_info(c_vaillant, DEVICE_HYDRAULIC_INTERFACE)
        self.assertEqual(
            getattr(info_v, "name", None), "multiMATIC VRC 700 (Climate Controller)"
        )
        self.assertEqual(getattr(info_v, "model", None), "multiMATIC VRC 700 (70000)")
        # VRC 700 must NOT inherit VRC 720 placeholder SW/HW (0708/4304) before scan.15
        self.assertIsNone(getattr(info_v, "sw_version", None))
        self.assertIsNone(getattr(info_v, "hw_version", None))
        self.assertEqual(
            getattr(hyd_v, "name", None), "VWZ MEH 97/6 (Hydraulic Interface)"
        )

        # VRC 720 keeps its default placeholder versions unchanged
        c_720 = SaunierGeniaCoordinator(
            hass,
            _make_entry(
                family=CONTROLLER_FAMILY_VRC720, manufacturer=MANUFACTURER_VAILLANT
            ),
        )
        info_720 = build_device_info(c_720, DEVICE_CLIMATE_CONTROLLER)
        self.assertEqual(getattr(info_720, "sw_version", None), "0708")
        self.assertEqual(getattr(info_720, "hw_version", None), "4304")

        c_saunier = SaunierGeniaCoordinator(
            hass,
            _make_entry(
                family=CONTROLLER_FAMILY_VRC700, manufacturer=MANUFACTURER_SAUNIER_DUVAL
            ),
        )
        info_s = build_device_info(c_saunier, DEVICE_CLIMATE_CONTROLLER)
        self.assertEqual(getattr(info_s, "name", None), "MiPro (Climate Controller)")
        self.assertEqual(getattr(info_s, "model", None), "MiPro (70000)")
        self.assertIsNone(getattr(info_s, "sw_version", None))
        self.assertIsNone(getattr(info_s, "hw_version", None))

        # parse_ebusd_info_hardware detects both 700/720 families AND manufacturer from MF= on 700
        hw_720 = parse_ebusd_info_hardware(
            [
                "signal: acquired",
                'address 15: slave #2, scanned "MF=Vaillant;ID=BASV3;SW=0708;HW=4304", loaded "vaillant/15.basv3.csv"',
            ],
            ("127.0.0.1", 8888),
        )
        self.assertEqual(hw_720.controller_family, CONTROLLER_FAMILY_VRC720)
        self.assertEqual(hw_720.manufacturer, MANUFACTURER_VAILLANT)

        hw_700_sd = parse_ebusd_info_hardware(
            [
                "signal: acquired",
                'address 15: slave #2, scanned "MF=Saunier Duval;ID=70000;SW=0615;HW=6903", loaded "vaillant/15.700.csv"',
            ],
            ("127.0.0.1", 8888),
        )
        self.assertEqual(hw_700_sd.controller_family, CONTROLLER_FAMILY_VRC700)
        self.assertEqual(hw_700_sd.manufacturer, MANUFACTURER_SAUNIER_DUVAL)


if __name__ == "__main__":
    unittest.main()
