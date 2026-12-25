"""Calendar platform for Saunier Duval / Vaillant eBUS weekly schedules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ENABLE_SCHEDULE_CALENDARS,
    DEFAULT_ENABLE_SCHEDULE_CALENDARS,
    DEVICE_CLIMATE_CONTROLLER,
    DOMAIN,
    WEEKDAYS_LIST,
)
from .controller_profiles import get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator
from .entity import SaunierGeniaEntity
from .time_programs import get_schedule_backend


@dataclass(frozen=True, kw_only=True)
class ScheduleCalendarSpec:
    """Declarative specification for a read-only weekly schedule calendar."""

    translation_key: str
    timer_prefix: str
    default_summary: str
    enabled_default: bool = True
    min_zone: int = 1


SCHEDULE_CALENDARS: tuple[ScheduleCalendarSpec, ...] = (
    ScheduleCalendarSpec(
        translation_key="z1_schedule_calendar",
        timer_prefix="Z1Timer",
        default_summary="Zone 1 Heating",
        enabled_default=True,
    ),
    ScheduleCalendarSpec(
        translation_key="hwc_schedule_calendar",
        timer_prefix="HwcTimer",
        default_summary="Domestic Hot Water (DHW)",
        enabled_default=True,
    ),
    ScheduleCalendarSpec(
        translation_key="cooling_schedule_calendar",
        timer_prefix="CoolingTimer",
        default_summary="Zone 1 Cooling",
        enabled_default=True,
    ),
    ScheduleCalendarSpec(
        translation_key="circulation_schedule_calendar",
        timer_prefix="CirculationTimer",
        default_summary="DHW Circulation",
        enabled_default=False,
    ),
    ScheduleCalendarSpec(
        translation_key="silent_mode_schedule_calendar",
        timer_prefix="SilentTimer",
        default_summary="Silent Mode",
        enabled_default=False,
    ),
    ScheduleCalendarSpec(
        translation_key="z2_schedule_calendar",
        timer_prefix="Z2Timer",
        default_summary="Zone 2 Heating",
        enabled_default=True,
        min_zone=2,
    ),
    ScheduleCalendarSpec(
        translation_key="z2_cooling_schedule_calendar",
        timer_prefix="Z2CoolingTimer",
        default_summary="Zone 2 Cooling",
        enabled_default=True,
        min_zone=2,
    ),
    ScheduleCalendarSpec(
        translation_key="z3_schedule_calendar",
        timer_prefix="Z3Timer",
        default_summary="Zone 3 Heating",
        enabled_default=True,
        min_zone=3,
    ),
    ScheduleCalendarSpec(
        translation_key="z3_cooling_schedule_calendar",
        timer_prefix="Z3CoolingTimer",
        default_summary="Zone 3 Cooling",
        enabled_default=True,
        min_zone=3,
    ),
)

DEFAULT_ENABLED_CALENDAR_SUFFIXES: tuple[str, ...] = tuple(
    f"_calendar_{spec.timer_prefix.lower()}"
    for spec in SCHEDULE_CALENDARS
    if spec.enabled_default
)
ALL_CALENDAR_SUFFIXES: tuple[str, ...] = tuple(
    f"_calendar_{spec.timer_prefix.lower()}" for spec in SCHEDULE_CALENDARS
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up read-only weekly schedule calendar entities."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    profile = get_coordinator_profile(coordinator)
    if not profile.has_weekly_schedule_backend:
        return
    active_zones = getattr(coordinator, "heating_circuits", 1)
    calendars_enabled = bool(
        entry.options.get(
            CONF_ENABLE_SCHEDULE_CALENDARS, DEFAULT_ENABLE_SCHEDULE_CALENDARS
        )
    )
    async_add_entities(
        SaunierGeniaScheduleCalendar(
            coordinator,
            spec,
            enabled_default=spec.enabled_default and calendars_enabled,
        )
        for spec in SCHEDULE_CALENDARS
        if spec.min_zone <= active_zones
    )


class SaunierGeniaScheduleCalendar(SaunierGeniaEntity, CalendarEntity):
    """Read-only calendar projecting a controller weekly schedule onto HA Calendar."""

    def __init__(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: ScheduleCalendarSpec,
        *,
        enabled_default: bool,
    ) -> None:
        """Initialize the weekly schedule calendar entity."""
        schedule_backend = get_schedule_backend(coordinator)
        subs = schedule_backend.subscriptions(spec.timer_prefix)

        super().__init__(
            coordinator=coordinator,
            device_key=DEVICE_CLIMATE_CONTROLLER,
            translation_key=spec.translation_key,
            subscriptions=subs,
            unique_id_suffix=f"calendar_{spec.timer_prefix.lower()}",
        )
        self._spec = spec
        self._schedule_backend = schedule_backend
        self._attr_entity_registry_enabled_default = enabled_default

    def _build_events_for_range(
        self, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Project recurring weekly slots onto [start_date, end_date)."""
        if end_date <= start_date:
            return []

        tz = dt_util.get_default_time_zone()
        start_local = dt_util.as_local(start_date)
        end_local = dt_util.as_local(end_date)

        base_summary = str(getattr(self, "name", None) or self._spec.default_summary)
        events: list[CalendarEvent] = []

        cursor_date = start_local.date() - timedelta(days=1)
        last_date = end_local.date() + timedelta(days=1)

        while cursor_date <= last_date:
            day_name = WEEKDAYS_LIST[cursor_date.weekday()]
            windows = self._schedule_backend.read_calendar_day_windows(
                self.coordinator, self._spec.timer_prefix, day_name
            )
            for fh_i, fm_i, th_i, tm_i, temp_val in windows:
                ev_start = datetime(
                    cursor_date.year,
                    cursor_date.month,
                    cursor_date.day,
                    fh_i,
                    fm_i,
                    tzinfo=tz,
                )
                if th_i == 24:
                    next_day = cursor_date + timedelta(days=1)
                    ev_end = datetime(
                        next_day.year,
                        next_day.month,
                        next_day.day,
                        0,
                        0,
                        tzinfo=tz,
                    )
                else:
                    ev_end = datetime(
                        cursor_date.year,
                        cursor_date.month,
                        cursor_date.day,
                        th_i,
                        tm_i,
                        tzinfo=tz,
                    )

                if ev_end > start_local and ev_start < end_local:
                    summary = (
                        f"{base_summary} ({temp_val:.1f} °C)"
                        if temp_val is not None
                        else base_summary
                    )
                    events.append(
                        CalendarEvent(
                            start=ev_start,
                            end=ev_end,
                            summary=summary,
                        )
                    )

            cursor_date += timedelta(days=1)

        events.sort(key=lambda ev: (ev.start, ev.end))
        return events

    @property
    def event(self) -> CalendarEvent | None:
        """Return the currently active slot or the next upcoming slot within 7 days."""
        now = dt_util.now()
        upcoming = self._build_events_for_range(now, now + timedelta(days=8))
        for ev in upcoming:
            if isinstance(ev.end, datetime) and ev.end > now:
                return ev
        return None

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return calendar events within the requested datetime window."""
        return self._build_events_for_range(start_date, end_date)
