"""Concurrency-safe collection manager and renewal workflow."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any, Protocol

from .calculations import AttentionStage, ExpiryState, calculate_state, renewal_dates
from .const import MAX_HISTORY
from .models import (
    DuplicateItemIdError,
    ExpiryItem,
    ItemNotFoundError,
    RevisionConflict,
    utc_now_iso,
)
from .queries import ItemQuery, completion_at, matches_search


class StorageProtocol(Protocol):
    async def async_load(self) -> list[dict[str, Any]]: ...
    async def async_save(self, records: list[dict[str, Any]]) -> None: ...


_ATTENTION_STATE_FIELDS = frozenset(
    {
        "expiry_date",
        "requires_action",
        "actionable_mode",
        "actionable_offset_value",
        "actionable_offset_unit",
        "actionable_from",
        "urgent_days_before",
    }
)
_NOTIFICATION_STATE_FIELDS = _ATTENTION_STATE_FIELDS | {
    "warning_thresholds",
    "notify_actionable",
    "notify_urgent",
    "notify_expiry",
}


def _system_local_date(value: datetime | None = None) -> date:
    """Fallback for standalone users of the manager outside Home Assistant."""
    return value.astimezone().date() if value is not None else datetime.now(UTC).astimezone().date()


class ExpiryTrackerManager:
    def __init__(
        self,
        storage: StorageProtocol,
        notify: Callable[[], None],
        local_date: Callable[[datetime | None], date] = _system_local_date,
    ) -> None:
        self._storage = storage
        self._notify = notify
        self._local_date = local_date
        self._items: dict[str, ExpiryItem] = {}
        self._lock = asyncio.Lock()
        self.delivery_lock = asyncio.Lock()
        self.active = True
        self.delivery_error = False
        self.storage_error = False
        self._change_listener: Callable[[str, ExpiryItem | None], Awaitable[None]] | None = None

    def set_delivery_error(self, failed: bool) -> None:
        """Publish status changes even when there were no successful deliveries."""
        if self.active and self.delivery_error != failed:
            self.delivery_error = failed
            self._notify()

    def set_change_listener(
        self, listener: Callable[[str, ExpiryItem | None], Awaitable[None]] | None
    ) -> None:
        """Set the optional external delivery reconciliation hook."""
        self._change_listener = listener

    async def _changed(self, action: str, item: ExpiryItem | None) -> None:
        if self._change_listener:
            await self._change_listener(action, item)

    async def async_load(self) -> None:
        records = await self._storage.async_load()
        loaded: dict[str, ExpiryItem] = {}
        migrated = False
        for record in records:
            item = ExpiryItem.from_dict(record)
            if item.last_completed_at is None and (last := completion_at(item)):
                # Preserve the last legacy completion before the bounded history rolls over.
                item = replace(item, last_completed_at=last.isoformat().replace("+00:00", "Z"))
                migrated = True
            if item.acknowledged and item.acknowledged_stage is None:
                acknowledged_on = self._local_date(None)
                if item.acknowledged_at:
                    with suppress(ValueError):
                        acknowledged_on = self._local_date(
                            datetime.fromisoformat(item.acknowledged_at.replace("Z", "+00:00"))
                        )
                stage = calculate_state(item, acknowledged_on).attention_stage
                if stage:
                    item = ExpiryItem.from_dict(
                        {**item.to_dict(), "acknowledged_stage": stage.value}
                    )
                    migrated = True
            if item.id in loaded:
                raise DuplicateItemIdError(f"duplicate stored item ID: {item.id}")
            loaded[item.id] = item
        self._items = loaded
        if migrated:
            await self._storage.async_save(self._snapshot())

    def _snapshot(self) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self._items.values()]

    async def async_stop(self) -> None:
        """Reject late writers and wait for an in-progress durable save before reload."""
        self.active = False
        async with self._lock:
            self._change_listener = None

    async def _commit(self, items: dict[str, ExpiryItem]) -> None:
        """Publish only verified saves. All callers hold the write lock."""
        if not self.active:
            raise ValueError("Expiry Tracker is reloading. Please retry.")
        try:
            await self._storage.async_save([item.to_dict() for item in items.values()])
        except Exception:
            self.storage_error = True
            raise
        self.storage_error = False
        self._items = items
        self._notify()

    def _checked(self, item_id: str, expected_revision: int | None) -> ExpiryItem:
        item = self.get_item(item_id)
        if expected_revision is not None and item.revision != expected_revision:
            raise RevisionConflict(
                "This item changed in another session. Review the latest version before saving."
            )
        return item

    async def async_create_item(self, data: Mapping[str, Any]) -> ExpiryItem:
        item = ExpiryItem.create(data)
        async with self._lock:
            if item.id in self._items:
                raise DuplicateItemIdError(item.id)
            await self._commit({**self._items, item.id: item})
        await self._changed("create", item)
        return item

    async def async_update_item(
        self, item_id: str, changes: Mapping[str, Any], *, expected_revision: int | None = None
    ) -> ExpiryItem:
        async with self._lock:
            old = self._checked(item_id, expected_revision)
            new = old.updated(changes)
            attention_changed = any(
                getattr(old, field) != getattr(new, field) for field in _ATTENTION_STATE_FIELDS
            )
            notifications_changed = any(
                getattr(old, field) != getattr(new, field) for field in _NOTIFICATION_STATE_FIELDS
            )
            if attention_changed or notifications_changed or old.enabled != new.enabled:
                payload = new.to_dict()
                if attention_changed:
                    payload.update(
                        {
                            "acknowledged": False,
                            "acknowledged_stage": None,
                            "acknowledged_at": None,
                        }
                    )
                if notifications_changed:
                    payload["last_notifications"] = {}
                payload["schedule_revision"] = old.schedule_revision + 1
                new = ExpiryItem.from_dict(payload)
            await self._commit({**self._items, item_id: new})
        await self._changed("update", new)
        return new

    async def async_delete_item(
        self, item_id: str, *, expected_revision: int | None = None
    ) -> ExpiryItem:
        async with self._lock:
            old = self._checked(item_id, expected_revision)
            remaining = self._items.copy()
            del remaining[item_id]
            await self._commit(remaining)
        await self._changed("delete", old)
        return old

    def get_item(self, item_id: str) -> ExpiryItem:
        if item_id not in self._items:
            raise ItemNotFoundError(item_id)
        return self._items[item_id]

    def list_items(self) -> list[ExpiryItem]:
        return sorted(self._items.values(), key=lambda row: (row.name.casefold(), row.id))

    def search(
        self,
        query: str,
        *,
        limit: int | None = 50,
        include_closed: bool = False,
    ) -> list[ExpiryItem]:
        scored: list[tuple[int, str, ExpiryItem]] = []
        for item in self._items.values():
            if item.closed and not include_closed:
                continue
            if not matches_search(item, query):
                continue
            score = (
                0
                if item.name.casefold() == query.casefold()
                else 1
                if item.name.casefold().startswith(query.casefold())
                else 2
            )
            scored.append((score, item.name.casefold(), item))
        ordered = sorted(scored, key=lambda row: (row[0], row[1], row[2].id))
        if limit is not None:
            ordered = ordered[:limit]
        return [row[2] for row in ordered]

    def query(
        self,
        today: date,
        *,
        start: date | None = None,
        end: date | None = None,
        actionable_only: bool = False,
        urgent_only: bool = False,
        expired_only: bool = False,
        important_only: bool = False,
        category: str | None = None,
        enabled_only: bool = True,
        include_closed: bool = False,
        limit: int = 500,
    ) -> list[tuple[ExpiryItem, ExpiryState]]:
        filters = ItemQuery(
            start=start,
            end=end,
            actionable_only=actionable_only,
            urgent_only=urgent_only,
            expired_only=expired_only,
            important_only=important_only,
            category=category,
            enabled=True if enabled_only else None,
            closed=None if include_closed else False,
        )
        return filters.select(self._items.values(), today)[:limit]

    async def _replace_workflow(self, old: ExpiryItem, payload: dict[str, Any]) -> ExpiryItem:
        new = ExpiryItem.from_dict({**payload, "revision": old.revision + 1})
        await self._commit({**self._items, old.id: new})
        return new

    async def async_acknowledge(
        self,
        item_id: str,
        acknowledged: bool = True,
        stage: AttentionStage | str | None = None,
        *,
        expected_revision: int | None = None,
    ) -> ExpiryItem:
        async with self._lock:
            old = self._checked(item_id, expected_revision)
            if old.closed:
                raise ValueError("closed items cannot be acknowledged")
            selected_stage = AttentionStage(stage) if stage is not None else None
            if acknowledged:
                current_stage = calculate_state(old, self._local_date(None)).attention_stage
                if selected_stage is None:
                    selected_stage = current_stage
                if not old.enabled or selected_stage is None or selected_stage != current_stage:
                    raise ValueError("only the active attention stage can be acknowledged")
            acknowledged_stage: str | None = None
            if acknowledged:
                assert selected_stage is not None
                acknowledged_stage = selected_stage.value
            now = utc_now_iso()
            event = {
                "type": "acknowledged" if acknowledged else "acknowledgement_reset",
                "at": now,
                "stage": selected_stage.value if selected_stage else old.acknowledged_stage,
            }
            receipts = dict(old.last_notifications or {})
            if not acknowledged and old.acknowledged and old.acknowledged_stage:
                # An explicit reset should rearm this stage even after its first alert.
                # Keep receipts for all other stages in the same renewal cycle.
                receipts.pop(old.acknowledged_stage, None)
                if (
                    old.acknowledged_stage
                    == calculate_state(old, self._local_date(None)).attention_stage
                ):
                    receipts.pop("attention_repeat", None)
            item = await self._replace_workflow(
                old,
                {
                    **old.to_dict(),
                    "last_notifications": receipts,
                    "acknowledged": acknowledged,
                    "schedule_revision": old.schedule_revision + 1,
                    "acknowledged_stage": acknowledged_stage,
                    "acknowledged_at": now if acknowledged else None,
                    "history": [*old.history, event][-MAX_HISTORY:],
                    "updated_at": now,
                },
            )
        await self._changed("acknowledge", item)
        return item

    async def async_complete(
        self,
        item_id: str,
        new_expiry_date: date | None = None,
        *,
        new_actionable_from: date | None = None,
        expected_revision: int | None = None,
    ) -> ExpiryItem:
        """Apply the configured action, including a typed cancellation."""
        item = self._checked(item_id, expected_revision)
        if item.closed or not item.requires_action:
            raise ValueError("Only open items with an action can be completed")
        if item.action_type == "cancel":
            if new_expiry_date is not None or new_actionable_from is not None:
                raise ValueError("A cancellation cannot set a new date")
            return await self.async_close(
                item_id, "Marked as cancelled", completion=True, expected_revision=item.revision
            )
        return await self.async_renew(
            item_id,
            new_expiry_date,
            new_actionable_from=new_actionable_from,
            expected_revision=item.revision,
        )

    async def async_renew(
        self,
        item_id: str,
        new_expiry_date: date | None = None,
        *,
        new_actionable_from: date | None = None,
        expected_revision: int | None = None,
    ) -> ExpiryItem:
        async with self._lock:
            old = self._checked(item_id, expected_revision)
            new_expiry_date, new_actionable_from = renewal_dates(
                old, self._local_date(None), new_expiry_date, new_actionable_from
            )
            now = utc_now_iso()
            history = [
                *old.history,
                {
                    "type": "renewed",
                    "completion": old.action_type,
                    "at": now,
                    "previous_expiry_date": old.expiry_date.isoformat(),
                    "new_expiry_date": new_expiry_date.isoformat(),
                },
            ][-MAX_HISTORY:]
            payload = {
                **old.to_dict(),
                "expiry_date": new_expiry_date.isoformat(),
                "actionable_from": new_actionable_from,
                "last_completed_at": now,
                "schedule_revision": old.schedule_revision + 1,
                "acknowledged": False,
                "acknowledged_stage": None,
                "acknowledged_at": None,
                "last_notifications": {},
                "history": history,
                "updated_at": now,
            }
            item = await self._replace_workflow(old, payload)
        await self._changed("renew", item)
        return item

    async def async_close(
        self,
        item_id: str,
        reason: str | None = None,
        *,
        expected_revision: int | None = None,
        completion: bool = False,
    ) -> ExpiryItem:
        async with self._lock:
            old = self._checked(item_id, expected_revision)
            if old.closed:
                return old
            now = utc_now_iso()
            clean_reason = " ".join(reason.split()) if reason else None
            if clean_reason and len(clean_reason) > 4000:
                raise ValueError("close reason is too long")
            event = {
                "type": "closed",
                "at": now,
                "reason": clean_reason,
                "completion": "cancel" if completion else None,
            }
            item = await self._replace_workflow(
                old,
                {
                    **old.to_dict(),
                    "closed": True,
                    "last_completed_at": now if completion else old.last_completed_at,
                    "schedule_revision": old.schedule_revision + 1,
                    "closed_at": now,
                    "closed_reason": clean_reason,
                    "acknowledged": False,
                    "acknowledged_stage": None,
                    "acknowledged_at": None,
                    "last_notifications": {},
                    "history": [*old.history, event][-MAX_HISTORY:],
                    "updated_at": now,
                },
            )
        await self._changed("close", item)
        return item

    async def async_reopen(
        self, item_id: str, *, expected_revision: int | None = None
    ) -> ExpiryItem:
        async with self._lock:
            old = self._checked(item_id, expected_revision)
            if not old.closed:
                return old
            now = utc_now_iso()
            event = {"type": "reopened", "at": now}
            item = await self._replace_workflow(
                old,
                {
                    **old.to_dict(),
                    "closed": False,
                    "schedule_revision": old.schedule_revision + 1,
                    "closed_at": None,
                    "closed_reason": None,
                    "last_notifications": {},
                    "history": [*old.history, event][-MAX_HISTORY:],
                    "updated_at": now,
                },
            )
        await self._changed("reopen", item)
        return item

    async def async_record_notification(self, item_id: str, event_key: str, timestamp: str) -> None:
        item = self.get_item(item_id)
        await self.async_record_notifications([(item, event_key, timestamp)])

    async def async_record_notifications(self, receipts: list[tuple[ExpiryItem, str, str]]) -> None:
        """Checkpoint only deliveries that still belong to the same schedule."""
        async with self._lock:
            if not self.active:
                return
            updated: dict[str, ExpiryItem] = {}
            for sent, event_key, timestamp in receipts:
                current = updated.get(sent.id) or self._items.get(sent.id)
                if current is None or current.schedule_revision != sent.schedule_revision:
                    continue
                updated[sent.id] = replace(
                    current,
                    last_notifications={**(current.last_notifications or {}), event_key: timestamp},
                )
            if updated:
                await self._commit({**self._items, **updated})

    def diagnostics_counts(self) -> dict[str, Any]:
        items = self.list_items()
        return {
            "item_count": len(items),
            "enabled_count": sum(i.enabled for i in items),
            "important_count": sum(i.important for i in items),
            "closed_count": sum(i.closed for i in items),
            "passive_count": sum(not i.requires_action for i in items),
            "exposed_entity_count": sum(i.expose_entity for i in items),
            "category_counts": dict(Counter(i.category for i in items)),
        }
