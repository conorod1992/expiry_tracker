"""Automatic recovery for a temporarily unavailable Reminders backend."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_USE_REMINDERS, SIGNAL_UPDATED
from .helpers import get_manager
from .notifications import delivery_status
from .reminders import (
    CLEANUP_ON_READY,
    ReminderBackend,
    async_cleanup_reminders,
    async_setup_reminders,
    reminders_available,
)

_ACTIVE_DATA_KEY = "expiry_tracker_reminders_active"
_BACKEND_DATA_KEY = "expiry_tracker_reminders_backend"
_RECOVERY_INTERVAL = timedelta(minutes=5)


async def async_recover_reminders(hass: HomeAssistant, entry: Any) -> bool:
    """Recover or clean up Reminders according to the current configuration."""
    use_reminders = entry.options.get(CONF_USE_REMINDERS, False)
    backend = hass.data.get(_BACKEND_DATA_KEY)

    if not use_reminders:
        if not isinstance(backend, ReminderBackend):
            hass.data[_ACTIVE_DATA_KEY] = False
            if hass.data.get(CLEANUP_ON_READY) and reminders_available(hass):
                await async_setup_reminders(hass, entry, get_manager(hass))
                return not hass.data.get(CLEANUP_ON_READY) and _BACKEND_DATA_KEY not in hass.data
            return True
        return await async_cleanup_reminders(hass)

    if (
        hass.data.get(_ACTIVE_DATA_KEY)
        and isinstance(backend, ReminderBackend)
        and not backend.needs_recovery
    ):
        healthy = await backend.async_healthy()
        if not backend.current:
            return False
        if healthy:
            return True
        hass.data[_ACTIVE_DATA_KEY] = False
        backend.manager.set_change_listener(None)
        return False

    if not isinstance(backend, ReminderBackend):
        unsubscribe = await async_setup_reminders(hass, entry, get_manager(hass))
        if unsubscribe is not None:
            entry.async_on_unload(unsubscribe)
        return bool(hass.data.get(_ACTIVE_DATA_KEY))

    return await backend.async_activate()


def async_setup_reminder_recovery(hass: HomeAssistant, entry: Any) -> CALLBACK_TYPE:
    """Periodically restore or clean up Reminders according to configuration."""

    manager = entry.runtime_data
    previous = delivery_status(hass)

    async def scheduled(_now: datetime) -> None:
        nonlocal previous
        # Never hand over an item while its native send is in flight.
        async with manager.delivery_lock:
            if not manager.active:
                return
            await async_recover_reminders(hass, entry)
            if manager.active and (current := delivery_status(hass)) != previous:
                previous = current
                async_dispatcher_send(hass, SIGNAL_UPDATED)

    return async_track_time_interval(hass, scheduled, _RECOVERY_INTERVAL)
