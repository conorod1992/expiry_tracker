"""Regression coverage for edit, scheduling and storage boundaries."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.expiry_tracker.calculations import renewal_preview
from custom_components.expiry_tracker.calendar import ExpiryTrackerCalendar
from custom_components.expiry_tracker.manager import ExpiryTrackerManager
from custom_components.expiry_tracker.models import (
    ExpiryItem,
    ItemValidationError,
    RevisionConflict,
)
from custom_components.expiry_tracker.storage import ExpiryTrackerStorage

from .conftest import MemoryStorage, item_data

TODAY = date(2026, 12, 26)


async def test_notes_do_not_clobber_concurrent_renewal(manager):
    item = await manager.async_create_item(
        item_data(name='Car "Blue" policy', aliases=['My "car"', "A, B"], recurrence_months=6)
    )
    renewed = await manager.async_renew(item.id, date(2031, 1, 1), expected_revision=item.revision)
    with pytest.raises(RevisionConflict):
        await manager.async_update_item(
            item.id,
            {"notes": "stale", "expiry_date": item.expiry_date},
            expected_revision=item.revision,
        )
    edited = await manager.async_update_item(
        item.id, {"notes": "one\ntwo"}, expected_revision=renewed.revision
    )
    assert edited.expiry_date == renewed.expiry_date
    assert (edited.name, edited.aliases, edited.recurrence_months, edited.notes) == (
        item.name,
        item.aliases,
        6,
        "one\ntwo",
    )
    for action in (
        manager.async_close,
        manager.async_delete_item,
        manager.async_acknowledge,
        manager.async_renew,
    ):
        with pytest.raises(RevisionConflict):
            await action(item.id, expected_revision=item.revision)


async def test_canonical_renewal_and_cancellation():
    manager = ExpiryTrackerManager(MemoryStorage(), lambda: None, lambda _: TODAY)
    item = await manager.async_create_item(
        item_data(
            expiry_date="2023-08-31",
            recurrence_months=12,
            actionable_mode="date",
            actionable_from="2023-08-01",
        )
    )
    preview = renewal_preview(item, TODAY)
    assert preview["new_expiry_date"] == "2027-08-31"
    assert preview["actionable_from"] == "2027-08-01"
    renewed = await manager.async_complete(item.id)
    assert renewed.actionable_from.isoformat() == preview["actionable_from"]
    assert renewed.last_completed_at == renewed.history[-1]["at"]
    updated = await manager.async_update_item(
        item.id, {"actionable_mode": "immediate", "expiry_date": "2027-01-01"}
    )
    assert updated.actionable_from is None
    cancel = await manager.async_create_item(item_data(action_type="cancel", recurrence_months=12))
    with pytest.raises(ValueError, match="cancellation"):
        await manager.async_renew(cancel.id)
    completed = await manager.async_complete(cancel.id)
    assert completed.closed and completed.history[-1]["completion"] == "cancel"
    assert completed.last_completed_at == completed.closed_at


async def test_partial_calendar_intervals(manager, monkeypatch):
    from zoneinfo import ZoneInfo

    from homeassistant.util import dt as dt_util

    tz = ZoneInfo("Europe/Dublin")
    monkeypatch.setattr(dt_util, "as_local", lambda value: value.astimezone(tz))
    for day in ("2027-03-28", "2027-03-29"):
        await manager.async_create_item(item_data(name=day, expiry_date=day))
    calendar = ExpiryTrackerCalendar(manager)
    start = datetime(2027, 3, 28, 10, tzinfo=tz)
    for end, expected in [
        (start + timedelta(hours=1), 1),
        (start + timedelta(hours=14), 1),
        (start + timedelta(days=1), 2),
        (start, 0),
    ]:
        events = await calendar.async_get_events(None, start.astimezone(UTC), end.astimezone(UTC))
        assert len(events) == expected
    with pytest.raises(ItemValidationError):
        ExpiryItem.create(item_data(expiry_date=date.max))


async def test_store_detects_swallowed_writer_errors(manager):
    store = ExpiryTrackerStorage.__new__(ExpiryTrackerStorage)
    store._hass = SimpleNamespace(state=None)
    store._store = SimpleNamespace(
        async_save=AsyncMock(), async_load=AsyncMock(return_value={"items": []})
    )
    manager._storage = store
    with pytest.raises(HomeAssistantError, match="verify"):
        await manager.async_create_item(item_data())
    assert manager.storage_error
    assert not manager.list_items()


async def test_save_is_invisible_to_readers_until_success(manager):
    gate = asyncio.Event()
    entered = asyncio.Event()

    async def blocked_save(_):
        entered.set()
        await gate.wait()

    manager._storage.async_save = blocked_save
    writing = asyncio.create_task(manager.async_create_item(item_data()))
    await entered.wait()
    assert manager.list_items() == []
    gate.set()
    item = await writing
    assert manager.get_item(item.id) == item


async def test_failed_edit_never_enters_a_later_snapshot(manager, monkeypatch):
    from unittest.mock import AsyncMock

    one = await manager.async_create_item(item_data(name="Original", notes="First line"))
    two = await manager.async_create_item(item_data(name="Second"))
    with monkeypatch.context() as scoped:
        scoped.setattr(
            manager._storage, "async_save", AsyncMock(side_effect=OSError("Out of space"))
        )
        with pytest.raises(OSError):
            await manager.async_update_item(one.id, {"name": "Rejected"})
    await manager.async_update_item(two.id, {"important": True})
    await manager.async_load()
    assert manager.get_item(one.id).name == "Original"
    assert manager.get_item(two.id).important
    await manager.async_delete_item(one.id)
    await manager.async_load()
    assert [row.id for row in manager.list_items()] == [two.id]


def test_export_has_its_own_mutable_collections():
    item = ExpiryItem.create(
        item_data(
            aliases=["Original"],
            history=[{"type": "updated"}],
            last_notifications={"urgent": "received"},
        )
    )
    exported = item.to_dict()
    exported["aliases"].clear()
    exported["warning_thresholds"].clear()
    exported["history"][0]["type"] = "changed"
    exported["last_notifications"].clear()
    assert item.aliases == ("Original",) and item.warning_thresholds
    assert item.history == ({"type": "updated"},)
    assert item.last_notifications == {"urgent": "received"}
