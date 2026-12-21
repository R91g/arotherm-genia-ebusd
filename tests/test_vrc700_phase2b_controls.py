"""Unit tests for Phase 2B VRC 700 basic write controls (climate, Quick Veto, Holiday, DHW boost, ManualCooling)."""

from __future__ import annotations

import csv
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401
from homeassistant.components.climate import HVACMode
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.arotherm_genia_ebusd import (
    climate,
    number,
    switch,
    water_heater,
)
from custom_components.arotherm_genia_ebusd import (
    datetime as dt_plat,
)
from custom_components.arotherm_genia_ebusd.const import (
    CONF_CONTROLLER_FAMILY,
    CONF_HAS_MIGO_LINK,
    CONF_HEATING_CIRCUITS,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONTROLLER_FAMILY_VRC700,
    MANUFACTURER_VAILLANT,
    PRESET_AWAY,
    PRESET_COMFORT,
    PRESET_MANUAL,
    PRESET_VENTILATION,
)
from custom_components.arotherm_genia_ebusd.coordinator import SaunierGeniaCoordinator


def _make_vrc700_entry(zones: int = 2) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "test_vrc700_2b"
    entry.data = {
        CONF_MQTT_PREFIX: "ebusd",
        CONF_MANUFACTURER: MANUFACTURER_VAILLANT,
        CONF_OUTDOOR_MODEL: "aroTHERM plus VWL 75/6 A 230V",
        CONF_INDOOR_MODEL: "VWZ MEH 97/6",
        CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC700,
        CONF_HAS_MIGO_LINK: True,
        CONF_HEATING_CIRCUITS: zones,
    }
    entry.options = {}
    return entry


def _read_hwc_sfmode_write_id() -> str | None:
    csv_path = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "ebusd-configuration",
            "vaillant",
            "15.700.csv",
        )
    )
    with open(csv_path, encoding="utf-8") as fp:
        for row in csv.reader(fp):
            if len(row) >= 9 and row[0] == "w" and row[3] == "HwcSFMode":
                return row[8]
    return None


def _push_700(
    coord: SaunierGeniaCoordinator, name: str, payload: dict[str, Any]
) -> None:
    msg = MagicMock()
    msg.topic = f"ebusd/700/{name}"
    msg.payload = json.dumps(payload)
    msg.retain = False
    coord._async_on_mqtt_message(msg)


class TestVrc700Phase2BBasicControls(unittest.IsolatedAsyncioTestCase):
    """Verify every byte-level Phase 2B control sequence for VRC 700 / MiPro."""

    async def test_climate_closed_table_heating_and_cooling_writes(self) -> None:
        """Verify closed preset x profile table on VRC 700: [OFF, HEAT, COOL], Z{n}DayTemp, Z{n}CoolingTemp."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=2))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Hc1CoolingEnabled", {"value": "on"})
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "Z1OpMode", {"value": "day"})
        _push_700(coord, "Z1OpModeCooling", {"value": "off"})
        _push_700(coord, "Z1DayTemp", {"value": 21.5})
        _push_700(coord, "Z1CoolingTemp", {"value": 24.0})
        _push_700(coord, "Z1NightTemp", {"value": 17.5})
        _push_700(coord, "ManualCooling", {"value": 0})

        clim1 = climate.SaunierGeniaZone1Climate(coord)
        clim1.async_write_ha_state = MagicMock()
        self.assertEqual(clim1.hvac_modes, [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL])
        self.assertNotIn(PRESET_VENTILATION, clim1._attr_preset_modes)

        published: list[tuple[str, str]] = []

        async def _fake_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            published.append((topic, payload))

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.climate.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch.object(coord, "_async_save_heating_veto_state", new=AsyncMock()),
        ):
            # 1. HEAT + PRESET_MANUAL -> writes Z1DayTemp (never Z1ManualTemp)
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 22.5})
            self.assertEqual(published, [("ebusd/700/Z1DayTemp/set", "22.5")])

            # 2. HEAT + PRESET_ECO -> writes Z1NightTemp
            published.clear()
            _push_700(coord, "Z1OpMode", {"value": "night"})
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 18.0})
            self.assertEqual(published, [("ebusd/700/Z1NightTemp/set", "18.0")])

            # 3. HEAT + PRESET_COMFORT -> starts 6.0 h Quick Veto (QuickVetoTemp + SFMode=veto, NO duration)
            published.clear()
            _push_700(coord, "Z1OpMode", {"value": "auto"})
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 23.5})
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1QuickVetoTemp/set", "23.5"),
                    ("ebusd/700/Z1SFMode/set", "veto"),
                ],
            )
            self.assertEqual(coord._get_hv_last_duration(1), 6.0)

            # 4. HEAT + PRESET_BOOST -> updates Z1QuickVetoTemp + reaffirms Z1SFMode=veto (NO duration)
            published.clear()
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 24.0})
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1QuickVetoTemp/set", "24.0"),
                    ("ebusd/700/Z1SFMode/set", "veto"),
                ],
            )

            # 5. Switch HEAT -> COOL: sets Z1OpMode=off, Z1OpModeCooling=auto without clobbering Z1CoolingTemp
            #    MUST NOT write CoolingStartDate, CoolingEndDate, Z1CoolingManualTemp, Z1CoolingTempDesired
            published.clear()
            _push_700(coord, "Z1SFMode", {"value": "auto"})
            _push_700(coord, "Z1Status", {"value": "auto"})
            coord._set_hv_end_time(1, None)
            await clim1.async_set_hvac_mode(HVACMode.COOL)
            topics_cool = [t for t, _ in published]
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1OpMode/set", "off"),
                    ("ebusd/700/Z1OpModeCooling/set", "auto"),
                ],
            )
            for forbidden in (
                "CoolingStartDate",
                "CoolingEndDate",
                "Z1CoolingManualTemp",
                "Z1CoolingTempDesired",
            ):
                self.assertFalse(any(forbidden in t for t in topics_cool))

            # 6. COOL + PRESET_COMFORT -> writes Z1CoolingTemp directly (no synthetic veto)
            published.clear()
            self.assertEqual(clim1.hvac_mode, HVACMode.COOL)
            self.assertEqual(clim1.preset_mode, PRESET_COMFORT)
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 23.0})
            self.assertEqual(published, [("ebusd/700/Z1CoolingTemp/set", "23.0")])

            # 7. COOL + PRESET_MANUAL -> writes Z1CoolingTemp directly
            published.clear()
            _push_700(coord, "Z1OpModeCooling", {"value": "day"})
            self.assertEqual(clim1.preset_mode, PRESET_MANUAL)
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 22.0})
            self.assertEqual(published, [("ebusd/700/Z1CoolingTemp/set", "22.0")])

            # 8. COOL -> HEAT while ManualCooling > 0 resets ManualCooling=0 and restores Z1DayTemp in MANUAL
            published.clear()
            _push_700(coord, "ManualCooling", {"value": 4})
            await clim1.async_set_hvac_mode(HVACMode.HEAT)
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1OpModeCooling/set", "off"),
                    ("ebusd/700/ManualCooling/set", "0"),
                    ("ebusd/700/Z1OpMode/set", "day"),
                    ("ebusd/700/Z1DayTemp/set", "22.5"),
                ],
            )

            # 9. PRESET_AWAY active via HolidayStartPeriod/EndPeriod -> set_temperature writes HolidayTemp
            published.clear()
            today = dt_util.now().date()
            _push_700(
                coord, "HolidayStartPeriod", {"value": today.strftime("%d.%m.%Y")}
            )
            _push_700(
                coord,
                "HolidayEndPeriod",
                {"value": (today + timedelta(days=3)).strftime("%d.%m.%Y")},
            )
            self.assertEqual(clim1.preset_mode, PRESET_AWAY)
            await clim1.async_set_temperature(**{ATTR_TEMPERATURE: 13.5})
            self.assertEqual(published, [("ebusd/700/HolidayTemp/set", "13.5")])

            # 10. PRESET_VENTILATION rejected on VRC 700 climate & coordinator services
            with self.assertRaises(HomeAssistantError):
                await clim1.async_set_preset_mode(PRESET_VENTILATION)
            with self.assertRaises(HomeAssistantError):
                await coord.async_activate_ventilation_boost()
            with self.assertRaises(HomeAssistantError):
                await coord.async_cancel_ventilation_boost()

    def test_manual_cooling_vs_opmode_cooling_and_release_semantics(self) -> None:
        """Contrast ManualCooling > 0 against Z{n}OpModeCooling, CoolingReleaseStatus, and active heating."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=2))
        coord._last_telemetry_time = 1000000000.0

        _push_700(coord, "Hc1CoolingEnabled", {"value": "on"})
        _push_700(coord, "Hc2CoolingEnabled", {"value": "off"})
        _push_700(coord, "Z1OpMode", {"value": "auto"})
        _push_700(coord, "Z1OpModeCooling", {"value": "off"})
        _push_700(coord, "Z2OpModeCooling", {"value": "off"})
        _push_700(coord, "ManualCooling", {"value": 3})

        # 1. ManualCooling=3 with CoolingReleaseStatus=on and standby -> Z1 cooling active, Z2 (cooling disabled) inactive
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "SystemOperatingState", {"value": "standby"})
        self.assertTrue(coord.is_cooling_active(1))
        self.assertFalse(coord.is_cooling_active(2))

        # 2. ManualCooling=3 cut off when CoolingReleaseStatus=off (e.g. T_ext < 4 °C)
        _push_700(coord, "CoolingReleaseStatus", {"value": "off"})
        self.assertFalse(coord.is_cooling_active(1))

        # 3. ManualCooling=3 with Z1OpModeCooling=off does NOT falsely override active heating
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "SystemOperatingState", {"value": "heating"})
        self.assertFalse(coord.is_cooling_active(1))

        # 4. Explicit Z1OpModeCooling=day is active cooling even with ManualCooling=0
        _push_700(coord, "ManualCooling", {"value": 0})
        _push_700(coord, "Z1OpModeCooling", {"value": "day"})
        self.assertTrue(coord.is_cooling_active(1))

    async def test_quick_veto_6h_early_software_cancel_and_external_veto_protection(
        self,
    ) -> None:
        """Verify 6.0h default, safe early software cancel (< 6.0h), external veto protection, and unknown-start None."""
        hass = MagicMock()
        tasks: list[Any] = []

        def _capture_task(coro: Any) -> MagicMock:
            tasks.append(coro)
            return MagicMock()

        hass.async_create_task = MagicMock(side_effect=_capture_task)
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=2))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Z1OpMode", {"value": "auto"})
        _push_700(coord, "Z1DayTemp", {"value": 21.5})

        published: list[tuple[str, str]] = []

        async def _fake_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            published.append((topic, payload))

        armed_timers: list[tuple[float, Any]] = []

        def _fake_call_later(_hass: Any, delay: float, cb: Any) -> MagicMock:
            armed_timers.append((delay, cb))
            return MagicMock()

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                side_effect=_fake_call_later,
            ),
            patch.object(coord, "_async_save_heating_veto_state", new=AsyncMock()),
            patch.object(coord, "_async_clear_store", new=AsyncMock()),
        ):
            # Case A: HA starts Quick Veto with duration=2.0h (< 6.0h) -> arms 2h early cancel
            await coord.async_set_quick_veto(temperature=23.0, duration=2.0)
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1QuickVetoTemp/set", "23.0"),
                    ("ebusd/700/Z1SFMode/set", "veto"),
                ],
            )
            self.assertEqual(armed_timers[-1][0], 7200.0)
            self.assertTrue(coord._get_hv_ha_early_cancel(1))

            # Timer fires while our veto is still active -> actively writes SFMode=auto
            published.clear()
            tasks.clear()
            _delay, cb = armed_timers[-1]
            cb(dt_util.now())
            self.assertEqual(len(tasks), 1)
            await tasks.pop()
            self.assertEqual(published, [("ebusd/700/Z1SFMode/set", "auto")])
            self.assertFalse(coord._get_hv_ha_early_cancel(1))

            # Case B: HA starts 1.5h veto, then external user changes Z1QuickVetoTemp to 25.0 °C
            #         -> early cancel is disarmed so HA does NOT cancel the user's new veto!
            published.clear()
            tasks.clear()
            _push_700(coord, "Z1SFMode", {"value": "auto"})
            await coord.async_set_quick_veto(temperature=23.0, duration=1.5)
            self.assertTrue(coord._get_hv_ha_early_cancel(1))

            _push_700(coord, "Z1QuickVetoTemp", {"value": 25.0})
            self.assertFalse(coord._get_hv_ha_early_cancel(1))

            published.clear()
            _delay2, cb2 = armed_timers[-1]
            cb2(dt_util.now())
            for coro in tasks:
                coro.close()
            tasks.clear()
            self.assertFalse(
                any(t == "ebusd/700/Z1SFMode/set" and p == "auto" for t, p in published)
            )

            # Case C: HA starts Quick Veto with duration=None (or > 6.0h) -> 6.0h hardware default, no early cancel
            published.clear()
            _push_700(coord, "Z1SFMode", {"value": "auto"})
            await coord.async_set_quick_veto(temperature=None, duration=8.0)
            # Target temp fell back to Z1DayTemp (21.5) when ActualRoomTempDesired was absent
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1QuickVetoTemp/set", "21.5"),
                    ("ebusd/700/Z1SFMode/set", "veto"),
                ],
            )
            self.assertEqual(armed_timers[-1][0], 6.0 * 3600.0)
            self.assertFalse(coord._get_hv_ha_early_cancel(1))

        # Case D: External veto observed without prior start transition -> remaining is None
        coord_cold = SaunierGeniaCoordinator(MagicMock(), _make_vrc700_entry(zones=1))
        _push_700(coord_cold, "Z1SFMode", {"value": "veto"})
        self.assertIsNone(coord_cold.get_quick_veto_remaining_minutes())
        self.assertTrue(coord_cold.get_quick_veto_remaining_attributes()["is_active"])

    async def test_holiday_mode_vrc700_activate_cancel_and_datetime_without_times(
        self,
    ) -> None:
        """VRC 700 Holiday writes HolidayTemp + HolidayStartPeriod/EndPeriod (DD.MM.YYYY), reset 01.01.2015, no times."""
        hass = MagicMock()
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0

        published: list[tuple[str, str]] = []

        async def _fake_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            published.append((topic, payload))

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.datetime.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
        ):
            today = dt_util.now().date()
            end_d = today + timedelta(days=7)

            # 1. Activate bounded holiday (accepts DD.MM.YYYY dot format too)
            await coord.async_activate_holiday_mode(
                temp=12.5,
                start_date=today.strftime("%d.%m.%Y"),
                end_date=end_d.strftime("%d.%m.%Y"),
            )
            self.assertEqual(
                published,
                [
                    ("ebusd/700/HolidayTemp/set", "12.5"),
                    ("ebusd/700/HolidayStartPeriod/set", today.strftime("%d.%m.%Y")),
                    ("ebusd/700/HolidayEndPeriod/set", end_d.strftime("%d.%m.%Y")),
                ],
            )
            self.assertEqual(coord.get_holiday_remaining_days(), 7)
            self.assertTrue(coord.get_holiday_remaining_attributes()["is_active"])
            self.assertIsNone(coord.get_holiday_remaining_attributes()["start_time"])
            self.assertIsNone(coord.get_holiday_remaining_attributes()["end_time"])

            # 2. Cancel holiday writes ONLY 01.01.2015 to HolidayStartPeriod & HolidayEndPeriod (no HolidayCancel/times)
            published.clear()
            await coord.async_cancel_holiday_mode()
            self.assertEqual(
                published,
                [
                    ("ebusd/700/HolidayStartPeriod/set", "01.01.2015"),
                    ("ebusd/700/HolidayEndPeriod/set", "01.01.2015"),
                ],
            )
            self.assertEqual(coord.get_holiday_remaining_days(), 0)
            self.assertFalse(coord.get_holiday_remaining_attributes()["is_active"])

            # 3. Open-ended holiday defaults to 01.01.2099
            published.clear()
            await coord.async_activate_holiday_mode(temp=10.0)
            self.assertEqual(
                published,
                [
                    ("ebusd/700/HolidayTemp/set", "10.0"),
                    ("ebusd/700/HolidayStartPeriod/set", today.strftime("%d.%m.%Y")),
                    ("ebusd/700/HolidayEndPeriod/set", "01.01.2099"),
                ],
            )
            self.assertIsNone(coord.get_holiday_remaining_days())
            self.assertTrue(coord.get_holiday_remaining_attributes()["is_open_ended"])

            # 4. Future scheduled holiday (start_date > today) is NOT active yet
            published.clear()
            _push_700(coord, "Z1Status", {"value": "auto"})
            fut_start = today + timedelta(days=3)
            fut_end = today + timedelta(days=8)
            _push_700(
                coord, "HolidayStartPeriod", {"value": fut_start.strftime("%d.%m.%Y")}
            )
            _push_700(
                coord, "HolidayEndPeriod", {"value": fut_end.strftime("%d.%m.%Y")}
            )
            self.assertFalse(coord.get_holiday_remaining_attributes()["is_active"])
            self.assertEqual(coord.get_holiday_remaining_days(), 0)

            # 5. DateTime entities write DD.MM.YYYY without writing HolidayStartTime / HolidayEndTime
            dt_start = dt_plat.SaunierGeniaHolidayStartDateTime(coord)
            dt_end = dt_plat.SaunierGeniaHolidayEndDateTime(coord)
            await dt_start.async_set_value(datetime(2026, 12, 24, 9, 30, 0))
            await dt_end.async_set_value(datetime(2026, 12, 31, 18, 0, 0))
            self.assertEqual(
                published,
                [
                    ("ebusd/700/HolidayStartPeriod/set", "24.12.2026"),
                    ("ebusd/700/HolidayEndPeriod/set", "31.12.2026"),
                ],
            )

            # 6. Invalid date order and factory sentinel year <= 2015 rejected
            with self.assertRaises(HomeAssistantError):
                await coord.async_activate_holiday_mode(
                    temp=12.0,
                    start_date="28.12.2026",
                    end_date="21.12.2026",
                )
            with self.assertRaises(HomeAssistantError):
                await coord.async_activate_holiday_mode(
                    temp=12.0,
                    start_date="01.01.2014",
                    end_date="28.12.2026",
                )

    async def test_dhw_boost_and_manual_cooling_number_on_vrc700(self) -> None:
        """Verify DHW boost over 700/HwcSFMode (020101ff0d00 in CSV) and ManualCooling / Z{n}DayTemp writes."""
        # Confirm 15.700.csv encodes w,,,HwcSFMode with instance byte 0xff (020101ff0d00)
        self.assertEqual(_read_hwc_sfmode_write_id(), "020101ff0d00")

        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=2))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "HwcTempDesired", {"value": 50.0})
        _push_700(coord, "HwcStorageTemp", {"value": 47.0})
        _push_700(coord, "CylinderChargeHyst", {"value": 5.0})

        published: list[tuple[str, str]] = []

        async def _fake_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            published.append((topic, payload))

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch.object(coord, "_async_save_dhw_boost_state", new=AsyncMock()),
            patch.object(coord, "_async_clear_store", new=AsyncMock()),
        ):
            # 1. Smart Forced DHW Boost via water_heater elevates HwcTempDesired then sends 700/HwcSFMode=load
            wh = water_heater.SaunierGeniaWaterHeater(coord)
            await wh.async_set_operation_mode(water_heater.OP_BOOST)
            self.assertEqual(
                published,
                [
                    ("ebusd/700/HwcTempDesired/set", "53.5"),
                    ("ebusd/700/HwcSFMode/set", "load"),
                ],
            )
            self.assertEqual(wh.current_operation, water_heater.OP_BOOST)

            # 2. Cancel DHW Boost via switch sends 700/HwcSFMode=auto and restores HwcTempDesired=50.0
            published.clear()
            dhw_sw = switch.SaunierGeniaDhwBoostSwitch(coord)
            self.assertTrue(dhw_sw.is_on)
            await dhw_sw.async_turn_off()
            self.assertEqual(
                published,
                [
                    ("ebusd/700/HwcSFMode/set", "auto"),
                    ("ebusd/700/HwcTempDesired/set", "50.0"),
                ],
            )

            # 3. manual_cooling_days and z1_day_temp Number writes route to 700/*
            published.clear()
            n_by_key = {d.key: d for d in number.NUMBER_DESCRIPTIONS}
            mc_num = number.SaunierGeniaNumber(coord, n_by_key["manual_cooling_days"])
            day_num = number.SaunierGeniaNumber(coord, n_by_key["z1_day_temp"])
            await mc_num.async_set_native_value(5.0)
            await day_num.async_set_native_value(22.0)
            self.assertEqual(
                published,
                [
                    ("ebusd/700/ManualCooling/set", "5"),
                    ("ebusd/700/Z1DayTemp/set", "22.0"),
                ],
            )


if __name__ == "__main__":
    unittest.main()
