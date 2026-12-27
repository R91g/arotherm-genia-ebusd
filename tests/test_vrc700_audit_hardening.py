"""Regression tests for the external audit hardening commit on feat/vrc700-support."""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import voluptuous as vol

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.components.climate import HVACMode
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.arotherm_genia_ebusd import (
    _anonymize_value,
    _async_register_services,
    _finite_float_validator,
    _validate_write_parameter_value,
    climate,
)
from custom_components.arotherm_genia_ebusd.config_flow import (
    SaunierGeniaOptionsFlowHandler,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_700,
    CIRCUIT_B7S,
    CIRCUIT_BASS3,
    CIRCUIT_CTLV2,
    CIRCUIT_HMU,
    CIRCUIT_HMUX0,
    CONF_AUTO_COOLING_LOCK_BYPASS,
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
    DEVICE_CLIMATE_CONTROLLER,
    DOMAIN,
    ISSUE_CONTROLLER_FAMILY_MISMATCH,
    ISSUE_OUTDATED_CONTROLLER_CSV,
    MANUFACTURER_SAUNIER_DUVAL,
    MANUFACTURER_VAILLANT,
    MIXER_MODULE_NONE,
    MIXER_MODULE_VR70,
    MIXER_MODULE_VR71,
    PRESET_AWAY,
    SERVICE_QUICK_VETO,
    SERVICE_RECORD_TOPIC_CHANGES,
    SERVICE_SET_WEEKLY_TIMER,
    SERVICE_WRITE_TIME_PROGRAM,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.sensor import SaunierGeniaSensor
from custom_components.arotherm_genia_ebusd.sensor_descriptions import (
    SENSOR_DESCRIPTIONS,
)
from custom_components.arotherm_genia_ebusd.time_programs import (
    B524ScheduleBackend,
    _async_force_read_controller_message,
    _validate_finite_float,
    decode_b524_day_message,
)


def _make_entry(
    *,
    entry_id: str = "audit_entry",
    family: str = CONTROLLER_FAMILY_VRC700,
    manufacturer: str = MANUFACTURER_VAILLANT,
    zones: int = 1,
    mixer: str = MIXER_MODULE_NONE,
    options: dict[str, Any] | None = None,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.domain = DOMAIN
    entry.data = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: manufacturer,
        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
        CONF_CONTROLLER_FAMILY: family,
        CONF_HAS_WIRELESS_ROOM_UNIT: True,
        CONF_HAS_MIGO_LINK: True,
        CONF_HEATING_CIRCUITS: zones,
        CONF_MIXER_MODULE: mixer,
    }
    entry.options = {
        CONF_ENABLE_EBUSD_TCP: True,
        CONF_ENABLE_SCHEDULE_CALENDARS: True,
        **(options or {}),
    }
    return entry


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


def _b524_dict(*tokens: str) -> dict[str, dict[str, str]]:
    padded = list(tokens) + ["-:-"] * (6 - len(tokens))
    return {str(idx): {"value": tok} for idx, tok in enumerate(padded[:6])}


class TestVrc700AuditHardening(unittest.IsolatedAsyncioTestCase):
    """Comprehensive regression suite covering P1, P2, and P3 external audit findings."""

    # ------------------------------------------------------------------
    # P1-1: scan.15/id serial numbers must never act as controller IDs
    # ------------------------------------------------------------------
    def test_p1_1_scan15_serial_never_treated_as_controller_id_or_mismatch(
        self,
    ) -> None:
        """28-char/semicolon/JSON serials under scan.15/id must store serial only, never switch circuit or mismatch."""
        hass = MagicMock()

        # Case A: VRC 700 on b7s receiving serials containing '700' / '70000'
        coord_700 = SaunierGeniaCoordinator(
            hass,
            _make_entry(
                entry_id="p1_1_700",
                family=CONTROLLER_FAMILY_VRC700,
                manufacturer=MANUFACTURER_SAUNIER_DUVAL,
            ),
        )
        _push_mqtt(coord_700, "ebusd/b7s/SystemOperatingState", {"value": "standby"})
        self.assertEqual(coord_700.active_controller_circuit, CIRCUIT_B7S)

        # Raw 28-char serial containing "70000"
        serial_raw = "21241000207000012345678901N1"
        _push_mqtt(coord_700, "ebusd/scan.15/id", serial_raw)
        self.assertEqual(coord_700.active_controller_circuit, CIRCUIT_B7S)
        self.assertEqual(
            coord_700.get_device_serial_number(DEVICE_CLIMATE_CONTROLLER), serial_raw
        )

        # Semicolon 7-part serial containing "70000"
        serial_semi = "21;24;10;0020700001;1234;567890;N2"
        _push_mqtt(coord_700, "ebusd/scan.15/identification", serial_semi)
        self.assertEqual(coord_700.active_controller_circuit, CIRCUIT_B7S)
        self.assertEqual(
            coord_700.get_device_serial_number(DEVICE_CLIMATE_CONTROLLER),
            "21241000207000011234567890N2",
        )

        # JSON {"id": "<28-char serial>"} containing "70000"
        serial_json = "21250100207000099999999999N3"
        _push_mqtt(coord_700, "ebusd/scan.15/id", {"id": serial_json})
        self.assertEqual(coord_700.active_controller_circuit, CIRCUIT_B7S)
        self.assertEqual(
            coord_700.get_device_serial_number(DEVICE_CLIMATE_CONTROLLER), serial_json
        )

        # Case B: VRC 720 receiving scan.15/id serial containing "70000" or "B7S00" -> NO mismatch Repair
        coord_720 = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p1_1_720", family=CONTROLLER_FAMILY_VRC720)
        )
        _push_mqtt(coord_720, "ebusd/scan.15/id", "21241000207000012345678901N1")
        _push_mqtt(
            coord_720,
            "ebusd/scan.15/identification",
            {"id": "2124100020B7S0012345678901N1"},
        )
        self.assertNotIn(
            ISSUE_CONTROLLER_FAMILY_MISMATCH, coord_720._active_repair_issues
        )

        # Case C: Short device ID token "b7s00" under scan.15/id STILL triggers mismatch on VRC 720
        _push_mqtt(coord_720, "ebusd/scan.15/id", "b7s00")
        self.assertIn(ISSUE_CONTROLLER_FAMILY_MISMATCH, coord_720._active_repair_issues)

    # ------------------------------------------------------------------
    # P1-2 (Part A + Option 2): Quick veto priority & soft cooling latch
    # ------------------------------------------------------------------
    def test_p1_2_cooling_veto_priority_and_vrc700_cooling_season_latch(self) -> None:
        """Active quick vetos override is_cooling_active, and VRC 700 auto/auto latches summer COOL until heating."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p1_2_700", family=CONTROLLER_FAMILY_VRC700)
        )
        coord._last_telemetry_time = 1000000000.0
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z1OpModeCooling", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/ManualCooling", {"value": 0})
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "standby"})

        clim = climate.SaunierGeniaZone1Climate(coord)
        # Winter/initial standby with auto/auto -> HEAT
        self.assertEqual(clim.hvac_mode, HVACMode.HEAT)

        # Retained SystemOperatingState=cooling on startup must NOT latch cooling season
        _push_mqtt(
            coord,
            "ebusd/700/SystemOperatingState",
            {"value": "cooling"},
            retain=True,
        )
        self.assertFalse(coord._vrc700_cooling_season_latched)
        _push_mqtt(
            coord,
            "ebusd/700/SystemOperatingState",
            {"value": "standby"},
            retain=False,
        )
        self.assertEqual(clim.hvac_mode, HVACMode.HEAT)

        # Live SystemOperatingState=cooling latches COOL across standby and dhw
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "cooling"})
        self.assertTrue(coord._vrc700_cooling_season_latched)
        self.assertEqual(clim.hvac_mode, HVACMode.COOL)

        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "standby"})
        self.assertEqual(clim.hvac_mode, HVACMode.COOL)

        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "dhw"})
        self.assertEqual(clim.hvac_mode, HVACMode.COOL)

        # Part A: Active heating quick veto takes priority over latched COOL -> HEAT
        _push_mqtt(coord, "ebusd/700/Z1SFMode", {"value": "veto"})
        self.assertEqual(clim.hvac_mode, HVACMode.HEAT)
        _push_mqtt(coord, "ebusd/700/Z1SFMode", {"value": "auto"})
        self.assertEqual(clim.hvac_mode, HVACMode.COOL)

        # Live SystemOperatingState=heating clears the cooling latch -> HEAT
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "heating"})
        self.assertFalse(coord._vrc700_cooling_season_latched)
        self.assertEqual(clim.hvac_mode, HVACMode.HEAT)

        # Part A: Active synthetic cooling quick veto forces COOL even during standby
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "standby"})
        coord._cooling_veto_end_time = dt_util.utcnow() + timedelta(minutes=30)
        self.assertEqual(clim.hvac_mode, HVACMode.COOL)
        coord._cooling_veto_end_time = None
        self.assertEqual(clim.hvac_mode, HVACMode.HEAT)

    # ------------------------------------------------------------------
    # P1-3: Explicit OpModeCooling=off & multi-zone ManualCooling cleanup
    # ------------------------------------------------------------------
    async def test_p1_3_vrc700_opmode_cooling_off_and_multizone_manual_cooling_cleanup(
        self,
    ) -> None:
        """Z1OpModeCooling=off is never COOL, and _any_other_zone_cooling requires real cooling on Z2."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(
            hass,
            _make_entry(
                entry_id="p1_3_700",
                family=CONTROLLER_FAMILY_VRC700,
                zones=2,
                mixer=MIXER_MODULE_VR70,
            ),
        )
        coord._last_telemetry_time = 1000000000.0
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "off"})
        _push_mqtt(coord, "ebusd/700/Z1OpModeCooling", {"value": "off"})
        _push_mqtt(coord, "ebusd/700/Z2OpMode", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z2OpModeCooling", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Hc2CoolingEnabled", {"value": "on"})
        _push_mqtt(coord, "ebusd/700/ManualCooling", {"value": 3})

        clim1 = climate.SaunierGeniaZone1Climate(coord)
        clim2 = climate.SaunierGeniaZoneClimate(coord, zone=2)
        self.assertEqual(clim1.hvac_mode, HVACMode.OFF)
        self.assertEqual(clim2.hvac_mode, HVACMode.COOL)

        # Z2 is auto/auto (not explicit day and not heat=off) -> _any_other_zone_cooling(ignore_manual_cooling=True) is False
        self.assertFalse(clim1._any_other_zone_cooling(ignore_manual_cooling=True))

        # Switching Z1 from COOL -> OFF when Z2 is auto/auto clears ManualCooling=0
        _push_mqtt(coord, "ebusd/700/Z1OpModeCooling", {"value": "auto"})
        self.assertEqual(clim1.hvac_mode, HVACMode.COOL)
        writes: list[tuple[str, str, Any]] = []

        async def _rec_write(circ: str, msg: str, val: Any) -> bool:
            writes.append((circ, msg, val))
            return True

        with (
            patch.object(coord, "async_write_parameter", side_effect=_rec_write),
            patch(
                "custom_components.arotherm_genia_ebusd.climate.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
        ):
            clim1.hass = hass
            clim1.async_write_ha_state = MagicMock()
            await clim1.async_set_hvac_mode(HVACMode.OFF)
            self.assertIn((CIRCUIT_BASS3, "ManualCooling", 0), writes)

            # Now set Z2 explicitly to cooling day (Z2OpModeCooling=day) -> ManualCooling must be preserved!
            writes.clear()
            _push_mqtt(coord, "ebusd/700/Z1OpModeCooling", {"value": "auto"})
            _push_mqtt(coord, "ebusd/700/ManualCooling", {"value": 3})
            _push_mqtt(coord, "ebusd/700/Z2OpModeCooling", {"value": "day"})
            self.assertTrue(clim1._any_other_zone_cooling(ignore_manual_cooling=True))

            await clim1.async_set_hvac_mode(HVACMode.OFF)
            self.assertNotIn((CIRCUIT_BASS3, "ManualCooling", 0), writes)

    # ------------------------------------------------------------------
    # P2-2: Stale retained from inactive circuit never overwrites live
    # ------------------------------------------------------------------
    def test_p2_2_stale_retained_inactive_circuit_never_overwrites_live_state(
        self,
    ) -> None:
        """Stale retained 700/* after live b7s/* must not clobber mirrored state or degrade provenance."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p2_2_700", family=CONTROLLER_FAMILY_VRC700)
        )
        _push_mqtt(coord, "ebusd/b7s/Z1OpMode", {"value": "day"}, retain=False)
        self.assertEqual(coord.active_controller_circuit, CIRCUIT_B7S)
        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z1OpMode", "value"), "day")
        self.assertEqual(coord.get_message_source(CIRCUIT_BASS3, "Z1OpMode"), "live")

        # Stale retained frame on inactive circuit 700 arrives
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "off"}, retain=True)
        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z1OpMode", "value"), "day")
        self.assertEqual(coord.get_message_source(CIRCUIT_BASS3, "Z1OpMode"), "live")

        # Same-circuit retained b7s/* STILL updates provenance (reconnect semantics preserved)
        _push_mqtt(coord, "ebusd/b7s/Z1OpMode", {"value": "auto"}, retain=True)
        self.assertEqual(coord.get_str(CIRCUIT_BASS3, "Z1OpMode", "value"), "auto")
        self.assertEqual(
            coord.get_message_source(CIRCUIT_BASS3, "Z1OpMode"), "retained"
        )

        # Same guard for outdoor circuits (live hmux0 vs stale retained hmu)
        _push_mqtt(coord, "ebusd/hmux0/CompressorSpeed", {"value": 65.0}, retain=False)
        _push_mqtt(coord, "ebusd/hmu/CompressorSpeed", {"value": 10.0}, retain=True)
        self.assertEqual(
            coord.get_float(CIRCUIT_HMUX0, "CompressorSpeed", "value"), 65.0
        )

    # ------------------------------------------------------------------
    # P2-3: _saved_heating_target ignores Holiday, Quick Veto, and Night
    # ------------------------------------------------------------------
    def test_p2_3_saved_heating_target_ignores_holiday_veto_and_night(self) -> None:
        """_saved_heating_target learns from DayTemp/ManualTemp and ignores Holiday, Veto, and Night."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p2_3_700", family=CONTROLLER_FAMILY_VRC700)
        )
        coord._last_telemetry_time = 1000000000.0
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z1DayTemp", {"value": 21.5})
        _push_mqtt(coord, "ebusd/700/Z1ActualRoomTempDesired", {"value": 21.5})

        clim = climate.SaunierGeniaZone1Climate(coord)
        clim._async_refresh_derived_state()
        self.assertEqual(clim._saved_heating_target, 21.5)

        # 1. Night mode (16.0 °C) must not overwrite 21.5 °C
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "night"})
        _push_mqtt(coord, "ebusd/700/Z1ActualRoomTempDesired", {"value": 16.0})
        clim._async_refresh_derived_state()
        self.assertEqual(clim._saved_heating_target, 21.5)

        # 2. Heating quick veto (24.0 °C) must not overwrite 21.5 °C
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z1SFMode", {"value": "veto"})
        _push_mqtt(coord, "ebusd/700/Z1ActualRoomTempDesired", {"value": 24.0})
        clim._async_refresh_derived_state()
        self.assertEqual(clim._saved_heating_target, 21.5)

        # 3. Holiday / Away mode (12.0 °C) must not overwrite 21.5 °C
        _push_mqtt(coord, "ebusd/700/Z1SFMode", {"value": "auto"})
        today = dt_util.now().date()
        future_end = today + timedelta(days=5)
        _push_mqtt(
            coord,
            "ebusd/700/HolidayStartPeriod",
            {"value": today.strftime("%d.%m.%Y")},
        )
        _push_mqtt(
            coord,
            "ebusd/700/HolidayEndPeriod",
            {"value": future_end.strftime("%d.%m.%Y")},
        )
        _push_mqtt(coord, "ebusd/700/HolidayTemp", {"value": 12.0})
        _push_mqtt(coord, "ebusd/700/Z1ActualRoomTempDesired", {"value": 12.0})
        self.assertEqual(clim.preset_mode, PRESET_AWAY)
        clim._async_refresh_derived_state()
        self.assertEqual(clim._saved_heating_target, 21.5)

    # ------------------------------------------------------------------
    # P2-4 & P2-5: Holiday cancels heating vetos and rejects past end
    # ------------------------------------------------------------------
    async def test_p2_4_and_p2_5_holiday_cancels_heating_veto_and_rejects_past_end(
        self,
    ) -> None:
        """async_activate_holiday_mode cancels active heating vetos and rejects expired end dates/datetimes."""
        hass = MagicMock()

        # VRC 700 (date-only): expired end date raises with zero bus writes
        coord_700 = SaunierGeniaCoordinator(
            hass,
            _make_entry(
                entry_id="p2_45_700",
                family=CONTROLLER_FAMILY_VRC700,
                zones=2,
                mixer=MIXER_MODULE_VR70,
            ),
        )
        coord_700._last_telemetry_time = 1000000000.0
        _push_mqtt(coord_700, "ebusd/700/Z1SFMode", {"value": "veto"})
        _push_mqtt(coord_700, "ebusd/700/Z2SFMode", {"value": "veto"})

        writes: list[tuple[str, str, Any]] = []

        async def _rec_write(circ: str, msg: str, val: Any) -> bool:
            writes.append((circ, msg, val))
            return True

        with (
            patch.object(coord_700, "async_write_parameter", side_effect=_rec_write),
            patch.object(
                coord_700, "_async_execute_cancel_zone_quick_veto", new=AsyncMock()
            ) as mock_cancel_hv,
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
        ):
            with self.assertRaises(HomeAssistantError) as ctx_700:
                await coord_700.async_activate_holiday_mode(
                    temp=15.0,
                    start_date="2020-01-01",
                    end_date="2020-01-10",
                )
            self.assertIn("past", str(ctx_700.exception).lower())
            self.assertEqual(writes, [])
            mock_cancel_hv.assert_not_awaited()

            # Valid future window cancels BOTH zones' active heating quick vetos first
            future_start = (dt_util.now().date() + timedelta(days=1)).isoformat()
            future_end = (dt_util.now().date() + timedelta(days=5)).isoformat()
            await coord_700.async_activate_holiday_mode(
                temp=15.0, start_date=future_start, end_date=future_end
            )
            self.assertEqual(mock_cancel_hv.await_count, 2)
            mock_cancel_hv.assert_any_await(1, restore_opmode=False)
            mock_cancel_hv.assert_any_await(2, restore_opmode=False)
            self.assertTrue(any(m == "HolidayStartPeriod" for _, m, _ in writes))

        # VRC 720 (date + time): past end datetime raises; indefinite default succeeds
        coord_720 = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p2_45_720", family=CONTROLLER_FAMILY_VRC720)
        )
        coord_720._last_telemetry_time = 1000000000.0
        with (
            patch.object(
                coord_720, "async_write_parameter", new=AsyncMock(return_value=True)
            ) as mock_w720,
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
        ):
            with self.assertRaises(HomeAssistantError) as ctx_720:
                await coord_720.async_activate_holiday_mode(
                    temp=15.0,
                    start_date="2020-01-01",
                    start_time="09:00",
                    end_date="2020-01-10",
                    end_time="18:00",
                )
            self.assertIn("past", str(ctx_720.exception).lower())
            mock_w720.assert_not_awaited()

            # Indefinite default still succeeds
            await coord_720.async_activate_holiday_mode(temp=15.0)
            self.assertEqual(mock_w720.await_count, 5)

    # ------------------------------------------------------------------
    # P2-6: VR 70 / VR 71 TCP Mc1Operation inverted order Repair check
    # ------------------------------------------------------------------
    async def test_p2_6_vr70_vr71_tcp_mc1operation_inverted_order_repair(self) -> None:
        """TCP check flags inverted Mc1Operation (status before pump) on VR 70/71 and clears once fixed."""
        hass = MagicMock()
        for mixer, csv_file, circuit_name in (
            (MIXER_MODULE_VR70, "vaillant/52.vr_70.csv", "vr_70"),
            (MIXER_MODULE_VR71, "vaillant/26.vr_71.csv", "vr_71"),
        ):
            with self.subTest(mixer=mixer):
                coord = SaunierGeniaCoordinator(
                    hass,
                    _make_entry(
                        entry_id=f"p2_6_{mixer}",
                        family=CONTROLLER_FAMILY_VRC700,
                        zones=2,
                        mixer=mixer,
                    ),
                )
                loaded_csvs = [
                    {
                        "address": "52" if mixer == MIXER_MODULE_VR70 else "26",
                        "csv": csv_file,
                    },
                ]

                def _make_tcp_pair(mc_line: str) -> tuple[MagicMock, MagicMock]:
                    responses: list[bytes] = []

                    def _on_write(data: bytes) -> None:
                        cmd = data.decode("ascii").strip()
                        if "SensorData1" in cmd:
                            responses.extend([b"vr_71 SensorData1 = 1\n", b"\n"])
                        elif "Mc1Operation" in cmd:
                            responses.extend([f"{mc_line}\n".encode("ascii"), b"\n"])
                        else:
                            responses.extend([b"ok\n", b"\n"])

                    writer = MagicMock()
                    writer.write = MagicMock(side_effect=_on_write)
                    writer.drain = AsyncMock()
                    reader = MagicMock()
                    reader.readline = AsyncMock(
                        side_effect=lambda: responses.pop(0) if responses else b""
                    )
                    return reader, writer

                # 1. Inverted order (status before pump) triggers Repair
                r_inv, w_inv = _make_tcp_pair(
                    f"w,{circuit_name},Mc1Operation,,52,b523,01,status,UCH,,,pump,UCH"
                )
                await coord._async_verify_csvs_via_tcp(r_inv, w_inv, loaded_csvs)
                self.assertIn(
                    "vr7x_mc1operation_order", coord._missing_controller_registers
                )
                self.assertIn(
                    ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues
                )

                # 2. Fixed order (pump before status) clears Repair
                r_fix, w_fix = _make_tcp_pair(
                    f"w,{circuit_name},Mc1Operation,,52,b523,01,pump,UCH,,,status,UCH"
                )
                await coord._async_verify_csvs_via_tcp(r_fix, w_fix, loaded_csvs)
                self.assertNotIn(
                    "vr7x_mc1operation_order", coord._missing_controller_registers
                )
                self.assertNotIn(
                    ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues
                )

    # ------------------------------------------------------------------
    # P2-7: Late controller circuit switch clears stale errors & re-hydrates
    # ------------------------------------------------------------------
    def test_p2_7_late_controller_circuit_switch_clears_stale_errors_and_rehydrates(
        self,
    ) -> None:
        """Switching 700 -> b7s after hydration starts clears stale controller errors/repairs and re-hydrates."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p2_7_700", family=CONTROLLER_FAMILY_VRC700)
        )
        self.assertEqual(coord.active_controller_circuit, CIRCUIT_700)
        coord._initial_hydration_started = True
        coord._unsupported_bus_messages.add((CIRCUIT_BASS3, "z1daytemp"))
        coord._missing_controller_registers.add("z1daytemp")
        coord._async_set_repair_issue(ISSUE_OUTDATED_CONTROLLER_CSV, active=True)

        queued: list[tuple[str, str]] = []

        def _capture_bg(coro: Any, name: str = "") -> MagicMock:
            coro.close()
            t = MagicMock()
            t.done.return_value = True
            return t

        hass.async_create_background_task = MagicMock(side_effect=_capture_bg)
        with patch.object(
            coord,
            "_async_run_hydration_queue",
            new=MagicMock(
                side_effect=lambda items: (
                    queued.extend(items),
                    MagicMock(close=MagicMock()),
                )[1]
            ),
        ):
            _push_mqtt(coord, "ebusd/b7s/SystemOperatingState", {"value": "heating"})

        self.assertEqual(coord.active_controller_circuit, CIRCUIT_B7S)
        self.assertNotIn((CIRCUIT_BASS3, "z1daytemp"), coord._unsupported_bus_messages)
        self.assertEqual(coord._missing_controller_registers, set())
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
        self.assertTrue(any(m == "Z1DayTemp" for _c, m in queued))

    # ------------------------------------------------------------------
    # P2-8 & P2-9: b5 24 set_weekly_timer fresh read + read-back check
    # ------------------------------------------------------------------
    async def test_p2_8_and_p2_9_b524_set_weekly_timer_fresh_read_and_readback(
        self,
    ) -> None:
        """set_weekly_timer force-reads fresh day before editing (ignoring stale cache) and verifies read-back."""
        hass = MagicMock()
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        entry = _make_entry(entry_id="p2_89_700", family=CONTROLLER_FAMILY_VRC700)
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000000000.0
        hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(hass)

        # Stale cache says 06:00-08:00, while wall unit bus actually has 07:00-11:00
        _push_mqtt(coord, "ebusd/700/Z1Timer_Monday", _b524_dict("06:00", "08:00"))
        bus_mem: dict[str, dict[str, dict[str, str]]] = {
            "Z1Timer_Monday": _b524_dict("07:00", "11:00"),
        }
        written: list[tuple[str, str, str]] = []
        tamper_readback = False

        async def _fake_write(circ: str, msg_name: str, payload: str) -> bool:
            written.append((circ, msg_name, payload))
            if not tamper_readback:
                bus_mem[msg_name] = _b524_dict(*payload.split(";"))
            return True

        async def _fake_get(_circ: str, msg_name: str) -> None:
            if msg_name in bus_mem:
                _push_mqtt(coord, f"ebusd/700/{msg_name}", bus_mem[msg_name])

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        with patch(
            "custom_components.arotherm_genia_ebusd.time_programs.asyncio.sleep",
            new=AsyncMock(),
        ):
            # Slot 2 edit must preserve wall unit's 07:00-11:00 (NOT stale cache's 06:00-08:00!)
            await registered[SERVICE_SET_WEEKLY_TIMER](
                MagicMock(
                    data={
                        "circuit_type": "heating",
                        "day": "Monday",
                        "action": "set",
                        "slot": 2,
                        "start_time": "14:00",
                        "end_time": "16:00",
                        "entry_id": entry.entry_id,
                    }
                )
            )
            self.assertEqual(
                written,
                [(CIRCUIT_BASS3, "Z1Timer_Monday", "07:00;11:00;14:00;16:00;-:-;-:-")],
            )

            # Now tamper read-back so bus does NOT reflect new write -> raises HomeAssistantError
            tamper_readback = True
            with self.assertRaises(HomeAssistantError) as ctx_rb:
                await registered[SERVICE_SET_WEEKLY_TIMER](
                    MagicMock(
                        data={
                            "circuit_type": "heating",
                            "day": "Monday",
                            "action": "set",
                            "slot": 3,
                            "start_time": "18:00",
                            "end_time": "20:00",
                            "entry_id": entry.entry_id,
                        }
                    )
                )
            self.assertIn("mismatch", str(ctx_rb.exception).lower())

    # ------------------------------------------------------------------
    # P2-10: Service schemas reject NaN / Inf floats
    # ------------------------------------------------------------------
    def test_p2_10_service_schemas_reject_nan_and_inf(self) -> None:
        """All float service validators reject NaN, +Inf, and -Inf, while accepting valid finite numbers."""
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(vol.Invalid):
                _finite_float_validator(bad)
            with self.assertRaises(vol.Invalid):
                _validate_write_parameter_value(bad)
            with self.assertRaises(vol.Invalid):
                _validate_finite_float(bad)
        self.assertEqual(_finite_float_validator(21.5), 21.5)
        self.assertEqual(_validate_write_parameter_value(21.5), 21.5)
        self.assertEqual(_validate_write_parameter_value("auto"), "auto")
        self.assertEqual(_validate_finite_float(21.5), 21.5)

    # ------------------------------------------------------------------
    # P2-12: Strengthened PII & serial redaction
    # ------------------------------------------------------------------
    def test_p2_12_pii_redaction_semicolon_json_serials_and_ebusd_info(self) -> None:
        """_anonymize_value and sanitize_ebusd_info_lines redact semicolon/JSON serials, installer PII, and 4+4 masks."""
        payload = {
            "28_char": "21210500100234560000001234N5",
            "semi_serial": "21;24;10;0020123456;1234;567890;N1",
            "Installer1": "John Doe HVAC",
            "PhoneNumber1": "+34 600 111 222",
            "KeyCodeforConfigMenu": "1000",
            "scan.15/id": {
                "prefix": "21",
                "year": "24",
                "week": "10",
                "product": "0020123456",
                "supplier": "1234",
                "counter": "567890",
                "suffix": "N1",
            },
        }
        redacted = _anonymize_value(payload)
        self.assertEqual(redacted["28_char"], "2121********************34N5")
        self.assertEqual(redacted["semi_serial"], "**REDACTED_SERIAL**")
        self.assertEqual(redacted["Installer1"], "**REDACTED**")
        self.assertEqual(redacted["PhoneNumber1"], "**REDACTED**")
        self.assertEqual(redacted["KeyCodeforConfigMenu"], "**REDACTED**")
        for field in (
            "prefix",
            "year",
            "week",
            "product",
            "supplier",
            "counter",
            "suffix",
        ):
            self.assertEqual(redacted["scan.15/id"][field], "**REDACTED**")

        info_lines = [
            "version: ebusd 26.1",
            "address 15: ID=21210500100234560000001234N5",
            "address 08: 21;24;10;0020123456;1234;567890;N1",
        ]
        sanitized = SaunierGeniaCoordinator.sanitize_ebusd_info_lines(info_lines)
        self.assertNotIn("21210500100234560000001234N5", sanitized[1])
        self.assertIn("**REDACTED_SERIAL**", sanitized[1])
        self.assertNotIn("0020123456", sanitized[2])
        self.assertIn("**REDACTED_SERIAL**", sanitized[2])

    # ------------------------------------------------------------------
    # P3 Bundle: OptionsFlow preservation, ctlv2 cleanup, strict b5 24,
    #            unhydrated active_slots, multi-day error, FlowPressure ERR,
    #            B7S00 translation labels
    # ------------------------------------------------------------------
    async def test_p3_hardening_bundle(self) -> None:
        """Verify all 7 P3 hardening items in one cohesive test."""
        hass = MagicMock()

        # P3-1: OptionsFlow preserves CONF_AUTO_COOLING_LOCK_BYPASS when hidden on VRC 700
        entry_700 = _make_entry(
            entry_id="p3_opt",
            family=CONTROLLER_FAMILY_VRC700,
            options={CONF_AUTO_COOLING_LOCK_BYPASS: True},
        )
        flow = SaunierGeniaOptionsFlowHandler()
        flow.config_entry = entry_700
        flow.hass = hass
        flow.async_create_entry = MagicMock(
            side_effect=lambda title="", data=None: {"title": title, "data": data}
        )
        result = await flow.async_step_init(
            user_input={CONF_ENABLE_SCHEDULE_CALENDARS: True}
        )
        self.assertTrue(result["data"][CONF_AUTO_COOLING_LOCK_BYPASS])

        # P3-2: controller_current_error has no ctlv2 subscription on VRC 700
        coord_700 = SaunierGeniaCoordinator(hass, entry_700)
        err_desc = next(
            d for d in SENSOR_DESCRIPTIONS if d.key == "controller_current_error"
        )
        err_ent = SaunierGeniaSensor(coord_700, err_desc)
        self.assertFalse(any(c == CIRCUIT_CTLV2 for c, _m in err_ent._subscriptions))

        # P3-3: decode_b524_day_message rejects non-10-min and overlapping slots;
        #       format_weekly_schedule_day returns active_slots=None when unhydrated vs 0 when empty
        self.assertIsNone(
            decode_b524_day_message({"value": "06:05;09:00;-:-;-:-;-:-;-:-"})
        )
        self.assertIsNone(
            decode_b524_day_message({"value": "10:00;12:00;09:00;11:00;-:-;-:-"})
        )
        self.assertEqual(
            decode_b524_day_message({"value": "-:-;-:-;-:-;-:-;-:-;-:-"}),
            [],
        )
        backend = B524ScheduleBackend()
        _cnt, _fmt, unhydrated = backend.format_weekly_schedule_day(
            coord_700, "Z1Timer", "Monday"
        )
        self.assertIsNone(unhydrated["active_slots"])
        _push_mqtt(coord_700, "ebusd/700/Z1Timer_Monday", _b524_dict())
        _cnt2, _fmt2, empty_day = backend.format_weekly_schedule_day(
            coord_700, "Z1Timer", "Monday"
        )
        self.assertEqual(empty_day["active_slots"], 0)

        # P3-4: Multi-day b5 24 write error lists already-written days
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        coord_700._last_telemetry_time = 1000000000.0
        hass.data = {DOMAIN: {entry_700.entry_id: coord_700}}
        _async_register_services(hass)

        async def _fail_on_tuesday(_c: str, msg_name: str, _val: str) -> bool:
            if msg_name.endswith("_Tuesday"):
                raise HomeAssistantError("bus timeout")
            return True

        async def _echo_monday(_c: str, msg_name: str) -> None:
            if msg_name == "Z1Timer_Monday":
                _push_mqtt(
                    coord_700, "ebusd/700/Z1Timer_Monday", _b524_dict("08:00", "12:00")
                )

        coord_700.async_write_parameter = AsyncMock(side_effect=_fail_on_tuesday)
        coord_700.async_request_get = AsyncMock(side_effect=_echo_monday)
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.time_programs.asyncio.sleep",
                new=AsyncMock(),
            ),
            self.assertRaises(HomeAssistantError) as ctx_md,
        ):
            await registered[SERVICE_WRITE_TIME_PROGRAM](
                MagicMock(
                    data={
                        "program": "Z1Timer",
                        "days": ["monday", "tuesday"],
                        "slots": [{"start": "08:00", "end": "12:00"}],
                        "entry_id": entry_700.entry_id,
                    }
                )
            )
        self.assertIn("monday", str(ctx_md.exception).lower())
        self.assertIn("tuesday", str(ctx_md.exception).lower())

        # P3-5: FlowPressure ERR: element not found suppresses further polls even when outdoor SW is unknown
        coord_hmu = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="p3_fp", family=CONTROLLER_FAMILY_VRC720)
        )
        coord_hmu._active_outdoor_circuit = CIRCUIT_HMU
        _push_mqtt(coord_hmu, "ebusd/hmu/FlowPressure", "ERR: element not found")
        self.assertIn(
            (CIRCUIT_HMU, "flowpressure"), coord_hmu._unsupported_bus_messages
        )
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                new=AsyncMock(),
            ) as mock_pub,
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
        ):
            await coord_hmu._async_force_poll_queue([(CIRCUIT_HMUX0, "FlowPressure")])
            mock_pub.assert_not_awaited()

    def test_p3_6_saunier_duval_b7s00_translation_labels(self) -> None:
        """Saunier Duval VRC 700 selector label includes MiPro R and B7S00 in strings.json and all 6 locales."""
        base_dir = os.path.join(
            os.path.dirname(__file__),
            "..",
            "custom_components",
            "arotherm_genia_ebusd",
        )
        for rel in (
            "strings.json",
            "translations/de.json",
            "translations/en.json",
            "translations/es.json",
            "translations/fr.json",
            "translations/it.json",
            "translations/pt.json",
        ):
            with open(os.path.join(base_dir, rel), encoding="utf-8") as fp:
                data = json.load(fp)
            label = data["selector"]["controller_family_saunier"]["options"]["vrc700"]
            self.assertIn("B7S00", label, f"Missing B7S00 in {rel}")
            self.assertIn("MiPro R", label, f"Missing MiPro R in {rel}")

    async def test_quick_veto_service_routes_by_active_veto_in_coordinator(
        self,
    ) -> None:
        """quick_veto service routes by active cooling/heating veto even after restart with latch=False."""
        hass = MagicMock()
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        entry = _make_entry(
            entry_id="qv_route_700",
            family=CONTROLLER_FAMILY_VRC700,
            zones=2,
            mixer=MIXER_MODULE_VR70,
        )
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000000000.0
        hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(hass)

        # Summer restart scenario: Z1/Z2 in auto/auto, ManualCooling=0, SystemOperatingState=standby,
        # _vrc700_cooling_season_latched=False, but restored cooling quick veto is active.
        _push_mqtt(coord, "ebusd/700/Z1OpMode", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z1OpModeCooling", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z2OpMode", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/Z2OpModeCooling", {"value": "auto"})
        _push_mqtt(coord, "ebusd/700/ManualCooling", {"value": 0})
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "standby"})
        self.assertFalse(coord._vrc700_cooling_season_latched)

        coord.async_set_cooling_quick_veto = AsyncMock()
        coord.async_set_quick_veto = AsyncMock()
        coord.async_set_zone_quick_veto = AsyncMock()

        # 1. Active cooling veto on Zone 1 -> service routes to cooling veto (NOT heating veto)
        coord._cooling_veto_end_time = dt_util.utcnow() + timedelta(minutes=30)
        self.assertTrue(coord.is_cooling_active(1))
        await registered[SERVICE_QUICK_VETO](
            MagicMock(
                data={
                    "zone": 1,
                    "temperature": 21.0,
                    "duration": 2.0,
                    "entry_id": entry.entry_id,
                }
            )
        )
        coord.async_set_cooling_quick_veto.assert_awaited_once_with(
            temperature=21.0, duration=2.0
        )
        coord.async_set_quick_veto.assert_not_awaited()
        coord._cooling_veto_end_time = None

        # 2. Active cooling veto on Zone 2 -> service routes to Zone 2 cooling veto
        coord.async_set_cooling_quick_veto.reset_mock()
        coord._z_cooling_veto_end_time[2] = dt_util.utcnow() + timedelta(minutes=30)
        self.assertTrue(coord.is_cooling_active(2))
        await registered[SERVICE_QUICK_VETO](
            MagicMock(
                data={
                    "zone": 2,
                    "temperature": 20.5,
                    "duration": 1.5,
                    "entry_id": entry.entry_id,
                }
            )
        )
        coord.async_set_cooling_quick_veto.assert_awaited_once_with(
            temperature=20.5, duration=1.5, zone=2
        )
        coord.async_set_zone_quick_veto.assert_not_awaited()
        coord._z_cooling_veto_end_time.pop(2, None)

        # 3. Symmetric: latched summer COOL + active heating veto on Zone 1 -> routes to heating veto
        coord.async_set_cooling_quick_veto.reset_mock()
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "cooling"})
        _push_mqtt(coord, "ebusd/700/SystemOperatingState", {"value": "standby"})
        self.assertTrue(coord._vrc700_cooling_season_latched)
        self.assertTrue(coord.is_cooling_active(1))

        _push_mqtt(coord, "ebusd/700/Z1SFMode", {"value": "veto"})
        self.assertFalse(coord.is_cooling_active(1))
        await registered[SERVICE_QUICK_VETO](
            MagicMock(
                data={
                    "zone": 1,
                    "temperature": 23.0,
                    "duration": 1.0,
                    "entry_id": entry.entry_id,
                }
            )
        )
        coord.async_set_quick_veto.assert_awaited_once_with(
            temperature=23.0, duration=1.0
        )
        coord.async_set_cooling_quick_veto.assert_not_awaited()

    def test_cold_start_700_to_b7s_retained_migration_race_purges_stale_and_rehydrates(
        self,
    ) -> None:
        """Migrating 700 -> b7s with stale retained 700/* in broker purges old retained keys and re-hydrates from b7s."""
        hass = MagicMock()

        # Case A: Stale retained 700/* arrives first, then retained b7s/* arrives before hydration
        coord_ret = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="mig_ret", family=CONTROLLER_FAMILY_VRC700)
        )
        _push_mqtt(coord_ret, "ebusd/700/Z1DayTemp", {"value": 19.0}, retain=True)
        _push_mqtt(coord_ret, "ebusd/700/Z1OpMode", {"value": "off"}, retain=True)
        self.assertEqual(coord_ret.get_float(CIRCUIT_BASS3, "Z1DayTemp", "value"), 19.0)

        # Retained b7s/* switches active circuit to b7s and purges stale 700 retained mirrors
        _push_mqtt(coord_ret, "ebusd/b7s/Z1OpMode", {"value": "auto"}, retain=True)
        self.assertEqual(coord_ret.active_controller_circuit, CIRCUIT_B7S)
        self.assertEqual(coord_ret.get_str(CIRCUIT_BASS3, "Z1OpMode", "value"), "auto")
        self.assertFalse(coord_ret.has_message(CIRCUIT_BASS3, "Z1DayTemp"))

        # Case B: Stale retained 700/* arrives first, hydration already ran, then live b7s/* arrives ->
        # purges stale retained Z1DayTemp and queues it for late re-hydration from b7s.
        coord_live = SaunierGeniaCoordinator(
            hass, _make_entry(entry_id="mig_live", family=CONTROLLER_FAMILY_VRC700)
        )
        _push_mqtt(coord_live, "ebusd/700/Z1DayTemp", {"value": 18.5}, retain=True)
        coord_live._initial_hydration_started = True
        queued: list[tuple[str, str]] = []

        def _capture_bg(coro: Any, name: str = "") -> MagicMock:
            coro.close()
            t = MagicMock()
            t.done.return_value = True
            return t

        hass.async_create_background_task = MagicMock(side_effect=_capture_bg)
        with patch.object(
            coord_live,
            "_async_run_hydration_queue",
            new=MagicMock(
                side_effect=lambda items: (
                    queued.extend(items),
                    MagicMock(close=MagicMock()),
                )[1]
            ),
        ):
            _push_mqtt(
                coord_live,
                "ebusd/b7s/SystemOperatingState",
                {"value": "heating"},
                retain=False,
            )

        self.assertEqual(coord_live.active_controller_circuit, CIRCUIT_B7S)
        self.assertFalse(coord_live.has_message(CIRCUIT_BASS3, "Z1DayTemp"))
        self.assertTrue(any(m == "Z1DayTemp" for _c, m in queued))

        # Case C: Once live b7s/* is confirmed, late stale retained 700/* for an empty key never enters bass3
        _push_mqtt(coord_live, "ebusd/700/Z1NightTemp", {"value": 15.0}, retain=True)
        self.assertFalse(coord_live.has_message(CIRCUIT_BASS3, "Z1NightTemp"))

    async def test_force_read_ignores_retained_and_optimistic_until_live_reply(
        self,
    ) -> None:
        """_async_force_read_controller_message ignores retained/optimistic updates and awaits genuine live replies."""
        hass = MagicMock()
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        entry = _make_entry(entry_id="fresh_700", family=CONTROLLER_FAMILY_VRC700)
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000000000.0
        hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(hass)

        # Subcase A: retained -> optimistic -> live during read -> returns live frame
        async def _retained_opt_then_live(_circ: str, msg_name: str) -> None:
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("06:00", "08:00"),
                retain=True,
            )
            coord._apply_optimistic_update(
                CIRCUIT_700, msg_name, "05:00;06:00;-:-;-:-;-:-;-:-"
            )
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("08:00", "12:00"),
                retain=False,
            )

        coord.async_request_get = AsyncMock(side_effect=_retained_opt_then_live)
        res_a = await _async_force_read_controller_message(
            coord, "Z1Timer_Monday", timeout=0.2
        )
        self.assertIsNotNone(res_a)
        slots_a = decode_b524_day_message(res_a)
        self.assertIsNotNone(slots_a)
        assert slots_a is not None
        self.assertEqual(
            [(s.start_str, s.end_str) for s in slots_a], [("08:00", "12:00")]
        )

        # Subcase B: retained only (no live reply) -> times out and returns None
        async def _retained_only(_circ: str, msg_name: str) -> None:
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("06:00", "08:00"),
                retain=True,
            )

        coord.async_request_get = AsyncMock(side_effect=_retained_only)
        res_b = await _async_force_read_controller_message(
            coord, "Z1Timer_Monday", timeout=0.05
        )
        self.assertIsNone(res_b)

        # Subcase C: live reply immediately followed by optimistic cache overwrite before resume ->
        # returns exact live reply snapshot (09:00-11:00), not the optimistic overwrite (05:00-06:00)
        async def _live_then_optimistic(_circ: str, msg_name: str) -> None:
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("09:00", "11:00"),
                retain=False,
            )
            coord._apply_optimistic_update(
                CIRCUIT_700, msg_name, "05:00;06:00;-:-;-:-;-:-;-:-"
            )

        coord.async_request_get = AsyncMock(side_effect=_live_then_optimistic)
        res_c = await _async_force_read_controller_message(
            coord, "Z1Timer_Monday", timeout=0.2
        )
        slots_c = decode_b524_day_message(res_c)
        self.assertIsNotNone(slots_c)
        assert slots_c is not None
        self.assertEqual(
            [(s.start_str, s.end_str) for s in slots_c], [("09:00", "11:00")]
        )

        # Subcase D: set_weekly_timer during reconnect with retained stale frame before live reply
        # merges slot 2 against live (07:00-11:00), NOT retained (06:00-07:00)
        bus_mem: dict[str, dict[str, dict[str, str]]] = {
            "Z1Timer_Tuesday": _b524_dict("07:00", "11:00"),
        }
        written: list[tuple[str, str, str]] = []

        async def _reconnect_get(_circ: str, msg_name: str) -> None:
            # Stale retained arrives first during reconnect
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("06:00", "07:00"),
                retain=True,
            )
            if msg_name in bus_mem:
                _push_mqtt(
                    coord,
                    f"ebusd/700/{msg_name}",
                    bus_mem[msg_name],
                    retain=False,
                )

        async def _fake_write(circ: str, msg_name: str, payload: str) -> bool:
            written.append((circ, msg_name, payload))
            bus_mem[msg_name] = _b524_dict(*payload.split(";"))
            return True

        coord.async_request_get = AsyncMock(side_effect=_reconnect_get)
        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        with patch(
            "custom_components.arotherm_genia_ebusd.time_programs.asyncio.sleep",
            new=AsyncMock(),
        ):
            await registered[SERVICE_SET_WEEKLY_TIMER](
                MagicMock(
                    data={
                        "circuit_type": "heating",
                        "day": "Tuesday",
                        "action": "set",
                        "slot": 2,
                        "start_time": "14:00",
                        "end_time": "16:00",
                        "entry_id": entry.entry_id,
                    }
                )
            )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1Timer_Tuesday", "07:00;11:00;14:00;16:00;-:-;-:-")],
        )

        # Subcase E: ERR before live reply does NOT abort wait -> returns the subsequent live reply
        async def _err_before_live(_circ: str, msg_name: str) -> None:
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                "ERR: read timeout",
                retain=False,
            )
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("10:00", "13:00"),
                retain=False,
            )

        coord.async_request_get = AsyncMock(side_effect=_err_before_live)
        res_e = await _async_force_read_controller_message(
            coord, "Z1Timer_Wednesday", timeout=0.2
        )
        slots_e = decode_b524_day_message(res_e)
        self.assertIsNotNone(slots_e)
        assert slots_e is not None
        self.assertEqual(
            [(s.start_str, s.end_str) for s in slots_e], [("10:00", "13:00")]
        )

        # Subcase F: ERR arriving AFTER live reply (before coroutine resumes) does NOT discard captured live_reply
        async def _live_then_err(_circ: str, msg_name: str) -> None:
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                _b524_dict("11:00", "15:00"),
                retain=False,
            )
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                "ERR: read timeout",
                retain=False,
            )

        coord.async_request_get = AsyncMock(side_effect=_live_then_err)
        res_f = await _async_force_read_controller_message(
            coord, "Z1Timer_Thursday", timeout=0.2
        )
        slots_f = decode_b524_day_message(res_f)
        self.assertIsNotNone(slots_f)
        assert slots_f is not None
        self.assertEqual(
            [(s.start_str, s.end_str) for s in slots_f], [("11:00", "15:00")]
        )

        # Subcase G: ERR only (no live reply) -> times out and returns None
        async def _err_only(_circ: str, msg_name: str) -> None:
            _push_mqtt(
                coord,
                f"ebusd/700/{msg_name}",
                "ERR: element not found",
                retain=False,
            )

        coord.async_request_get = AsyncMock(side_effect=_err_only)
        res_g = await _async_force_read_controller_message(
            coord, "Z1Timer_Friday", timeout=0.05
        )
        self.assertIsNone(res_g)

    async def test_b524_multiday_readback_error_lists_all_sent_days(self) -> None:
        """Multi-day b5 24 read-back mismatch clearly lists all days already sent to controller."""
        hass = MagicMock()
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        entry = _make_entry(entry_id="rb_multi", family=CONTROLLER_FAMILY_VRC700)
        coord = SaunierGeniaCoordinator(hass, entry)
        _push_mqtt(coord, "ebusd/global/signal", "true")
        _push_mqtt(coord, "ebusd/global/running", "on")
        hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(hass)

        coord.async_write_parameter = AsyncMock(return_value=True)

        async def _partial_readback(_circ: str, msg_name: str) -> None:
            if msg_name == "Z1Timer_Monday":
                _push_mqtt(coord, f"ebusd/700/{msg_name}", _b524_dict("08:00", "12:00"))
            elif msg_name == "Z1Timer_Tuesday":
                # Mismatch on Tuesday
                _push_mqtt(coord, f"ebusd/700/{msg_name}", _b524_dict("06:00", "09:00"))

        coord.async_request_get = AsyncMock(side_effect=_partial_readback)
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.time_programs.asyncio.sleep",
                new=AsyncMock(),
            ),
            self.assertRaises(HomeAssistantError) as ctx,
        ):
            await registered[SERVICE_WRITE_TIME_PROGRAM](
                MagicMock(
                    data={
                        "program": "Z1Timer",
                        "days": ["monday", "tuesday"],
                        "slots": [{"start": "08:00", "end": "12:00"}],
                        "entry_id": entry.entry_id,
                    }
                )
            )
        err_text = str(ctx.exception).lower()
        self.assertIn("all days already sent to controller", err_text)
        self.assertIn("monday", err_text)
        self.assertIn("tuesday", err_text)

    async def test_record_topic_changes_enforces_message_cap_and_sets_truncated(
        self,
    ) -> None:
        """record_topic_changes caps captured records at MAX_RECORDED_TOPIC_MESSAGES and sets truncated."""
        hass = MagicMock()
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        entry = _make_entry(entry_id="rec_cap", family=CONTROLLER_FAMILY_VRC720)
        coord = SaunierGeniaCoordinator(hass, entry)
        hass.data = {DOMAIN: {entry.entry_id: coord}}
        _async_register_services(hass)

        captured_cb: Any = None
        mock_unsub = MagicMock()

        async def _fake_sub(_h: Any, _topic: str, cb: Any, qos: int = 0) -> Any:
            nonlocal captured_cb
            captured_cb = cb
            return mock_unsub

        async def _deliver_five(_dur: float) -> None:
            for idx in range(5):
                m = MagicMock()
                m.topic = f"ebusd/bass3/Msg{idx}"
                m.payload = json.dumps({"value": idx})
                m.retain = False
                m.qos = 0
                captured_cb(m)

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.MAX_RECORDED_TOPIC_MESSAGES",
                3,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.mqtt.async_subscribe",
                side_effect=_fake_sub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.asyncio.sleep",
                side_effect=_deliver_five,
            ),
        ):
            res = await registered[SERVICE_RECORD_TOPIC_CHANGES](
                MagicMock(data={"duration": 5, "anonymize": True})
            )

        self.assertEqual(res["message_count"], 3)
        self.assertEqual(len(res["records"]), 3)
        self.assertTrue(res["truncated"])
        mock_unsub.assert_called_once()

    async def test_vrc700_write_parameter_translates_timer_aliases_and_rejects_slots(
        self,
    ) -> None:
        """write_parameter translates VRC 720 day aliases on VRC 700 and rejects _SlotN/_Slots."""
        from custom_components.arotherm_genia_ebusd.const import (
            SERVICE_WRITE_PARAMETER,
        )

        hass = MagicMock()
        registered: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: registered.__setitem__(
                name, handler
            )
        )
        entry_700 = _make_entry(
            entry_id="wp_alias_700", family=CONTROLLER_FAMILY_VRC700
        )
        coord_700 = SaunierGeniaCoordinator(hass, entry_700)
        hass.data = {DOMAIN: {entry_700.entry_id: coord_700}}
        _async_register_services(hass)

        with patch(
            "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
            new=AsyncMock(),
        ) as mock_pub:
            for alias_name, expected_wire in (
                ("CirculationTimer_Monday", "CcTimer_Monday"),
                ("SilentTimer_Friday", "NoiseReductionTimer_Friday"),
                ("CoolingTimer_Tuesday", "Z1CoolingTimer_Tuesday"),
                ("CcTimer_Wednesday", "CcTimer_Wednesday"),
            ):
                mock_pub.reset_mock()
                res = await registered[SERVICE_WRITE_PARAMETER](
                    MagicMock(
                        data={
                            "circuit": "700",
                            "name": alias_name,
                            "value": "06:00;08:00;-:-;-:-;-:-;-:-",
                            "entry_id": entry_700.entry_id,
                        }
                    )
                )
                self.assertEqual(res["name"], expected_wire)
                self.assertEqual(res["topic"], f"ebusd/700/{expected_wire}/set")
                mock_pub.assert_awaited_once_with(
                    hass,
                    f"ebusd/700/{expected_wire}/set",
                    "06:00;08:00;-:-;-:-;-:-;-:-",
                    qos=0,
                    retain=False,
                )

            # VRC 720 multi-slot / slot-count registers must raise HomeAssistantError on VRC 700
            for invalid_vrc700_timer in (
                "CirculationTimer_Monday_Slot2",
                "Z1Timer_Monday_Slot2",
                "Z1Timer_Slots",
                "CcTimer_Monday_Slot2",
            ):
                with self.assertRaises(HomeAssistantError):
                    await registered[SERVICE_WRITE_PARAMETER](
                        MagicMock(
                            data={
                                "circuit": "700",
                                "name": invalid_vrc700_timer,
                                "value": "1;6;0;8;0",
                                "entry_id": entry_700.entry_id,
                            }
                        )
                    )

        # VRC 720 keeps CirculationTimer_Monday untouched
        entry_720 = _make_entry(
            entry_id="wp_alias_720", family=CONTROLLER_FAMILY_VRC720
        )
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        self.assertEqual(
            coord_720.resolve_write_message("bass3", "CirculationTimer_Monday"),
            "CirculationTimer_Monday",
        )
        self.assertEqual(
            coord_720.resolve_write_message("bass3", "Z1Timer_Monday_Slot2"),
            "Z1Timer_Monday_Slot2",
        )

    def test_vrc700_timer_write_ids_and_multirelay_enum_in_csvs(self) -> None:
        """Verify 15.700/15.b7s CcTimer/NoiseReductionTimer 0x00 write IDs and MultiRelaySetting 4/5 across all 11 CSVs."""
        import csv
        from pathlib import Path

        csv_dir = Path(__file__).parent.parent / "ebusd-configuration" / "vaillant"
        weekdays = (
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday",
        )
        for fname in ("15.700.csv", "15.b7s.csv"):
            with (csv_dir / fname).open(encoding="utf-8", newline="") as fp:
                rows = list(csv.reader(fp))
            write_ids = {
                r[3].strip(): (r[7].strip().lower(), r[8].strip().lower())
                for r in rows
                if len(r) >= 9 and r[0].strip() == "w"
            }
            for day_idx, day in enumerate(weekdays):
                self.assertEqual(
                    write_ids.get(f"CcTimer_{day}"),
                    ("b524", f"040100020{day_idx}"),
                    f"{fname}: CcTimer_{day} write ID mismatch",
                )
                self.assertEqual(
                    write_ids.get(f"NoiseReductionTimer_{day}"),
                    ("b524", f"040000020{day_idx}"),
                    f"{fname}: NoiseReductionTimer_{day} write ID mismatch",
                )

        controller_csvs = (
            "15.700.csv",
            "15.b7s.csv",
            "15.720.csv",
            "15.bass2.csv",
            "15.bass3.csv",
            "15.basv2.csv",
            "15.basv3.csv",
            "15.ctls2.csv",
            "15.ctls3.csv",
            "15.ctlv2.csv",
            "15.ctlv3.csv",
        )
        for fname in controller_csvs:
            content = (csv_dir / fname).read_text(encoding="utf-8")
            matching = [
                line for line in content.splitlines() if ",MultiRelaySetting," in line
            ]
            self.assertEqual(
                len(matching), 2, f"{fname}: expected r;u and w MultiRelaySetting rows"
            )
            for line in matching:
                self.assertIn(
                    "4=not_connected;5=cool", line, f"{fname}: missing 4/5 enum"
                )


if __name__ == "__main__":
    unittest.main()
