"""Optional, service-only bridge to the Reminders integration."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant
from homeassistant.util import dt as dt_util

from .calculations import AttentionStage, calculate_state, renewal_dates, subtract_days
from .const import (
    CONF_USE_REMINDERS,
    REMINDERS_DOMAIN,
    REMINDERS_LIFECYCLE_EVENT,
    REMINDERS_SOURCE,
    RENEWAL_REQUESTED_EVENT,
)
from .helpers import local_today
from .manager import ExpiryTrackerManager
from .models import ExpiryItem, ItemNotFoundError

_LOGGER = logging.getLogger(__name__)
_SERVICES = ("create", "list", "update", "delete", "external_action")
_COMPLETED_LABELS = {
    "renew": "Renewed",
    "replace": "Replaced",
    "review": "Reviewed",
    "retest": "Re-tested",
    "reregister": "Re-registered",
    "cancel": "Cancelled",
    "check": "Checked",
}
_MAX_EXTERNAL_ACTION_LABEL = 64
_ACTIVE_DATA_KEY = "expiry_tracker_reminders_active"
_BACKEND_DATA_KEY = "expiry_tracker_reminders_backend"
CLEANUP_ON_READY = "expiry_tracker_cleanup_on_ready"


def _completion_label(item: ExpiryItem) -> str:
    if item.action_type == "custom":
        label = item.custom_action_label or "Completed"
    else:
        label = _COMPLETED_LABELS.get(item.action_type, "Renewed")
    return label[:_MAX_EXTERNAL_ACTION_LABEL].rstrip()


def _completion_action(item: ExpiryItem) -> dict[str, str]:
    return {"id": "renewed", "label": _completion_label(item)}


def _stage_notifications_enabled(item: ExpiryItem, event: str | None) -> bool:
    """Return whether an attention milestone is enabled for this item."""
    if event == AttentionStage.ACTIONABLE.value:
        return item.notify_actionable
    if event == AttentionStage.URGENT.value:
        return item.notify_urgent
    if event == AttentionStage.EXPIRY.value:
        return item.notify_expiry
    return False


def reminders_available(hass: HomeAssistant) -> bool:
    """Check the public service contract; never import Reminders internals."""
    return all(hass.services.has_service(REMINDERS_DOMAIN, service) for service in _SERVICES)


def uses_reminders(hass: HomeAssistant, item_id: str) -> bool:
    """A failed row may fall back only after any partial remote work is gone."""
    backend = hass.data.get(_BACKEND_DATA_KEY)
    if not hass.data.get(_ACTIVE_DATA_KEY):
        # A partial opt-out can leave a live remote reminder for only some items.
        return (
            isinstance(backend, ReminderBackend)
            and item_id in backend.pending_delete_ids
            and reminders_available(hass)
        )
    return reminders_available(hass) and (
        not isinstance(backend, ReminderBackend) or item_id not in backend.fallback_ids
    )


async def _owner_user_id(hass: HomeAssistant) -> str | None:
    """Resolve the single active Home Assistant owner for Reminders ownership."""
    users = await hass.auth.async_get_users()
    owners = [
        user.id for user in users if user.is_owner and user.is_active and not user.system_generated
    ]
    if len(owners) != 1:
        _LOGGER.warning(
            "Could not resolve exactly one active Home Assistant owner for Expiry Tracker Reminders"
        )
        return None
    return owners[0]


class ReminderBackend:
    """Reconciles one-time, source-owned milestone reminders."""

    def __init__(
        self, hass: HomeAssistant, manager: ExpiryTrackerManager, owner_user_id: str
    ) -> None:
        self.hass = hass
        self.manager = manager
        self.owner_user_id = owner_user_id
        self._lock = asyncio.Lock()
        self._detached = False
        self.failed_ids: set[str] = set()
        self.fallback_ids: set[str] = set()
        self.cleanup_pending = False
        self.pending_delete_ids: set[str] = set()
        self.reconciled_on: date | None = None

    def _milestones(self, item: ExpiryItem) -> dict[str, dict[str, Any]]:
        if not item.enabled or item.closed:
            return {}
        today = local_today()
        state = calculate_state(item, today)
        dates: dict[str, date] = {
            f"warning_{days}": subtract_days(item.expiry_date, days)
            for days in item.warning_thresholds
        }
        if item.notify_expiry:
            dates["expiry"] = item.expiry_date
        if item.requires_action:
            if item.notify_actionable:
                dates["actionable"] = state.actionable_date
            if item.notify_urgent:
                dates["urgent"] = state.urgent_date
        current = state.attention_stage.value if state.attention_stage else None
        enabled_current = current if _stage_notifications_enabled(item, current) else None
        result: dict[str, dict[str, Any]] = {}
        # A single local date should produce one alert. Prefer an enabled
        # attention transition to a warning, with expiry taking precedence.
        by_date = {dates[key]: key for key in ("actionable", "urgent", "expiry") if key in dates}
        for event, due_date in dates.items():
            if due_date in by_date and by_date[due_date] != event:
                continue
            if (event == current and state.acknowledged) or event in (
                item.last_notifications or {}
            ):
                continue
            if event == "actionable" and item.notify_urgent and state.urgent_date <= due_date:
                continue
            warning = event.startswith("warning_")
            passive_expiry = event == "expiry" and not item.requires_action
            if warning and (
                due_date < today or (due_date == today and enabled_current is not None)
            ):
                continue
            if not warning and not passive_expiry and due_date <= today and event != current:
                continue
            if passive_expiry and due_date < today:
                continue
            scheduled_date = today if event == current and due_date < today else due_date
            if warning or passive_expiry:
                acknowledgement_policy: str = "not_required"
                escalation: dict[str, int] | None = None
                external_actions: list[dict[str, str]] = []
            elif event == "actionable":
                acknowledgement_policy = "required"
                escalation = {
                    "initial_delay_minutes": 240,
                    "repeat_minutes": 720,
                    "max_attempts": 2,
                }
                external_actions = [_completion_action(item)]
            elif event == "urgent":
                acknowledgement_policy = "required"
                escalation = {
                    "initial_delay_minutes": 60,
                    "repeat_minutes": 240,
                    "max_attempts": 3,
                }
                external_actions = [_completion_action(item)]
            else:
                acknowledgement_policy = "required"
                escalation = {
                    "initial_delay_minutes": 30,
                    "repeat_minutes": 120,
                    "max_attempts": 5,
                }
                external_actions = [_completion_action(item)]
            result[event] = {
                "title": f"Expiry Tracker: {item.name}",
                "message": (
                    f"{item.name}: {event.replace('_', ' ')}. "
                    f"Expires {item.expiry_date.isoformat()}."
                ),
                "due": f"{scheduled_date.isoformat()} 09:00:00",
                "acknowledgement_policy": acknowledgement_policy,
                "allow_manual_completion": False,
                "escalation": escalation,
                "external_actions": external_actions,
                "source": REMINDERS_SOURCE,
                "source_id": item.id,
                "source_event": event,
                "managed_externally": True,
            }
        return result

    async def _call(self, service: str, data: dict[str, Any], *, response: bool = False) -> Any:
        payload = dict(data)
        if service in {"create", "list"}:
            payload.setdefault("user_id", self.owner_user_id)
        return await self.hass.services.async_call(
            REMINDERS_DOMAIN,
            service,
            payload,
            blocking=True,
            context=Context(user_id=self.owner_user_id),
            return_response=response,
        )

    @staticmethod
    def _id(reminder: dict[str, Any]) -> str | None:
        value = reminder.get("id", reminder.get("reminder_id"))
        return str(value) if value else None

    async def _list(
        self, item_id: str | None = None, *, health: bool = False
    ) -> list[dict[str, Any]]:
        """Take a complete owner-scoped snapshot before modifying any pages."""
        rows: list[dict[str, Any]] = []
        total = None
        while True:
            args: dict[str, Any] = {
                "source": REMINDERS_SOURCE,
                "offset": len(rows),
                "limit": 1 if health else 500,
            }
            if item_id is not None:
                args["source_id"] = item_id
            result = await self._call("list", args, response=True)
            if not isinstance(result, dict) or not isinstance(result.get("reminders"), list):
                raise ValueError("Invalid Reminders list response")
            page = result["reminders"]
            if not all(isinstance(row, dict) for row in page):
                raise ValueError("Invalid Reminders record")
            if health:
                return []
            if len(page) == args["limit"] and "total" not in result:
                raise ValueError("A full Reminders page needs a total")
            size = result.get("total", len(page))
            if (
                type(size) is not int
                or (total is not None and size != total)
                or result.get("offset", len(rows)) != len(rows)
                or len(rows) + len(page) > size
                or (not page and len(rows) < size)
            ):
                raise ValueError("Reminders list changed while paging")
            total = size
            rows.extend(page)
            if len(rows) >= total:
                break
        ids = [self._id(row) for row in rows if self._id(row)]
        if len(set(ids)) != len(ids):
            raise ValueError("Overlapping Reminders pages")
        return [
            r
            for r in rows
            if r.get("source") == REMINDERS_SOURCE
            and r.get("user_id", self.owner_user_id) == self.owner_user_id
            and (item_id is None or r.get("source_id") == item_id)
        ]

    async def async_healthy(self) -> bool:
        """Service registration outlives the companion's runtime."""
        try:
            await self._list(health=True)
        except Exception:
            return False
        return True

    @staticmethod
    def _due(reminder: dict[str, Any]) -> str:
        raw = str(reminder.get("scheduled_due") or reminder.get("due") or "")
        try:
            value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return ""
        if value.tzinfo:
            value = dt_util.as_local(value)
        return value.strftime("%Y-%m-%d %H:%M:%S")

    async def _delete(self, row: dict[str, Any]) -> None:
        if not (reminder_id := self._id(row)):
            raise ValueError("An owned reminder is missing its ID")
        await self._call("delete", {"reminder_id": reminder_id})

    async def _sync(self, item: ExpiryItem, existing: list[dict[str, Any]]) -> None:
        expected = self._milestones(item)
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in existing:
            grouped.setdefault(str(row.get("source_event")), []).append(row)
        state = calculate_state(item, local_today())
        for event, rows in grouped.items():
            keep = min(rows, key=lambda r: (self._id(r) is None, self._id(r) or ""))
            for extra in rows:
                if extra is not keep:
                    await self._delete(extra)
            wanted = expected.get(event)
            resolved = keep.get("status") in {"acknowledged", "dismissed", "completed"}
            if wanted is None:
                if (
                    resolved
                    and item.enabled
                    and not item.closed
                    and state.acknowledged
                    and event == state.attention_stage
                ):
                    # An acknowledgement received from Reminders is already final.
                    continue
                await self._delete(keep)
                continue
            if not (reminder_id := self._id(keep)):
                continue
            same_cycle = str(keep.get("message", "")).endswith(
                f"Expires {item.expiry_date.isoformat()}."
            )
            if not same_cycle or (
                resolved
                and event == state.attention_stage
                and item.history
                and item.history[-1].get("type") == "acknowledgement_reset"
            ):
                await self._delete(keep)
                continue
            expected.pop(event)
            scheduled = self._due(keep)
            if (
                scheduled
                and event == state.attention_stage
                and scheduled[:10] <= local_today().isoformat()
                and wanted["due"][:10] == local_today().isoformat()
            ):
                # Catch-up on first creation only. Moving yesterday's occurrence
                # every midnight would undo acknowledgement or snooze.
                wanted["due"] = scheduled
            changed = {
                key: value
                for key, value in wanted.items()
                if key != "due" and keep.get(key) != value
            }
            # One-time reminders may have scheduled_due=None. The current
            # occurrence carries the explicit snooze even in that case.
            snoozed = any(
                occurrence.get("id") == keep.get("current_occurrence_id")
                and occurrence.get("snoozed")
                for occurrence in keep.get("occurrence_history", [])
            )
            if scheduled != wanted["due"] and not snoozed:
                changed["due"] = wanted["due"]
            if changed:
                await self._call("update", {"reminder_id": reminder_id, **changed})
        for wanted in expected.values():
            # The companion requires a dict on create and permits null to
            # clear this field on update.
            await self._call(
                "create", {key: value for key, value in wanted.items() if value is not None}
            )

    async def _try_sync(self, item: ExpiryItem, existing: list[dict[str, Any]]) -> bool:
        try:
            await self._sync(item, existing)
        except Exception:
            self.failed_ids.add(item.id)
            _LOGGER.warning("Could not reconcile Expiry Tracker item %s", item.id, exc_info=True)
            # Keep established schedules and snoozes intact on a transient update
            # failure. Only roll back a partial first creation for native fallback.
            if existing:
                self.fallback_ids.discard(item.id)
                return False
            # Never run two delivery channels for a partially-created item.
            try:
                for row in await self._list(item.id):
                    await self._delete(row)
            except Exception:
                self.fallback_ids.discard(item.id)
                _LOGGER.warning("Could not verify cleanup for %s", item.id, exc_info=True)
            else:
                self.fallback_ids.add(item.id)
            return False
        self.failed_ids.discard(item.id)
        self.fallback_ids.discard(item.id)
        return True

    async def async_reconcile(self, item: ExpiryItem | None) -> bool:
        if item is None or not reminders_available(self.hass):
            return False
        try:
            existing = await self._list(item.id)
        except Exception:
            self.failed_ids.add(item.id)
            _LOGGER.warning("Could not list Expiry Tracker reminders", exc_info=True)
            return False
        return await self._try_sync(item, existing)

    async def async_removed(self, item: ExpiryItem) -> bool:
        if not reminders_available(self.hass):
            return False
        try:
            for row in await self._list(item.id):
                await self._delete(row)
            return True
        except Exception:
            _LOGGER.warning("Could not remove Expiry Tracker reminders", exc_info=True)
            return False

    async def async_remove_all(self) -> bool:
        """Delete only the signed-in owner's source rows, after all pages load."""
        if not reminders_available(self.hass):
            return False
        async with self._lock:
            try:
                rows = await self._list()
            except Exception:
                _LOGGER.warning(
                    "Could not list Expiry Tracker reminders for removal", exc_info=True
                )
                return False
            # Removing the entire owner/source also covers legacy records without
            # an item reference. Only identifiable item IDs can gate native delivery.
            self.pending_delete_ids = {str(row.get("source_id") or "") for row in rows}
            failed: set[str] = set()
            for row in rows:
                try:
                    await self._delete(row)
                except Exception:
                    failed.add(str(row.get("source_id") or ""))
                    _LOGGER.warning("Could not remove an Expiry Tracker reminder", exc_info=True)
            self.pending_delete_ids = failed
            return not failed

    @property
    def installed(self) -> bool:
        """Only this instance may clean up its own registration."""
        return self.hass.data.get(_BACKEND_DATA_KEY) is self

    @property
    def current(self) -> bool:
        """A previous entry's pending work must never change its replacement."""
        return self.manager.active and not self._detached and self.installed

    async def async_activate(self) -> bool:
        """Queue edits behind the snapshot, including during initial setup and recovery."""
        if not self.current:
            return False
        # The listener and the full comparison share _lock. An edit committed after
        # the snapshot will re-read the item once the comparison has finished.
        self.manager.set_change_listener(self.async_changed)
        ready = False
        try:
            ready = await self.async_reconcile_all() and self.current
            return ready
        finally:
            if self.current:
                self.hass.data[_ACTIVE_DATA_KEY] = ready
                if not ready:
                    self.manager.set_change_listener(None)

    async def async_detach(self) -> None:
        """Drain in-flight writes before the next entry takes over."""
        self._detached = True
        self.manager.set_change_listener(None)
        async with self._lock:
            pass

    async def async_changed(self, action: str, item: ExpiryItem | None) -> None:
        if item is None:
            return
        async with self._lock:
            if not self.current or not self.hass.data.get(_ACTIVE_DATA_KEY):
                return
            if action == "delete":
                if not await self.async_removed(item):
                    self.cleanup_pending = True
                self.failed_ids.discard(item.id)
                self.fallback_ids.discard(item.id)
                return
            try:
                current = self.manager.get_item(item.id)
            except ItemNotFoundError:
                return
            if not await self.async_reconcile(current):
                self.failed_ids.add(item.id)

    async def async_reconcile_all(self) -> bool:
        """Compare complete owner/source snapshots. A single invalid row is isolated."""
        async with self._lock:
            try:
                remote = await self._list()
            except Exception:
                _LOGGER.warning("Could not verify access to Reminders", exc_info=True)
                return False
            groups: dict[str, list[dict[str, Any]]] = {}
            for row in remote:
                # A collection-wide diff can prune unrelated records. Never compute
                # it from an incomplete snapshot, even if a single-row repair is safe.
                source_id = row.get("source_id")
                if not self._id(row) or not isinstance(source_id, str) or not source_id:
                    _LOGGER.warning(
                        "Incomplete identity on an owned reminder. Skipping reconciliation"
                    )
                    return False
                groups.setdefault(source_id, []).append(row)
            # Setup invokes this only after a complete, validated local load.
            if not self.manager.active:
                return False
            items = self.manager.list_items()
            self.failed_ids.intersection_update(i.id for i in items)
            self.fallback_ids.intersection_update(i.id for i in items)
            for item in items:
                if not self.manager.active:
                    return False
                await self._try_sync(item, groups.pop(item.id, []))
            self.cleanup_pending = False
            for orphaned in groups.values():
                if not self.manager.active:
                    return False
                for row in orphaned:
                    try:
                        await self._delete(row)
                    except Exception:
                        self.cleanup_pending = True
                        _LOGGER.warning(
                            "Could not remove orphan Expiry Tracker reminder", exc_info=True
                        )
            self.reconciled_on = local_today()
            return True

    @property
    def needs_recovery(self) -> bool:
        return bool(self.cleanup_pending or self.failed_ids or self.reconciled_on != local_today())

    async def async_lifecycle(self, event: Event[Any]) -> None:
        if not self.manager.active or not self.hass.data.get(_ACTIVE_DATA_KEY):
            return
        data = event.data
        if data.get("source") != REMINDERS_SOURCE:
            return
        item_id = data.get("source_id")
        source_event = data.get("source_event")
        if (
            not isinstance(item_id, str)
            or not isinstance(source_event, str)
            or source_event not in {stage.value for stage in AttentionStage}
        ):
            return
        try:
            item = self.manager.get_item(item_id)
        except ItemNotFoundError:
            return
        if (
            item.closed
            or not item.enabled
            or not item.requires_action
            or data.get("user_id") != self.owner_user_id
            or source_event != calculate_state(item, local_today()).attention_stage
        ):
            return
        # Accept the actual Reminders 3.0 action and the existing event alias.
        # Only a committed, current occurrence can
        # dismiss an alert, start a renewal or complete a cancellation.
        action = data.get("action")
        external = action in ("external_action", "external_action_selected")
        if external:
            if data.get("external_action_id") != "renewed":
                return
        elif action not in ("dismissed", "acknowledged"):
            return
        reminder_id, occurrence_id = data.get("reminder_id"), data.get("occurrence_id")
        if not reminder_id or not occurrence_id:
            return
        try:
            rows = await self._list(item.id)
        except Exception:
            self.failed_ids.add(item.id)
            return
        if not any(
            self._id(row) == reminder_id
            and row.get("source_event") == source_event
            and row.get("current_occurrence_id") == occurrence_id
            and str(row.get("message", "")).endswith(f"Expires {item.expiry_date.isoformat()}.")
            and any(
                isinstance(occurrence, dict)
                and occurrence.get("id") == occurrence_id
                and (
                    occurrence.get("external_action_id") == "renewed"
                    if external
                    else occurrence.get("status") in ("acknowledged", "dismissed")
                )
                for occurrence in (row.get("occurrence_history") or [])
            )
            for row in rows
        ):
            return
        try:
            if (
                not self.manager.active
                or not self.hass.data.get(_ACTIVE_DATA_KEY)
                or self.manager.get_item(item.id).revision != item.revision
                or calculate_state(item, local_today()).attention_stage != source_event
            ):
                return
            if external:
                if item.action_type == "cancel":
                    await self.manager.async_complete(item.id, expected_revision=item.revision)
                else:
                    await self._request_renewal(item)
            elif not calculate_state(item, local_today()).acknowledged:
                await self.manager.async_acknowledge(
                    item_id, stage=source_event, expected_revision=item.revision
                )
        except (ItemNotFoundError, ValueError):
            # The record or stage changed while the event was queued.
            _LOGGER.debug("Ignoring obsolete Reminders event for %s", item_id)

    async def _request_renewal(self, item: ExpiryItem) -> None:
        """Guide the user to confirmation; an external action never changes the date silently."""
        suggested = None
        if item.recurrence_months:
            try:
                suggested = renewal_dates(item, local_today())[0].isoformat()
            except ValueError:
                suggested = None
        self.hass.bus.async_fire(
            RENEWAL_REQUESTED_EVENT,
            {"item_id": item.id, "suggested_expiry_date": suggested},
        )
        completion = _completion_label(item)
        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "notification_id": f"expiry_tracker_renewal_{item.id}",
                "title": f"Confirm {completion.lower()}: {item.name}",
                "message": (
                    f"{completion} was selected, but the expiry has not changed. "
                    f"[Open Expiry Tracker to confirm the new date](/expiry-tracker?renew={item.id})."
                ),
            },
            blocking=True,
        )


async def async_cleanup_reminders(hass: HomeAssistant, *, remove_remote: bool = True) -> bool:
    """Deactivate the backend and optionally remove all source-owned reminders."""
    hass.data[_ACTIVE_DATA_KEY] = False
    backend = hass.data.get(_BACKEND_DATA_KEY)
    if not isinstance(backend, ReminderBackend):
        return True
    await backend.async_detach()
    if not remove_remote or not backend.installed:
        return True
    if not await backend.async_remove_all():
        backend.cleanup_pending = True
        return False
    if backend.installed:
        hass.data.pop(_BACKEND_DATA_KEY, None)
    return True


async def async_setup_reminders(
    hass: HomeAssistant, entry: Any, manager: ExpiryTrackerManager
) -> CALLBACK_TYPE | None:
    """Enable the adapter only after its owner and public service contract are verified."""
    hass.data[_ACTIVE_DATA_KEY] = False
    hass.data.pop(CLEANUP_ON_READY, None)
    previous_backend = hass.data.get(_BACKEND_DATA_KEY)
    if not entry.options.get(CONF_USE_REMINDERS, False):
        if isinstance(previous_backend, ReminderBackend):
            await async_cleanup_reminders(hass)
            return None
        owner_user_id = await _owner_user_id(hass) if reminders_available(hass) else None
        if not manager.active:
            return None
        if owner_user_id is None:
            # At startup the companion may register later than Expiry Tracker.
            hass.data[CLEANUP_ON_READY] = True
            return None
        cleanup_backend = ReminderBackend(hass, manager, owner_user_id)
        hass.data[_BACKEND_DATA_KEY] = cleanup_backend
        if await cleanup_backend.async_remove_all():
            if cleanup_backend.installed:
                hass.data.pop(_BACKEND_DATA_KEY, None)
        else:
            cleanup_backend.cleanup_pending = True
        return None
    hass.data.pop(_BACKEND_DATA_KEY, None)
    if not reminders_available(hass):
        return None
    owner_user_id = await _owner_user_id(hass)
    if (
        owner_user_id is None
        or not manager.active
        or not entry.options.get(CONF_USE_REMINDERS, False)
    ):
        return None
    backend = ReminderBackend(hass, manager, owner_user_id)
    hass.data[_BACKEND_DATA_KEY] = backend
    if not await backend.async_activate():
        if backend.current:
            hass.data.pop(_BACKEND_DATA_KEY, None)
        return None
    return hass.bus.async_listen(REMINDERS_LIFECYCLE_EVENT, backend.async_lifecycle)
