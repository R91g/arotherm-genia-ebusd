"""Unit tests for read_time_program and write_time_program services."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from custom_components.arotherm_genia_ebusd import (
    _async_register_services,
    async_unload_entry,
    time_programs,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BASS3,
    CIRCUIT_GLOBAL,
    DOMAIN,
    SERVICE_READ_TIME_PROGRAM,
    SERVICE_WRITE_TIME_PROGRAM,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator


def _make_mqtt_msg(topic: str, payload: dict[str, Any] | str) -> MagicMock:
    msg = MagicMock()
    msg.topic = topic
    msg.payload = json.dumps(payload) if isinstance(payload, dict) else payload
    msg.retain = False
    msg.qos = 0
    return msg


def _make_hass_and_coordinator(
    entry_id: str = "entry_1",
    circuit: str = "bass3",
) -> tuple[MagicMock, SaunierGeniaCoordinator, dict[str, Any]]:
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    hass.async_create_task = MagicMock(
        side_effect=lambda coro: asyncio.create_task(coro)
    )
    hass.async_create_background_task = MagicMock(
        side_effect=lambda coro, name="": asyncio.create_task(coro)
    )

    registered: dict[str, dict[str, Any]] = {}

    def _register(
        domain: str,
        service: str,
        handler: Any,
        schema: Any = None,
        supports_response: Any = None,
    ) -> None:
        registered[service] = {
            "handler": handler,
            "schema": schema,
            "supports_response": supports_response,
        }

    hass.services = MagicMock()
    hass.services.has_service = MagicMock(side_effect=lambda _d, s: s in registered)
    hass.services.async_register = MagicMock(side_effect=_register)
    hass.services.async_remove = MagicMock(
        side_effect=lambda _d, s: registered.pop(s, None)
    )

    entry = MagicMock()
    entry.entry_id = entry_id
    entry.domain = DOMAIN
    entry.data = {
        "mqtt_prefix": "ebusd",
        "manufacturer": "Saunier Duval",
    }
    entry.options = {}

    coord = SaunierGeniaCoordinator(hass, entry)
    coord._active_controller_circuit = circuit
    # Mark bus operational with basic telemetry
    coord._async_on_mqtt_message(
        _make_mqtt_msg(f"ebusd/{circuit}/Z1OpMode", {"value": {"value": "auto"}})
    )
    hass.data[DOMAIN][entry_id] = coord
    return hass, coord, registered


class TestTimeProgramServices(unittest.IsolatedAsyncioTestCase):
    """Tests for arotherm_genia_ebusd.read_time_program and write_time_program."""

    def setUp(self) -> None:
        """Speed up bus pacing constants for unit tests."""
        self._patches = [
            patch.object(time_programs, "WRITE_PACING_SECONDS", 0.0),
            patch.object(time_programs, "READBACK_SETTLE_SECONDS", 0.0),
            patch.object(time_programs, "READBACK_STEP_DELAY_SECONDS", 0.0),
            patch.object(time_programs, "BUS_READ_TIMEOUT_SECONDS", 0.15),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        """Restore patched constants."""
        for p in reversed(self._patches):
            p.stop()

    async def test_services_registered_with_response_only_and_unloaded(self) -> None:
        """Both services register with SupportsResponse.ONLY and unload cleanly."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        self.assertIn(SERVICE_READ_TIME_PROGRAM, registered)
        self.assertIn(SERVICE_WRITE_TIME_PROGRAM, registered)
        self.assertEqual(
            registered[SERVICE_READ_TIME_PROGRAM]["supports_response"],
            SupportsResponse.ONLY,
        )
        self.assertEqual(
            registered[SERVICE_WRITE_TIME_PROGRAM]["supports_response"],
            SupportsResponse.ONLY,
        )

        hass.config_entries = MagicMock()
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        coord.async_unload = AsyncMock()
        entry = coord.entry
        await async_unload_entry(hass, entry)

        self.assertNotIn(SERVICE_READ_TIME_PROGRAM, registered)
        self.assertNotIn(SERVICE_WRITE_TIME_PROGRAM, registered)

    async def test_read_z1_timer_from_cache(self) -> None:
        """read_time_program returns all 7 days, temperature=True, and 24:00 normalization."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Slots",
                {
                    "mon": {"value": 2},
                    "tue": {"value": 1},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 1},
                    "sun": {"value": 0},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Monday",
                {
                    "from_hour": {"value": 6},
                    "from_min": {"value": 0},
                    "to_hour": {"value": 9},
                    "to_min": {"value": 30},
                    "temp": {"value": 21.0},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Monday_Slot2",
                {
                    "from_hour": {"value": 17},
                    "from_min": {"value": 0},
                    "to_hour": {"value": 0},
                    "to_min": {"value": 0},
                    "temp": {"value": 20.5},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Tuesday",
                {
                    "from_hour": {"value": 0},
                    "from_min": {"value": 0},
                    "to_hour": {"value": 24},
                    "to_min": {"value": 0},
                    "temp": {"value": 21.5},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Saturday",
                {
                    "from_hour": {"value": 14},
                    "from_min": {"value": 0},
                    "to_hour": {"value": 22},
                    "to_min": {"value": 0},
                    "temp": {"value": 21.0},
                },
            )
        )

        call = MagicMock()
        call.data = {"program": "Z1Timer"}
        res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)

        self.assertEqual(res["program"], "Z1Timer")
        self.assertEqual(res["circuit"], "bass3")
        self.assertIs(res["temperature"], True)
        self.assertEqual(res["max_slots"], 12)
        self.assertNotIn("enabled", res)
        self.assertNotIn("incomplete", res)
        self.assertEqual(
            res["days"]["monday"],
            [
                {"start": "06:00", "end": "09:30", "temperature": 21.0},
                {"start": "17:00", "end": "24:00", "temperature": 20.5},
            ],
        )
        self.assertEqual(
            res["days"]["tuesday"],
            [{"start": "00:00", "end": "24:00", "temperature": 21.5}],
        )
        self.assertEqual(res["days"]["wednesday"], [])
        self.assertEqual(
            res["days"]["saturday"],
            [{"start": "14:00", "end": "22:00", "temperature": 21.0}],
        )

    async def test_read_circulation_omits_temperature_and_hydrates_missing_slot(
        self,
    ) -> None:
        """CirculationTimer returns temperature=False without temperature keys and fetches missing slots."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "CirculationTimer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/CirculationTimer_Slots",
                        {
                            "mon": {"value": 1},
                            "tue": {"value": 1},
                            "wed": {"value": 0},
                            "thu": {"value": 0},
                            "fri": {"value": 0},
                            "sat": {"value": 0},
                            "sun": {"value": 0},
                        },
                    )
                )
            elif msg_name == "CirculationTimer_Monday":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/CirculationTimer_Monday",
                        {
                            "from_hour": {"value": 6},
                            "from_min": {"value": 30},
                            "to_hour": {"value": 8},
                            "to_min": {"value": 0},
                        },
                    )
                )
            # Tuesday intentionally times out to test incomplete reporting

        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        call = MagicMock()
        call.data = {"program": "CirculationTimer"}
        res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)

        self.assertEqual(res["program"], "CirculationTimer")
        self.assertIs(res["temperature"], False)
        self.assertEqual(
            res["days"]["monday"],
            [{"start": "06:30", "end": "08:00"}],
        )
        self.assertNotIn("temperature", res["days"]["monday"][0])
        self.assertEqual(res["days"]["tuesday"], [])
        self.assertEqual(res["incomplete"], ["tuesday"])

    async def test_read_cooling_timer_reads_cooling_temp_field(self) -> None:
        """CoolingTimer decodes cooling_temp field cleanly."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/CoolingTimer_Slots",
                {
                    "mon": {"value": 1},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/CoolingTimer_Monday",
                {
                    "from_hour": {"value": 12},
                    "from_min": {"value": 0},
                    "to_hour": {"value": 20},
                    "to_min": {"value": 0},
                    "cooling_temp": {"value": 23.5},
                },
            )
        )

        call = MagicMock()
        call.data = {"program": "CoolingTimer"}
        res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)

        self.assertEqual(res["program"], "CoolingTimer")
        self.assertIs(res["temperature"], True)
        self.assertEqual(
            res["days"]["monday"],
            [{"start": "12:00", "end": "20:00", "temperature": 23.5}],
        )

    async def test_unsupported_program_error_matches_card_contract(self) -> None:
        """Unsupported programs (e.g. Z2Timer) raise 'not available on this controller'."""
        hass, _coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        call = MagicMock()
        call.data = {"program": "Z2Timer"}
        with self.assertRaises(HomeAssistantError) as ctx:
            await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)
        self.assertIn("not available on this controller", str(ctx.exception))

        call_w = MagicMock()
        call_w.data = {"program": "Z3Timer", "days": ["monday"], "slots": []}
        with self.assertRaises(HomeAssistantError) as ctx_w:
            await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call_w)
        self.assertIn("not available on this controller", str(ctx_w.exception))

    async def test_entry_id_selection(self) -> None:
        """entry_id targets the requested config entry or raises if unknown."""
        hass, _coord1, registered = _make_hass_and_coordinator(
            entry_id="entry_a", circuit="bass3"
        )
        entry_b = MagicMock()
        entry_b.entry_id = "entry_b"
        entry_b.domain = DOMAIN
        entry_b.data = {"mqtt_prefix": "ebusd2", "manufacturer": "Vaillant"}
        entry_b.options = {}
        coord2 = SaunierGeniaCoordinator(hass, entry_b)
        coord2._active_controller_circuit = "basv3"
        coord2._async_on_mqtt_message(
            _make_mqtt_msg("ebusd2/basv3/Z1OpMode", {"value": {"value": "auto"}})
        )
        coord2._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd2/basv3/SilentTimer_Slots",
                {
                    "mon": {"value": 0},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )
        hass.data[DOMAIN]["entry_b"] = coord2
        _async_register_services(hass)

        call = MagicMock()
        call.data = {"program": "SilentTimer", "entry_id": "entry_b"}
        res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)
        self.assertEqual(res["circuit"], "basv3")
        self.assertIs(res["temperature"], False)

        call_bad = MagicMock()
        call_bad.data = {"program": "SilentTimer", "entry_id": "missing_entry"}
        with self.assertRaises(HomeAssistantError):
            await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call_bad)

    async def test_write_time_program_writes_and_confirms_readback(self) -> None:
        """write_time_program writes b5 55 payloads and verifies bus read-back."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        written: list[tuple[str, str, str]] = []
        bus_slots_state: dict[str, dict[str, Any]] = {}
        bus_counts: dict[str, int] = {
            "mon": 0,
            "tue": 0,
            "wed": 0,
            "thu": 0,
            "fri": 0,
            "sat": 0,
            "sun": 0,
        }

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> None:
            written.append((circuit, msg_name, payload))
            parts = payload.split(";")
            total = int(parts[0])
            day_token = msg_name.split("_")[1][:3].lower()
            bus_counts[day_token] = total
            if total > 0:
                bus_slots_state[msg_name] = {
                    "from_hour": {"value": int(parts[1])},
                    "from_min": {"value": int(parts[2])},
                    "to_hour": {"value": int(parts[3])},
                    "to_min": {"value": int(parts[4])},
                    "temp": {"value": float(parts[5])},
                }

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Z1Timer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/Z1Timer_Slots",
                        {k: {"value": v} for k, v in bus_counts.items()},
                    )
                )
            elif msg_name in bus_slots_state:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        f"ebusd/bass3/{msg_name}",
                        bus_slots_state[msg_name],
                    )
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        call = MagicMock()
        call.data = {
            "program": "Z1Timer",
            "days": ["monday", "tuesday"],
            "slots": [
                {"start": "17:00", "end": "24:00", "temperature": 20.5},
                {"start": "06:00", "end": "09:00", "temperature": 21.0},
            ],
        }
        res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)

        # Slots are sorted chronologically before writing
        self.assertEqual(
            written,
            [
                (CIRCUIT_BASS3, "Z1Timer_Monday", "2;6;0;9;0;21.0"),
                (CIRCUIT_BASS3, "Z1Timer_Monday_Slot2", "2;17;0;24;0;20.5"),
                (CIRCUIT_BASS3, "Z1Timer_Tuesday", "2;6;0;9;0;21.0"),
                (CIRCUIT_BASS3, "Z1Timer_Tuesday_Slot2", "2;17;0;24;0;20.5"),
            ],
        )
        self.assertEqual(res["program"], "Z1Timer")
        self.assertEqual(res["circuit"], "bass3")
        expected_day = [
            {"start": "06:00", "end": "09:00", "temperature": 21.0},
            {"start": "17:00", "end": "24:00", "temperature": 20.5},
        ]
        self.assertEqual(res["days"], {"monday": expected_day, "tuesday": expected_day})

    async def test_write_time_program_clear_day_with_empty_slots(self) -> None:
        """Passing slots=[] clears the day (0;0;0;0;0) and confirms count == 0."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        written: list[tuple[str, str, str]] = []

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> None:
            written.append((circuit, msg_name, payload))

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "CirculationTimer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/CirculationTimer_Slots",
                        {
                            "mon": {"value": 0},
                            "tue": {"value": 0},
                            "wed": {"value": 0},
                            "thu": {"value": 0},
                            "fri": {"value": 0},
                            "sat": {"value": 0},
                            "sun": {"value": 0},
                        },
                    )
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        call = MagicMock()
        call.data = {
            "program": "CirculationTimer",
            "days": ["monday"],
            "slots": [],
        }
        res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)

        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "CirculationTimer_Monday", "0;0;0;0;0")],
        )
        self.assertEqual(res["days"], {"monday": []})

    async def test_write_time_program_readback_mismatch_raises(self) -> None:
        """If controller read-back disagrees with written slots, HomeAssistantError is raised."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        coord.async_write_parameter = AsyncMock()

        async def _stale_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "HwcTimer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/HwcTimer_Slots",
                        {
                            "mon": {"value": 1},
                            "tue": {"value": 0},
                            "wed": {"value": 0},
                            "thu": {"value": 0},
                            "fri": {"value": 0},
                            "sat": {"value": 0},
                            "sun": {"value": 0},
                        },
                    )
                )
            elif msg_name == "HwcTimer_Monday":
                # Controller still has old window 05:00-07:00 instead of 13:00-15:00
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/HwcTimer_Monday",
                        {
                            "from_hour": {"value": 5},
                            "from_min": {"value": 0},
                            "to_hour": {"value": 7},
                            "to_min": {"value": 0},
                            "temp": {"value": 50.0},
                        },
                    )
                )

        coord.async_request_get = AsyncMock(side_effect=_stale_get)

        call = MagicMock()
        call.data = {
            "program": "HwcTimer",
            "days": ["monday"],
            "slots": [{"start": "13:00", "end": "15:00"}],
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertIn("mismatch", str(ctx.exception).lower())

    async def test_hwc_timer_reports_temp_and_writes_noop_sentinel_when_omitted(
        self,
    ) -> None:
        """HwcTimer reports temperature=True and writes '-' (0xFFFF) when temperature is omitted."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        written: list[tuple[str, str, str]] = []

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> None:
            written.append((circuit, msg_name, payload))

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "HwcTimer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/HwcTimer_Slots",
                        {
                            "mon": {"value": 1},
                            "tue": {"value": 0},
                            "wed": {"value": 0},
                            "thu": {"value": 0},
                            "fri": {"value": 0},
                            "sat": {"value": 0},
                            "sun": {"value": 0},
                        },
                    )
                )
            elif msg_name == "HwcTimer_Monday":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/HwcTimer_Monday",
                        {
                            "from_hour": {"value": 13},
                            "from_min": {"value": 10},
                            "to_hour": {"value": 14},
                            "to_min": {"value": 50},
                            "temp": {"value": 50.0},
                        },
                    )
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        write_call = MagicMock()
        write_call.data = {
            "program": "HwcTimer",
            "days": ["monday"],
            "slots": [{"start": "13:10", "end": "14:50"}],
        }
        w_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](write_call)

        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "HwcTimer_Monday", "1;13;10;14;50;-")],
        )
        self.assertEqual(
            w_res["days"]["monday"],
            [{"start": "13:10", "end": "14:50", "temperature": 50.0}],
        )

        read_call = MagicMock()
        read_call.data = {"program": "HwcTimer"}
        r_res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](read_call)
        self.assertIs(r_res["temperature"], True)
        self.assertEqual(
            r_res["days"]["monday"],
            [{"start": "13:10", "end": "14:50", "temperature": 50.0}],
        )

        # Explicit temperature on HwcTimer is written and verified
        written.clear()
        write_temp_call = MagicMock()
        write_temp_call.data = {
            "program": "HwcTimer",
            "days": ["monday"],
            "slots": [{"start": "13:10", "end": "14:50", "temperature": 50.0}],
        }
        w_temp_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](
            write_temp_call
        )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "HwcTimer_Monday", "1;13;10;14;50;50.0")],
        )
        self.assertEqual(
            w_temp_res["days"]["monday"],
            [{"start": "13:10", "end": "14:50", "temperature": 50.0}],
        )

    async def test_write_accepts_one_minute_resolution(self) -> None:
        """b5 55 hardware supports 1-minute resolution (e.g. 17:22-19:58)."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        written: list[tuple[str, str, str]] = []

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> None:
            written.append((circuit, msg_name, payload))

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Z1Timer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/Z1Timer_Slots",
                        {
                            "mon": {"value": 1},
                            "tue": {"value": 0},
                            "wed": {"value": 0},
                            "thu": {"value": 0},
                            "fri": {"value": 0},
                            "sat": {"value": 0},
                            "sun": {"value": 0},
                        },
                    )
                )
            elif msg_name == "Z1Timer_Monday":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/Z1Timer_Monday",
                        {
                            "from_hour": {"value": 17},
                            "from_min": {"value": 22},
                            "to_hour": {"value": 19},
                            "to_min": {"value": 58},
                            "temp": {"value": 21.0},
                        },
                    )
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        call = MagicMock()
        call.data = {
            "program": "Z1Timer",
            "days": ["monday"],
            "slots": [{"start": "17:22", "end": "19:58", "temperature": 21.0}],
        }
        res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "1;17;22;19;58;21.0")],
        )
        self.assertEqual(
            res["days"]["monday"],
            [{"start": "17:22", "end": "19:58", "temperature": 21.0}],
        )

    async def test_write_validation_rejects_bad_grid_overlaps_count_and_temp(
        self,
    ) -> None:
        """Validation rejects >3 slots, off-grid times, overlaps, and out-of-range temperatures."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)
        coord.async_write_parameter = AsyncMock()

        invalid_payloads = [
            # Invalid time format / out of bounds
            {
                "program": "Z1Timer",
                "days": ["monday"],
                "slots": [{"start": "25:00", "end": "24:00", "temperature": 21.0}],
            },
            # Conflicting temperatures on shared-setpoint HwcTimer
            {
                "program": "HwcTimer",
                "days": ["monday"],
                "slots": [
                    {"start": "13:00", "end": "14:00", "temperature": 50.0},
                    {"start": "15:00", "end": "16:00", "temperature": 55.0},
                ],
            },
            # Overlapping slots
            {
                "program": "Z1Timer",
                "days": ["monday"],
                "slots": [
                    {"start": "06:00", "end": "10:00", "temperature": 21.0},
                    {"start": "09:30", "end": "12:00", "temperature": 21.0},
                ],
            },
            # > 3 slots on 3-slot programs (HwcTimer / CirculationTimer)
            {
                "program": "HwcTimer",
                "days": ["monday"],
                "slots": [
                    {"start": "01:00", "end": "02:00"},
                    {"start": "03:00", "end": "04:00"},
                    {"start": "05:00", "end": "06:00"},
                    {"start": "07:00", "end": "08:00"},
                ],
            },
            {
                "program": "CirculationTimer",
                "days": ["monday"],
                "slots": [
                    {"start": "01:00", "end": "02:00"},
                    {"start": "03:00", "end": "04:00"},
                    {"start": "05:00", "end": "06:00"},
                    {"start": "07:00", "end": "08:00"},
                ],
            },
            # > 12 slots on 12-slot program (Z1Timer)
            {
                "program": "Z1Timer",
                "days": ["monday"],
                "slots": [
                    {
                        "start": f"{h:02d}:00",
                        "end": f"{h:02d}:30",
                        "temperature": 20.0,
                    }
                    for h in range(13)
                ],
            },
            # Out-of-range temperature for Z1Timer
            {
                "program": "Z1Timer",
                "days": ["monday"],
                "slots": [{"start": "06:00", "end": "09:00", "temperature": 45.0}],
            },
            # Empty days
            {
                "program": "Z1Timer",
                "days": [],
                "slots": [{"start": "06:00", "end": "09:00", "temperature": 21.0}],
            },
            # Invalid day
            {
                "program": "Z1Timer",
                "days": ["funday"],
                "slots": [],
            },
            # Start >= End
            {
                "program": "Z1Timer",
                "days": ["monday"],
                "slots": [{"start": "12:00", "end": "12:00", "temperature": 20.0}],
            },
        ]

        for payload in invalid_payloads:
            call = MagicMock()
            call.data = payload
            with self.assertRaises(HomeAssistantError):
                await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)

        coord.async_write_parameter.assert_not_called()

    async def test_write_fails_when_ebus_offline(self) -> None:
        """Writing when eBUS signal is offline fails immediately without writing."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)
        coord._async_on_mqtt_message(
            _make_mqtt_msg(f"ebusd/{CIRCUIT_GLOBAL}/signal", "false")
        )
        coord.async_write_parameter = AsyncMock()

        call = MagicMock()
        call.data = {
            "program": "Z1Timer",
            "days": ["monday"],
            "slots": [{"start": "06:00", "end": "09:00", "temperature": 21.0}],
        }
        with self.assertRaises(HomeAssistantError):
            await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        coord.async_write_parameter.assert_not_called()

    async def test_write_time_program_propagates_false_from_exhausted_tcp_retries(
        self,
    ) -> None:
        """Even on an idempotent rewrite, async_write_parameter returning False must raise."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Slots",
                {
                    "mon": {"value": 1},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/Z1Timer_Monday",
                {
                    "from_hour": {"value": 6},
                    "from_min": {"value": 0},
                    "to_hour": {"value": 9},
                    "to_min": {"value": 0},
                    "temp": {"value": 21.0},
                },
            )
        )
        coord.async_write_parameter = AsyncMock(return_value=False)

        call = MagicMock()
        call.data = {
            "program": "Z1Timer",
            "days": ["monday"],
            "slots": [{"start": "06:00", "end": "09:00", "temperature": 21.0}],
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertIn("failed to write", str(ctx.exception).lower())
        coord.async_write_parameter.assert_awaited_once()
        # Slot cache for Monday was invalidated for safety
        self.assertNotIn("mon", coord.get_message("bass3", "Z1Timer_Slots") or {})

    async def test_ctlv2_enforces_ten_minute_increments_while_bass3_allows_one_minute(
        self,
    ) -> None:
        """ctlv2 rejects non-10-minute slots before writing; bass3 accepts 1-minute resolution."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)
        coord._active_controller_circuit = "ctlv2"
        coord.async_write_parameter = AsyncMock(return_value=True)

        for bad_slots in (
            [{"start": "06:05", "end": "09:00", "temperature": 21.0}],
            [{"start": "06:00", "end": "09:15", "temperature": 21.0}],
        ):
            call = MagicMock()
            call.data = {
                "program": "Z1Timer",
                "days": ["monday"],
                "slots": bad_slots,
            }
            with self.assertRaises(HomeAssistantError) as ctx:
                await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
            self.assertIn("10-minute", str(ctx.exception))
            self.assertIn("ctlv2", str(ctx.exception))

        coord.async_write_parameter.assert_not_called()

        # 10-minute-aligned slots (including 24:00) pass validation on ctlv2
        ok_slots = time_programs.validate_slots(
            [
                {"start": "06:10", "end": "09:50", "temperature": 21.0},
                {"start": "18:00", "end": "24:00", "temperature": 20.5},
            ],
            time_programs.resolve_time_program_spec("Z1Timer"),
            20.0,
            minute_step=10,
            controller_circuit="ctlv2",
        )
        self.assertEqual(len(ok_slots), 2)

    async def test_z1_timer_supports_5_and_12_slots_read_and_write(self) -> None:
        """Z1Timer/CoolingTimer/SilentTimer accept up to 12 slots; HwcTimer stays at 3."""
        hass, coord, registered = _make_hass_and_coordinator(circuit="ctlv2")
        _async_register_services(hass)

        # Reproduce real CTLV2 setup with 5 heating slots/day (citoki/ebusd-time-program#18)
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/ctlv2/Z1Timer_Slots",
                {
                    "mon": {"value": 5},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )
        five_slots = [
            (6, 0, 8, 0, 21.0),
            (9, 0, 11, 0, 20.0),
            (12, 0, 14, 0, 21.5),
            (15, 0, 17, 0, 20.5),
            (18, 0, 22, 0, 21.0),
        ]
        for idx, (fh, fm, th, tm, temp) in enumerate(five_slots, start=1):
            suffix = "" if idx == 1 else f"_Slot{idx}"
            coord._async_on_mqtt_message(
                _make_mqtt_msg(
                    f"ebusd/ctlv2/Z1Timer_Monday{suffix}",
                    {
                        "from_hour": {"value": fh},
                        "from_min": {"value": fm},
                        "to_hour": {"value": th},
                        "to_min": {"value": tm},
                        "temp": {"value": temp},
                    },
                )
            )

        read_call = MagicMock()
        read_call.data = {"program": "Z1Timer"}
        res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](read_call)

        self.assertNotIn("incomplete", res)
        self.assertEqual(res["max_slots"], 12)
        self.assertEqual(len(res["days"]["monday"]), 5)
        self.assertEqual(
            res["days"]["monday"][4],
            {"start": "18:00", "end": "22:00", "temperature": 21.0},
        )

        # Write 5 slots via write_time_program and verify bus read-back
        written: list[tuple[str, str, str]] = []
        bus_slots: dict[str, dict[str, Any]] = {}

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> None:
            written.append((circuit, msg_name, payload))
            parts = payload.split(";")
            bus_slots[msg_name] = {
                "from_hour": {"value": int(parts[1])},
                "from_min": {"value": int(parts[2])},
                "to_hour": {"value": int(parts[3])},
                "to_min": {"value": int(parts[4])},
                "temp": {"value": float(parts[5])},
            }

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Z1Timer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/ctlv2/Z1Timer_Slots",
                        {
                            "mon": {"value": 5},
                            "tue": {"value": 0},
                            "wed": {"value": 0},
                            "thu": {"value": 0},
                            "fri": {"value": 0},
                            "sat": {"value": 0},
                            "sun": {"value": 0},
                        },
                    )
                )
            elif msg_name in bus_slots:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(f"ebusd/ctlv2/{msg_name}", bus_slots[msg_name])
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        write_call = MagicMock()
        write_call.data = {
            "program": "Z1Timer",
            "days": ["monday"],
            "slots": [
                {"start": "06:00", "end": "08:00", "temperature": 21.0},
                {"start": "09:00", "end": "11:00", "temperature": 20.0},
                {"start": "12:00", "end": "14:00", "temperature": 21.5},
                {"start": "15:00", "end": "17:00", "temperature": 20.5},
                {"start": "18:00", "end": "22:00", "temperature": 21.0},
            ],
        }
        w_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](write_call)
        self.assertEqual(len(written), 5)
        self.assertEqual(
            written[4], (CIRCUIT_BASS3, "Z1Timer_Monday_Slot5", "5;18;0;22;0;21.0")
        )
        self.assertEqual(len(w_res["days"]["monday"]), 5)

        # CoolingTimer and SilentTimer accept up to 12 slots; HwcTimer stays capped at 3
        twelve_slots = [
            {"start": f"{h * 2:02d}:00", "end": f"{h * 2 + 1:02d}:00"}
            for h in range(12)
        ]
        self.assertEqual(
            len(
                time_programs.validate_slots(
                    twelve_slots,
                    time_programs.resolve_time_program_spec("SilentTimer"),
                    20.0,
                )
            ),
            12,
        )
        self.assertEqual(
            len(
                time_programs.validate_slots(
                    [dict(s, temperature=22.0) for s in twelve_slots],
                    time_programs.resolve_time_program_spec("CoolingTimer"),
                    22.0,
                )
            ),
            12,
        )
        self.assertEqual(
            time_programs.resolve_time_program_spec("HwcTimer").max_slots, 3
        )
        self.assertEqual(
            time_programs.resolve_time_program_spec("CirculationTimer").max_slots, 3
        )

    async def test_read_cooling_enabled_true_false_null_and_non_cooling_omits_enabled(
        self,
    ) -> None:
        """read_time_program reports enabled=True/False/None on cooling and omits it elsewhere."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/CoolingTimer_Slots",
                {
                    "mon": {"value": 0},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/SilentTimer_Slots",
                {
                    "mon": {"value": 0},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )

        # Non-cooling program must not include 'enabled'
        silent_call = MagicMock()
        silent_call.data = {"program": "SilentTimer"}
        silent_res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](silent_call)
        self.assertNotIn("enabled", silent_res)

        # 1) Live reply 'on' -> enabled=True
        live_payload: dict[str, Any] | str | None = {"value": {"value": "on"}}

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Hc1CoolingEnabled" and live_payload is not None:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg("ebusd/bass3/Hc1CoolingEnabled", live_payload)
                )

        coord.async_request_get = AsyncMock(side_effect=_fake_get)
        cool_call = MagicMock()
        cool_call.data = {"program": "CoolingTimer"}

        res_on = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](cool_call)
        self.assertIs(res_on["enabled"], True)

        # 2) Live reply 'off' -> enabled=False
        live_payload = {"value": {"value": "off"}}
        res_off = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](cool_call)
        self.assertIs(res_off["enabled"], False)

        # 3) Live reply ERR: element not found -> enabled=None (even though cache had 'off')
        live_payload = "ERR: element not found"
        res_err = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](cool_call)
        self.assertIn("enabled", res_err)
        self.assertIsNone(res_err["enabled"])

        # 4) Empty cache + timeout -> enabled=None
        coord._state.pop(("bass3", "Hc1CoolingEnabled"), None)
        live_payload = None
        res_timeout = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](cool_call)
        self.assertIn("enabled", res_timeout)
        self.assertIsNone(res_timeout["enabled"])

    async def test_read_cooling_enabled_refreshes_stale_cache_both_directions_and_offline(
        self,
    ) -> None:
        """read_time_program refreshes stale Hc1CoolingEnabled in both directions and falls back offline."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)
        coord._async_on_mqtt_message(
            _make_mqtt_msg(
                "ebusd/bass3/CoolingTimer_Slots",
                {
                    "mon": {"value": 0},
                    "tue": {"value": 0},
                    "wed": {"value": 0},
                    "thu": {"value": 0},
                    "fri": {"value": 0},
                    "sat": {"value": 0},
                    "sun": {"value": 0},
                },
            )
        )

        # Stale cache 'off', live bus replies 'on'
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}})
        )
        live_val = "on"

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Hc1CoolingEnabled":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": live_val}}
                    )
                )

        coord.async_request_get = AsyncMock(side_effect=_fake_get)
        call = MagicMock()
        call.data = {"program": "CoolingTimer"}
        res1 = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)
        self.assertIs(res1["enabled"], True)

        # Stale cache 'on', live bus replies 'off'
        live_val = "off"
        res2 = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)
        self.assertIs(res2["enabled"], False)

        # Offline bus skips refresh and returns cached value
        coord.async_request_get.reset_mock()
        coord._async_on_mqtt_message(
            _make_mqtt_msg(f"ebusd/{CIRCUIT_GLOBAL}/signal", "false")
        )
        res3 = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](call)
        self.assertIs(res3["enabled"], False)
        coord.async_request_get.assert_not_called()

    async def test_read_and_write_cooling_enabled_multizone_z1_z2_z3(self) -> None:
        """CoolingTimer/Z2CoolingTimer/Z3CoolingTimer map to Hc1/Hc2/Hc3CoolingEnabled."""
        hass, coord, registered = _make_hass_and_coordinator()
        coord.entry.data["heating_circuits"] = 3
        coord.entry.data["mixer_module"] = "vr71"
        _async_register_services(hass)

        empty_slots = {
            "mon": {"value": 0},
            "tue": {"value": 0},
            "wed": {"value": 0},
            "thu": {"value": 0},
            "fri": {"value": 0},
            "sat": {"value": 0},
            "sun": {"value": 0},
        }
        for prefix in ("CoolingTimer", "Z2CoolingTimer", "Z3CoolingTimer"):
            coord._async_on_mqtt_message(
                _make_mqtt_msg(f"ebusd/bass3/{prefix}_Slots", empty_slots)
            )

        reg_states = {
            "Hc1CoolingEnabled": "on",
            "Hc2CoolingEnabled": "off",
            "Hc3CoolingEnabled": "off",
        }

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name in reg_states:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        f"ebusd/bass3/{msg_name}",
                        {"value": {"value": reg_states[msg_name]}},
                    )
                )

        coord.async_request_get = AsyncMock(side_effect=_fake_get)
        coord.async_write_parameter = AsyncMock(return_value=True)

        for program, expected_enabled in (
            ("CoolingTimer", True),
            ("Z2CoolingTimer", False),
            ("Z3CoolingTimer", False),
        ):
            r_call = MagicMock()
            r_call.data = {"program": program}
            res = await registered[SERVICE_READ_TIME_PROGRAM]["handler"](r_call)
            self.assertIs(res["enabled"], expected_enabled)

        # Writing Z2CoolingTimer and Z3CoolingTimer fails fast naming circuit & Hc{n}CoolingEnabled
        for program, circuit_num, reg in (
            ("Z2CoolingTimer", 2, "Hc2CoolingEnabled"),
            ("Z3CoolingTimer", 3, "Hc3CoolingEnabled"),
        ):
            w_call = MagicMock()
            w_call.data = {
                "program": program,
                "days": ["monday"],
                "slots": [{"start": "12:00", "end": "18:00", "temperature": 22.0}],
            }
            with self.assertRaises(HomeAssistantError) as ctx:
                await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](w_call)
            self.assertIn(f"circuit {circuit_num}", str(ctx.exception))
            self.assertIn(reg, str(ctx.exception))
            self.assertIn(program, str(ctx.exception))

        coord.async_write_parameter.assert_not_called()

    async def test_write_cooling_timer_guard_stale_cache_null_and_clear(self) -> None:
        """write_time_program forces live check, handles stale cache both ways, allows null & clear."""
        hass, coord, registered = _make_hass_and_coordinator()
        _async_register_services(hass)

        written: list[tuple[str, str, str]] = []
        live_enabled: dict[str, Any] | str | None = {"value": {"value": "off"}}
        bus_counts: dict[str, int] = {
            "mon": 0,
            "tue": 0,
            "wed": 0,
            "thu": 0,
            "fri": 0,
            "sat": 0,
            "sun": 0,
        }
        bus_slots: dict[str, dict[str, Any]] = {}

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> bool:
            written.append((circuit, msg_name, payload))
            parts = payload.split(";")
            total = int(parts[0])
            bus_counts["mon"] = total
            if total > 0:
                bus_slots[msg_name] = {
                    "from_hour": {"value": int(parts[1])},
                    "from_min": {"value": int(parts[2])},
                    "to_hour": {"value": int(parts[3])},
                    "to_min": {"value": int(parts[4])},
                    "cooling_temp": {"value": float(parts[5])},
                }
            return True

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Hc1CoolingEnabled":
                if live_enabled is not None:
                    coord._async_on_mqtt_message(
                        _make_mqtt_msg("ebusd/bass3/Hc1CoolingEnabled", live_enabled)
                    )
            elif msg_name == "CoolingTimer_Slots":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/bass3/CoolingTimer_Slots",
                        {k: {"value": v} for k, v in bus_counts.items()},
                    )
                )
            elif msg_name in bus_slots:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(f"ebusd/bass3/{msg_name}", bus_slots[msg_name])
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        slot_payload = {
            "program": "CoolingTimer",
            "days": ["monday"],
            "slots": [{"start": "12:00", "end": "18:00", "temperature": 23.0}],
        }

        # 1) Stale cache 'on', live bus 'off' -> blocked before any write
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "on"}})
        )
        live_enabled = {"value": {"value": "off"}}
        call = MagicMock()
        call.data = slot_payload
        with self.assertRaises(HomeAssistantError) as ctx:
            await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertIn("Hc1CoolingEnabled", str(ctx.exception))
        self.assertEqual(written, [])

        # 2) Clear (slots: []) while Hc1CoolingEnabled is 'off' -> ALWAYS allowed
        clear_call = MagicMock()
        clear_call.data = {
            "program": "CoolingTimer",
            "days": ["monday"],
            "slots": [],
        }
        clear_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](clear_call)
        self.assertEqual(clear_res["days"], {"monday": []})
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0][1], "CoolingTimer_Monday")

        # 3) Stale cache 'off', live bus 'on' -> allowed
        written.clear()
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}})
        )
        live_enabled = {"value": {"value": "on"}}
        ok_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertEqual(
            ok_res["days"]["monday"],
            [{"start": "12:00", "end": "18:00", "temperature": 23.0}],
        )
        self.assertEqual(len(written), 1)

        # 4) Unknown / ERR: element not found (null) -> allowed
        written.clear()
        live_enabled = "ERR: element not found"
        null_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertEqual(
            null_res["days"]["monday"],
            [{"start": "12:00", "end": "18:00", "temperature": 23.0}],
        )
        self.assertEqual(len(written), 1)

        # 5) Stale cache 'off' + live read timeout (unconfirmed) -> treated as null, allowed
        written.clear()
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}})
        )
        live_enabled = None
        timeout_res = await registered[SERVICE_WRITE_TIME_PROGRAM]["handler"](call)
        self.assertEqual(
            timeout_res["days"]["monday"],
            [{"start": "12:00", "end": "18:00", "temperature": 23.0}],
        )
        self.assertEqual(len(written), 1)


if __name__ == "__main__":
    unittest.main()
