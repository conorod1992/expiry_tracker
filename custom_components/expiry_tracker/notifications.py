"""Quiet notification/escalation scheduler using normal HA notify services."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .calculations import AttentionStage, ExpiryState, ExpiryStatus, calculate_state
from .const import CONF_NOTIFICATION_SERVICE, CONF_NOTIFICATION_TARGET
from .helpers import get_entry, get_manager, local_today, valid_notify_service
from .manager import ExpiryTrackerManager
from .models import ExpiryItem, ItemNotFoundError
from .reminders import ReminderBackend, reminders_available, uses_reminders

_LOGGER = logging.getLogger(__name__)


def _notification_timestamp(value: str | None) -> datetime | None:
    """Parse a stored notification timestamp without breaking the delivery loop."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _stage_notifications_enabled(item: ExpiryItem, stage: AttentionStage | None) -> bool:
    """Return whether delivery is enabled for the current attention stage."""
    if stage is AttentionStage.ACTIONABLE:
        return item.notify_actionable
    if stage is AttentionStage.URGENT:
        return item.notify_urgent
    if stage is AttentionStage.EXPIRY:
        return item.notify_expiry
    return False


def _current_event(item: ExpiryItem, status: ExpiryStatus, days: int) -> str | None:
    """Return only the most relevant milestone for the item's current state."""
    if days == 0:
        return "expiry" if item.notify_expiry else None
    if status is ExpiryStatus.EXPIRED:
        return "expiry" if item.notify_expiry else None
    if status is ExpiryStatus.URGENT:
        return "urgent" if item.notify_urgent else None
    if status is ExpiryStatus.ACTIONABLE:
        return "actionable" if item.notify_actionable else None
    if status is ExpiryStatus.WARNING:
        crossed = [threshold for threshold in item.warning_thresholds if 0 <= days <= threshold]
        return f"warning_{min(crossed)}" if crossed else None
    return None


def _target_available(hass: HomeAssistant, target: str) -> bool:
    """A new notify entity can have an unknown state until its first message."""
    if not target.startswith("notify."):
        return False
    state = hass.states.get(target)
    return state is not None and state.state != STATE_UNAVAILABLE


def native_status(hass: HomeAssistant) -> str:
    """Expose readiness, never the configured destination, to the panel."""
    entry = get_entry(hass)
    configured = entry.options.get(CONF_NOTIFICATION_SERVICE, "").strip()
    if not configured:
        return "unconfigured"
    if not valid_notify_service(configured) or not hass.services.has_service(
        *configured.split(".", 1)
    ):
        return "unavailable"
    if configured == "notify.send_message":
        target = entry.options.get(CONF_NOTIFICATION_TARGET, "").strip()
        if not target:
            return "missing_target"
        if not _target_available(hass, target):
            return "target_unavailable"
    return "failed" if entry.runtime_data.delivery_error else "ready"


def delivery_status(hass: HomeAssistant) -> dict[str, bool | str | int]:
    """Non-sensitive delivery capabilities used for status and change detection."""
    backend = hass.data.get("expiry_tracker_reminders_backend")
    available = reminders_available(hass)
    active = bool(available and hass.data.get("expiry_tracker_reminders_active"))
    return {
        "reminders_available": available,
        "reminders_active": active,
        "reminders_failed": len(backend.failed_ids) if isinstance(backend, ReminderBackend) else 0,
        "cleanup_pending": isinstance(backend, ReminderBackend) and backend.cleanup_pending,
        "delivery_backend": "reminders" if active else "native",
        "native_status": native_status(hass),
    }


async def _send(hass: HomeAssistant, service: str, target: str, title: str, message: str) -> None:
    data = {"title": title, "message": message}
    if service == "send_message":
        # Core can log a missing entity and return normally. Never turn that
        # into a delivery receipt, even if the target vanished during a sweep.
        if not _target_available(hass, target):
            raise ValueError("The configured notify entity is not available")
        data["entity_id"] = target
    elif target:
        data["target"] = target
    await hass.services.async_call("notify", service, data, blocking=True)


async def async_test_notification(hass: HomeAssistant) -> None:
    """Send only a fixed test message to the saved destination."""
    entry = get_entry(hass)
    if native_status(hass) not in {"ready", "failed"}:
        raise ValueError("Configure an available notify action and target in Options first.")
    service = entry.options[CONF_NOTIFICATION_SERVICE].strip().split(".", 1)[1]
    try:
        await _send(
            hass,
            service,
            entry.options.get(CONF_NOTIFICATION_TARGET, "").strip(),
            "Expiry Tracker",
            "Test notification from Expiry Tracker. No item was changed.",
        )
    except Exception as err:
        entry.runtime_data.set_delivery_error(True)
        raise ValueError("Test delivery failed. Check the notify action and target.") from err
    entry.runtime_data.set_delivery_error(False)


def _due_event(item: ExpiryItem, state: ExpiryState, now: datetime) -> str | None:
    current = _current_event(item, state.status, state.days_until_expiry)
    if state.acknowledged:
        return None
    # A disabled transition must not swallow a separately requested warning
    # on the very same date. Never replay older thresholds for a later stage.
    if current is None and state.days_until_expiry in item.warning_thresholds:
        current = f"warning_{state.days_until_expiry}"
    ledger = item.last_notifications or {}
    if current and current not in ledger:
        return current
    if not (
        item.require_acknowledgement
        and item.repeat_until_acknowledged
        and state.requires_attention
        and _stage_notifications_enabled(item, state.attention_stage)
    ):
        return None
    stage = state.attention_stage
    if stage is None:
        return None
    times = [
        stamp
        for key in ("attention_repeat", stage.value)
        if (stamp := _notification_timestamp(ledger.get(key))) is not None
    ]
    if not times or now - max(times) >= timedelta(hours=item.repeat_interval_hours):
        return "attention_repeat"
    return None


async def async_process_notifications(hass: HomeAssistant) -> None:
    """Serialize sweeps without holding the manager write lock during network I/O."""
    entries = hass.config_entries.async_entries("expiry_tracker")
    if not entries:
        return
    entry = entries[0]
    configured = entry.options.get(CONF_NOTIFICATION_SERVICE, "").strip()
    if not valid_notify_service(configured):
        return
    manager = get_manager(hass)
    if manager.delivery_lock.locked():
        return
    async with manager.delivery_lock:
        target = entry.options.get(CONF_NOTIFICATION_TARGET, "").strip()
        service = configured.split(".", 1)[1]
        if service == "send_message" and not _target_available(hass, target):
            return
        now = datetime.now(UTC)
        today = local_today()
        receipts: list[tuple[ExpiryItem, str, str]] = []
        failed = attempted = False
        for snapshot in manager.list_items():
            if not manager.active:
                break
            try:
                item = manager.get_item(snapshot.id)
            except ItemNotFoundError:
                continue
            if not item.enabled or item.closed or uses_reminders(hass, item.id):
                continue
            state = calculate_state(item, today)
            event_key = _due_event(item, state, now)
            if not event_key:
                continue
            attempted = True
            if event_key == "expiry":
                summary = (
                    f"{item.name} expires today."
                    if state.days_until_expiry == 0
                    else f"{item.name} is expired."
                )
            elif event_key.startswith("warning_"):
                summary = f"{item.name} is nearing its expiry."
            else:
                summary = f"{item.name} is {state.status.value}."
            try:
                await _send(
                    hass,
                    service,
                    target,
                    f"Expiry Tracker: {item.name}",
                    f"{summary} Expiry: {item.expiry_date.isoformat()} ({state.days_until_expiry} days).",
                )
            except Exception:
                failed = True
                _LOGGER.warning(
                    "Could not deliver Expiry Tracker notification %s for item %s",
                    event_key,
                    item.id,
                    exc_info=True,
                )
                continue
            if not manager.active:
                return
            receipts.append((item, event_key, now.isoformat().replace("+00:00", "Z")))
            if len(receipts) >= 25:
                await manager.async_record_notifications(receipts)
                receipts.clear()
        if receipts and manager.active:
            await manager.async_record_notifications(receipts)
        if attempted:
            manager.set_delivery_error(failed)


def async_setup_notifications(
    hass: HomeAssistant, entry: ConfigEntry[ExpiryTrackerManager]
) -> CALLBACK_TYPE:
    manager = entry.runtime_data

    running: set[asyncio.Task[object]] = set()

    async def scheduled(now: datetime | None = None) -> None:
        if not manager.active or getattr(entry, "runtime_data", None) is not manager:
            return
        current = asyncio.current_task()
        assert current is not None
        running.add(current)
        try:
            await async_process_notifications(hass)
        finally:
            running.discard(current)

    hass.async_create_task(scheduled(), "expiry_tracker_initial_notifications")
    unsubscribe = async_track_time_interval(hass, scheduled, timedelta(hours=1))

    @callback
    def stop() -> None:
        manager.active = False
        unsubscribe()
        for task in running:
            if task is not asyncio.current_task():
                task.cancel()

    return stop
