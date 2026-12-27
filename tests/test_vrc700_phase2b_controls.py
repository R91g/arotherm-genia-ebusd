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
    _async_register_services,
    climate,
    number,
    select,
    sensor,
    sensor_descriptions,
    switch,
    water_heater,
)
from custom_components.arotherm_genia_ebusd import (
    datetime as dt_plat,
)
from custom_components.arotherm_genia_ebusd.const import (
    CIRCUIT_BASS3,
    CONF_CONTROLLER_FAMILY,
    CONF_HAS_MIGO_LINK,
    CONF_HEATING_CIRCUITS,
    CONF_INDOOR_MODEL,
    CONF_MANUFACTURER,
    CONF_MQTT_PREFIX,
    CONF_OUTDOOR_MODEL,
    CONTROLLER_FAMILY_VRC700,
    CONTROLLER_FAMILY_VRC720,
    DOMAIN,
    MANUFACTURER_VAILLANT,
    PRESET_AWAY,
    PRESET_BOOST,
    PRESET_COMFORT,
    PRESET_MANUAL,
    PRESET_VENTILATION,
    SERVICE_READ_TIME_PROGRAM,
    SERVICE_SET_WEEKLY_TIMER,
    SERVICE_WRITE_TIME_PROGRAM,
)
from custom_components.arotherm_genia_ebusd.coordinator import (
    _EARLY_CANCEL_MAX_RETRIES,
    SaunierGeniaCoordinator,
)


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
    coord: SaunierGeniaCoordinator,
    name: str,
    payload: dict[str, Any],
    *,
    retain: bool = False,
) -> None:
    msg = MagicMock()
    msg.topic = f"ebusd/700/{name}"
    msg.payload = json.dumps(payload)
    msg.retain = retain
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

        # 1. Explicit Z1OpModeCooling=off is NOT cooling even when ManualCooling=3 (P1-3 multi-zone isolation);
        #    with Z1OpModeCooling=auto and CoolingReleaseStatus=on + standby -> Z1 cooling active, Z2 (cooling disabled) inactive
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "SystemOperatingState", {"value": "standby"})
        self.assertFalse(coord.is_cooling_active(1))
        self.assertFalse(coord.is_cooling_active(2))

        _push_700(coord, "Z1OpModeCooling", {"value": "auto"})
        self.assertTrue(coord.is_cooling_active(1))
        self.assertFalse(coord.is_cooling_active(2))

        # 2. ManualCooling=3 cut off when CoolingReleaseStatus=off (e.g. T_ext < 4 °C)
        _push_700(coord, "CoolingReleaseStatus", {"value": "off"})
        self.assertFalse(coord.is_cooling_active(1))

        # 3. ManualCooling=3 with Z1OpModeCooling=off does NOT falsely override active heating
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "SystemOperatingState", {"value": "heating"})
        self.assertFalse(coord.is_cooling_active(1))

        # 4. Explicit Z1OpModeCooling=day with heating OFF is active cooling even with ManualCooling=0
        _push_700(coord, "ManualCooling", {"value": 0})
        _push_700(coord, "Z1OpMode", {"value": "off"})
        _push_700(coord, "Z1OpModeCooling", {"value": "day"})
        self.assertTrue(coord.is_cooling_active(1))

        # 5. Winter coexistence: Z1OpMode=auto/day + Z1OpModeCooling=auto + ManualCooling=0
        # + CoolingReleaseStatus=on (installer setting) + SystemOperatingState=heating -> NOT cooling!
        _push_700(coord, "Z1OpMode", {"value": "day"})
        _push_700(coord, "Z1OpModeCooling", {"value": "auto"})
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "SystemOperatingState", {"value": "heating"})
        coord._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/broadcast/CoolingStatus",
                payload=json.dumps({"status": "off"}),
                retain=False,
            )
        )
        self.assertFalse(coord.is_cooling_active(1))

        # Real cooling evidence flips Z1OpModeCooling=auto to active cooling:
        # (a) SystemOperatingState=cooling
        _push_700(coord, "SystemOperatingState", {"value": "cooling"})
        self.assertTrue(coord.is_cooling_active(1))

        # (b) broadcast/CoolingStatus=on (even if SystemOperatingState is standby)
        _push_700(coord, "SystemOperatingState", {"value": "standby"})
        coord._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/broadcast/CoolingStatus",
                payload=json.dumps({"status": "on"}),
                retain=False,
            )
        )
        self.assertTrue(coord.is_cooling_active(1))

        # (c) Heating mode off while Z1OpModeCooling=auto & CoolingReleaseStatus=on
        coord._async_on_mqtt_message(
            MagicMock(
                topic="ebusd/broadcast/CoolingStatus",
                payload=json.dumps({"status": "off"}),
                retain=False,
            )
        )
        _push_700(coord, "Z1OpMode", {"value": "off"})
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

            # Timer fires while our veto is still active with live telemetry -> actively writes SFMode=auto
            _push_700(coord, "Z1SFMode", {"value": "veto"})
            _push_700(coord, "Z1QuickVetoTemp", {"value": 23.0})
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

    async def test_p1_cooling_quick_veto_set_temperature_updates_active_veto_on_vrc700(
        self,
    ) -> None:
        """P1 regression: COOL + PRESET_BOOST temperature change on VRC 700 updates cooling veto state."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Z1OpMode", {"value": "off"})
        _push_700(coord, "Z1OpModeCooling", {"value": "auto"})
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "Z1CoolingTemp", {"value": 24.0})
        _push_700(coord, "Z1CoolingTempDesired", {"value": 24.0})

        entity = climate.SaunierGeniaZone1Climate(coord)
        entity.hass = hass
        entity.async_write_ha_state = MagicMock()
        entity._async_refresh_derived_state()
        self.assertEqual(entity._saved_cooling_target, 24.0)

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
                "custom_components.arotherm_genia_ebusd.climate.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch.object(coord, "_async_save_cooling_veto_state", new=AsyncMock()),
        ):
            await entity.async_set_preset_mode(PRESET_BOOST)
            self.assertEqual(entity.preset_mode, PRESET_BOOST)
            self.assertEqual(entity.native_target_temperature, 22.0)

            published.clear()
            await entity.async_set_temperature(**{ATTR_TEMPERATURE: 20.5})
            self.assertEqual(
                published,
                [("ebusd/700/Z1CoolingTemp/set", "20.5")],
            )
            self.assertEqual(coord.get_cooling_quick_veto_target_temp(1), 20.5)
            self.assertEqual(entity.native_target_temperature, 20.5)
            self.assertEqual(entity._saved_cooling_target, 24.0)

    async def test_p1_heating_boost_set_temperature_preserves_and_persists_early_cancel(
        self,
    ) -> None:
        """P1 regression: HEAT + PRESET_BOOST temp edit updates/persists ha_target_temp before MQTT echo."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Z1OpMode", {"value": "auto"})
        _push_700(coord, "Z1SFMode", {"value": "auto"})
        _push_700(coord, "Z1ActualRoomTempDesired", {"value": 20.0})

        entity = climate.SaunierGeniaZone1Climate(coord)
        entity.hass = hass
        entity.async_write_ha_state = MagicMock()

        saved_payloads: list[dict[str, Any]] = []

        async def _capture_save(_store: Any, data: dict[str, Any], _label: str) -> None:
            saved_payloads.append(dict(data))

        async def _echo_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            if topic == "ebusd/700/Z1QuickVetoTemp/set":
                # Simulate live MQTT echo arriving before async_write_parameter returns
                _push_700(coord, "Z1QuickVetoTemp", {"value": float(payload)})

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_echo_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.climate.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch.object(coord, "_async_save_store", side_effect=_capture_save),
        ):
            await coord.async_set_quick_veto(temperature=22.0, duration=2.0)
            self.assertTrue(coord._get_hv_ha_early_cancel(1))
            self.assertEqual(coord._get_hv_ha_target_temp(1), 22.0)
            saved_payloads.clear()

            await entity.async_set_temperature(**{ATTR_TEMPERATURE: 23.5})
            self.assertTrue(coord._get_hv_ha_early_cancel(1))
            self.assertEqual(coord._get_hv_ha_target_temp(1), 23.5)
            self.assertTrue(
                any(
                    p.get("ha_early_cancel") is True and p.get("ha_target_temp") == 23.5
                    for p in saved_payloads
                )
            )

            # Rollback expected target temp if write fails
            with (
                patch.object(
                    coord,
                    "async_write_parameter",
                    new=AsyncMock(side_effect=HomeAssistantError("bus error")),
                ),
                self.assertRaises(HomeAssistantError),
            ):
                await entity.async_set_temperature(**{ATTR_TEMPERATURE: 25.0})
            self.assertTrue(coord._get_hv_ha_early_cancel(1))
            self.assertEqual(coord._get_hv_ha_target_temp(1), 23.5)

    async def test_p2_cooling_manual_shows_cooling_temp_and_comfort_refreshes_desired(
        self,
    ) -> None:
        """P2 regression: COOL + PRESET_MANUAL reads Z{n}CoolingTemp first; COOL + COMFORT schedules desired GET."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Z1OpMode", {"value": "off"})
        _push_700(coord, "Z1OpModeCooling", {"value": "day"})
        _push_700(coord, "CoolingReleaseStatus", {"value": "on"})
        _push_700(coord, "Z1CoolingTemp", {"value": 24.0})
        _push_700(coord, "Z1CoolingTempDesired", {"value": 24.0})

        entity = climate.SaunierGeniaZone1Climate(coord)
        entity.hass = hass
        entity.async_write_ha_state = MagicMock()

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch.object(coord, "_schedule_confirmation_get") as sched_get,
        ):
            # In COOL + PRESET_MANUAL, optimistic Z1CoolingTemp=22.5 must not snap back to stale Z1CoolingTempDesired=24.0
            await entity.async_set_temperature(**{ATTR_TEMPERATURE: 22.5})
            self.assertEqual(entity.native_target_temperature, 22.5)

            # In COOL + PRESET_COMFORT, setting Z1CoolingTemp schedules a confirmation GET for Z1CoolingTempDesired
            _push_700(coord, "Z1OpModeCooling", {"value": "auto"})
            sched_get.reset_mock()
            await entity.async_set_temperature(**{ATTR_TEMPERATURE: 21.5})
            sched_get.assert_any_call(
                CIRCUIT_BASS3,
                "Z1CoolingTempDesired",
                key_circuit=CIRCUIT_BASS3.lower(),
            )

    async def test_p2_expired_offline_early_cancel_veto_restore_and_defer(self) -> None:
        """P2 regression: expired persisted early-cancel veto cancels safely, restores off, and defers when offline."""
        expired_ts = (dt_util.utcnow() - timedelta(minutes=10)).timestamp()

        # Case A: Offline on restart -> defers; once operational with matching SFMode=veto & temp -> cancels + restores off
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        # Offline initially (no telemetry timestamp)
        coord._last_telemetry_time = None

        published: list[tuple[str, str]] = []

        async def _fake_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            published.append((topic, payload))

        persisted = {
            "pre_opmode": "off",
            "end_timestamp": expired_ts,
            "ha_early_cancel": True,
            "ha_target_temp": 22.0,
        }
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch.object(
                coord, "_async_load_store", new=AsyncMock(return_value=persisted)
            ),
            patch.object(coord, "_async_clear_store", new=AsyncMock()) as clear_mock,
        ):
            await coord._async_restore_persisted_heating_veto(zone=1)
            self.assertEqual(published, [])
            self.assertTrue(coord._get_hv_pending_restore(1))
            self.assertTrue(coord._get_hv_ha_early_cancel(1))
            clear_mock.assert_not_awaited()

            # Bus comes online with Z1SFMode=veto and matching Z1QuickVetoTemp=22.0
            coord._last_telemetry_time = 1000000000.0
            _push_700(coord, "Z1SFMode", {"value": "veto"})
            _push_700(coord, "Z1QuickVetoTemp", {"value": 22.0})
            await coord._async_execute_pending_heating_veto_restore(zone=1)
            self.assertEqual(
                published,
                [
                    ("ebusd/700/Z1SFMode/set", "auto"),
                    ("ebusd/700/Z1OpMode/set", "off"),
                ],
            )
            self.assertFalse(coord._get_hv_pending_restore(1))
            self.assertFalse(coord._get_hv_ha_early_cancel(1))
            clear_mock.assert_awaited()

        # Case B: Online on restart with pre_opmode='auto' and matching temp -> cancels SFMode=auto only
        published.clear()
        coord_b = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_b._last_telemetry_time = 1000000000.0
        _push_700(coord_b, "Z1SFMode", {"value": "veto"})
        _push_700(coord_b, "Z1QuickVetoTemp", {"value": 22.0})
        persisted_auto = {
            "pre_opmode": "auto",
            "end_timestamp": expired_ts,
            "ha_early_cancel": True,
            "ha_target_temp": 22.0,
        }
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch.object(
                coord_b, "_async_load_store", new=AsyncMock(return_value=persisted_auto)
            ),
            patch.object(coord_b, "_async_clear_store", new=AsyncMock()) as clear_b,
        ):
            await coord_b._async_restore_persisted_heating_veto(zone=1)
            self.assertEqual(published, [("ebusd/700/Z1SFMode/set", "auto")])
            clear_b.assert_awaited()

        # Case C: Replaced externally (Z1QuickVetoTemp=24.5 != 22.0) -> must NOT cancel
        published.clear()
        coord_c = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_c._last_telemetry_time = 1000000000.0
        _push_700(coord_c, "Z1SFMode", {"value": "veto"})
        _push_700(coord_c, "Z1QuickVetoTemp", {"value": 24.5})
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch.object(
                coord_c, "_async_load_store", new=AsyncMock(return_value=persisted_auto)
            ),
            patch.object(coord_c, "_async_clear_store", new=AsyncMock()) as clear_c,
        ):
            await coord_c._async_restore_persisted_heating_veto(zone=1)
            self.assertEqual(published, [])
            self.assertFalse(coord_c._get_hv_ha_early_cancel(1))
            clear_c.assert_awaited()

        # Case D: Hardware veto already ended (SFMode=auto) while offline with pre_opmode='off' -> restores off only
        published.clear()
        coord_d = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_d._last_telemetry_time = 1000000000.0
        _push_700(coord_d, "Z1SFMode", {"value": "auto"})
        _push_700(coord_d, "Z1Status", {"value": "auto"})
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub,
            ),
            patch.object(
                coord_d, "_async_load_store", new=AsyncMock(return_value=persisted)
            ),
            patch.object(coord_d, "_async_clear_store", new=AsyncMock()) as clear_d,
        ):
            await coord_d._async_restore_persisted_heating_veto(zone=1)
            self.assertEqual(published, [("ebusd/700/Z1OpMode/set", "off")])
            clear_d.assert_awaited()

    async def test_p2_external_quick_veto_temp_disarm_clears_end_time_timer_and_store(
        self,
    ) -> None:
        """P2 regression: external QuickVetoTemp change disarms early cancel, clears end_time/timer, and persists."""
        scheduled_coros: list[Any] = []
        hass = MagicMock()
        hass.async_create_task = MagicMock(
            side_effect=lambda coro: scheduled_coros.append(coro)
        )
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Z1OpMode", {"value": "auto"})
        _push_700(coord, "Z1SFMode", {"value": "auto"})

        timer_unsub = MagicMock()
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=timer_unsub,
            ),
            patch.object(coord, "_async_save_store", new=AsyncMock()),
            patch.object(coord, "_async_clear_store", new=AsyncMock()) as clear_mock,
        ):
            await coord.async_set_quick_veto(temperature=22.0, duration=2.0)
            self.assertTrue(coord._get_hv_ha_early_cancel(1))
            self.assertIsNotNone(coord._get_hv_end_time(1))
            scheduled_coros.clear()

            # External wall controller changes QuickVetoTemp to 24.5 °C
            _push_700(coord, "Z1QuickVetoTemp", {"value": 24.5})
            self.assertFalse(coord._get_hv_ha_early_cancel(1))
            self.assertIsNone(coord._get_hv_end_time(1))
            timer_unsub.assert_called_once()
            self.assertIsNone(coord.get_quick_veto_remaining_minutes())
            # Execute the scheduled persistence task -> clears persisted early-cancel store
            self.assertTrue(len(scheduled_coros) >= 1)
            for coro in scheduled_coros:
                await coro
            clear_mock.assert_awaited()

    async def test_p2_select_op_mode_cooling_options_by_profile(self) -> None:
        """P2 regression: select.z{1..3}_op_mode_cooling omits 'night' on VRC 700 and keeps it on VRC 720."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        sel_by_key = {d.key: d for d in select.SELECT_DESCRIPTIONS}

        coord_700 = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=3))
        for zone in (1, 2, 3):
            ent = select.SaunierGeniaSelect(
                coord_700, sel_by_key[f"z{zone}_op_mode_cooling"]
            )
            self.assertEqual(ent._effective_options(), ["off", "auto", "day"])
            _push_700(coord_700, f"Z{zone}OpModeCooling", {"value": "night"})
            self.assertIsNone(ent.current_option)
            _push_700(coord_700, f"Z{zone}OpModeCooling", {"value": "day"})
            self.assertEqual(ent.current_option, "day")
            with self.assertRaises(HomeAssistantError):
                await ent.async_select_option("night")

        entry_720 = _make_vrc700_entry(zones=1)
        entry_720.data[CONF_CONTROLLER_FAMILY] = CONTROLLER_FAMILY_VRC720
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        ent_720 = select.SaunierGeniaSelect(coord_720, sel_by_key["z1_op_mode_cooling"])
        self.assertEqual(ent_720._effective_options(), ["off", "auto", "day", "night"])

    async def test_p3_holiday_window_blocks_quick_veto_without_z1status(self) -> None:
        """P3 regression: active VRC 700 Holiday period blocks heating and cooling Quick Veto even without Z1Status=holidayaway."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0
        today = dt_util.now().date()
        _push_700(coord, "Z1Status", {"value": "auto"})
        _push_700(
            coord,
            "HolidayStartPeriod",
            {"value": (today - timedelta(days=1)).strftime("%d.%m.%Y")},
        )
        _push_700(
            coord,
            "HolidayEndPeriod",
            {"value": (today + timedelta(days=3)).strftime("%d.%m.%Y")},
        )

        with self.assertRaises(HomeAssistantError):
            await coord.async_set_quick_veto(temperature=22.0)
        with self.assertRaises(HomeAssistantError):
            await coord.async_set_cooling_quick_veto(temperature=21.0)

    async def test_p3_number_quick_veto_temp_updates_and_persists_ha_early_cancel(
        self,
    ) -> None:
        """P3 regression: adjusting number.z1_quick_veto_temp in HA preserves and persists early cancel."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord._last_telemetry_time = 1000000000.0
        _push_700(coord, "Z1OpMode", {"value": "auto"})
        _push_700(coord, "Z1SFMode", {"value": "auto"})

        saved_payloads: list[dict[str, Any]] = []

        async def _capture_save(_store: Any, data: dict[str, Any], _label: str) -> None:
            saved_payloads.append(dict(data))

        async def _echo_pub(_hass: Any, topic: str, payload: str, **_kw: Any) -> None:
            if topic == "ebusd/700/Z1QuickVetoTemp/set":
                _push_700(coord, "Z1QuickVetoTemp", {"value": float(payload)})

        n_by_key = {d.key: d for d in number.NUMBER_DESCRIPTIONS}
        qv_num = number.SaunierGeniaNumber(coord, n_by_key["z1_quick_veto_temp"])

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_echo_pub,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=MagicMock(),
            ),
            patch.object(coord, "_async_save_store", side_effect=_capture_save),
        ):
            await coord.async_set_quick_veto(temperature=22.0, duration=2.0)
            saved_payloads.clear()

            await qv_num.async_set_native_value(23.0)
            self.assertTrue(coord._get_hv_ha_early_cancel(1))
            self.assertEqual(coord._get_hv_ha_target_temp(1), 23.0)
            self.assertTrue(
                any(
                    p.get("ha_early_cancel") is True and p.get("ha_target_temp") == 23.0
                    for p in saved_payloads
                )
            )

    def test_p3_quick_veto_remaining_sensor_subscriptions_follow_profile(self) -> None:
        """P3 regression: quick_veto_remaining sensors subscribe to Z{n}CoolingTemp on VRC 700, Z{n}CoolingManualTemp on VRC 720."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        s_by_key = {d.key: d for d in sensor_descriptions.SENSOR_DESCRIPTIONS}

        coord_700 = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=2))
        s1_700 = sensor.SaunierGeniaSensor(
            coord_700, s_by_key["quick_veto_remaining_time"]
        )
        s2_700 = sensor.SaunierGeniaSensor(
            coord_700, s_by_key["z2_quick_veto_remaining_time"]
        )
        self.assertIn((CIRCUIT_BASS3, "Z1CoolingTemp"), s1_700._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Z1CoolingManualTemp"), s1_700._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Z1QuickVetoDuration"), s1_700._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Z2CoolingTemp"), s2_700._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Z2CoolingManualTemp"), s2_700._subscriptions)
        self.assertNotIn((CIRCUIT_BASS3, "Z2QuickVetoDuration"), s2_700._subscriptions)

        entry_720 = _make_vrc700_entry(zones=2)
        entry_720.data[CONF_CONTROLLER_FAMILY] = CONTROLLER_FAMILY_VRC720
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        s1_720 = sensor.SaunierGeniaSensor(
            coord_720, s_by_key["quick_veto_remaining_time"]
        )
        self.assertIn((CIRCUIT_BASS3, "Z1CoolingManualTemp"), s1_720._subscriptions)
        self.assertIn((CIRCUIT_BASS3, "Z1QuickVetoDuration"), s1_720._subscriptions)

    async def test_unified_early_cancel_live_probe_retained_missing_offline_write_error_and_bounds(
        self,
    ) -> None:
        """Audit P1 regression: unified early-cancel requires live SFMode & QuickVetoTemp, preserves intent, and bounds retries."""
        tasks: list[Any] = []
        hass = MagicMock()
        hass.async_create_task = MagicMock(
            side_effect=lambda coro: (tasks.append(coro), MagicMock())[1]
        )

        # 1. Live timeout from OFF with stale cache -> actively probes live SFMode + QuickVetoTemp, then cancels + restores OFF
        coord_off = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_off._last_telemetry_time = 1000000000.0
        _push_700(coord_off, "Z1OpMode", {"value": "off"})
        _push_700(coord_off, "Z1SFMode", {"value": "auto"})

        published: list[tuple[str, str]] = []
        armed: list[tuple[float, Any]] = []

        async def _fake_pub_probe(
            _hass: Any, topic: str, payload: str, **_kw: Any
        ) -> None:
            published.append((topic, payload))
            if topic == "ebusd/700/Z1SFMode/get":
                _push_700(coord_off, "Z1SFMode", {"value": "veto"})
            elif topic == "ebusd/700/Z1QuickVetoTemp/get":
                _push_700(coord_off, "Z1QuickVetoTemp", {"value": 22.0})

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_fake_pub_probe,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                side_effect=lambda _h, d, cb: (armed.append((d, cb)), MagicMock())[1],
            ),
            patch.object(coord_off, "_async_save_store", new=AsyncMock()),
            patch.object(coord_off, "_async_clear_store", new=AsyncMock()),
        ):
            await coord_off.async_set_quick_veto(temperature=22.0, duration=1.5)
            # Clear live timestamps to simulate stale/unconfirmed cache at expiration
            coord_off._live_message_timestamps.clear()
            published.clear()
            tasks.clear()
            _delay, cb = armed[-1]
            cb(dt_util.now())
            self.assertEqual(len(tasks), 1)
            await tasks.pop()
            self.assertIn(("ebusd/700/Z1SFMode/get", ""), published)
            self.assertIn(("ebusd/700/Z1QuickVetoTemp/get", ""), published)
            self.assertIn(("ebusd/700/Z1SFMode/set", "auto"), published)
            self.assertIn(("ebusd/700/Z1OpMode/set", "off"), published)
            self.assertFalse(coord_off._get_hv_ha_early_cancel(1))

        # 2. Missing QuickVetoTemp or retained-only telemetry -> NEVER cancels, preserves intent, bounded retries then gives up cleanly
        coord_ret = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_ret._last_telemetry_time = 1000000000.0
        _push_700(coord_ret, "Z1OpMode", {"value": "auto"})
        _push_700(coord_ret, "Z1SFMode", {"value": "veto"}, retain=True)
        _push_700(coord_ret, "Z1QuickVetoTemp", {"value": 22.0}, retain=True)
        coord_ret._live_message_timestamps.clear()
        coord_ret._set_hv_pre_opmode(1, "auto")
        coord_ret._set_hv_ha_early_cancel(1, True)
        coord_ret._set_hv_ha_target_temp(1, 22.0)

        published.clear()
        retry_cbs: list[Any] = []
        saved_states: list[dict[str, Any]] = []

        async def _pub_no_reply(
            _hass: Any, topic: str, payload: str, **_kw: Any
        ) -> None:
            published.append((topic, payload))

        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_pub_no_reply,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                side_effect=lambda _h, d, cb: (retry_cbs.append((d, cb)), MagicMock())[
                    1
                ],
            ),
            patch.object(
                coord_ret,
                "_async_save_store",
                side_effect=lambda _s, d, _l: saved_states.append(dict(d)),
            ),
            patch.object(coord_ret, "_async_clear_store", new=AsyncMock()) as clr_ret,
        ):
            # Trigger via live timeout path -> retained-only cache must NOT cause cancellation
            tasks.clear()
            coord_ret._async_handle_zone_heating_veto_timeout(1)
            await tasks.pop()
            self.assertFalse(any(t.endswith("/set") for t, _ in published))
            self.assertTrue(coord_ret._get_hv_ha_early_cancel(1))
            self.assertTrue(coord_ret._get_hv_pending_restore(1))
            self.assertEqual(coord_ret._get_hv_ha_early_cancel_attempts(1), 1)
            self.assertEqual(len(retry_cbs), 1)
            self.assertTrue(saved_states[-1]["ha_early_cancel"])

            # Live SFMode=veto arrives, but QuickVetoTemp is still missing -> STILL must NOT cancel
            coord_ret._state.pop(("bass3", "Z1QuickVetoTemp"), None)
            coord_ret._state.pop(("700", "Z1QuickVetoTemp"), None)
            _push_700(coord_ret, "Z1SFMode", {"value": "veto"}, retain=False)
            await coord_ret._async_handle_expired_ha_early_cancel(1)
            self.assertFalse(any(t.endswith("/set") for t, _ in published))
            self.assertTrue(coord_ret._get_hv_ha_early_cancel(1))
            self.assertEqual(coord_ret._get_hv_ha_early_cancel_attempts(1), 2)

            # Exhaust remaining bounded retries -> disarms cleanly without cancelling hardware veto
            for _ in range(_EARLY_CANCEL_MAX_RETRIES - 1):
                await coord_ret._async_handle_expired_ha_early_cancel(1)
            self.assertFalse(any(t.endswith("/set") for t, _ in published))
            self.assertFalse(coord_ret._get_hv_ha_early_cancel(1))
            self.assertFalse(coord_ret._get_hv_pending_restore(1))
            self.assertEqual(coord_ret._get_hv_ha_early_cancel_attempts(1), 0)
            clr_ret.assert_awaited()

        # 3. Bus write failure on SFMode=auto -> preserves intent, schedules bounded retry (not 0s spin), succeeds on retry
        coord_err = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_err._last_telemetry_time = 1000000000.0
        _push_700(coord_err, "Z1OpMode", {"value": "auto"})
        _push_700(coord_err, "Z1SFMode", {"value": "veto"})
        _push_700(coord_err, "Z1QuickVetoTemp", {"value": 22.0})
        coord_err._set_hv_pre_opmode(1, "auto")
        coord_err._set_hv_ha_early_cancel(1, True)
        coord_err._set_hv_ha_target_temp(1, 22.0)

        err_timers: list[tuple[float, Any]] = []
        fail_first = {"fail": True}
        err_writes: list[tuple[str, str]] = []

        async def _flaky_write(circuit: str, message: str, value: Any) -> bool:
            if fail_first["fail"]:
                fail_first["fail"] = False
                return False
            err_writes.append((message, str(value)))
            return True

        with (
            patch.object(coord_err, "async_write_parameter", side_effect=_flaky_write),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                side_effect=lambda _h, d, cb: (err_timers.append((d, cb)), MagicMock())[
                    1
                ],
            ),
            patch.object(coord_err, "_async_save_store", new=AsyncMock()),
            patch.object(coord_err, "_async_clear_store", new=AsyncMock()) as clr_err,
        ):
            tasks.clear()
            coord_err._async_handle_zone_heating_veto_timeout(1)
            await tasks.pop()
            # Intent preserved and retry armed with 30s delay (never 0s spin)
            self.assertTrue(coord_err._get_hv_ha_early_cancel(1))
            self.assertTrue(coord_err._get_hv_pending_restore(1))
            self.assertEqual(coord_err._get_hv_ha_early_cancel_attempts(1), 1)
            self.assertEqual(len(err_timers), 1)
            self.assertGreater(err_timers[0][0], 0.0)

            # Retry fires -> succeeds cleanly
            _d, retry_cb = err_timers[0]
            tasks.clear()
            retry_cb(dt_util.now())
            await tasks.pop()
            self.assertEqual(err_writes, [("Z1SFMode", "auto")])
            self.assertFalse(coord_err._get_hv_ha_early_cancel(1))
            self.assertFalse(coord_err._get_hv_pending_restore(1))
            clr_err.assert_awaited()

        # 4. Bus offline at live timeout -> preserves intent without burning retry attempts, then cancels on reconnect
        coord_down = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        coord_down._last_telemetry_time = None
        coord_down._set_hv_pre_opmode(1, "auto")
        coord_down._set_hv_ha_early_cancel(1, True)
        coord_down._set_hv_ha_target_temp(1, 22.0)
        published.clear()
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                side_effect=_pub_no_reply,
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch.object(coord_down, "_async_save_store", new=AsyncMock()),
            patch.object(coord_down, "_async_clear_store", new=AsyncMock()),
        ):
            tasks.clear()
            coord_down._async_handle_zone_heating_veto_timeout(1)
            await tasks.pop()
            self.assertTrue(coord_down._get_hv_ha_early_cancel(1))
            self.assertTrue(coord_down._get_hv_pending_restore(1))
            self.assertEqual(coord_down._get_hv_ha_early_cancel_attempts(1), 0)
            self.assertEqual(published, [])

            # Bus reconnects with live matching telemetry -> cancels cleanly
            coord_down._last_telemetry_time = 1000000000.0
            _push_700(coord_down, "Z1SFMode", {"value": "veto"})
            _push_700(coord_down, "Z1QuickVetoTemp", {"value": 22.0})
            await coord_down._async_execute_pending_heating_veto_restore(zone=1)
            self.assertEqual(published, [("ebusd/700/Z1SFMode/set", "auto")])
            self.assertFalse(coord_down._get_hv_ha_early_cancel(1))

    async def test_vrc700_weekly_schedule_services_reopened_for_all_programs(
        self,
    ) -> None:
        """Phase 4: VRC 700 supports full weekly schedule reads & writes across all programs including CcTimer and NoiseReductionTimer."""
        registered: dict[str, Any] = {}
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        hass.services.has_service = MagicMock(
            side_effect=lambda _d, name: name in registered
        )
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, fn, **_kw: registered.__setitem__(name, fn)
        )

        entry = _make_vrc700_entry(zones=2)
        coord = SaunierGeniaCoordinator(hass, entry)
        coord._last_telemetry_time = 1000000000.0
        for prefix in (
            "Z1Timer",
            "HwcTimer",
            "Z1CoolingTimer",
            "CcTimer",
            "NoiseReductionTimer",
        ):
            for day in (
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
            ):
                _push_700(
                    coord,
                    f"{prefix}_{day}",
                    {
                        "0": "06:00",
                        "1": "22:00",
                        "2": "-:-",
                        "3": "-:-",
                        "4": "-:-",
                        "5": "-:-",
                    },
                )
        _push_700(coord, "Hc1CoolingEnabled", {"value": "on"})
        written: list[tuple[str, str, str]] = []
        last_payload: dict[str, str] = {}

        async def _fake_write(circuit: str, msg_name: str, value: str) -> bool:
            written.append((circuit, msg_name, value))
            last_payload[msg_name] = value
            return True

        async def _fake_get(_circuit: str, msg_name: str) -> None:
            stored = last_payload.get(msg_name, "06:00;22:00;-:-;-:-;-:-;-:-")
            tokens = stored.split(";")
            _push_700(coord, msg_name, {str(i): t for i, t in enumerate(tokens)})

        coord.async_write_parameter = AsyncMock(side_effect=_fake_write)
        coord.async_request_get = AsyncMock(side_effect=_fake_get)
        hass.data = {DOMAIN: {entry.entry_id: coord}}

        _async_register_services(hass)

        def _call(data: dict[str, Any]) -> MagicMock:
            call = MagicMock()
            call.data = data
            return call

        # read_time_program works for every program (including CcTimer / NoiseReductionTimer)
        for prog in (
            "Z1Timer",
            "HwcTimer",
            "CoolingTimer",
            "CirculationTimer",
            "SilentTimer",
        ):
            res = await registered[SERVICE_READ_TIME_PROGRAM](_call({"program": prog}))
            self.assertEqual(res["program"], prog)
            self.assertIs(res["temperature"], False)
            self.assertEqual(res["max_slots"], 3)
            self.assertEqual(
                res["days"]["monday"], [{"start": "06:00", "end": "22:00"}]
            )

        # write_time_program works for circulation / silent as well (instance 0x00 verified on hardware)
        for prog, wire in (
            ("CirculationTimer", "CcTimer_Monday"),
            ("CcTimer", "CcTimer_Monday"),
            ("SilentTimer", "NoiseReductionTimer_Monday"),
            ("NoiseReductionTimer", "NoiseReductionTimer_Monday"),
        ):
            written.clear()
            res = await registered[SERVICE_WRITE_TIME_PROGRAM](
                _call(
                    {
                        "program": prog,
                        "days": ["Monday"],
                        "slots": [{"start": "06:00", "end": "22:00"}],
                    }
                )
            )
            self.assertEqual(
                written,
                [(CIRCUIT_BASS3, wire, "06:00;22:00;-:-;-:-;-:-;-:-")],
            )
            self.assertEqual(
                res["days"]["monday"], [{"start": "06:00", "end": "22:00"}]
            )

        # set_weekly_timer works for circulation / silent as well
        for ctype, wire in (
            ("circulation", "CcTimer_Monday"),
            ("silent", "NoiseReductionTimer_Monday"),
        ):
            written.clear()
            await registered[SERVICE_SET_WEEKLY_TIMER](
                _call(
                    {
                        "circuit_type": ctype,
                        "day": "Monday",
                        "action": "set",
                        "slot": 1,
                        "start_time": "07:00",
                        "end_time": "21:00",
                    }
                )
            )
            self.assertEqual(
                written,
                [(CIRCUIT_BASS3, wire, "07:00;21:00;-:-;-:-;-:-;-:-")],
            )

    async def test_early_cancel_provenance_both_arrival_orders_and_optimistic(
        self,
    ) -> None:
        """Reaudit regression: retained or optimistic values never inherit prior live timestamp (both orders, SFMode & temp separately)."""
        hass = MagicMock()
        hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())

        async def _run_expiration(
            coord: SaunierGeniaCoordinator,
            *,
            reply_map: dict[str, tuple[str, dict[str, Any]]] | None = None,
        ) -> list[tuple[str, str]]:
            published: list[tuple[str, str]] = []

            async def _fake_pub(
                _hass: Any, topic: str, payload: str, **_kw: Any
            ) -> None:
                published.append((topic, payload))
                if reply_map and topic in reply_map:
                    msg_name, reply_payload = reply_map[topic]
                    _push_700(coord, msg_name, reply_payload, retain=False)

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
                patch.object(coord, "_async_save_store", new=AsyncMock()),
                patch.object(coord, "_async_clear_store", new=AsyncMock()),
            ):
                await coord._async_handle_expired_ha_early_cancel(1)
            return published

        def _arm_expired_early_cancel(
            coord: SaunierGeniaCoordinator, temp: float = 22.0
        ) -> None:
            coord._last_telemetry_time = 1000000000.0
            coord._set_hv_pre_opmode(1, "auto")
            coord._set_hv_ha_early_cancel(1, True)
            coord._set_hv_ha_target_temp(1, temp)
            coord._set_hv_ha_early_cancel_attempts(1, 0)
            coord._set_hv_pending_restore(1, True)

        # 1A. QuickVetoTemp: live(25.0) THEN retained(22.0) -> retained MUST NOT inherit live ts; forces /get on QuickVetoTemp and does not cancel without live reply
        c1a = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        _push_700(c1a, "Z1SFMode", {"value": "veto"}, retain=False)
        _push_700(c1a, "Z1QuickVetoTemp", {"value": 25.0}, retain=False)
        _push_700(c1a, "Z1QuickVetoTemp", {"value": 22.0}, retain=True)
        self.assertEqual(
            c1a.get_message_source(CIRCUIT_BASS3, "Z1QuickVetoTemp"), "retained"
        )
        _arm_expired_early_cancel(c1a, 22.0)
        pub_1a = await _run_expiration(c1a)
        self.assertIn(("ebusd/700/Z1QuickVetoTemp/get", ""), pub_1a)
        self.assertNotIn(("ebusd/700/Z1SFMode/get", ""), pub_1a)
        self.assertFalse(any(t.endswith("/set") for t, _ in pub_1a))
        self.assertTrue(c1a._get_hv_ha_early_cancel(1))

        # 1B. QuickVetoTemp: retained(22.0) THEN live(22.0) -> latest is live -> cancels directly with 0 extra /get
        c1b = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        _push_700(c1b, "Z1SFMode", {"value": "veto"}, retain=False)
        _push_700(c1b, "Z1QuickVetoTemp", {"value": 22.0}, retain=True)
        _push_700(c1b, "Z1QuickVetoTemp", {"value": 22.0}, retain=False)
        self.assertEqual(
            c1b.get_message_source(CIRCUIT_BASS3, "Z1QuickVetoTemp"), "live"
        )
        _arm_expired_early_cancel(c1b, 22.0)
        pub_1b = await _run_expiration(c1b)
        self.assertEqual(pub_1b, [("ebusd/700/Z1SFMode/set", "auto")])

        # 2A. SFMode: live(veto) THEN retained(veto) (while QuickVetoTemp is fresh live) -> forces /get on SFMode only, does not cancel without live reply
        c2a = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        _push_700(c2a, "Z1QuickVetoTemp", {"value": 22.0}, retain=False)
        _push_700(c2a, "Z1SFMode", {"value": "veto"}, retain=False)
        _push_700(c2a, "Z1SFMode", {"value": "veto"}, retain=True)
        self.assertEqual(c2a.get_message_source(CIRCUIT_BASS3, "Z1SFMode"), "retained")
        _arm_expired_early_cancel(c2a, 22.0)
        pub_2a = await _run_expiration(c2a)
        self.assertIn(("ebusd/700/Z1SFMode/get", ""), pub_2a)
        self.assertNotIn(("ebusd/700/Z1QuickVetoTemp/get", ""), pub_2a)
        self.assertFalse(any(t.endswith("/set") for t, _ in pub_2a))
        self.assertTrue(c2a._get_hv_ha_early_cancel(1))

        # 2B. SFMode: retained(veto) THEN live(veto) -> latest is live -> cancels directly with 0 extra /get
        c2b = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        _push_700(c2b, "Z1QuickVetoTemp", {"value": 22.0}, retain=False)
        _push_700(c2b, "Z1SFMode", {"value": "veto"}, retain=True)
        _push_700(c2b, "Z1SFMode", {"value": "veto"}, retain=False)
        self.assertEqual(c2b.get_message_source(CIRCUIT_BASS3, "Z1SFMode"), "live")
        _arm_expired_early_cancel(c2b, 22.0)
        pub_2b = await _run_expiration(c2b)
        self.assertEqual(pub_2b, [("ebusd/700/Z1SFMode/set", "auto")])

        # 3. Optimistic write value after prior live timestamp -> source='optimistic' forces /get on BOTH SFMode and QuickVetoTemp
        c3 = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        c3._last_telemetry_time = 1000000000.0
        _push_700(c3, "Z1OpMode", {"value": "auto"}, retain=False)
        _push_700(c3, "Z1SFMode", {"value": "auto"}, retain=False)
        _push_700(c3, "Z1QuickVetoTemp", {"value": 20.0}, retain=False)
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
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
            patch.object(c3, "_async_save_store", new=AsyncMock()),
        ):
            await c3.async_set_quick_veto(temperature=22.0, duration=2.0)
        self.assertEqual(c3.get_message_source(CIRCUIT_BASS3, "Z1SFMode"), "optimistic")
        self.assertEqual(
            c3.get_message_source(CIRCUIT_BASS3, "Z1QuickVetoTemp"), "optimistic"
        )
        # Without live replies to /get -> must NOT cancel
        pub_3_no_reply = await _run_expiration(c3)
        self.assertIn(("ebusd/700/Z1SFMode/get", ""), pub_3_no_reply)
        self.assertIn(("ebusd/700/Z1QuickVetoTemp/get", ""), pub_3_no_reply)
        self.assertFalse(any(t.endswith("/set") for t, _ in pub_3_no_reply))
        self.assertTrue(c3._get_hv_ha_early_cancel(1))
        # When live replies confirm veto + 22.0 -> cancels cleanly
        pub_3_live = await _run_expiration(
            c3,
            reply_map={
                "ebusd/700/Z1SFMode/get": ("Z1SFMode", {"value": "veto"}),
                "ebusd/700/Z1QuickVetoTemp/get": ("Z1QuickVetoTemp", {"value": 22.0}),
            },
        )
        self.assertIn(("ebusd/700/Z1SFMode/set", "auto"), pub_3_live)
        self.assertFalse(c3._get_hv_ha_early_cancel(1))

    async def test_early_cancel_disarms_on_live_sfmode_exit_reentry_and_temp_change(
        self,
    ) -> None:
        """Reaudit regression: live SFMode exit, SFMode re-entry into veto, or QuickVetoTemp mismatch all disarm early cancel."""
        tasks: list[Any] = []
        hass = MagicMock()
        hass.async_create_task = MagicMock(
            side_effect=lambda coro: (tasks.append(coro), MagicMock())[1]
        )

        # Case A: Live SFMode exits veto (veto -> auto) -> disarms early cancel, clears end_time/timers/store
        c_exit = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        c_exit._last_telemetry_time = 1000000000.0
        _push_700(c_exit, "Z1OpMode", {"value": "auto"})
        _push_700(c_exit, "Z1SFMode", {"value": "auto"})
        unsub_exit = MagicMock()
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=unsub_exit,
            ),
            patch.object(c_exit, "_async_save_store", new=AsyncMock()),
            patch.object(c_exit, "_async_clear_store", new=AsyncMock()) as clr_exit,
        ):
            await c_exit.async_set_quick_veto(temperature=22.0, duration=2.0)
            # First live SFMode=veto confirms HA's own veto (must NOT disarm)
            _push_700(c_exit, "Z1SFMode", {"value": "veto"})
            self.assertTrue(c_exit._get_hv_ha_early_cancel(1))
            self.assertTrue(c_exit._get_hv_ha_seen_live_veto(1))

            # Live SFMode exits veto -> auto
            tasks.clear()
            _push_700(c_exit, "Z1SFMode", {"value": "auto"})
            self.assertFalse(c_exit._get_hv_ha_early_cancel(1))
            self.assertIsNone(c_exit._get_hv_end_time(1))
            unsub_exit.assert_called_once()
            for coro in tasks:
                await coro
            clr_exit.assert_awaited()

            # Re-entering veto later in live starts external tracking with ha_early_cancel=False
            tasks.clear()
            _push_700(c_exit, "Z1SFMode", {"value": "veto"})
            self.assertFalse(c_exit._get_hv_ha_early_cancel(1))
            for coro in tasks:
                await coro

        # Case B: Live SFMode re-enters veto from non-veto state after seen_live_veto=True (e.g. retained auto in between) -> disarms early cancel
        c_reenter = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        c_reenter._last_telemetry_time = 1000000000.0
        _push_700(c_reenter, "Z1OpMode", {"value": "auto"})
        _push_700(c_reenter, "Z1SFMode", {"value": "auto"})
        unsub_reenter = MagicMock()
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.async_call_later",
                return_value=unsub_reenter,
            ),
            patch.object(c_reenter, "_async_save_store", new=AsyncMock()),
            patch.object(c_reenter, "_async_clear_store", new=AsyncMock()) as clr_re,
        ):
            await c_reenter.async_set_quick_veto(temperature=22.0, duration=2.0)
            _push_700(c_reenter, "Z1SFMode", {"value": "veto"})
            self.assertTrue(c_reenter._get_hv_ha_seen_live_veto(1))
            # Intermediate retained auto (unobserved live exit) followed by live veto re-entry
            _push_700(c_reenter, "Z1SFMode", {"value": "auto"}, retain=True)
            self.assertTrue(c_reenter._get_hv_ha_early_cancel(1))
            tasks.clear()
            _push_700(c_reenter, "Z1SFMode", {"value": "veto"}, retain=False)
            self.assertFalse(c_reenter._get_hv_ha_early_cancel(1))
            unsub_reenter.assert_called_once()
            for coro in tasks:
                await coro
            clr_re.assert_awaited()

        # Case C: Live QuickVetoTemp change disarms early cancel even with same SFMode=veto
        c_temp = SaunierGeniaCoordinator(hass, _make_vrc700_entry(zones=1))
        c_temp._last_telemetry_time = 1000000000.0
        _push_700(c_temp, "Z1OpMode", {"value": "auto"})
        _push_700(c_temp, "Z1SFMode", {"value": "auto"})
        with (
            patch(
                "custom_components.arotherm_genia_ebusd.coordinator.mqtt.async_publish",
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
            patch.object(c_temp, "_async_save_store", new=AsyncMock()),
            patch.object(c_temp, "_async_clear_store", new=AsyncMock()) as clr_temp,
        ):
            await c_temp.async_set_quick_veto(temperature=22.0, duration=2.0)
            tasks.clear()
            _push_700(c_temp, "Z1QuickVetoTemp", {"value": 24.0}, retain=False)
            self.assertFalse(c_temp._get_hv_ha_early_cancel(1))
            self.assertIsNone(c_temp._get_hv_end_time(1))
            for coro in tasks:
                await coro
            clr_temp.assert_awaited()

    async def test_vrc700_real_winter_fixtures_stay_in_heat_and_heating_quick_veto(
        self,
    ) -> None:
        """Real winter VRC 700 community dumps (xUniverse & rama1981) stay in HEAT and route quick_veto to heating."""
        from custom_components.arotherm_genia_ebusd.const import SERVICE_QUICK_VETO

        fixtures_dir = os.path.join(os.path.dirname(__file__), "fixtures", "community")
        cases = [
            (
                "vaillant_vrc700_sw0614_hmu00_sw0904_xuniverse.json",
                1,
                1,
                21.0,
                PRESET_MANUAL,
            ),
            (
                "vaillant_vrc700_sw0110_vr70_2zone.json",
                2,
                2,
                22.0,
                PRESET_COMFORT,
            ),
        ]

        def _load_fixture_json(path: str) -> dict[str, Any]:
            with open(path, encoding="utf-8") as fp:
                return json.load(fp)

        for filename, zones, test_zone, expected_target, expected_preset in cases:
            with self.subTest(fixture=filename, zone=test_zone):
                dump = _load_fixture_json(os.path.join(fixtures_dir, filename))

                hass = MagicMock()
                registered_services: dict[str, Any] = {}
                hass.services.has_service = MagicMock(return_value=False)
                hass.services.async_register = MagicMock(
                    side_effect=lambda _d, name, handler, _reg=registered_services, **_kw: (
                        _reg.__setitem__(name, handler)
                    )
                )

                entry = _make_vrc700_entry(zones=zones)
                coord = SaunierGeniaCoordinator(hass, entry)
                coord._last_telemetry_time = 1000000000.0
                hass.data = {DOMAIN: {entry.entry_id: coord}}

                # Replay every broadcast and 700 message from the real hardware dump
                for circ_key in ("broadcast", "700"):
                    for msg_name, payload in dump["values"].get(circ_key, {}).items():
                        coord._async_on_mqtt_message(
                            MagicMock(
                                topic=f"ebusd/{circ_key}/{msg_name}",
                                payload=json.dumps(payload),
                                retain=False,
                            )
                        )

                clims: list[Any] = []
                await climate.async_setup_entry(hass, entry, clims.extend)
                clim = clims[test_zone - 1]

                self.assertFalse(coord.is_cooling_active(test_zone))
                self.assertEqual(clim.hvac_mode, HVACMode.HEAT)
                self.assertEqual(clim.preset_mode, expected_preset)
                self.assertEqual(clim.target_temperature, expected_target)

                # Calling quick_veto must trigger HEATING quick veto, NOT cooling quick veto
                _async_register_services(hass)
                published: list[tuple[str, str]] = []

                async def _fake_pub(
                    _h: Any,
                    topic: str,
                    payload: str,
                    _out: list[tuple[str, str]] = published,
                    **_kw: Any,
                ) -> None:
                    _out.append((topic, payload))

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
                    patch.object(
                        coord, "_async_save_heating_veto_state", new=AsyncMock()
                    ),
                ):
                    call = MagicMock()
                    call.data = {
                        "zone": test_zone,
                        "temperature": 23.5,
                        "duration": 2.0,
                        "entry_id": entry.entry_id,
                    }
                    await registered_services[SERVICE_QUICK_VETO](call)

                z_prefix = f"Z{test_zone}"
                self.assertEqual(
                    published,
                    [
                        (f"ebusd/700/{z_prefix}QuickVetoTemp/set", "23.5"),
                        (f"ebusd/700/{z_prefix}SFMode/set", "veto"),
                    ],
                )
                self.assertFalse(coord.is_cooling_quick_veto_active(test_zone))

    async def test_vrc700_vs_vrc720_hwc_and_holiday_max_ranges(self) -> None:
        """VRC 700 permits HwcTempDesired up to 70 °C and HolidayTemp up to 30 °C; VRC 720 stays at 68 °C / 24 °C."""
        from custom_components.arotherm_genia_ebusd.const import (
            SERVICE_FORCE_DHW_BOOST,
            SERVICE_SET_HOLIDAY_MODE,
        )

        hass = MagicMock()
        registered_services: dict[str, Any] = {}
        hass.services.has_service = MagicMock(return_value=False)
        hass.services.async_register = MagicMock(
            side_effect=lambda _d, name, handler, **_kw: (
                registered_services.__setitem__(name, handler)
            )
        )

        import time

        entry_700 = _make_vrc700_entry(zones=1)
        entry_700.entry_id = "range_700"
        coord_700 = SaunierGeniaCoordinator(hass, entry_700)
        coord_700._last_telemetry_time = time.monotonic()
        _push_700(coord_700, "HwcTempDesired", {"value": 50.0})

        entry_720 = _make_vrc700_entry(zones=1)
        entry_720.entry_id = "range_720"
        entry_720.data = {
            **entry_720.data,
            CONF_CONTROLLER_FAMILY: CONTROLLER_FAMILY_VRC720,
        }
        coord_720 = SaunierGeniaCoordinator(hass, entry_720)
        coord_720._last_telemetry_time = time.monotonic()
        coord_720._state[(CIRCUIT_BASS3, "HwcTempDesired")] = {"value": 50.0}

        hass.data = {
            DOMAIN: {
                entry_700.entry_id: coord_700,
                entry_720.entry_id: coord_720,
            }
        }

        nums_700: list[Any] = []
        await number.async_setup_entry(hass, entry_700, nums_700.extend)
        by_key_700 = {
            e.entity_description.key: e
            for e in nums_700
            if hasattr(e, "entity_description")
        }
        self.assertEqual(by_key_700["hwc_temp_desired"].native_max_value, 70.0)
        self.assertEqual(by_key_700["holiday_temp"].native_max_value, 30.0)

        wh_700: list[Any] = []
        await water_heater.async_setup_entry(hass, entry_700, wh_700.extend)
        self.assertEqual(wh_700[0]._attr_max_temp, 70.0)

        nums_720: list[Any] = []
        await number.async_setup_entry(hass, entry_720, nums_720.extend)
        by_key_720 = {
            e.entity_description.key: e
            for e in nums_720
            if hasattr(e, "entity_description")
        }
        self.assertEqual(by_key_720["hwc_temp_desired"].native_max_value, 68.0)
        self.assertEqual(by_key_720["holiday_temp"].native_max_value, 24.0)

        wh_720: list[Any] = []
        await water_heater.async_setup_entry(hass, entry_720, wh_720.extend)
        self.assertEqual(wh_720[0]._attr_max_temp, 68.0)

        # Service-level validation enforces profile-specific ceilings
        _async_register_services(hass)
        coord_700.async_trigger_dhw_boost = AsyncMock()
        coord_720.async_trigger_dhw_boost = AsyncMock()
        coord_700.async_activate_holiday_mode = AsyncMock()
        coord_720.async_activate_holiday_mode = AsyncMock()

        # VRC 700 accepts 70.0 °C boost and 28.0 °C holiday
        await registered_services[SERVICE_FORCE_DHW_BOOST](
            MagicMock(data={"boost_temp": 70.0, "entry_id": entry_700.entry_id})
        )
        coord_700.async_trigger_dhw_boost.assert_awaited_once_with(
            override_boost_temp=70.0
        )
        await registered_services[SERVICE_SET_HOLIDAY_MODE](
            MagicMock(data={"temperature": 28.0, "entry_id": entry_700.entry_id})
        )
        coord_700.async_activate_holiday_mode.assert_awaited_once()

        # VRC 720 rejects > 68.0 °C boost and > 24.0 °C holiday
        with self.assertRaises(HomeAssistantError):
            await registered_services[SERVICE_FORCE_DHW_BOOST](
                MagicMock(data={"boost_temp": 69.0, "entry_id": entry_720.entry_id})
            )
        coord_720.async_trigger_dhw_boost.assert_not_awaited()

        with self.assertRaises(HomeAssistantError):
            await registered_services[SERVICE_SET_HOLIDAY_MODE](
                MagicMock(data={"temperature": 26.0, "entry_id": entry_720.entry_id})
            )
        coord_720.async_activate_holiday_mode.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
