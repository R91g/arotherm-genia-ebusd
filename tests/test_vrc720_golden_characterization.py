"""Golden characterization tests freezing VRC 720 (b5 55) behavior before VRC 700 changes.

Locks down:
1. Exact unique_id inventory across all 11 platforms for zones 1..3 and mixer modules.
2. Hydration and fallback (fast/slow) polling queues for VRC 720.
3. Repairs behavior for legacy Z1DayTemp detection and clearing in VRC 720.
4. b5 55 time program specifications and read response contract.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401

from custom_components.arotherm_genia_ebusd import (
    binary_sensor,
    button,
    calendar,
    climate,
    number,
    select,
    sensor,
    switch,
    water_heater,
)
from custom_components.arotherm_genia_ebusd import (
    datetime as dt_plat,
)
from custom_components.arotherm_genia_ebusd import (
    time as time_plat,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BASS3,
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
    DOMAIN,
    ESSENTIAL_HYDRATION_MESSAGES,
    FALLBACK_FAST_BASS3_MESSAGES,
    FALLBACK_SLOW_BASS3_MESSAGES,
    ISSUE_OUTDATED_CONTROLLER_CSV,
    MANUFACTURER_SAUNIER_DUVAL,
    MIXER_MODULE_NONE,
    MIXER_MODULE_VR70,
    MIXER_MODULE_VR71,
    build_zone_fallback_fast_messages,
    build_zone_fallback_slow_messages,
    build_zone_hydration_messages,
)
from custom_components.arotherm_genia_ebusd.controller_profiles import VRC720_PROFILE
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator
from custom_components.arotherm_genia_ebusd.time_programs import (
    TIME_PROGRAM_SPECS,
    async_handle_read_time_program,
    resolve_time_program_spec,
)

GOLDEN_INVENTORY_PATH = os.path.join(
    os.path.dirname(__file__), "fixtures", "golden_vrc720_inventory.json"
)

_PLATFORM_MODULES: dict[str, Any] = {
    "climate": climate,
    "water_heater": water_heater,
    "sensor": sensor,
    "binary_sensor": binary_sensor,
    "number": number,
    "select": select,
    "switch": switch,
    "datetime": dt_plat,
    "time": time_plat,
    "button": button,
    "calendar": calendar,
}


def _make_vrc720_entry(
    *,
    zones: int = 1,
    mixer: str = MIXER_MODULE_NONE,
    has_migo_link: bool = True,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "golden"
    entry.data = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: MANUFACTURER_SAUNIER_DUVAL,
        CONF_OUTDOOR_MODEL: "GeniaAir Max ES 15",
        CONF_INDOOR_MODEL: "HPIM 7 230V",
        CONF_HAS_WIRELESS_ROOM_UNIT: True,
        CONF_HAS_MIGO_LINK: has_migo_link,
        CONF_HEATING_CIRCUITS: zones,
        CONF_MIXER_MODULE: mixer,
    }
    entry.options = {
        CONF_ENABLE_EBUSD_TCP: True,
        CONF_ENABLE_SCHEDULE_CALENDARS: True,
    }
    return entry


def _load_golden_inventory() -> dict[str, dict[str, list[str]]]:
    with open(GOLDEN_INVENTORY_PATH, "r", encoding="utf-8") as fp:
        return json.load(fp)


class TestVrc720GoldenCharacterization(unittest.IsolatedAsyncioTestCase):
    """Golden safety net guaranteeing zero regressions in VRC 720 (b5 55) support."""

    async def test_golden_unique_id_inventory_all_platforms_and_zones(self) -> None:
        """Freeze the exact sorted unique_id inventory across all 11 platforms for Z1..Z3."""
        expected_all = _load_golden_inventory()

        configs = [
            ("z1_none", 1, MIXER_MODULE_NONE),
            ("z2_none", 2, MIXER_MODULE_NONE),
            ("z2_vr70", 2, MIXER_MODULE_VR70),
            ("z3_vr71", 3, MIXER_MODULE_VR71),
        ]

        for label, zones, mixer in configs:
            with self.subTest(config=label):
                hass = MagicMock()
                entry = _make_vrc720_entry(zones=zones, mixer=mixer)
                coord = SaunierGeniaCoordinator(hass, entry)
                hass.data = {DOMAIN: {entry.entry_id: coord}}

                for platform_name, mod in _PLATFORM_MODULES.items():
                    added: list[Any] = []
                    await mod.async_setup_entry(
                        hass,
                        entry,
                        lambda ents, _target=added, **kw: _target.extend(ents),
                    )
                    actual_uids = [e.unique_id for e in added]
                    self.assertEqual(
                        len(actual_uids),
                        len(set(actual_uids)),
                        f"Duplicate unique_id in {platform_name} ({label})",
                    )
                    actual_suffixes = sorted(
                        uid.removeprefix("golden_") for uid in actual_uids
                    )
                    self.assertEqual(
                        actual_suffixes,
                        expected_all[label][platform_name],
                        f"VRC 720 unique_id drift in {platform_name} ({label})",
                    )

    def test_golden_vrc720_hydration_and_fallback_queues(self) -> None:
        """Freeze exact ordered VRC 720 hydration, fallback, timer, and optional queues for Z1..Z3."""
        expected_queues = _load_golden_inventory()["queues"]

        self.assertEqual(
            sorted(VRC720_PROFILE.optional_controller_energy_messages),
            expected_queues["optional_energy"],
        )
        self.assertEqual(
            sorted(VRC720_PROFILE.optional_controller_slow_messages),
            expected_queues["optional_slow"],
        )
        self.assertEqual(
            sorted(VRC720_PROFILE.optional_controller_live_messages),
            expected_queues["optional_live"],
        )

        for zones in (1, 2, 3):
            z_exp = expected_queues["by_zones"][str(zones)]
            hyd = [list(x) for x in VRC720_PROFILE.controller_hydration_messages(zones)]
            fast = [
                list(x) for x in VRC720_PROFILE.controller_fallback_fast_messages(zones)
            ]
            slow = [
                list(x) for x in VRC720_PROFILE.controller_fallback_slow_messages(zones)
            ]
            static_timers = [
                list(x) for x in VRC720_PROFILE.timer_hydration_messages(zones)
            ]
            full_hyd = [
                *hyd,
                *[
                    list(x)
                    for x in ESSENTIAL_HYDRATION_MESSAGES
                    if x[0] != CIRCUIT_BASS3
                ],
            ]

            with self.subTest(zones=zones):
                self.assertEqual(hyd, z_exp["controller_hydration"])
                self.assertEqual(fast, z_exp["controller_fallback_fast"])
                self.assertEqual(slow, z_exp["controller_fallback_slow"])
                self.assertEqual(static_timers, z_exp["static_timers"])
                self.assertEqual(full_hyd, z_exp["full_base_hydration"])

                # Zero duplicates in any queue
                for label, lst in (
                    ("hydration", hyd),
                    ("fallback_fast", fast),
                    ("fallback_slow", slow),
                    ("full_base_hydration", full_hyd),
                ):
                    tuples = [tuple(x) for x in lst]
                    self.assertEqual(
                        len(tuples),
                        len(set(tuples)),
                        f"Duplicate message in VRC 720 z={zones} {label}",
                    )

                # Verify exact ordered timer slot expansion for 1/2/3 zones
                coord = SaunierGeniaCoordinator(
                    MagicMock(), _make_vrc720_entry(zones=zones, has_migo_link=False)
                )
                for prefix in (
                    "Z1Timer",
                    "Z2Timer",
                    "Z3Timer",
                    "HwcTimer",
                    "CoolingTimer",
                    "Z2CoolingTimer",
                    "Z3CoolingTimer",
                    "CirculationTimer",
                    "SilentTimer",
                ):
                    coord._state[(CIRCUIT_BASS3, f"{prefix}_Slots")] = {"mon": 1}
                active_slots = [
                    list(x)
                    for x in coord._collect_active_timer_slot_messages(
                        only_if_missing=True
                    )
                ]
                self.assertEqual(active_slots, z_exp["active_timer_slots_mon1"])

        ctrl_hydration = {
            msg for circ, msg in ESSENTIAL_HYDRATION_MESSAGES if circ == CIRCUIT_BASS3
        }
        ctrl_fast = {msg for _c, msg in FALLBACK_FAST_BASS3_MESSAGES}
        ctrl_slow = {msg for _c, msg in FALLBACK_SLOW_BASS3_MESSAGES}

        # Startup-only legacy probes must never leak into slow fallback polling
        self.assertNotIn("Z1DayTemp", ctrl_slow)
        self.assertNotIn("Z1HolidayTemp", ctrl_slow)
        self.assertTrue(ctrl_fast.isdisjoint(ctrl_slow))

        # Single-zone hydration/fallback must never contain Z2/Z3/Hc2/Hc3 messages
        for msg in ctrl_hydration | ctrl_fast | ctrl_slow:
            self.assertFalse(
                msg.startswith(("Z2", "Z3", "Hc2", "Hc3")),
                f"Single-zone VRC 720 queue leaked secondary zone message: {msg}",
            )

        # Secondary zone helpers return disjoint fast/slow queues with VRC 720 registers
        for zone in (2, 3):
            z_fast = {m for _c, m in build_zone_fallback_fast_messages(zone)}
            z_slow = {m for _c, m in build_zone_fallback_slow_messages(zone)}
            z_hyd = {m for _c, m in build_zone_hydration_messages(zone)}
            self.assertEqual(z_hyd, z_fast | z_slow)
            self.assertTrue(z_fast.isdisjoint(z_slow))

    async def test_golden_vrc720_repairs_z1daytemp_mqtt_and_tcp(self) -> None:
        """Freeze VRC 720 Repairs behavior when legacy Z1DayTemp is detected or cleared."""
        hass = MagicMock()
        entry = _make_vrc720_entry(zones=1, has_migo_link=False)
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000.0

        # 1. Live Z1DayTemp payload on bass3 flags outdated controller CSV on VRC 720
        msg = MagicMock()
        msg.topic = "ebusd/bass3/Z1DayTemp"
        msg.payload = '{"value": {"value": 21.0}}'
        msg.retain = False
        coord._async_on_mqtt_message(msg)
        self.assertIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)
        self.assertIn(("bass3", "Z1DayTemp"), coord._state)

        # 2. Receiving live Z1CoolingManualTemp clears Z1DayTemp and resolves the Repair
        msg2 = MagicMock()
        msg2.topic = "ebusd/bass3/Z1CoolingManualTemp"
        msg2.payload = '{"value": {"value": 24.0}}'
        msg2.retain = False
        coord._async_on_mqtt_message(msg2)
        self.assertNotIn(("bass3", "Z1DayTemp"), coord._state)
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

        # 3. TCP find -f verification with modern Hc3CircuitType also pops stale Z1DayTemp
        coord._state[("bass3", "Z1DayTemp")] = {"value": 21.0}
        coord._active_repair_issues.add(ISSUE_OUTDATED_CONTROLLER_CSV)

        sent_cmds: list[str] = []
        writer = MagicMock()
        writer.write = MagicMock(
            side_effect=lambda data: sent_cmds.append(data.decode("ascii").strip())
        )
        writer.drain = AsyncMock()
        reader = MagicMock()

        async def _fake_read_block(_reader: Any, timeout: float = 2.0) -> list[str]:
            cmd = sent_cmds[-1]
            if "Hc3CircuitType" in cmd:
                return ["bass3 Hc3CircuitType = inactive"]
            if "Errorhistory" in cmd:
                return [
                    "r;u,bass3,Errorhistory,err,,15,b503,0101,status,,UCH,,,time,,BTM,,,date,,BDA:3,,,"
                ]
            if "RunDataSuperheatTarget" in cmd:
                return ["r;u,hmux0,RunDataSuperheatTarget,..."]
            if "LpcPowerLimit" in cmd:
                return ["vwzio LpcPowerLimit = 655350"]
            return []

        with patch.object(coord, "_async_read_tcp_block", side_effect=_fake_read_block):
            await coord._async_verify_csvs_via_tcp(
                reader,
                writer,
                loaded_csv_devices=[
                    {"address": "08", "id": "HMUX0", "csv": "vaillant/08.hmux0.csv"},
                    {"address": "15", "id": "BASS3", "csv": "vaillant/15.bass3.csv"},
                    {"address": "76", "id": "VWZIO", "csv": "vaillant/76.vwzio.csv"},
                ],
            )

        self.assertNotIn(("bass3", "Z1DayTemp"), coord._state)
        self.assertNotIn(ISSUE_OUTDATED_CONTROLLER_CSV, coord._active_repair_issues)

    async def test_golden_vrc720_b555_time_program_contracts(self) -> None:
        """Freeze b5 55 TIME_PROGRAM_SPECS and async_read_time_program contract."""
        spec_by_program = {s.program: s for s in TIME_PROGRAM_SPECS}
        self.assertEqual(
            set(spec_by_program.keys()),
            {
                "Z1Timer",
                "Z2Timer",
                "Z3Timer",
                "HwcTimer",
                "CoolingTimer",
                "Z2CoolingTimer",
                "Z3CoolingTimer",
                "CirculationTimer",
                "SilentTimer",
            },
        )
        self.assertEqual(spec_by_program["Z1Timer"].max_slots, 12)
        self.assertTrue(spec_by_program["Z1Timer"].has_temperature)
        self.assertEqual(spec_by_program["HwcTimer"].max_slots, 3)
        self.assertTrue(spec_by_program["HwcTimer"].optional_temperature)
        self.assertEqual(spec_by_program["CirculationTimer"].max_slots, 3)
        self.assertFalse(spec_by_program["CirculationTimer"].has_temperature)
        self.assertEqual(spec_by_program["SilentTimer"].max_slots, 12)
        self.assertFalse(spec_by_program["SilentTimer"].has_temperature)
        self.assertEqual(resolve_time_program_spec("heating").program, "Z1Timer")

        # Verify read_time_program response shape for VRC 720 (b5 55)
        hass = MagicMock()
        entry = _make_vrc720_entry(zones=1)
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000.0
        hass.data = {DOMAIN: {entry.entry_id: coord}}
        coord._state[("bass3", "Z1Timer_Slots")] = {
            "mon": 1,
            "tue": 0,
            "wed": 0,
            "thu": 0,
            "fri": 0,
            "sat": 0,
            "sun": 0,
        }
        coord._state[("bass3", "Z1Timer_Monday")] = {
            "from_hour": 7,
            "from_min": 0,
            "to_hour": 22,
            "to_min": 0,
            "temp": 21.5,
        }
        coord.async_request_get = AsyncMock()

        resp = await async_handle_read_time_program(hass, program="Z1Timer")
        assert resp is not None
        self.assertEqual(resp["program"], "Z1Timer")
        self.assertEqual(
            resp["days"]["monday"],
            [{"start": "07:00", "end": "22:00", "temperature": 21.5}],
        )
        self.assertEqual(resp["days"]["tuesday"], [])


if __name__ == "__main__":
    unittest.main()
