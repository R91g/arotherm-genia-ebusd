"""DateTime platform for Saunier Duval MiPro Sense (Holiday / Away Mode & Manual Cooling Windows)."""

from __future__ import annotations

import asyncio
from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CIRCUIT_BASS3, DEVICE_CLIMATE_CONTROLLER, DOMAIN
from .controller_profiles import (
    get_coordinator_profile,
    parse_controller_date_message,
)
from .coordinator import SaunierGeniaCoordinator, async_write_parameter_or_raise
from .entity import SaunierGeniaEntity


def _to_local_aware(value: datetime) -> datetime:
    """Return a timezone-aware local datetime, attaching default TZ if naive."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_local(value)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Saunier Duval MiPro Sense DateTime entities."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    profile = get_coordinator_profile(coordinator)

    entities: list[DateTimeEntity] = [
        SaunierGeniaHolidayStartDateTime(coordinator),
        SaunierGeniaHolidayEndDateTime(coordinator),
    ]
    if profile.has_cooling_date_lock:
        entities.extend(
            [
                SaunierGeniaCoolingStartDateTime(coordinator),
                SaunierGeniaCoolingEndDateTime(coordinator),
            ]
        )
    async_add_entities(entities)


class SaunierGeniaHolidayStartDateTime(SaunierGeniaEntity, DateTimeEntity):
    """DateTime entity for Holiday / Away Mode Start Date and Time."""

    _attr_entity_category = EntityCategory.CONFIG
    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Holiday Start DateTime entity."""
        profile = get_coordinator_profile(coordinator)
        subscriptions = [
            (CIRCUIT_BASS3, profile.holiday_start_message),
            (CIRCUIT_BASS3, "Z1Status"),
        ]
        if profile.has_holiday_time_registers:
            subscriptions.append((CIRCUIT_BASS3, "HolidayStartTime"))
        else:
            subscriptions.append((CIRCUIT_BASS3, profile.holiday_end_message))
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="holiday_start_datetime",
            subscriptions=subscriptions,
            unique_id_suffix="datetime_bass3_holiday_start",
        )
        self._write_lock = asyncio.Lock()

    @property
    def native_value(self) -> datetime | None:
        """Return the current holiday start datetime or preselected buffer.

        Returns None when the bus holds an inactive sentinel (year <= 2015, or expired
        range on date-only controllers) and no preselected buffer exists, so Home
        Assistant shows 'Unknown'. Year == 2099 (open-ended) is shown normally.
        """
        profile = get_coordinator_profile(self.coordinator)
        parsed = parse_controller_date_message(
            self.coordinator.get_message(CIRCUIT_BASS3, profile.holiday_start_message)
        )

        if parsed is not None:
            day, month, full_year = parsed
            if full_year <= 2015:
                return self.coordinator.preselected_holiday_start_datetime
            if not profile.has_holiday_time_registers:
                end_parts = parse_controller_date_message(
                    self.coordinator.get_message(
                        CIRCUIT_BASS3, profile.holiday_end_message
                    )
                )
                if end_parts is not None:
                    ed, em, ey = end_parts
                    try:
                        if ey <= 2015 or (
                            ey != 2099
                            and datetime(ey, em, ed).date() < dt_util.now().date()
                        ):
                            return self.coordinator.preselected_holiday_start_datetime
                    except ValueError:
                        return self.coordinator.preselected_holiday_start_datetime
            time_msg = (
                self.coordinator.get_message(CIRCUIT_BASS3, "HolidayStartTime")
                if profile.has_holiday_time_registers
                else None
            )
            h = time_msg.get("hours", 0) if time_msg else 0
            m = time_msg.get("minutes", 0) if time_msg else 0
            s = time_msg.get("seconds", 0) if time_msg else 0
            try:
                tz = dt_util.get_default_time_zone()
                return datetime(
                    full_year, month, day, int(h), int(m), int(s), tzinfo=tz
                )
            except (ValueError, TypeError):
                pass

        return self.coordinator.preselected_holiday_start_datetime

    async def async_set_value(self, value: datetime) -> None:
        """Set new holiday start date (and time when supported by controller profile)."""
        async with self._write_lock:
            profile = get_coordinator_profile(self.coordinator)
            loc_val = _to_local_aware(value)
            date_str = profile.format_holiday_date_payload(
                loc_val.day, loc_val.month, loc_val.year
            )

            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                profile.holiday_start_message,
                date_str,
            )
            if profile.has_holiday_time_registers:
                time_str = (
                    f"{loc_val.hour:02d};{loc_val.minute:02d};{loc_val.second:02d}"
                )
                await asyncio.sleep(0.4)
                await async_write_parameter_or_raise(
                    self.coordinator, CIRCUIT_BASS3, "HolidayStartTime", time_str
                )
            self.coordinator.preselected_holiday_start_datetime = loc_val


class SaunierGeniaHolidayEndDateTime(SaunierGeniaEntity, DateTimeEntity):
    """DateTime entity for Holiday / Away Mode End Date and Time."""

    _attr_entity_category = EntityCategory.CONFIG
    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Holiday End DateTime entity."""
        profile = get_coordinator_profile(coordinator)
        subscriptions = [
            (CIRCUIT_BASS3, profile.holiday_end_message),
            (CIRCUIT_BASS3, "Z1Status"),
        ]
        if profile.has_holiday_time_registers:
            subscriptions.append((CIRCUIT_BASS3, "HolidayEndTime"))
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="holiday_end_datetime",
            subscriptions=subscriptions,
            unique_id_suffix="datetime_bass3_holiday_end",
        )
        self._write_lock = asyncio.Lock()

    @property
    def native_value(self) -> datetime | None:
        """Return the current holiday end datetime or preselected buffer.

        Returns None when the bus holds an inactive sentinel (year <= 2015, or expired
        range on date-only controllers) and no preselected buffer exists, so Home
        Assistant shows 'Unknown'. Year == 2099 (open-ended) is shown normally.
        """
        profile = get_coordinator_profile(self.coordinator)
        parsed = parse_controller_date_message(
            self.coordinator.get_message(CIRCUIT_BASS3, profile.holiday_end_message)
        )

        if parsed is not None:
            day, month, full_year = parsed
            if full_year <= 2015:
                return self.coordinator.preselected_holiday_end_datetime
            if not profile.has_holiday_time_registers and full_year != 2099:
                try:
                    if datetime(full_year, month, day).date() < dt_util.now().date():
                        return self.coordinator.preselected_holiday_end_datetime
                except ValueError:
                    return self.coordinator.preselected_holiday_end_datetime
            time_msg = (
                self.coordinator.get_message(CIRCUIT_BASS3, "HolidayEndTime")
                if profile.has_holiday_time_registers
                else None
            )
            h = time_msg.get("hours", 23) if time_msg else 23
            m = time_msg.get("minutes", 59) if time_msg else 59
            s = time_msg.get("seconds", 59) if time_msg else 59
            try:
                tz = dt_util.get_default_time_zone()
                return datetime(
                    full_year, month, day, int(h), int(m), int(s), tzinfo=tz
                )
            except (ValueError, TypeError):
                pass

        return self.coordinator.preselected_holiday_end_datetime

    async def async_set_value(self, value: datetime) -> None:
        """Set new holiday end date (and time when supported by controller profile)."""
        async with self._write_lock:
            profile = get_coordinator_profile(self.coordinator)
            loc_val = _to_local_aware(value)
            date_str = profile.format_holiday_date_payload(
                loc_val.day, loc_val.month, loc_val.year
            )

            await async_write_parameter_or_raise(
                self.coordinator,
                CIRCUIT_BASS3,
                profile.holiday_end_message,
                date_str,
            )
            if profile.has_holiday_time_registers:
                time_str = (
                    f"{loc_val.hour:02d};{loc_val.minute:02d};{loc_val.second:02d}"
                )
                await asyncio.sleep(0.4)
                await async_write_parameter_or_raise(
                    self.coordinator, CIRCUIT_BASS3, "HolidayEndTime", time_str
                )
            self.coordinator.preselected_holiday_end_datetime = loc_val


class SaunierGeniaCoolingStartDateTime(SaunierGeniaEntity, DateTimeEntity):
    """DateTime entity for Cooling Season Start Date (Lock 1)."""

    _attr_entity_category = EntityCategory.CONFIG
    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Cooling Start DateTime entity."""
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="cooling_start_datetime",
            subscriptions=[
                (CIRCUIT_BASS3, "CoolingStartDate"),
            ],
            unique_id_suffix="datetime_bass3_cooling_start",
        )

    @property
    def native_value(self) -> datetime | None:
        """Return the cooling start date.

        Returns None when the bus holds the inactive sentinel (year == 19),
        so Home Assistant shows 'Unknown'. Year == 99 is shown normally.
        """
        date_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingStartDate")
        if date_msg:
            day = date_msg.get("day")
            month = date_msg.get("month")
            year = date_msg.get("year")
            if (
                isinstance(day, int)
                and isinstance(month, int)
                and isinstance(year, int)
            ):
                if year == 19:
                    return None
                try:
                    tz = dt_util.get_default_time_zone()
                    return datetime(2000 + year, month, day, 0, 0, 0, tzinfo=tz)
                except (ValueError, TypeError):
                    pass

        return None

    async def async_set_value(self, value: datetime) -> None:
        """Set new cooling season start date."""
        loc_val = _to_local_aware(value)
        date_str = f"{loc_val.day:02d};{loc_val.month:02d};{loc_val.year % 100:02d}"
        await async_write_parameter_or_raise(
            self.coordinator, CIRCUIT_BASS3, "CoolingStartDate", date_str
        )
        self.coordinator.set_custom_cooling_start_date(date_str)


class SaunierGeniaCoolingEndDateTime(SaunierGeniaEntity, DateTimeEntity):
    """DateTime entity for Cooling Season End Date (Lock 1)."""

    _attr_entity_category = EntityCategory.CONFIG
    _gate_availability_on_ebus = True

    def __init__(self, coordinator: SaunierGeniaCoordinator) -> None:
        """Initialize the Cooling End DateTime entity."""
        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key="cooling_end_datetime",
            subscriptions=[
                (CIRCUIT_BASS3, "CoolingEndDate"),
            ],
            unique_id_suffix="datetime_bass3_cooling_end",
        )

    @property
    def native_value(self) -> datetime | None:
        """Return the cooling end date.

        Returns None when the bus holds the inactive sentinel (year == 19),
        so Home Assistant shows 'Unknown'. Year == 99 (indefinite) is
        shown normally.
        """
        date_msg = self.coordinator.get_message(CIRCUIT_BASS3, "CoolingEndDate")
        if date_msg:
            day = date_msg.get("day")
            month = date_msg.get("month")
            year = date_msg.get("year")
            if (
                isinstance(day, int)
                and isinstance(month, int)
                and isinstance(year, int)
            ):
                if year == 19:
                    return None
                try:
                    tz = dt_util.get_default_time_zone()
                    return datetime(2000 + year, month, day, 0, 0, 0, tzinfo=tz)
                except (ValueError, TypeError):
                    pass

        return None

    async def async_set_value(self, value: datetime) -> None:
        """Set new cooling season end date."""
        loc_val = _to_local_aware(value)
        date_str = f"{loc_val.day:02d};{loc_val.month:02d};{loc_val.year % 100:02d}"
        await async_write_parameter_or_raise(
            self.coordinator, CIRCUIT_BASS3, "CoolingEndDate", date_str
        )
        self.coordinator.set_custom_cooling_end_date(date_str)
