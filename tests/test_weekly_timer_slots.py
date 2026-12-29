"""Unit tests for multi-slot weekly timer safety logic and CSV coverage."""

import asyncio
import json
import os
import re
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.exceptions import HomeAssistantError

from custom_components.arotherm_genia_ebusd import (
    _async_register_services,
    _collect_upper_slots,
    _get_active_slot_count,
    _parse_hhmm,
    _time_to_minutes,
    _validate_daily_schedule,
    upper_slots_to_writes,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BASS3,
    DOMAIN,
    MAX_SLOTS_BY_TIMER_PREFIX,
    SERVICE_SET_WEEKLY_TIMER,
    TIMER_CIRCUIT_PREFIXES,
    WEEKDAYS_LIST,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator

CSV_DIR = Path(__file__).parent.parent / "ebusd-configuration" / "vaillant"
CONTROLLER_CSVS = (
    "15.720.csv",
    "15.bass3.csv",
    "15.bass2.csv",
    "15.basv3.csv",
    "15.basv2.csv",
    "15.ctlv2.csv",
    "15.ctlv3.csv",
    "15.ctls2.csv",
    "15.ctls3.csv",
)


class FakeCoordinator:
    """Minimal coordinator exposing get_message."""

    def __init__(self, messages: dict[str, dict]) -> None:
        self._messages = messages

    def get_message(self, circuit: str, message: str):
        return self._messages.get(message)


def _slot(fh: int, fm: int, th: int, tm: int) -> dict:
    return {"from_hour": fh, "from_min": fm, "to_hour": th, "to_min": tm}


class TestWeeklyTimerSlots(unittest.TestCase):
    """Verify cascade rewrite helpers and CSV slot definitions."""

    def test_active_slot_count(self) -> None:
        coord = FakeCoordinator(
            {
                "Z1Timer_Slots": {"mon": 2, "tue": 12, "wed": 13},
                "HwcTimer_Slots": {"mon": 3, "tue": 4},
            }
        )
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Monday"), 2)
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Tuesday"), 12)
        self.assertIsNone(_get_active_slot_count(coord, "Z1Timer", "Wednesday"))
        self.assertIsNone(_get_active_slot_count(coord, "Z1Timer", "Sunday"))
        self.assertEqual(_get_active_slot_count(coord, "HwcTimer", "Monday"), 3)
        self.assertIsNone(_get_active_slot_count(coord, "HwcTimer", "Tuesday"))

    def test_collect_upper_slots_restores_in_ascending_order(self) -> None:
        coord = FakeCoordinator(
            {
                "Z1Timer_Monday_Slot2": _slot(10, 0, 12, 30),
                "Z1Timer_Monday_Slot3": _slot(18, 15, 22, 0),
            }
        )
        upper = _collect_upper_slots(coord, "Z1Timer", "Monday", 1, 3)
        self.assertEqual([n for n, _ in upper], [2, 3])
        writes = upper_slots_to_writes("Z1Timer", "Monday", upper)
        self.assertEqual(
            writes,
            [
                ("Z1Timer_Monday_Slot2", "10;0;12;30"),
                ("Z1Timer_Monday_Slot3", "18;15;22;0"),
            ],
        )

    def test_no_upper_slots_when_writing_highest(self) -> None:
        coord = FakeCoordinator({})
        self.assertEqual(_collect_upper_slots(coord, "Z1Timer", "Monday", 3, 3), [])
        self.assertEqual(_collect_upper_slots(coord, "Z1Timer", "Monday", 1, None), [])

    def test_unknown_upper_slot_data_aborts(self) -> None:
        coord = FakeCoordinator({})
        with self.assertRaises(HomeAssistantError):
            _collect_upper_slots(coord, "Z1Timer", "Monday", 1, 2)

    def test_time_parsing_and_minutes_conversion(self) -> None:
        """Verify time parsing, midnight rules, and minutes conversion."""
        # Normal times
        self.assertEqual(_parse_hhmm("08:30"), (8, 30))
        self.assertEqual(_time_to_minutes(8, 30), 510)

        # Start 00:00 -> 0 minutes
        self.assertEqual(_parse_hhmm("00:00", is_end=False), (0, 0))
        self.assertEqual(_time_to_minutes(0, 0, is_end=False), 0)

        # End 00:00 (with start > 0) -> 1440 minutes (24:00)
        self.assertEqual(_parse_hhmm("00:00", is_end=True), (0, 0))
        self.assertEqual(_time_to_minutes(0, 0, is_end=True, start_minutes=600), 1440)
        self.assertEqual(_time_to_minutes(0, 0, is_end=True, start_minutes=0), 0)

        # End 24:00 -> 1440 minutes
        self.assertEqual(_parse_hhmm("24:00", is_end=True), (24, 0))
        self.assertEqual(_time_to_minutes(24, 0, is_end=True), 1440)

        # Invalid start 24:00
        with self.assertRaises(HomeAssistantError):
            _parse_hhmm("24:00", is_end=False)

        # Invalid 24:01 or negative/unsupported
        with self.assertRaises(HomeAssistantError):
            _parse_hhmm("24:01", is_end=True)
        with self.assertRaises(HomeAssistantError):
            _parse_hhmm("abc", is_end=False)

    def test_validate_daily_schedule_overlaps_and_order(self) -> None:
        """Verify non-overlapping, chronological order, and contiguous slots."""
        # Case 1: Valid separate slots (8:00-14:30 and 16:00-17:15)
        coord = FakeCoordinator({"Z1Timer_Monday": _slot(8, 0, 14, 30)})
        _validate_daily_schedule(
            coordinator=coord,
            prefix="Z1Timer",
            day_name="Monday",
            slot=2,
            from_minutes=960,  # 16:00
            to_minutes=1035,  # 17:15
            start_time_str="16:00",
            end_time_str="17:15",
            active_count=1,
        )

        # Case 2: Valid contiguous slots (8:00-14:30 and 14:30-17:15)
        _validate_daily_schedule(
            coordinator=coord,
            prefix="Z1Timer",
            day_name="Monday",
            slot=2,
            from_minutes=870,  # 14:30
            to_minutes=1035,  # 17:15
            start_time_str="14:30",
            end_time_str="17:15",
            active_count=1,
        )

        # Case 3: Invalid overlap (Slot 2 starts at 13:30 while Slot 1 ends at 14:30)
        with self.assertRaises(HomeAssistantError) as ctx:
            _validate_daily_schedule(
                coordinator=coord,
                prefix="Z1Timer",
                day_name="Monday",
                slot=2,
                from_minutes=810,  # 13:30
                to_minutes=1035,  # 17:15
                start_time_str="13:30",
                end_time_str="17:15",
                active_count=1,
            )
        self.assertIn("overlaps with slot 1", str(ctx.exception))

        # Case 4: Reverse overlap (Editing Slot 1 to end at 16:30 when Slot 2 starts at 16:00)
        coord2 = FakeCoordinator({"Z1Timer_Monday_Slot2": _slot(16, 0, 17, 15)})
        with self.assertRaises(HomeAssistantError) as ctx:
            _validate_daily_schedule(
                coordinator=coord2,
                prefix="Z1Timer",
                day_name="Monday",
                slot=1,
                from_minutes=480,  # 08:00
                to_minutes=990,  # 16:30
                start_time_str="08:00",
                end_time_str="16:30",
                active_count=2,
            )
        self.assertIn("overlaps with slot 1", str(ctx.exception))

        # Case 5: Out of order slots (Writing Slot 2 earlier than Slot 1)
        coord3 = FakeCoordinator({"Z1Timer_Monday": _slot(16, 0, 18, 0)})
        with self.assertRaises(HomeAssistantError) as ctx:
            _validate_daily_schedule(
                coordinator=coord3,
                prefix="Z1Timer",
                day_name="Monday",
                slot=2,
                from_minutes=480,  # 08:00
                to_minutes=600,  # 10:00
                start_time_str="08:00",
                end_time_str="10:00",
                active_count=1,
            )
        self.assertIn("overlaps with slot 1", str(ctx.exception))

        # Case 6: Missing slot data in memory aborts safely
        coord_empty = FakeCoordinator({})
        with self.assertRaises(HomeAssistantError) as ctx:
            _validate_daily_schedule(
                coordinator=coord_empty,
                prefix="Z1Timer",
                day_name="Monday",
                slot=2,
                from_minutes=960,
                to_minutes=1035,
                start_time_str="16:00",
                end_time_str="17:15",
                active_count=1,
            )
        self.assertIn("data of slot 1 is unknown", str(ctx.exception))

    def test_service_rejects_unknown_counter_and_invalid_slot(self) -> None:
        """Verify service rejects execution when active_count is None or slot is disconnected."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}  # operational
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 1,
            "start_time": "08:00",
            "end_time": "14:30",
        }

        # 1. Unknown counter -> HomeAssistantError
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))
        self.assertIn(
            "active slot count (Z1Timer_Slots) is not known yet", str(ctx.exception)
        )

        # 2. Counter is 1, but user tries to write slot 3 directly
        coord.async_set_optimistic_active_slots("Z1Timer", "Monday", 1)
        call.data["slot"] = 3
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))
        self.assertIn(
            "only 1 slot(s) are currently active. Fill slot 2 first", str(ctx.exception)
        )

    def test_service_consecutive_writes_restores_slots_and_updates_optimistic_counter(
        self,
    ) -> None:
        """Verify that adding Slot 2 and then editing Slot 1 restores Slot 2 using optimistic counter."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        entry = MagicMock(data={"mqtt_prefix": "ebusd"})
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}  # operational

        # Seed initial state: Monday has 1 slot (08:00 to 14:30)
        coord.async_set_optimistic_active_slots("Z1Timer", "Monday", 1)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday")] = _slot(8, 0, 14, 30)

        written_params: list[tuple[str, str, str]] = []

        async def mock_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))
            # Simulate optimistic update
            coord._apply_optimistic_update(circuit, message, payload)

        coord.async_write_parameter = AsyncMock(side_effect=mock_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # Call 1: Write Monday Slot 2 (16:00 to 17:15)
        call1 = MagicMock()
        call1.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 2,
            "start_time": "16:00",
            "end_time": "17:15",
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call1))

        # Check writes for Call 1: Both Slot 1 and Slot 2 written with total_slots=2
        self.assertEqual(len(written_params), 2)
        self.assertEqual(
            written_params[0], (CIRCUIT_BASS3, "Z1Timer_Monday", "2;8;0;14;30;20.0")
        )
        self.assertEqual(
            written_params[1],
            (CIRCUIT_BASS3, "Z1Timer_Monday_Slot2", "2;16;0;17;15;20.0"),
        )
        # Check optimistic counter updated to 2
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Monday"), 2)

        # Call 2: Edit Monday Slot 1 (07:00 to 14:00)
        written_params.clear()
        call2 = MagicMock()
        call2.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 1,
            "start_time": "07:00",
            "end_time": "14:00",
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call2))

        # Check writes for Call 2: Slot 1 written AND Slot 2 retained with total_slots=2!
        self.assertEqual(len(written_params), 2)
        self.assertEqual(
            written_params[0], (CIRCUIT_BASS3, "Z1Timer_Monday", "2;7;0;14;0;20.0")
        )
        self.assertEqual(
            written_params[1],
            (CIRCUIT_BASS3, "Z1Timer_Monday_Slot2", "2;16;0;17;15;20.0"),
        )
        # Counter remains 2
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Monday"), 2)

    def test_service_multi_day_prevalidation_aborts_before_first_write(self) -> None:
        """Verify that in multi-day calls, an error on day 2 prevents writing day 1."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}  # operational
        # Monday is valid, but Tuesday has no slot count
        coord.async_set_optimistic_active_slots("Z1Timer", "Monday", 1)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday")] = _slot(8, 0, 14, 30)

        coord.async_write_parameter = AsyncMock()
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "heating",
            "day": "Weekdays",
            "slot": 1,
            "start_time": "08:00",
            "end_time": "14:00",
        }

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertIn("Tuesday", str(ctx.exception))
        # Ensure zero writes were made!
        coord.async_write_parameter.assert_not_called()

    def test_service_reset_remaining_slot_1_proceeds_without_cached_count(self) -> None:
        """Verify that setting slot 1 with reset_remaining=True succeeds even if active count is unknown."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}  # operational
        # Monday slot count is NOT set (None)

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "dhw",
            "day": "Monday",
            "slot": 1,
            "start_time": "13:10",
            "end_time": "14:50",
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertEqual(len(written_params), 1)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "HwcTimer_Monday", "1;13;10;14;50;50.0"),
        )
        self.assertEqual(_get_active_slot_count(coord, "HwcTimer", "Monday"), 1)

    def test_service_mid_cascade_failure_invalidates_cache(self) -> None:
        """Verify that failure during writing upper slots invalidates day's cached count."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}  # operational

        # Seed initial state: Monday has 2 slots
        coord.async_set_optimistic_active_slots("Z1Timer", "Monday", 2)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday")] = _slot(8, 0, 12, 0)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday_Slot2")] = _slot(14, 0, 18, 0)

        # First write succeeds, second write (restoration) fails
        write_count = 0

        async def fail_second_write(circuit: str, message: str, payload: str) -> None:
            nonlocal write_count
            write_count += 1
            if write_count == 2:
                raise ConnectionError("Bus collision on restoration")

        coord.async_write_parameter = AsyncMock(side_effect=fail_second_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 1,
            "start_time": "07:00",
            "end_time": "11:00",
        }

        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertIn(
            "Cached slot count has been invalidated for safety", str(ctx.exception)
        )
        # Verify that Monday's slot count was invalidated from coordinator state
        self.assertIsNone(_get_active_slot_count(coord, "Z1Timer", "Monday"))

    def test_service_tcp_exhausted_write_false_aborts_and_invalidates_cache(
        self,
    ) -> None:
        """When async_write_parameter returns False (TCP retries exhausted), cascade aborts without advancing count."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}
        coord.async_set_optimistic_active_slots("Z1Timer", "Monday", 1)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday")] = _slot(8, 0, 12, 0)

        coord.async_write_parameter = AsyncMock(return_value=False)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 2,
            "start_time": "14:00",
            "end_time": "18:00",
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertIn(
            "Cached slot count has been invalidated for safety", str(ctx.exception)
        )
        self.assertEqual(coord.async_write_parameter.await_count, 1)
        self.assertIsNone(_get_active_slot_count(coord, "Z1Timer", "Monday"))

    def test_service_ctlv2_rejects_non_ten_minute_slot(self) -> None:
        """set_weekly_timer rejects non-10-minute steps on ctlv2 before touching the bus."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}
        coord._active_controller_circuit = "ctlv2"
        coord.async_write_parameter = AsyncMock(return_value=True)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 1,
            "start_time": "07:05",
            "end_time": "11:00",
            "reset_remaining": True,
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertIn("10-minute", str(ctx.exception))
        self.assertIn("ctlv2", str(ctx.exception))
        coord.async_write_parameter.assert_not_called()

    def test_csv_defines_all_slots(self) -> None:
        """Every circuit/day/slot up to its hardware max must have read and write definitions."""
        for fname in CONTROLLER_CSVS:
            text = (CSV_DIR / fname).read_text(encoding="utf-8")
            for prefix in TIMER_CIRCUIT_PREFIXES.values():
                max_slots = MAX_SLOTS_BY_TIMER_PREFIX[prefix]
                slots_name = f"{prefix}_Slots"
                self.assertIsNotNone(
                    re.search(rf"^r;u,,,{slots_name},", text, re.MULTILINE),
                    f"{fname}: {slots_name} must be defined as r;u",
                )
                for day in WEEKDAYS_LIST:
                    for slot_num in range(1, max_slots + 1):
                        suffix = "" if slot_num == 1 else f"_Slot{slot_num}"
                        name = f"{prefix}_{day}{suffix}"
                        pattern = rf"^(r;u|u|w),,,{re.escape(name)},.*$"
                        rows = re.findall(pattern, text, flags=re.MULTILINE)
                        self.assertEqual(
                            sorted(rows), ["r;u", "w"], f"{fname}: {name} incomplete"
                        )
                        w_row = re.search(
                            rf"^w,,,{re.escape(name)},[^,]*,,,b555,(a60[0-2][0-9a-f]+),total_slots,,UCH,",
                            text,
                            flags=re.MULTILINE,
                        )
                        self.assertIsNotNone(
                            w_row, f"{fname}: {name} write pattern mismatch"
                        )
                    # Ensure out-of-range slot is not defined (e.g. Slot4 for DHW, Slot13 for Z1)
                    over_name = f"{prefix}_{day}_Slot{max_slots + 1}"
                    self.assertIsNone(
                        re.search(rf",,,{re.escape(over_name)},", text, re.MULTILINE),
                        f"{fname}: unexpected out-of-range {over_name}",
                    )

    def test_controller_csvs_stay_identical(self) -> None:
        """Verify that all 8 controller CSV variants stay byte-for-byte identical."""
        bass3_bytes = (CSV_DIR / "15.bass3.csv").read_bytes()
        for fname in CONTROLLER_CSVS[1:]:
            self.assertEqual(
                (CSV_DIR / fname).read_bytes(),
                bass3_bytes,
                f"{fname} must be byte-for-byte identical to 15.bass3.csv",
            )

    def test_csv_defines_all_passive_migo_slots(self) -> None:
        """Verify all 84 passive MiGo Link schedule write definitions exist in all controller CSVs."""
        for fname in CONTROLLER_CSVS:
            text = (CSV_DIR / fname).read_text(encoding="utf-8")
            for day_idx, day in enumerate(WEEKDAYS_LIST):
                for slot_num in range(1, MAX_SLOTS_BY_TIMER_PREFIX["Z1Timer"] + 1):
                    slot_idx = slot_num - 1
                    suffix = "" if slot_num == 1 else f"_Slot{slot_num}"
                    name = f"Z1Timer_{day}{suffix}_Passive"
                    expected_id = f"a60000{day_idx:02x}{slot_idx:02x}"
                    pattern = (
                        rf"^u,,,{re.escape(name)},[^,]*,,,b555,{expected_id},"
                        rf"total_slots,m,UCH,,,,from_hour,m,UCH,,,,from_min,m,UCH,,,,"
                        rf"to_hour,m,UCH,,,,to_min,m,UCH,,,,temp,m,UIN,10,°C,"
                    )
                    self.assertTrue(
                        bool(re.search(pattern, text, flags=re.MULTILINE)),
                        f"{fname}: missing or invalid definition for {name} with ID {expected_id}",
                    )

    def test_migolink_captured_schedule_telegrams(self) -> None:
        """Verify regression matching and coordinator handling for the 4 MiGo Link captured telegrams.

        Empirical hardware captures from live bus (MiGo Link f1 -> 15 controller):
        1. Thursday Slot 1: f115b5550ca60000 03 00 01 0000 1600 c800 / 0100 (00:00 - 22:00, Total 1, 20.0 °C)
        2. Friday Slot 1:   f115b5550ca60000 04 00 02 0600 1600 c800 / 0100 (06:00 - 22:00, Total 2, 20.0 °C)
        3. Friday Slot 2:   f115b5550ca60000 04 01 02 1700 1800 c800 / 0100 (23:00 - 24:00, Total 2, 20.0 °C)
        4. Saturday Slot 1: f115b5550ca60000 05 00 01 0000 1800 c800 / 0100 (00:00 - 24:00, Total 1, 20.0 °C)
        """
        captured_frames = [
            {
                "raw": "f115b5550ca6000003000100001600c800",
                "passive_msg": "Z1Timer_Thursday_Passive",
                "canonical_msg": "Z1Timer_Thursday",
                "day_name": "Thursday",
                "expected": {
                    "total_slots": 1,
                    "from_hour": 0,
                    "from_min": 0,
                    "to_hour": 22,
                    "to_min": 0,
                    "temp": 20.0,
                },
                "expected_active_slots": 1,
            },
            {
                "raw": "f115b5550ca6000004000206001600c800",
                "passive_msg": "Z1Timer_Friday_Passive",
                "canonical_msg": "Z1Timer_Friday",
                "day_name": "Friday",
                "expected": {
                    "total_slots": 2,
                    "from_hour": 6,
                    "from_min": 0,
                    "to_hour": 22,
                    "to_min": 0,
                    "temp": 20.0,
                },
                "expected_active_slots": 2,
            },
            {
                "raw": "f115b5550ca6000004010217001800c800",
                "passive_msg": "Z1Timer_Friday_Slot2_Passive",
                "canonical_msg": "Z1Timer_Friday_Slot2",
                "day_name": "Friday",
                "expected": {
                    "total_slots": 2,
                    "from_hour": 23,
                    "from_min": 0,
                    "to_hour": 24,
                    "to_min": 0,
                    "temp": 20.0,
                },
                "expected_active_slots": 2,
            },
            {
                "raw": "f115b5550ca6000005000100001800c800",
                "passive_msg": "Z1Timer_Saturday_Passive",
                "canonical_msg": "Z1Timer_Saturday",
                "day_name": "Saturday",
                "expected": {
                    "total_slots": 1,
                    "from_hour": 0,
                    "from_min": 0,
                    "to_hour": 24,
                    "to_min": 0,
                    "temp": 20.0,
                },
                "expected_active_slots": 1,
            },
        ]

        # 1. Verify byte extraction against the 4 captured frames
        for frame in captured_frames:
            raw_hex = frame["raw"]
            data_bytes = bytes.fromhex(raw_hex)
            # Prefix: QQ(f1), ZZ(15), PB(b5), SB(55), NN(0c)
            self.assertEqual(data_bytes[:5], bytes.fromhex("f115b5550c"))
            # Command ID: a6 00 00 [day] [slot]
            cmd_id = data_bytes[5:10].hex()
            self.assertTrue(cmd_id.startswith("a60000"))
            # Master data fields
            total_slots = data_bytes[10]
            from_hour = data_bytes[11]
            from_min = data_bytes[12]
            to_hour = data_bytes[13]
            to_min = data_bytes[14]
            temp_raw = int.from_bytes(data_bytes[15:17], "little")
            temp = temp_raw / 10.0

            exp = frame["expected"]
            self.assertEqual(total_slots, exp["total_slots"])
            self.assertEqual(from_hour, exp["from_hour"])
            self.assertEqual(from_min, exp["from_min"])
            self.assertEqual(to_hour, exp["to_hour"])
            self.assertEqual(to_min, exp["to_min"])
            self.assertEqual(temp, exp["temp"])

        # 2. Verify coordinator handling via _async_on_mqtt_message
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))

        # Deliver each frame via MQTT to coordinator as ebusd would publish it
        for frame in captured_frames:
            passive_msg = frame["passive_msg"]
            exp = frame["expected"]
            # ebusd publishes JSON payload when decoding the telegram
            mqtt_payload = json.dumps(
                {
                    "total_slots": {"value": exp["total_slots"]},
                    "from_hour": {"value": exp["from_hour"]},
                    "from_min": {"value": exp["from_min"]},
                    "to_hour": {"value": exp["to_hour"]},
                    "to_min": {"value": exp["to_min"]},
                    "temp": {"value": exp["temp"]},
                }
            )
            msg = MagicMock()
            msg.topic = f"ebusd/bass3/{passive_msg}"
            msg.payload = mqtt_payload
            coord._async_on_mqtt_message(msg)

            canonical_msg = frame["canonical_msg"]
            # State must be mapped to the canonical timer message
            state_val = coord.get_message(CIRCUIT_BASS3, canonical_msg)
            self.assertIsNotNone(state_val)
            self.assertEqual(state_val["from_hour"], exp["from_hour"])
            self.assertEqual(state_val["to_hour"], exp["to_hour"])

            # Active slots must be updated immediately in Z1Timer_Slots
            active_slots = _get_active_slot_count(coord, "Z1Timer", frame["day_name"])
            self.assertEqual(active_slots, frame["expected_active_slots"])

    def test_service_clear_day_action(self) -> None:
        """Verify action='clear' zeroes active slots and sets 00:00-00:00 payload."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "dhw",
            "day": "Monday",
            "action": "clear",
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertEqual(len(written_params), 1)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "HwcTimer_Monday", "0;0;0;0;0;50.0"),
        )
        self.assertEqual(_get_active_slot_count(coord, "HwcTimer", "Monday"), 0)

    def test_service_delete_slot_action(self) -> None:
        """Verify action='delete' shifts subsequent slots and decrements total_slots."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        # Seed initial state: Monday has 3 slots
        coord.async_set_optimistic_active_slots("HwcTimer", "Monday", 3)
        coord._state[(CIRCUIT_BASS3, "HwcTimer_Monday")] = _slot(8, 0, 10, 0)
        coord._state[(CIRCUIT_BASS3, "HwcTimer_Monday_Slot2")] = _slot(12, 0, 14, 0)
        coord._state[(CIRCUIT_BASS3, "HwcTimer_Monday_Slot3")] = _slot(17, 0, 20, 0)

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # Delete Slot 2: Slot 3 should become Slot 2, total_slots = 2
        call = MagicMock()
        call.data = {
            "circuit_type": "dhw",
            "day": "Monday",
            "action": "delete",
            "slot": 2,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertEqual(len(written_params), 2)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "HwcTimer_Monday", "2;8;0;10;0;50.0"),
        )
        self.assertEqual(
            written_params[1],
            (CIRCUIT_BASS3, "HwcTimer_Monday_Slot2", "2;17;0;20;0;50.0"),
        )
        self.assertEqual(_get_active_slot_count(coord, "HwcTimer", "Monday"), 2)

    def test_service_spanish_day_names_accepted(self) -> None:
        """Verify Spanish day names (Lunes, Fin de semana, Todos) are normalized and accepted."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # 1. "Lunes" with reset_remaining
        call1 = MagicMock()
        call1.data = {
            "circuit_type": "dhw",
            "day": "Lunes",
            "slot": 1,
            "start_time": "13:10",
            "end_time": "14:50",
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call1))
        self.assertEqual(len(written_params), 1)
        self.assertEqual(written_params[0][1], "HwcTimer_Monday")

        # 2. "Fin de semana"
        written_params.clear()
        coord.async_set_optimistic_active_slots("HwcTimer", "Saturday", 1)
        coord.async_set_optimistic_active_slots("HwcTimer", "Sunday", 1)
        call2 = MagicMock()
        call2.data = {
            "circuit_type": "dhw",
            "day": "Fin de semana",
            "slot": 1,
            "start_time": "10:00",
            "end_time": "12:00",
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call2))
        self.assertEqual(len(written_params), 2)
        self.assertEqual(written_params[0][1], "HwcTimer_Saturday")
        self.assertEqual(written_params[1][1], "HwcTimer_Sunday")

    def test_service_zero_zero_rejected_with_action_advice(self) -> None:
        """Verify start_time='00:00' and end_time='00:00' raises educational error advising '24:00' or 'delete'/'clear'."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "dhw",
            "day": "Monday",
            "action": "set",
            "slot": 1,
            "start_time": "00:00",
            "end_time": "00:00",
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))
        self.assertIn(
            "To program a full 24-hour day (all day), set end_time to '24:00'",
            str(ctx.exception),
        )
        self.assertIn("action to 'delete' or 'clear'", str(ctx.exception))

    def test_service_full_day_twenty_four_hours(self) -> None:
        """Verify start_time='00:00' and end_time='24:00' correctly encodes 24-hour full day."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "action": "set",
            "slot": 1,
            "start_time": "00:00",
            "end_time": "24:00",
            "temp": 20.5,
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertEqual(len(written_params), 1)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "Z1Timer_Monday", "1;0;0;24;0;20.5"),
        )
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Monday"), 1)

    def test_service_circulation_writes_payload_without_temp(self) -> None:
        """Verify circulation timer writes 5-field payload (total;fh;fm;th;tm) without temperature."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call = MagicMock()
        call.data = {
            "circuit_type": "circulation",
            "day": "Monday",
            "action": "set",
            "slot": 1,
            "start_time": "06:00",
            "end_time": "22:00",
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertEqual(len(written_params), 1)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "CirculationTimer_Monday", "1;6;0;22;0"),
        )
        self.assertEqual(_get_active_slot_count(coord, "CirculationTimer", "Monday"), 1)

        # Test clear action for circulation
        call_clear = MagicMock()
        call_clear.data = {
            "circuit_type": "circulation",
            "day": "Monday",
            "action": "clear",
        }
        written_params.clear()
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_clear))
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "CirculationTimer_Monday", "0;0;0;0;0"),
        )

    def test_service_silent_mode_writes_payload_without_temp(self) -> None:
        """Verify silent mode timer writes 5-field payload (total;fh;fm;th;tm) without temperature."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # 1. Set slot 1 with reset_remaining: true
        call = MagicMock()
        call.data = {
            "circuit_type": "silent",
            "day": "Monday",
            "action": "set",
            "slot": 1,
            "start_time": "22:00",
            "end_time": "24:00",
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call))

        self.assertEqual(len(written_params), 1)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "SilentTimer_Monday", "1;22;0;24;0"),
        )
        self.assertEqual(_get_active_slot_count(coord, "SilentTimer", "Monday"), 1)

        # 2. Set slot 1 with optional temp passed: temp is ignored for silent mode
        written_params.clear()
        call_with_temp = MagicMock()
        call_with_temp.data = {
            "circuit_type": "silent",
            "day": "Tuesday",
            "action": "set",
            "slot": 1,
            "start_time": "13:00",
            "end_time": "15:00",
            "temp": 22.5,
            "reset_remaining": True,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_with_temp))
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "SilentTimer_Tuesday", "1;13;0;15;0"),
        )

        # 3. Clear action for silent mode writes 0;0;0;0;0
        call_clear = MagicMock()
        call_clear.data = {
            "circuit_type": "silent",
            "day": "Monday",
            "action": "clear",
        }
        written_params.clear()
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_clear))
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "SilentTimer_Monday", "0;0;0;0;0"),
        )

        # 4. Delete slot 1 when 2 active slots exist: slot 2 shifts down with 5 fields
        coord._state[(CIRCUIT_BASS3, "SilentTimer_Slots")] = {"wed": 2}
        coord._state[(CIRCUIT_BASS3, "SilentTimer_Wednesday")] = _slot(8, 0, 12, 0)
        coord._state[(CIRCUIT_BASS3, "SilentTimer_Wednesday_Slot2")] = _slot(
            20, 0, 23, 0
        )
        call_del = MagicMock()
        call_del.data = {
            "circuit_type": "silent",
            "day": "Wednesday",
            "action": "delete",
            "slot": 1,
        }
        written_params.clear()
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_del))
        self.assertEqual(len(written_params), 1)
        self.assertEqual(
            written_params[0],
            (CIRCUIT_BASS3, "SilentTimer_Wednesday", "1;20;0;23;0"),
        )

    def test_silent_mode_weekly_schedule_sensor_formatting(self) -> None:
        """Verify silent mode schedule sensor formats windows cleanly without temperature."""
        from custom_components.arotherm_genia_ebusd.sensor import (
            SaunierGeniaWeeklyScheduleSensor,
        )

        coord = FakeCoordinator(
            {
                "SilentTimer_Slots": {"mon": 2, "tue": 0},
                "SilentTimer_Monday": {
                    "from_hour": 22,
                    "from_min": 0,
                    "to_hour": 24,
                    "to_min": 0,
                },
                "SilentTimer_Monday_Slot2": {
                    "from_hour": 13,
                    "from_min": 0,
                    "to_hour": 15,
                    "to_min": 0,
                },
            }
        )
        coord.entry = MagicMock(entry_id="mock_entry")
        coord.manufacturer = "Saunier Duval"
        coord.has_wireless_room_unit = False

        sensor = SaunierGeniaWeeklyScheduleSensor(
            coord, "silent_mode_weekly_schedule_summary", "SilentTimer"
        )
        self.assertEqual(sensor._format_slot("Monday", 1), "22:00 - 24:00")
        self.assertEqual(sensor._format_slot("Monday", 2), "13:00 - 15:00")
        self.assertIsNone(sensor._format_slot("Tuesday", 1))

        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["timer_prefix"], "SilentTimer")
        self.assertEqual(attrs["weekly_schedule"]["Monday"]["active_slots"], 2)
        self.assertEqual(attrs["weekly_schedule"]["Monday"]["Slot 1"], "22:00 - 24:00")
        self.assertEqual(attrs["weekly_schedule"]["Monday"]["Slot 2"], "13:00 - 15:00")
        self.assertIsNone(attrs["weekly_schedule"]["Monday"]["Slot 3"])

        # Bool / invalid / missing slot counts normalize cleanly with default=1
        coord_edge = FakeCoordinator(
            {
                "SilentTimer_Slots": {"mon": True, "tue": "2"},
                "SilentTimer_Monday": {
                    "from_hour": 6,
                    "from_min": 0,
                    "to_hour": 8,
                    "to_min": 0,
                },
                "SilentTimer_Monday_Slot2": {
                    "from_hour": 10,
                    "from_min": 0,
                    "to_hour": 12,
                    "to_min": 0,
                },
                "SilentTimer_Tuesday": {
                    "from_hour": 7,
                    "from_min": 0,
                    "to_hour": 9,
                    "to_min": 0,
                },
                "SilentTimer_Tuesday_Slot2": {
                    "from_hour": 14,
                    "from_min": 0,
                    "to_hour": 16,
                    "to_min": 0,
                },
            }
        )
        coord_edge.entry = MagicMock(entry_id="edge_entry")
        coord_edge.manufacturer = "Saunier Duval"
        coord_edge.has_wireless_room_unit = False
        edge_sensor = SaunierGeniaWeeklyScheduleSensor(
            coord_edge, "silent_mode_weekly_schedule_summary", "SilentTimer"
        )
        self.assertEqual(edge_sensor._get_day_slots("Monday"), ["06:00 - 08:00"])
        self.assertEqual(
            edge_sensor._get_day_slots("Tuesday"), ["07:00 - 09:00", "14:00 - 16:00"]
        )
        edge_attrs = edge_sensor.extra_state_attributes
        self.assertEqual(edge_attrs["weekly_schedule"]["Monday"]["active_slots"], 1)
        self.assertEqual(edge_attrs["weekly_schedule"]["Tuesday"]["active_slots"], 2)

        # Hydrated 0-slot day reports "Off" instead of unknown (None); unhydrated day stays None
        from datetime import datetime

        from homeassistant.util import dt as dt_util

        coord_zero = FakeCoordinator({"SilentTimer_Slots": {"mon": 0}})
        coord_zero.entry = MagicMock(entry_id="zero_entry")
        coord_zero.manufacturer = "Saunier Duval"
        coord_zero.has_wireless_room_unit = False
        zero_sensor = SaunierGeniaWeeklyScheduleSensor(
            coord_zero, "silent_mode_weekly_schedule_summary", "SilentTimer"
        )
        fixed_monday = datetime(
            2026, 11, 16, 10, 0, tzinfo=dt_util.get_default_time_zone()
        )
        fixed_tuesday = datetime(
            2026, 11, 17, 10, 0, tzinfo=dt_util.get_default_time_zone()
        )
        with patch.object(dt_util, "now", return_value=fixed_monday):
            self.assertEqual(zero_sensor.native_value, "Off")
        with patch.object(dt_util, "now", return_value=fixed_tuesday):
            self.assertIsNone(zero_sensor.native_value)

    def test_delete_slot_raises_when_remaining_slot_unhydrated(self) -> None:
        """Deleting slot 1 must raise HomeAssistantError instead of zeroing unhydrated slot 2."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}
        coord._state[("bass3", "HeatingTimer_Slots")] = {"mon": 2}
        coord._state[("bass3", "HeatingTimer_Monday")] = {
            "from_hour": 6,
            "from_min": 0,
            "to_hour": 9,
            "to_min": 0,
            "temp": 21.0,
        }
        coord.async_write_parameter = AsyncMock()
        coord.async_request_get = AsyncMock()
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        call_del = MagicMock()
        call_del.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "action": "delete",
            "slot": 1,
        }
        with (
            patch("asyncio.sleep", new_callable=AsyncMock),
            self.assertRaises(HomeAssistantError),
        ):
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_del))

        coord.async_write_parameter.assert_not_called()

    def test_delete_out_of_range_slot_does_not_wipe_existing_slots(self) -> None:
        """Deleting slot > active_count must be a safe no-op and never wipe existing slots."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}
        coord._state[("bass3", "Z1Timer_Slots")] = {"mon": 1, "tue": 2, "wed": 0}
        coord._state[("bass3", "Z1Timer_Monday")] = {
            "from_hour": 6,
            "from_min": 0,
            "to_hour": 22,
            "to_min": 0,
            "temp": 21.0,
        }
        coord._state[("bass3", "Z1Timer_Tuesday")] = {
            "from_hour": 6,
            "from_min": 0,
            "to_hour": 10,
            "to_min": 0,
            "temp": 20.5,
        }
        coord._state[("bass3", "Z1Timer_Tuesday_Slot2")] = {
            "from_hour": 18,
            "from_min": 0,
            "to_hour": 22,
            "to_min": 0,
            "temp": 21.5,
        }

        written_params: list[tuple[str, str, str]] = []

        async def record_write(circuit: str, message: str, payload: str) -> None:
            written_params.append((circuit, message, payload))

        coord.async_write_parameter = AsyncMock(side_effect=record_write)
        coord.async_request_get = AsyncMock()
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # 1. Single-day out-of-range delete (slot 2 when Monday has 1 slot) -> zero writes
        call_single = MagicMock()
        call_single.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "action": "delete",
            "slot": 2,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_single))
        self.assertEqual(written_params, [])
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Monday"), 1)

        # 2. Delete slot 2 across Mon-Wed: only Tuesday (2 slots) is rewritten; Monday (1) & Wednesday (0) untouched
        coord._state[("bass3", "Z1Timer_Slots")] = {
            "mon": 1,
            "tue": 2,
            "wed": 0,
            "thu": 0,
            "fri": 0,
            "sat": 0,
            "sun": 0,
        }
        call_all = MagicMock()
        call_all.data = {
            "circuit_type": "heating",
            "day": "All",
            "action": "delete",
            "slot": 2,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_all))
        self.assertEqual(
            written_params,
            [(CIRCUIT_BASS3, "Z1Timer_Tuesday", "1;6;0;10;0;20.5")],
        )
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Monday"), 1)
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Tuesday"), 1)
        self.assertEqual(_get_active_slot_count(coord, "Z1Timer", "Wednesday"), 0)

    def test_midnight_end_normalization_for_0015_and_delete_shift(self) -> None:
        """Normalize 00:00 hardware end sentinel to 24:00 for 00:15 start and delete slot shifting."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}

        written_params: list[tuple[str, str, Any]] = []

        async def mock_write(circuit: str, param: str, val: Any) -> bool:
            written_params.append((circuit, param, val))
            return True

        coord.async_write_parameter = mock_write
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # Case A: Slot 1 is 00:15 - 24:00 (hardware stores to_hour=0, to_min=0),
        # and user sets Slot 1 leaving another 00:15-24:00 slot untouched via Slot 2 add -> Slot 1 rewrite.
        # Setup: Slot 1 = 00:15-24:00 (0,15,0,0), Slot 2 = 23:00-24:00? Test directly via Slot 1 = 00:15-24:00
        # being preserved when modifying Slot 1/2 -> put Slot 1 = 00:15-24:00 (raw 0;15;0;0) and delete Slot 2!
        coord._state[("bass3", "Z1Timer_Slots")] = {
            "mon": 2,
            "tue": 0,
            "wed": 0,
            "thu": 0,
            "fri": 0,
            "sat": 0,
            "sun": 0,
        }
        coord._state[("bass3", "Z1Timer_Monday")] = {
            "total_slots": 2,
            "from_hour": 0,
            "from_min": 15,
            "to_hour": 0,
            "to_min": 0,
            "temp": 20.5,
        }
        coord._state[("bass3", "Z1Timer_Monday_Slot2")] = {
            "total_slots": 2,
            "from_hour": 20,
            "from_min": 0,
            "to_hour": 0,
            "to_min": 0,
            "temp": 21.0,
        }

        # Delete Slot 1 -> Slot 2 (20:00 - 24:00 stored as 0;0) shifts to Slot 1 with 24;0!
        call_del = MagicMock()
        call_del.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "action": "delete",
            "slot": 1,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_del))
        self.assertEqual(
            written_params,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "1;20;0;24;0;21.0")],
        )

        # Case B: Setting Slot 2 after Slot 1 = 00:15-12:00 and wait: test _async_collect_day_writes directly
        # when Slot 1 = 00:15-24:00 (raw 0,15,0,0) and user edits Slot 2 -> must write Slot 1 with 24;0!
        written_params.clear()
        coord._state[("bass3", "Z1Timer_Slots")]["mon"] = 2
        coord._state[("bass3", "Z1Timer_Monday")] = {
            "total_slots": 2,
            "from_hour": 0,
            "from_min": 15,
            "to_hour": 0,
            "to_min": 0,
            "temp": 20.5,
        }
        # Give Slot 1 00:15-10:00 when validating non-overlap, wait: Slot 1 = 00:15-24:00 overlaps Slot 2,
        # OR Slot 2 = 00:15-24:00? Actually Slot 1 = 00:15-24:00 when deleting Slot 2!
        call_del2 = MagicMock()
        call_del2.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "action": "delete",
            "slot": 2,
        }
        asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](call_del2))
        self.assertEqual(
            written_params,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "1;0;15;24;0;20.5")],
        )

        # Also test _async_collect_day_writes directly with raw 00:15 - 00:00 stored on slot 1
        from custom_components.arotherm_genia_ebusd import _async_collect_day_writes

        writes = asyncio.run(
            _async_collect_day_writes(
                coord,
                "Z1Timer",
                "Monday",
                2,
                2,
                21,
                0,
                22,
                0,
                19.5,
                20.0,
            )
        )
        self.assertEqual(
            writes,
            [
                ("Z1Timer_Monday", "2;0;15;24;0;20.5"),
                ("Z1Timer_Monday_Slot2", "2;21;0;22;0;19.5"),
            ],
        )

    def test_german_weekday_names_supported(self) -> None:
        """normalize_day_name accepts German weekdays and range aliases."""
        from custom_components.arotherm_genia_ebusd import normalize_day_name

        self.assertEqual(normalize_day_name("Montag"), "Monday")
        self.assertEqual(normalize_day_name("Dienstag"), "Tuesday")
        self.assertEqual(normalize_day_name("Mittwoch"), "Wednesday")
        self.assertEqual(normalize_day_name("Donnerstag"), "Thursday")
        self.assertEqual(normalize_day_name("Freitag"), "Friday")
        self.assertEqual(normalize_day_name("Samstag"), "Saturday")
        self.assertEqual(normalize_day_name("Sonntag"), "Sunday")
        self.assertEqual(normalize_day_name("Werktags"), "Weekdays")
        self.assertEqual(normalize_day_name("Wochenende"), "Weekend")
        self.assertEqual(normalize_day_name("Alle"), "All")

    def test_set_weekly_timer_enforces_per_program_max_slots(self) -> None:
        """set_weekly_timer rejects slot > 3 on DHW/Circulation and allows up to 12 on Heating."""
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.return_value = False
        hass.services.async_register.side_effect = (
            lambda d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )

        coord = SaunierGeniaCoordinator(hass, MagicMock(data={"mqtt_prefix": "ebusd"}))
        coord._state[("hmux0", "status01")] = {"temp1": 35.0}
        coord.async_write_parameter = AsyncMock(return_value=True)
        hass.data = {DOMAIN: {"entry_id": coord}}
        _async_register_services(hass)

        # DHW rejects slot 4 immediately
        dhw_call = MagicMock()
        dhw_call.data = {
            "circuit_type": "dhw",
            "day": "Monday",
            "slot": 4,
            "start_time": "18:00",
            "end_time": "19:00",
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](dhw_call))
        self.assertIn("at most 3 slots", str(ctx.exception))
        coord.async_write_parameter.assert_not_called()

        # Heating allows writing slot 4 when 3 slots exist
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Slots")] = {"mon": 3}
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday")] = _slot(6, 0, 8, 0)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday_Slot2")] = _slot(10, 0, 12, 0)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Monday_Slot3")] = _slot(14, 0, 16, 0)
        heat_call = MagicMock()
        heat_call.data = {
            "circuit_type": "heating",
            "day": "Monday",
            "slot": 4,
            "start_time": "18:00",
            "end_time": "20:00",
            "temp": 21.0,
        }
        with patch("asyncio.sleep", new=AsyncMock()):
            asyncio.run(services[SERVICE_SET_WEEKLY_TIMER](heat_call))
        written_msgs = [c.args[1] for c in coord.async_write_parameter.call_args_list]
        self.assertEqual(
            written_msgs,
            [
                "Z1Timer_Monday",
                "Z1Timer_Monday_Slot2",
                "Z1Timer_Monday_Slot3",
                "Z1Timer_Monday_Slot4",
            ],
        )

    def test_schedule_summary_sensor_exposes_slots_above_three(self) -> None:
        """Schedule summary sensor exposes Slot 4..N attributes when active_slots > 3."""
        from custom_components.arotherm_genia_ebusd.sensor import (
            SaunierGeniaWeeklyScheduleSensor,
        )

        hass = MagicMock()
        entry = MagicMock(entry_id="e1", data={"mqtt_prefix": "ebusd"}, options={})
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._state[(CIRCUIT_BASS3, "Z1Timer_Slots")] = {"mon": 5}
        for idx, (fh, th) in enumerate(
            ((6, 8), (9, 11), (12, 14), (15, 17), (18, 22)), start=1
        ):
            suffix = "" if idx == 1 else f"_Slot{idx}"
            coord._state[(CIRCUIT_BASS3, f"Z1Timer_Monday{suffix}")] = {
                "from_hour": fh,
                "from_min": 0,
                "to_hour": th,
                "to_min": 0,
                "temp": 21.0,
            }

        sensor = SaunierGeniaWeeklyScheduleSensor(
            coord, "z1_weekly_schedule", "Z1Timer"
        )
        attrs = sensor.extra_state_attributes
        mon = attrs["weekly_schedule"]["Monday"]
        self.assertEqual(mon["active_slots"], 5)
        self.assertEqual(mon["Slot 4"], "15:00 - 17:00 (21.0 °C)")
        self.assertEqual(mon["Slot 5"], "18:00 - 22:00 (21.0 °C)")
        # Coordinator hydration helper also collects Slot4 & Slot5 when missing
        coord._state.pop((CIRCUIT_BASS3, "Z1Timer_Monday_Slot4"))
        coord._state.pop((CIRCUIT_BASS3, "Z1Timer_Monday_Slot5"))
        missing = coord._collect_active_timer_slot_messages(only_if_missing=True)
        self.assertIn((CIRCUIT_BASS3, "Z1Timer_Monday_Slot4"), missing)
        self.assertIn((CIRCUIT_BASS3, "Z1Timer_Monday_Slot5"), missing)


class TestSetWeeklyTimerCoolingGuard(unittest.IsolatedAsyncioTestCase):
    """Tests for cooling enabled guard and multi-instance preflight in set_weekly_timer."""

    def setUp(self) -> None:
        from custom_components.arotherm_genia_ebusd import time_programs

        self._patches = [
            patch.object(time_programs, "BUS_READ_TIMEOUT_SECONDS", 0.15),
            patch("asyncio.sleep", new=AsyncMock()),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()

    @staticmethod
    def _make_mqtt_msg(topic: str, payload: dict[str, Any] | str) -> MagicMock:
        msg = MagicMock()
        msg.topic = topic
        msg.payload = json.dumps(payload) if isinstance(payload, dict) else payload
        msg.retain = False
        msg.qos = 0
        return msg

    def _make_coord(
        self,
        hass: MagicMock,
        *,
        entry_id: str = "entry_1",
        prefix: str = "ebusd",
        zones: int = 1,
    ) -> SaunierGeniaCoordinator:
        entry = MagicMock()
        entry.entry_id = entry_id
        entry.domain = DOMAIN
        entry.data = {
            "mqtt_prefix": prefix,
            "manufacturer": "Saunier Duval",
            "heating_circuits": zones,
        }
        if zones > 1:
            entry.data["mixer_module"] = "vr71"
        entry.options = {}
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._active_controller_circuit = "bass3"
        coord._async_on_mqtt_message(
            self._make_mqtt_msg(
                f"{prefix}/bass3/Z1OpMode", {"value": {"value": "auto"}}
            )
        )
        coord.async_write_parameter = AsyncMock(return_value=True)
        return coord

    def _make_hass_with_services(
        self,
    ) -> tuple[MagicMock, dict[str, Any]]:
        hass = MagicMock()
        services: dict[str, Any] = {}
        hass.services.has_service.side_effect = lambda _d, s: s in services
        hass.services.async_register.side_effect = (
            lambda _d, s, h, schema=None, *args, **kwargs: services.update({s: h})
        )
        hass.data = {DOMAIN: {}}
        return hass, services

    async def test_set_weekly_timer_cooling_set_guard_z1_z2_z3_and_stale_cache(
        self,
    ) -> None:
        """action=set blocks confirmed off (Z1/Z2/Z3), refreshes stale cache both ways, allows on/null."""
        hass, services = self._make_hass_with_services()
        coord = self._make_coord(hass, zones=3)
        hass.data[DOMAIN]["entry_1"] = coord
        _async_register_services(hass)

        for prefix in ("CoolingTimer", "Z2CoolingTimer", "Z3CoolingTimer"):
            coord._state[(CIRCUIT_BASS3, f"{prefix}_Slots")] = {"mon": 0}

        live_regs: dict[str, dict[str, Any] | str | None] = {
            "Hc1CoolingEnabled": {"value": {"value": "off"}},
            "Hc2CoolingEnabled": {"value": {"value": "off"}},
            "Hc3CoolingEnabled": {"value": {"value": "off"}},
        }

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            payload = live_regs.get(msg_name)
            if payload is not None:
                coord._async_on_mqtt_message(
                    self._make_mqtt_msg(f"ebusd/bass3/{msg_name}", payload)
                )

        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        # 1) Stale cache 'on', live 'off' on Z1/Z2/Z3 -> all blocked with zero writes
        for circuit_type, zone, reg in (
            ("cooling", 1, "Hc1CoolingEnabled"),
            ("cooling_z2", 2, "Hc2CoolingEnabled"),
            ("cooling_z3", 3, "Hc3CoolingEnabled"),
        ):
            coord._async_on_mqtt_message(
                self._make_mqtt_msg(f"ebusd/bass3/{reg}", {"value": {"value": "on"}})
            )
            call = MagicMock()
            call.data = {
                "circuit_type": circuit_type,
                "day": "Monday",
                "action": "set",
                "slot": 1,
                "start_time": "12:00",
                "end_time": "18:00",
                "temp": 23.0,
            }
            with self.assertRaises(HomeAssistantError) as ctx:
                await services[SERVICE_SET_WEEKLY_TIMER](call)
            self.assertIn(f"circuit {zone}", str(ctx.exception))
            self.assertIn(reg, str(ctx.exception))
        coord.async_write_parameter.assert_not_called()

        # 2) Stale cache 'off', live 'on' -> write succeeds
        coord._async_on_mqtt_message(
            self._make_mqtt_msg(
                "ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}}
            )
        )
        live_regs["Hc1CoolingEnabled"] = {"value": {"value": "on"}}
        set_call = MagicMock()
        set_call.data = {
            "circuit_type": "cooling",
            "day": "Monday",
            "action": "set",
            "slot": 1,
            "start_time": "12:00",
            "end_time": "18:00",
            "temp": 23.0,
        }
        await services[SERVICE_SET_WEEKLY_TIMER](set_call)
        coord.async_write_parameter.assert_awaited_once_with(
            CIRCUIT_BASS3, "CoolingTimer_Monday", "1;12;0;18;0;23.0"
        )

        # 3) Unknown / ERR: element not found (null) -> write allowed
        coord.async_write_parameter.reset_mock()
        live_regs["Hc1CoolingEnabled"] = "ERR: element not found"
        await services[SERVICE_SET_WEEKLY_TIMER](set_call)
        coord.async_write_parameter.assert_awaited_once_with(
            CIRCUIT_BASS3, "CoolingTimer_Monday", "1;12;0;18;0;23.0"
        )

        # 4) Stale cache 'off' + live read timeout (unconfirmed) -> treated as null, write allowed
        coord.async_write_parameter.reset_mock()
        coord._async_on_mqtt_message(
            self._make_mqtt_msg(
                "ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}}
            )
        )
        live_regs["Hc1CoolingEnabled"] = None
        await services[SERVICE_SET_WEEKLY_TIMER](set_call)
        coord.async_write_parameter.assert_awaited_once_with(
            CIRCUIT_BASS3, "CoolingTimer_Monday", "1;12;0;18;0;23.0"
        )

    async def test_set_weekly_timer_cooling_delete_and_clear_allowed_when_off(
        self,
    ) -> None:
        """action=delete and action=clear on cooling are allowed even when cooling is off."""
        hass, services = self._make_hass_with_services()
        coord = self._make_coord(hass)
        hass.data[DOMAIN]["entry_1"] = coord
        _async_register_services(hass)

        coord._async_on_mqtt_message(
            self._make_mqtt_msg(
                "ebusd/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}}
            )
        )
        coord._state[(CIRCUIT_BASS3, "CoolingTimer_Slots")] = {"mon": 1}
        coord._state[(CIRCUIT_BASS3, "CoolingTimer_Monday")] = _slot(12, 0, 18, 0)
        coord.async_request_get = AsyncMock()

        delete_call = MagicMock()
        delete_call.data = {
            "circuit_type": "cooling",
            "day": "Monday",
            "action": "delete",
            "slot": 1,
        }
        await services[SERVICE_SET_WEEKLY_TIMER](delete_call)
        coord.async_write_parameter.assert_awaited_once()
        self.assertEqual(
            coord.async_write_parameter.call_args.args[1], "CoolingTimer_Monday"
        )

        coord.async_write_parameter.reset_mock()
        clear_call = MagicMock()
        clear_call.data = {
            "circuit_type": "cooling",
            "day": "Monday",
            "action": "clear",
        }
        await services[SERVICE_SET_WEEKLY_TIMER](clear_call)
        coord.async_write_parameter.assert_awaited_once()
        self.assertEqual(
            coord.async_write_parameter.call_args.args[1], "CoolingTimer_Monday"
        )
        # Neither delete nor clear needed to query Hc1CoolingEnabled
        coord.async_request_get.assert_not_called()

    async def test_set_weekly_timer_cooling_multi_instance_preflight_no_partial_write(
        self,
    ) -> None:
        """Multi-instance set_weekly_timer preflights all instances before any write occurs."""
        hass, services = self._make_hass_with_services()
        coord1 = self._make_coord(hass, entry_id="entry_1", prefix="ebusd1")
        coord2 = self._make_coord(hass, entry_id="entry_2", prefix="ebusd2")
        hass.data[DOMAIN]["entry_1"] = coord1
        hass.data[DOMAIN]["entry_2"] = coord2
        _async_register_services(hass)

        coord1._state[(CIRCUIT_BASS3, "CoolingTimer_Slots")] = {"mon": 0}
        coord2._state[(CIRCUIT_BASS3, "CoolingTimer_Slots")] = {"mon": 0}

        async def _get_1(_circuit: str, msg_name: str) -> None:
            if msg_name == "Hc1CoolingEnabled":
                coord1._async_on_mqtt_message(
                    self._make_mqtt_msg(
                        "ebusd1/bass3/Hc1CoolingEnabled", {"value": {"value": "on"}}
                    )
                )

        async def _get_2(_circuit: str, msg_name: str) -> None:
            if msg_name == "Hc1CoolingEnabled":
                coord2._async_on_mqtt_message(
                    self._make_mqtt_msg(
                        "ebusd2/bass3/Hc1CoolingEnabled", {"value": {"value": "off"}}
                    )
                )

        coord1.async_request_get = AsyncMock(side_effect=_get_1)
        coord2.async_request_get = AsyncMock(side_effect=_get_2)

        call = MagicMock()
        call.data = {
            "circuit_type": "cooling",
            "day": "Monday",
            "action": "set",
            "slot": 1,
            "start_time": "12:00",
            "end_time": "18:00",
            "temp": 23.0,
        }
        with self.assertRaises(HomeAssistantError) as ctx:
            await services[SERVICE_SET_WEEKLY_TIMER](call)
        self.assertIn("Hc1CoolingEnabled", str(ctx.exception))

        # Preflight failed on coord2 before writing to coord1 -> zero writes on both
        coord1.async_write_parameter.assert_not_called()
        coord2.async_write_parameter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
