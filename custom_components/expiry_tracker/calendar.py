"""Collection calendar projection for expiry dates."""

from datetime import date, datetime, time, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import SIGNAL_UPDATED
from .helpers import local_today
from .manager import ExpiryTrackerManager
from .models import ExpiryItem


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[ExpiryTrackerManager],
    async_add_entities: AddEntitiesCallback,
) -> None:
    entity = ExpiryTrackerCalendar(entry.runtime_data)
    async_add_entities([entity])

    @callback
    def update() -> None:
        if entity.hass is not None:
            entity.async_write_ha_state()

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_UPDATED, update))


class ExpiryTrackerCalendar(CalendarEntity):
    _attr_has_entity_name = True
    _attr_name = "Expiries"
    _attr_unique_id = "expiry_tracker_calendar"
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, manager: ExpiryTrackerManager) -> None:
        self._manager = manager

    @staticmethod
    def _event(item: ExpiryItem) -> CalendarEvent:
        return CalendarEvent(
            start=item.expiry_date,
            end=item.expiry_date + timedelta(days=1),
            summary=f"{item.name} expires",
            description=f"Expiry Tracker category: {item.category}",
            uid=f"expiry:{item.id}:{item.expiry_date.isoformat()}",
            recurrence_id=item.expiry_date.isoformat(),
        )

    @property
    def event(self) -> CalendarEvent | None:
        rows = [
            item
            for item in self._manager.list_items()
            if item.enabled and not item.closed and local_today() <= item.expiry_date < date.max
        ]
        return self._event(min(rows, key=lambda item: item.expiry_date)) if rows else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        if start_date >= end_date:
            return []
        start, end = dt_util.as_local(start_date), dt_util.as_local(end_date)

        # Each expiry spans two consecutive local midnights. The end of the
        # requested interval is exclusive, including on 23- and 25-hour days.
        def overlaps(day: date) -> bool:
            if day == date.max:
                return False
            event_start = datetime.combine(day, time.min, tzinfo=start.tzinfo)
            event_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=start.tzinfo)
            return event_start < end and start < event_end

        items = sorted(
            (
                item
                for item in self._manager.list_items()
                if item.enabled and not item.closed and overlaps(item.expiry_date)
            ),
            key=lambda item: (item.expiry_date, item.name.casefold(), item.id),
        )
        return [self._event(item) for item in items]
