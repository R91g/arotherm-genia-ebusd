"""Unit tests for Phase 3 VRC 700 b5 24 weekly schedules (read/write services, calendars, sensors, registry sync)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er_mod
from homeassistant.util import dt as dt_util

from custom_components.arotherm_genia_ebusd import (
    _async_register_services,
    _async_sync_profile_entities,
    _async_sync_schedule_calendar_entities,
    calendar,
    sensor,
    time_programs,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_700,
    CIRCUIT_BASS3,
    CIRCUIT_GLOBAL,
    CONF_CONTROLLER_FAMILY,
    CONF_ENABLE_SCHEDULE_CALENDARS,
    CONF_HAS_MIGO_LINK,
    CONF_HEATING_CIRCUITS,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MIXER_MODULE,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONTROLLER_FAMILY_VRC700,
    CONTROLLER_FAMILY_VRC720,
    DOMAIN,
    MANUFACTURER_VAILLANT,
    MIXER_MODULE_NONE,
    MIXER_MODULE_VR70,
    MIXER_MODULE_VR71,
    SERVICE_READ_TIME_PROGRAM,
    SERVICE_SET_WEEKLY_TIMER,
    SERVICE_WRITE_TIME_PROGRAM,
    WEEKDAYS_LIST,
)
from custom_components.arotherm_genia_ebusd.controller_profiles import (
    VRC700_PROFILE,
    VRC720_PROFILE,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.time_programs import (
    B524_SCHEDULE_BACKEND,
    B555_SCHEDULE_BACKEND,
    ParsedTimeSlot,
    decode_b524_day_message,
    encode_b524_day_payload,
    get_schedule_backend,
)

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "community")
FIXTURE_10_PATH = os.path.join(
    FIXTURES_DIR, "vaillant_vrc700_sw0615_hmu00_1zone_upstream_csv.json"
)
FIXTURE_29_BETA1_PATH = os.path.join(
    FIXTURES_DIR, "vaillant_vrc700_sw0110_vr70_2zone_rama1981_beta1.json"
)
FIXTURE_XUNIVERSE_PATH = os.path.join(
    FIXTURES_DIR, "vaillant_vrc700_sw0614_hmu00_sw0904_xuniverse.json"
)


def _make_mqtt_msg(
    topic: str, payload: dict[str, Any] | str, *, retain: bool = False
) -> MagicMock:
    msg = MagicMock()
    msg.topic = topic
    msg.payload = json.dumps(payload) if isinstance(payload, dict) else payload
    msg.retain = retain
    msg.qos = 0
    return msg


def _make_vrc700_hass_and_coord(
    *,
    entry_id: str = "entry_vrc700",
    zones: int = 2,
    mixer: str = MIXER_MODULE_VR70,
    calendars_enabled: bool = True,
) -> tuple[MagicMock, MagicMock, SaunierGeniaCoordinator, dict[str, Any]]:
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    hass.async_create_task = MagicMock(
        side_effect=lambda coro: asyncio.create_task(coro)
    )
    hass.async_create_background_task = MagicMock(
        side_effect=lambda coro, name="": asyncio.create_task(coro)
    )

    registered: dict[str, Any] = {}

    def _register(
        _domain: str,
        service: str,
        handler: Any,
        schema: Any = None,
        supports_response: Any = None,
    ) -> None:
        registered[service] = handler

    hass.services = MagicMock()
    hass.services.has_service = MagicMock(side_effect=lambda _d, s: s in registered)
    hass.services.async_register = MagicMock(side_effect=_register)

    entry = MagicMock()
    entry.entry_id = entry_id
    entry.domain = DOMAIN
    entry.data = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
        CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
        CONF_HAS_MIGO_LINK: True,
        CONF_HEATING_CIRCUITS: zones,
        CONF_MIXER_MODULE: mixer,
    }
    entry.options = {CONF_ENABLE_SCHEDULE_CALENDARS: calendars_enabled}

    coord = SaunierGeniaCoordinator(hass, entry)
    coord._async_on_mqtt_message(
        _make_mqtt_msg("ebusd/700/Z1OpMode", {"value": {"value": "auto"}})
    )
    hass.data[DOMAIN][entry_id] = coord
    _async_register_services(hass)
    return hass, entry, coord, registered


def _hydrate_fixture(coord: SaunierGeniaCoordinator, path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fp:
        data = json.load(fp)
    for msg_name, payload in data["values"].get("700", {}).items():
        coord._async_on_mqtt_message(_make_mqtt_msg(f"ebusd/700/{msg_name}", payload))
    return data


def _b524_dict(*tokens: str) -> dict[str, dict[str, str]]:
    padded = list(tokens) + ["-:-"] * (6 - len(tokens))
    return {str(i): {"value": padded[i]} for i in range(6)}


class TestVrc700Phase3B524Schedules(unittest.IsolatedAsyncioTestCase):
    """Comprehensive Phase 3 tests for VRC 700 b5 24 weekly schedules."""

    def setUp(self) -> None:
        self._patches = [
            patch.object(time_programs, "WRITE_PACING_SECONDS", 0.0),
            patch.object(time_programs, "READBACK_SETTLE_SECONDS", 0.0),
            patch.object(time_programs, "READBACK_STEP_DELAY_SECONDS", 0.0),
            patch.object(time_programs, "BUS_READ_TIMEOUT_SECONDS", 0.15),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()

    def test_backend_dispatch_by_profile(self) -> None:
        """get_schedule_backend resolves B555 for VRC 720 and B524 for VRC 700."""
        self.assertIs(get_schedule_backend(VRC720_PROFILE), B555_SCHEDULE_BACKEND)
        self.assertIs(get_schedule_backend(VRC700_PROFILE), B524_SCHEDULE_BACKEND)
        self.assertEqual(
            B524_SCHEDULE_BACKEND.wire_prefix("CoolingTimer"), "Z1CoolingTimer"
        )
        self.assertEqual(
            B524_SCHEDULE_BACKEND.wire_prefix("CirculationTimer"), "CcTimer"
        )
        self.assertEqual(
            B524_SCHEDULE_BACKEND.wire_prefix("SilentTimer"), "NoiseReductionTimer"
        )
        self.assertEqual(B524_SCHEDULE_BACKEND.wire_prefix("Z1Timer"), "Z1Timer")
        self.assertEqual(B524_SCHEDULE_BACKEND.wire_prefix("HwcTimer"), "HwcTimer")

    def test_b524_decoder_and_encoder_formats_and_0x90_midnight_rule(self) -> None:
        """Verify all b5 24 payload formats and exact 0x90 ('-:-') <-> '24:00' round-trip."""
        # 1. Standard ebusd --mqttjson {"0".."5"} including 0x90 = 24:00 (#10 Z1CoolingTimer_Monday)
        slots_10 = decode_b524_day_message(
            {
                "0": "00:00",
                "1": "07:00",
                "2": "21:00",
                "3": "-:-",
                "4": "-:-",
                "5": "-:-",
            }
        )
        self.assertEqual(
            slots_10,
            [
                ParsedTimeSlot(from_hour=0, from_min=0, to_hour=7, to_min=0),
                ParsedTimeSlot(from_hour=21, from_min=0, to_hour=24, to_min=0),
            ],
        )
        assert slots_10 is not None
        self.assertEqual(
            encode_b524_day_payload(slots_10),
            "00:00;07:00;21:00;-:-;-:-;-:-",
        )

        # 2. Single window ending at 24:00 (xuniverse Z1Timer_Monday: 08:00 -> -:-)
        slots_x = decode_b524_day_message(
            {
                "0": "08:00",
                "1": "-:-",
                "2": "-:-",
                "3": "-:-",
                "4": "-:-",
                "5": "-:-",
            }
        )
        self.assertEqual(
            slots_x,
            [ParsedTimeSlot(from_hour=8, from_min=0, to_hour=24, to_min=0)],
        )
        assert slots_x is not None
        self.assertEqual(
            encode_b524_day_payload(slots_x),
            "08:00;-:-;-:-;-:-;-:-;-:-",
        )

        # 3. Full-day 00:00-24:00 round-trip
        full_day = [ParsedTimeSlot(from_hour=0, from_min=0, to_hour=24, to_min=0)]
        encoded_full = encode_b524_day_payload(full_day)
        self.assertEqual(encoded_full, "00:00;-:-;-:-;-:-;-:-;-:-")
        self.assertEqual(decode_b524_day_message({"value": encoded_full}), full_day)

        # 4. Empty day (all -:-) -> [] (distinct from None!)
        self.assertEqual(
            decode_b524_day_message(
                {
                    "0": "-:-",
                    "1": "-:-",
                    "2": "-:-",
                    "3": "-:-",
                    "4": "-:-",
                    "5": "-:-",
                }
            ),
            [],
        )
        self.assertEqual(encode_b524_day_payload([]), "-:-;-:-;-:-;-:-;-:-;-:-")

        # 5. Named fields (from_1..to_3 and from/to/from_1/to_1/from_2/to_2) & semicolon string
        self.assertEqual(
            decode_b524_day_message(
                {
                    "from_1": "06:00",
                    "to_1": "08:30",
                    "from_2": "12:10",
                    "to_2": "14:50",
                    "from_3": "18:00",
                    "to_3": "23:40",
                }
            ),
            [
                ParsedTimeSlot(from_hour=6, from_min=0, to_hour=8, to_min=30),
                ParsedTimeSlot(from_hour=12, from_min=10, to_hour=14, to_min=50),
                ParsedTimeSlot(from_hour=18, from_min=0, to_hour=23, to_min=40),
            ],
        )
        self.assertEqual(
            decode_b524_day_message(
                {
                    "from": "07:00",
                    "to": "21:00",
                    "from_1": "-:-",
                    "to_1": "-:-",
                    "from_2": "-:-",
                    "to_2": "-:-",
                }
            ),
            [ParsedTimeSlot(from_hour=7, from_min=0, to_hour=21, to_min=0)],
        )
        self.assertEqual(
            decode_b524_day_message({"value": "07:00;21:00;-:-;-:-;-:-;-:-"}),
            [ParsedTimeSlot(from_hour=7, from_min=0, to_hour=21, to_min=0)],
        )

        # 6. Missing / malformed payloads -> None
        self.assertIsNone(decode_b524_day_message(None))
        self.assertIsNone(decode_b524_day_message({}))
        self.assertIsNone(decode_b524_day_message({"value": "ERR: read timeout"}))
        self.assertIsNone(
            decode_b524_day_message(
                {
                    "0": "-:-",
                    "1": "12:00",
                    "2": "-:-",
                    "3": "-:-",
                    "4": "-:-",
                    "5": "-:-",
                }
            )
        )

    async def test_read_time_program_real_community_fixtures_10_29_xuniverse(
        self,
    ) -> None:
        """Verify read_time_program across real VRC 700 fixtures (#10, #29 beta.1, xuniverse)."""
        # A. Fixture #10 (TobiaszJ, SW=0615, 1 zone, upstream CSV without Hc1CoolingEnabled)
        _hass10, _e10, coord10, reg10 = _make_vrc700_hass_and_coord(
            entry_id="fix10", zones=1, mixer=MIXER_MODULE_NONE
        )
        _hydrate_fixture(coord10, FIXTURE_10_PATH)
        coord10.async_request_get = AsyncMock()

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        cool10 = await reg10[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "CoolingTimer", "entry_id": "fix10"})
        )
        self.assertEqual(cool10["program"], "CoolingTimer")
        self.assertEqual(cool10["circuit"], CIRCUIT_700)
        self.assertIs(cool10["temperature"], False)
        self.assertEqual(cool10["max_slots"], 3)
        # Upstream CSV has no Hc1CoolingEnabled -> enabled is None (fail-open)
        self.assertIn("enabled", cool10)
        self.assertIsNone(cool10["enabled"])
        # Real 0x90 -> 24:00 decoding on #10 Z1CoolingTimer_Monday
        self.assertEqual(
            cool10["days"]["monday"],
            [
                {"start": "00:00", "end": "07:00"},
                {"start": "21:00", "end": "24:00"},
            ],
        )
        # Alias Z1CoolingTimer resolves identically
        cool10_alias = await reg10[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "Z1CoolingTimer", "entry_id": "fix10"})
        )
        self.assertEqual(cool10_alias["days"]["monday"], cool10["days"]["monday"])

        # Empty CcTimer is valid empty (not incomplete)
        cc10 = await reg10[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "CcTimer", "entry_id": "fix10"})
        )
        self.assertEqual(cc10["program"], "CirculationTimer")
        self.assertNotIn("incomplete", cc10)
        self.assertEqual(cc10["days"]["monday"], [])

        # Z2Timer rejected on 1-zone VRC 700
        with self.assertRaises(HomeAssistantError) as ctx_z2:
            await reg10[SERVICE_READ_TIME_PROGRAM](
                _call({"program": "Z2Timer", "entry_id": "fix10"})
            )
        self.assertIn("not available on this controller", str(ctx_z2.exception))

        # B. Fixture #29 beta.1 (rama1981, SW=0110, 2 zones + VR70)
        _h29, _e29, coord29, reg29 = _make_vrc700_hass_and_coord(
            entry_id="fix29", zones=2, mixer=MIXER_MODULE_VR70
        )
        _hydrate_fixture(coord29, FIXTURE_29_BETA1_PATH)
        coord29.async_request_get = AsyncMock()

        z2_29 = await reg29[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "Z2Timer", "entry_id": "fix29"})
        )
        self.assertEqual(z2_29["days"]["monday"], [{"start": "08:00", "end": "21:00"}])
        self.assertNotIn("temperature", z2_29["days"]["monday"][0])
        self.assertNotIn("incomplete", z2_29)

        # NoiseReductionTimer_Wednesday is absent in beta.1 dump -> reported in incomplete
        silent29 = await reg29[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "NoiseReductionTimer", "entry_id": "fix29"})
        )
        self.assertEqual(silent29["program"], "SilentTimer")
        self.assertEqual(silent29["incomplete"], ["wednesday"])
        self.assertEqual(
            silent29["days"]["saturday"], [{"start": "07:30", "end": "23:30"}]
        )

        # C. Fixture xuniverse (SW=0614, 1 zone, Z1Timer 08:00 -> -:- = 24:00)
        _hx, _ex, coordx, regx = _make_vrc700_hass_and_coord(
            entry_id="fixx", zones=1, mixer=MIXER_MODULE_NONE
        )
        _hydrate_fixture(coordx, FIXTURE_XUNIVERSE_PATH)
        coordx.async_request_get = AsyncMock()

        z1_x = await regx[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "Z1Timer", "entry_id": "fixx"})
        )
        self.assertEqual(z1_x["days"]["monday"], [{"start": "08:00", "end": "24:00"}])

    async def test_calendars_and_weekly_sensors_on_vrc700_7_subs_and_rollover(
        self,
    ) -> None:
        """VRC 700 calendars & weekly sensors subscribe to exactly 7 b5 24 messages and render 0x90=24:00."""
        hass, entry, coord, _reg = _make_vrc700_hass_and_coord(
            entry_id="cal700", zones=2, mixer=MIXER_MODULE_VR70
        )
        _hydrate_fixture(coord, FIXTURE_10_PATH)

        # 1. Setup calendars on 2-zone VRC 700 -> 7 calendars (5 base + Z2 heating + Z2 cooling)
        cals: list[calendar.SaunierGeniaScheduleCalendar] = []
        await calendar.async_setup_entry(hass, entry, cals.extend)
        self.assertEqual(len(cals), 7)

        cal_by_prefix = {c._spec.timer_prefix: c for c in cals}
        # Cooling calendar subscribes to Z1CoolingTimer_<Day> (7 subs, zero *_Slots!)
        cool_cal = cal_by_prefix["CoolingTimer"]
        self.assertEqual(len(cool_cal._subscriptions), 7)
        self.assertEqual(
            cool_cal._subscriptions,
            [(CIRCUIT_BASS3, f"Z1CoolingTimer_{d}") for d in WEEKDAYS_LIST],
        )
        self.assertFalse(
            any("_Slots" in m or "_Slot" in m for _c, m in cool_cal._subscriptions)
        )

        # Project Monday (2026-11-16) from #10 Z1CoolingTimer_Monday (00:00-07:00 & 21:00-24:00)
        tz = dt_util.get_default_time_zone()
        events = await cool_cal.async_get_events(
            hass,
            datetime(2026, 11, 16, 0, 0, tzinfo=tz),
            datetime(2026, 11, 17, 0, 0, tzinfo=tz),
        )
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].start, datetime(2026, 11, 16, 0, 0, tzinfo=tz))
        self.assertEqual(events[0].end, datetime(2026, 11, 16, 7, 0, tzinfo=tz))
        self.assertEqual(events[0].summary, "Zone 1 Cooling")  # no temp suffix
        self.assertEqual(events[1].start, datetime(2026, 11, 16, 21, 0, tzinfo=tz))
        self.assertEqual(events[1].end, datetime(2026, 11, 17, 0, 0, tzinfo=tz))

        # 2. Weekly schedule sensors on VRC 700 -> 7 subscriptions, no *_Slots
        all_sensors: list[Any] = []
        await sensor.async_setup_entry(hass, entry, all_sensors.extend)
        weekly_sensors = {
            s._timer_prefix: s
            for s in all_sensors
            if isinstance(s, sensor.SaunierGeniaWeeklyScheduleSensor)
        }
        self.assertEqual(
            set(weekly_sensors.keys()),
            {
                "Z1Timer",
                "HwcTimer",
                "CoolingTimer",
                "CirculationTimer",
                "SilentTimer",
                "Z2Timer",
                "Z2CoolingTimer",
            },
        )

        cool_sensor = weekly_sensors["CoolingTimer"]
        self.assertEqual(len(cool_sensor._subscriptions), 7)
        self.assertEqual(
            cool_sensor._subscriptions,
            [(CIRCUIT_BASS3, f"Z1CoolingTimer_{d}") for d in WEEKDAYS_LIST],
        )
        # Circulation sensor subscribes to CcTimer_<Day>; Silent to NoiseReductionTimer_<Day>
        self.assertEqual(
            weekly_sensors["CirculationTimer"]._subscriptions,
            [(CIRCUIT_BASS3, f"CcTimer_{d}") for d in WEEKDAYS_LIST],
        )
        self.assertEqual(
            weekly_sensors["SilentTimer"]._subscriptions,
            [(CIRCUIT_BASS3, f"NoiseReductionTimer_{d}") for d in WEEKDAYS_LIST],
        )

        fixed_monday = datetime(2026, 11, 16, 10, 0, tzinfo=tz)
        with patch.object(dt_util, "now", return_value=fixed_monday):
            self.assertEqual(cool_sensor.native_value, "00:00 - 07:00 / 21:00 - 24:00")
            self.assertEqual(weekly_sensors["Z1Timer"].native_value, "07:00 - 21:00")
            self.assertEqual(weekly_sensors["CirculationTimer"].native_value, "Off")

        attrs = cool_sensor.extra_state_attributes
        self.assertEqual(attrs["timer_prefix"], "CoolingTimer")
        self.assertEqual(attrs["weekly_schedule"]["Monday"]["active_slots"], 2)
        self.assertEqual(attrs["weekly_schedule"]["Monday"]["Slot 1"], "00:00 - 07:00")
        self.assertEqual(attrs["weekly_schedule"]["Monday"]["Slot 2"], "21:00 - 24:00")
        self.assertIsNone(attrs["weekly_schedule"]["Monday"]["Slot 3"])

        # 3. Midnight rollover notifies b5 24 timer listeners (not *_Slots)
        rollover_msgs = VRC700_PROFILE.timer_midnight_rollover_messages(2)
        self.assertIn((CIRCUIT_BASS3, "Z1CoolingTimer_Monday"), rollover_msgs)
        self.assertIn((CIRCUIT_BASS3, "CcTimer_Monday"), rollover_msgs)
        self.assertIn((CIRCUIT_BASS3, "NoiseReductionTimer_Monday"), rollover_msgs)
        self.assertFalse(any("_Slots" in m for _c, m in rollover_msgs))

    async def test_write_time_program_b524_z1_z2_z3_hwc_cooling_clear_and_optimistic(
        self,
    ) -> None:
        """write_time_program writes atomic 6xTTM frames, verifies read-back, and updates optimistic state as '0'..'5'."""
        _hass, _entry, coord, reg = _make_vrc700_hass_and_coord(
            entry_id="w700", zones=3, mixer=MIXER_MODULE_VR71
        )
        # Seed cooling enabled on all 3 circuits while ManualCooling=0 and OpModeCooling=off
        for z in (1, 2, 3):
            coord._async_on_mqtt_message(
                _make_mqtt_msg(
                    f"ebusd/700/Hc{z}CoolingEnabled", {"value": {"value": "on"}}
                )
            )
            coord._async_on_mqtt_message(
                _make_mqtt_msg(
                    f"ebusd/700/Z{z}OpModeCooling", {"value": {"value": "off"}}
                )
            )
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/ManualCooling", {"value": {"value": 0}})
        )

        written: list[tuple[str, str, str]] = []
        bus_mem: dict[str, dict[str, dict[str, str]]] = {}

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> bool:
            written.append((circuit, msg_name, payload))
            # Exercise real optimistic update on coordinator!
            coord._apply_optimistic_update(CIRCUIT_700, msg_name, payload)
            coord._apply_optimistic_update(CIRCUIT_BASS3, msg_name, payload)
            tokens = payload.split(";")
            bus_mem[msg_name] = _b524_dict(*tokens)
            return True

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name in bus_mem:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(f"ebusd/700/{msg_name}", bus_mem[msg_name])
                )
            elif msg_name in (
                "Hc1CoolingEnabled",
                "Hc2CoolingEnabled",
                "Hc3CoolingEnabled",
            ):
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(f"ebusd/700/{msg_name}", {"value": {"value": "on"}})
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        # 1. Z1Timer with 2 unsorted slots including 24:00 (serialized as -:-)
        res_z1 = await reg[SERVICE_WRITE_TIME_PROGRAM](
            _call(
                {
                    "program": "Z1Timer",
                    "days": ["monday", "tuesday"],
                    "slots": [
                        {"start": "18:00", "end": "24:00"},
                        {"start": "06:30", "end": "09:10"},
                    ],
                }
            )
        )
        self.assertEqual(
            written,
            [
                (CIRCUIT_BASS3, "Z1Timer_Monday", "06:30;09:10;18:00;-:-;-:-;-:-"),
                (CIRCUIT_BASS3, "Z1Timer_Tuesday", "06:30;09:10;18:00;-:-;-:-;-:-"),
            ],
        )
        self.assertEqual(res_z1["program"], "Z1Timer")
        self.assertEqual(res_z1["circuit"], CIRCUIT_700)
        self.assertEqual(
            res_z1["days"]["monday"],
            [
                {"start": "06:30", "end": "09:10"},
                {"start": "18:00", "end": "24:00"},
            ],
        )
        # Optimistic state stored under '0'..'5' (NOT b5 55 total_slots/from_hour!)
        cached_mon = coord.get_message(CIRCUIT_BASS3, "Z1Timer_Monday")
        assert cached_mon is not None
        self.assertEqual(cached_mon["0"], "06:30")
        self.assertEqual(cached_mon["3"], "-:-")
        self.assertNotIn("total_slots", cached_mon)

        # 2. HwcTimer, Z2Timer, Z3Timer, CoolingTimer (maps to Z1CoolingTimer), Z2CoolingTimer, Z3CoolingTimer, CirculationTimer (CcTimer), SilentTimer (NoiseReductionTimer)
        for prog, expected_wire in (
            ("HwcTimer", "HwcTimer_Wednesday"),
            ("Z2Timer", "Z2Timer_Wednesday"),
            ("Z3Timer", "Z3Timer_Wednesday"),
            ("CoolingTimer", "Z1CoolingTimer_Wednesday"),
            ("Z2CoolingTimer", "Z2CoolingTimer_Wednesday"),
            ("Z3CoolingTimer", "Z3CoolingTimer_Wednesday"),
            ("CirculationTimer", "CcTimer_Wednesday"),
            ("SilentTimer", "NoiseReductionTimer_Wednesday"),
        ):
            written.clear()
            res = await reg[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": prog,
                        "days": ["wednesday"],
                        "slots": [{"start": "12:00", "end": "16:30"}],
                    }
                )
            )
            self.assertEqual(
                written,
                [(CIRCUIT_BASS3, expected_wire, "12:00;16:30;-:-;-:-;-:-;-:-")],
            )
            self.assertEqual(
                res["days"]["wednesday"], [{"start": "12:00", "end": "16:30"}]
            )

        # 3. Clear day with empty slots=[] -> six '-:-' tokens
        written.clear()
        res_clear = await reg[SERVICE_WRITE_TIME_PROGRAM](
            _call({"program": "HwcTimer", "days": ["friday"], "slots": []})
        )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "HwcTimer_Friday", "-:-;-:-;-:-;-:-;-:-;-:-")],
        )
        self.assertEqual(res_clear["days"], {"friday": []})

    async def test_vrc700_rejects_temperature_clearly_in_both_write_services(
        self,
    ) -> None:
        """Passing temp/temperature on VRC 700 raises a clear HomeAssistantError (never a silent warning)."""
        _hass, _entry, coord, reg = _make_vrc700_hass_and_coord(
            entry_id="notemp700", zones=1, mixer=MIXER_MODULE_NONE
        )
        coord.async_write_parameter = AsyncMock(return_value=True)

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        # 1. write_time_program with temperature
        for prog in ("Z1Timer", "HwcTimer", "CoolingTimer"):
            with self.assertRaises(HomeAssistantError) as ctx:
                await reg[SERVICE_WRITE_TIME_PROGRAM](
                    _call(
                        {
                            "program": prog,
                            "days": ["monday"],
                            "slots": [
                                {"start": "08:00", "end": "20:00", "temperature": 21.5}
                            ],
                        }
                    )
                )
            self.assertIn("b5 24", str(ctx.exception))
            self.assertIn("temperature", str(ctx.exception).lower())

        # 2. set_weekly_timer with temp
        for ctype in ("heating", "dhw", "cooling"):
            with self.assertRaises(HomeAssistantError) as ctx:
                await reg[SERVICE_SET_WEEKLY_TIMER](
                    _call(
                        {
                            "circuit_type": ctype,
                            "day": "Monday",
                            "action": "set",
                            "slot": 1,
                            "start_time": "08:00",
                            "end_time": "20:00",
                            "temp": 21.5,
                            "reset_remaining": True,
                        }
                    )
                )
            self.assertIn("b5 24", str(ctx.exception))
            self.assertIn("temp", str(ctx.exception).lower())

        coord.async_write_parameter.assert_not_awaited()

    async def test_write_time_program_b524_validation_and_readback_mismatch(
        self,
    ) -> None:
        """Verify max 3 slots, 10-min step, overlap rejection, Z3 gating, and readback mismatch."""
        _hass, _entry, coord, reg = _make_vrc700_hass_and_coord(
            entry_id="val700", zones=2, mixer=MIXER_MODULE_VR70
        )
        coord.async_write_parameter = AsyncMock(return_value=True)

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        # > 3 slots rejected
        with self.assertRaises(HomeAssistantError) as ctx_max:
            await reg[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": "Z1Timer",
                        "days": ["monday"],
                        "slots": [
                            {"start": "01:00", "end": "02:00"},
                            {"start": "03:00", "end": "04:00"},
                            {"start": "05:00", "end": "06:00"},
                            {"start": "07:00", "end": "08:00"},
                        ],
                    }
                )
            )
        self.assertIn("at most 3", str(ctx_max.exception))

        # Non-10-minute step rejected
        for bad in (
            [{"start": "06:05", "end": "09:00"}],
            [{"start": "06:00", "end": "09:15"}],
        ):
            with self.assertRaises(HomeAssistantError) as ctx_step:
                await reg[SERVICE_WRITE_TIME_PROGRAM](
                    _call({"program": "Z1Timer", "days": ["monday"], "slots": bad})
                )
            self.assertIn("10-minute", str(ctx_step.exception))

        # Overlap rejected
        with self.assertRaises(HomeAssistantError) as ctx_ov:
            await reg[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": "Z1Timer",
                        "days": ["monday"],
                        "slots": [
                            {"start": "06:00", "end": "10:00"},
                            {"start": "09:50", "end": "12:00"},
                        ],
                    }
                )
            )
        self.assertIn("overlap", str(ctx_ov.exception).lower())

        # Z3Timer rejected on 2-zone setup (Z3 is opt-in with heating_circuits=3 / VR71)
        with self.assertRaises(HomeAssistantError) as ctx_z3:
            await reg[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": "Z3Timer",
                        "days": ["monday"],
                        "slots": [{"start": "06:00", "end": "10:00"}],
                    }
                )
            )
        self.assertIn("not available on this controller", str(ctx_z3.exception))

        coord.async_write_parameter.assert_not_awaited()

        # Read-back mismatch raises HomeAssistantError
        async def _stale_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Z1Timer_Monday":
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(
                        "ebusd/700/Z1Timer_Monday", _b524_dict("07:00", "19:00")
                    )
                )

        coord.async_request_get = AsyncMock(side_effect=_stale_get)
        with self.assertRaises(HomeAssistantError) as ctx_mm:
            await reg[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": "Z1Timer",
                        "days": ["monday"],
                        "slots": [{"start": "08:00", "end": "21:00"}],
                    }
                )
            )
        self.assertIn("mismatch", str(ctx_mm.exception).lower())

    async def test_set_weekly_timer_b524_set_edit_delete_clear_and_validations(
        self,
    ) -> None:
        """set_weekly_timer supports set/delete/clear, multi-day, slot preservation, 3-slot max, and 10-min step."""
        _hass, _entry, coord, reg = _make_vrc700_hass_and_coord(
            entry_id="swt700", zones=2, mixer=MIXER_MODULE_VR70
        )
        # Seed Monday with 1 slot: 08:00 - 12:00
        bus_state: dict[str, dict[str, Any]] = {
            "Z1Timer_Monday": _b524_dict("08:00", "12:00"),
        }
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/Z1Timer_Monday", bus_state["Z1Timer_Monday"])
        )

        written: list[tuple[str, str, str]] = []

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> bool:
            written.append((circuit, msg_name, payload))
            tokens = payload.split(";")
            bus_state[msg_name] = {
                str(idx): {"value": tok} for idx, tok in enumerate(tokens)
            }
            coord._apply_optimistic_update(CIRCUIT_700, msg_name, payload)
            coord._apply_optimistic_update(CIRCUIT_BASS3, msg_name, payload)
            return True

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name in bus_state:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(f"ebusd/700/{msg_name}", bus_state[msg_name])
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        # 1. Add Slot 2 (14:00 - 18:00) -> atomic frame preserves Slot 1
        await reg[SERVICE_SET_WEEKLY_TIMER](
            _call(
                {
                    "circuit_type": "heating",
                    "day": "Lunes",
                    "action": "set",
                    "slot": 2,
                    "start_time": "14:00",
                    "end_time": "18:00",
                }
            )
        )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "08:00;12:00;14:00;18:00;-:-;-:-")],
        )

        # 2. Add Slot 3 ending at 24:00 (serialized as -:-)
        written.clear()
        await reg[SERVICE_SET_WEEKLY_TIMER](
            _call(
                {
                    "circuit_type": "heating",
                    "day": "Monday",
                    "action": "set",
                    "slot": 3,
                    "start_time": "20:00",
                    "end_time": "24:00",
                }
            )
        )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "08:00;12:00;14:00;18:00;20:00;-:-")],
        )

        # 3. Delete Slot 2 -> shifts Slot 3 (20:00-24:00) down to Slot 2
        written.clear()
        await reg[SERVICE_SET_WEEKLY_TIMER](
            _call(
                {
                    "circuit_type": "heating",
                    "day": "Monday",
                    "action": "delete",
                    "slot": 2,
                }
            )
        )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "08:00;12:00;20:00;-:-;-:-;-:-")],
        )

        # 4. Deleting out-of-range slot 3 is a safe no-op
        written.clear()
        await reg[SERVICE_SET_WEEKLY_TIMER](
            _call(
                {
                    "circuit_type": "heating",
                    "day": "Monday",
                    "action": "delete",
                    "slot": 3,
                }
            )
        )
        self.assertEqual(written, [])

        # 5. Clear day -> six '-:-'
        await reg[SERVICE_SET_WEEKLY_TIMER](
            _call({"circuit_type": "heating", "day": "Monday", "action": "clear"})
        )
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1Timer_Monday", "-:-;-:-;-:-;-:-;-:-;-:-")],
        )

        # 6. Slot 4 rejected on VRC 700
        written.clear()
        with self.assertRaises(HomeAssistantError) as ctx_s4:
            await reg[SERVICE_SET_WEEKLY_TIMER](
                _call(
                    {
                        "circuit_type": "heating",
                        "day": "Monday",
                        "action": "set",
                        "slot": 4,
                        "start_time": "08:00",
                        "end_time": "10:00",
                    }
                )
            )
        self.assertIn("at most 3", str(ctx_s4.exception))

        # 7. Non-10-min step rejected on VRC 700
        with self.assertRaises(HomeAssistantError) as ctx_10m:
            await reg[SERVICE_SET_WEEKLY_TIMER](
                _call(
                    {
                        "circuit_type": "dhw",
                        "day": "Monday",
                        "action": "set",
                        "slot": 1,
                        "start_time": "12:05",
                        "end_time": "14:00",
                        "reset_remaining": True,
                    }
                )
            )
        self.assertIn("10-minute", str(ctx_10m.exception))

        # 8. Gap rejection (slot 2 when 0 active slots)
        with self.assertRaises(HomeAssistantError) as ctx_gap:
            await reg[SERVICE_SET_WEEKLY_TIMER](
                _call(
                    {
                        "circuit_type": "heating",
                        "day": "Monday",
                        "action": "set",
                        "slot": 2,
                        "start_time": "14:00",
                        "end_time": "18:00",
                    }
                )
            )
        self.assertIn("Fill slot 1 first", str(ctx_gap.exception))

        # 9. Weekend reset_remaining=True works without prior cache for Saturday/Sunday
        written.clear()
        await reg[SERVICE_SET_WEEKLY_TIMER](
            _call(
                {
                    "circuit_type": "dhw",
                    "day": "Weekend",
                    "action": "set",
                    "slot": 1,
                    "start_time": "13:00",
                    "end_time": "15:00",
                    "reset_remaining": True,
                }
            )
        )
        self.assertEqual(
            written,
            [
                (CIRCUIT_BASS3, "HwcTimer_Saturday", "13:00;15:00;-:-;-:-;-:-;-:-"),
                (CIRCUIT_BASS3, "HwcTimer_Sunday", "13:00;15:00;-:-;-:-;-:-;-:-"),
            ],
        )

    async def test_vrc700_cooling_guard_issue35_hc_cooling_enabled_vs_manual_cooling(
        self,
    ) -> None:
        """VRC 700 cooling guard uses Hc{n}CoolingEnabled (not ManualCooling/OpModeCooling), fail-open on null."""
        _hass, _entry, coord, reg = _make_vrc700_hass_and_coord(
            entry_id="cool700", zones=2, mixer=MIXER_MODULE_VR70
        )
        # Seed Z1CoolingTimer_Monday
        for d in WEEKDAYS_LIST:
            coord._async_on_mqtt_message(
                _make_mqtt_msg(
                    f"ebusd/700/Z1CoolingTimer_{d}", _b524_dict("08:30", "19:00")
                )
            )

        live_hc1: dict[str, Any] | str | None = {"value": {"value": "on"}}
        written: list[tuple[str, str, str]] = []
        bus_mem: dict[str, dict[str, dict[str, str]]] = {}

        async def _fake_write(circuit: str, msg_name: str, payload: str) -> bool:
            written.append((circuit, msg_name, payload))
            bus_mem[msg_name] = _b524_dict(*payload.split(";"))
            return True

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            if msg_name == "Hc1CoolingEnabled" and live_hc1 is not None:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg("ebusd/700/Hc1CoolingEnabled", live_hc1)
                )
            elif msg_name in bus_mem:
                coord._async_on_mqtt_message(
                    _make_mqtt_msg(f"ebusd/700/{msg_name}", bus_mem[msg_name])
                )

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        # 1. Winter state: ManualCooling=0, Z1OpModeCooling='off', Hc1CoolingEnabled='on' -> enabled=True, write ALLOWED!
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/ManualCooling", {"value": {"value": 0}})
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/Z1OpModeCooling", {"value": {"value": "off"}})
        )
        live_hc1 = {"value": {"value": "on"}}

        r_on = await reg[SERVICE_READ_TIME_PROGRAM](_call({"program": "CoolingTimer"}))
        self.assertIs(r_on["enabled"], True)

        w_on = await reg[SERVICE_WRITE_TIME_PROGRAM](
            _call(
                {
                    "program": "CoolingTimer",
                    "days": ["monday"],
                    "slots": [{"start": "09:00", "end": "18:00"}],
                }
            )
        )
        self.assertEqual(w_on["days"]["monday"], [{"start": "09:00", "end": "18:00"}])
        self.assertEqual(
            written,
            [(CIRCUIT_BASS3, "Z1CoolingTimer_Monday", "09:00;18:00;-:-;-:-;-:-;-:-")],
        )

        # 2. Hc1CoolingEnabled='off' even with ManualCooling=5 & Z1OpModeCooling='auto' -> enabled=False, non-empty write BLOCKED!
        written.clear()
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/ManualCooling", {"value": {"value": 5}})
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/Z1OpModeCooling", {"value": {"value": "auto"}})
        )
        live_hc1 = {"value": {"value": "off"}}

        r_off = await reg[SERVICE_READ_TIME_PROGRAM](_call({"program": "CoolingTimer"}))
        self.assertIs(r_off["enabled"], False)

        with self.assertRaises(HomeAssistantError) as ctx_w:
            await reg[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": "CoolingTimer",
                        "days": ["monday"],
                        "slots": [{"start": "09:00", "end": "18:00"}],
                    }
                )
            )
        self.assertIn("Hc1CoolingEnabled", str(ctx_w.exception))

        with self.assertRaises(HomeAssistantError) as ctx_swt:
            await reg[SERVICE_SET_WEEKLY_TIMER](
                _call(
                    {
                        "circuit_type": "cooling",
                        "day": "Monday",
                        "action": "set",
                        "slot": 1,
                        "start_time": "09:00",
                        "end_time": "18:00",
                        "reset_remaining": True,
                    }
                )
            )
        self.assertIn("Hc1CoolingEnabled", str(ctx_swt.exception))
        self.assertEqual(written, [])

        # Clearing cooling day while Hc1CoolingEnabled='off' is STILL allowed
        w_clr = await reg[SERVICE_WRITE_TIME_PROGRAM](
            _call({"program": "CoolingTimer", "days": ["monday"], "slots": []})
        )
        self.assertEqual(w_clr["days"], {"monday": []})

        # 3. Upstream CSV / missing Hc1CoolingEnabled -> enabled=None, write ALLOWED (fail-open)
        written.clear()
        live_hc1 = "ERR: element not found"
        r_null = await reg[SERVICE_READ_TIME_PROGRAM](
            _call({"program": "CoolingTimer"})
        )
        self.assertIsNone(r_null["enabled"])

        w_null = await reg[SERVICE_WRITE_TIME_PROGRAM](
            _call(
                {
                    "program": "CoolingTimer",
                    "days": ["monday"],
                    "slots": [{"start": "10:00", "end": "17:00"}],
                }
            )
        )
        self.assertEqual(w_null["days"]["monday"], [{"start": "10:00", "end": "17:00"}])

    async def test_read_time_program_b524_offline_all_missing_raises_partial_cache_succeeds(
        self,
    ) -> None:
        """Offline bus raises when all 7 days are missing, and returns cached days + incomplete when partially cached."""
        _hass, _entry, coord, reg = _make_vrc700_hass_and_coord(
            entry_id="off700", zones=1, mixer=MIXER_MODULE_NONE
        )
        coord._async_on_mqtt_message(
            _make_mqtt_msg(f"ebusd/{CIRCUIT_GLOBAL}/signal", "false")
        )
        coord.async_request_get = AsyncMock()

        def _call(data: dict[str, Any]) -> MagicMock:
            c = MagicMock()
            c.data = data
            return c

        # All 7 days missing + offline -> raises HomeAssistantError
        with self.assertRaises(HomeAssistantError):
            await reg[SERVICE_READ_TIME_PROGRAM](_call({"program": "Z1Timer"}))

        # Seed Monday only while offline -> returns Monday + 6 incomplete days
        coord._async_on_mqtt_message(
            _make_mqtt_msg("ebusd/700/Z1Timer_Monday", _b524_dict("07:00", "21:00"))
        )
        res = await reg[SERVICE_READ_TIME_PROGRAM](_call({"program": "Z1Timer"}))
        self.assertEqual(res["days"]["monday"], [{"start": "07:00", "end": "21:00"}])
        self.assertEqual(len(res["incomplete"]), 6)
        coord.async_request_get.assert_not_awaited()

    def test_entity_registry_sync_beta1_to_beta2_respects_user_disabled_and_calendar_option(
        self,
    ) -> None:
        """Upgrading VRC 700 from beta.1 to beta.2 reopens INTEGRATION-disabled schedules and respects USER and calendars=False."""
        hass = MagicMock()
        ent_reg = MagicMock()
        entry_id = "upg700"

        def _reg_item(eid: str, suffix: str, disabled_by: Any) -> MagicMock:
            r = MagicMock()
            r.entity_id = eid
            r.unique_id = f"{entry_id}_{suffix}"
            r.disabled_by = disabled_by
            r.disabled = disabled_by is not None
            return r

        cal_z1_int = _reg_item(
            "calendar.z1",
            "calendar_z1timer",
            er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        cal_hwc_user = _reg_item(
            "calendar.hwc",
            "calendar_hwctimer",
            er_mod.RegistryEntryDisabler.USER,
        )
        cal_silent_int = _reg_item(
            "calendar.silent",
            "calendar_silenttimer",
            er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        sen_z1_int = _reg_item(
            "sensor.z1_sched",
            "bass3_z1timer_weekly_schedule",
            er_mod.RegistryEntryDisabler.INTEGRATION,
        )
        sen_cool_user = _reg_item(
            "sensor.cool_sched",
            "bass3_coolingtimer_weekly_schedule",
            er_mod.RegistryEntryDisabler.USER,
        )
        items = [cal_z1_int, cal_hwc_user, cal_silent_int, sen_z1_int, sen_cool_user]
        by_eid = {i.entity_id: i for i in items}

        def _apply(eid: str, *, disabled_by: Any = None) -> None:
            by_eid[eid].disabled_by = disabled_by
            by_eid[eid].disabled = disabled_by is not None

        ent_reg.async_update_entity.side_effect = _apply

        entry = MagicMock()
        entry.entry_id = entry_id
        entry.data = {CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700}

        # Case 1: enable_schedule_calendars=False -> weekly sensor reopens, calendar stays INTEGRATION-disabled, USER untouched
        entry.options = {CONF_ENABLE_SCHEDULE_CALENDARS: False}
        with (
            patch.object(er_mod, "async_get", return_value=ent_reg),
            patch.object(er_mod, "async_entries_for_config_entry", return_value=items),
        ):
            changed = _async_sync_profile_entities(hass, entry, VRC700_PROFILE)
            self.assertTrue(changed)
            self.assertIsNone(sen_z1_int.disabled_by)
            self.assertEqual(
                cal_z1_int.disabled_by, er_mod.RegistryEntryDisabler.INTEGRATION
            )
            self.assertEqual(
                cal_hwc_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            self.assertEqual(
                sen_cool_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )

            # Case 2: enable_schedule_calendars=True -> default calendar reopens, silent stays disabled, USER untouched
            entry.options = {CONF_ENABLE_SCHEDULE_CALENDARS: True}
            _async_sync_profile_entities(hass, entry, VRC700_PROFILE)
            _async_sync_schedule_calendar_entities(hass, entry, reload_on_change=False)
            self.assertIsNone(cal_z1_int.disabled_by)
            self.assertEqual(
                cal_silent_int.disabled_by, er_mod.RegistryEntryDisabler.INTEGRATION
            )
            self.assertEqual(
                cal_hwc_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            self.assertEqual(
                sen_cool_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )

            # Case 3: Switch 700 -> 720 keeps shared weekly schedule entities enabled
            entry.data = {CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC720}
            _async_sync_profile_entities(hass, entry, VRC720_PROFILE)
            self.assertIsNone(sen_z1_int.disabled_by)
            self.assertIsNone(cal_z1_int.disabled_by)
            self.assertEqual(
                cal_hwc_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )
            self.assertEqual(
                sen_cool_user.disabled_by, er_mod.RegistryEntryDisabler.USER
            )


if __name__ == "__main__":
    unittest.main()
