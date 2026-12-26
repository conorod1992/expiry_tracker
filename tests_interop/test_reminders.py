"""Run with the pinned Reminders checkout on PYTHONPATH. No real destinations."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from custom_components.reminders import services as rs
from custom_components.reminders.delivery import DeliveryDispatcher
from custom_components.reminders.interop_manager import InteropReminderManager
from custom_components.reminders.storage import ReminderStore
from homeassistant.core import Context
from homeassistant.util import dt as dt_util

from custom_components.expiry_tracker.const import RENEWAL_REQUESTED_EVENT
from custom_components.expiry_tracker.helpers import local_date
from custom_components.expiry_tracker.manager import ExpiryTrackerManager
from custom_components.expiry_tracker.reminder_recovery import async_recover_reminders
from custom_components.expiry_tracker.reminders import (
    async_cleanup_reminders,
    async_setup_reminders,
    reminders_available,
)
from tests.conftest import MemoryStorage


class Sink:
    channel = "persistent_notification"

    def __init__(self):
        self.deliveries = []

    async def async_deliver(self, reminder, policy):
        self.deliveries.append(reminder.source_event)


def item(days=260, **extra):
    return {
        "name": "Fixture",
        "expiry_date": (dt_util.now().date() + timedelta(days=days)).isoformat(),
        **extra,
    }


@pytest.fixture
async def bridge(hass, hass_owner_user, freezer):
    freezer.move_to("2026-12-26 20:00:00+00:00")
    sink = Sink()
    remote = InteropReminderManager(hass, ReminderStore(hass), DeliveryDispatcher([sink]))
    hass.data["reminders"] = remote
    rs.async_register_services(hass)
    await remote.async_load()
    entry = SimpleNamespace(options={"use_reminders": True})
    storage = MemoryStorage()
    local = ExpiryTrackerManager(storage, lambda: None, local_date)
    unsub = await async_setup_reminders(hass, entry, local)
    assert unsub
    try:
        yield SimpleNamespace(
            local=local,
            remote=remote,
            sink=sink,
            storage=storage,
            entry=entry,
            unsubscribe=unsub,
            backend=hass.data["expiry_tracker_reminders_backend"],
        )
    finally:
        unsub()
        await async_cleanup_reminders(hass)
        await remote.async_unload()
        await hass.async_block_till_done()


async def test_default_and_passive_stable_milestones(bridge):
    await bridge.local.async_create_item(item())
    await bridge.local.async_create_item(item(requires_action=False, warning_thresholds=[]))
    rows = await bridge.remote.async_list()
    assert sorted(x.source_event for x in rows) == [
        "actionable",
        "expiry",
        "expiry",
        "urgent",
        "warning_1",
        "warning_180",
        "warning_90",
    ]
    for _ in range(2):
        assert await bridge.backend.async_reconcile_all()
        assert not bridge.backend.needs_recovery
        assert {x.id for x in rows} == {x.id for x in await bridge.remote.async_list()}


async def test_recover_manager_and_failed_delete(hass, bridge, monkeypatch):
    record = await bridge.local.async_create_item(item(warning_thresholds=[]))
    saved = hass.data.pop("reminders")
    try:
        assert reminders_available(hass)
        assert not await async_recover_reminders(hass, bridge.entry)
        assert not hass.data["expiry_tracker_reminders_active"]
    finally:
        hass.data["reminders"] = saved
    assert await async_recover_reminders(hass, bridge.entry)

    async def fail_remove(_):
        return False

    with monkeypatch.context() as m:
        m.setattr(bridge.backend, "async_removed", fail_remove)
        await bridge.local.async_delete_item(record.id)
    assert len(await bridge.remote.async_list()) == 3
    assert await async_recover_reminders(hass, bridge.entry)
    assert not await bridge.remote.async_list()


async def test_panel_dismiss_reset_and_snooze(hass, bridge):
    record = await bridge.local.async_create_item(
        item(days=16, warning_thresholds=[], notify_urgent=False, notify_expiry=False)
    )
    await bridge.local.async_acknowledge(record.id)
    await hass.async_block_till_done()
    assert not await bridge.remote.async_list()
    await bridge.remote._async_process_escalations(dt_util.utcnow() + timedelta(hours=5))
    assert bridge.sink.deliveries == ["actionable"]
    await bridge.local.async_acknowledge(record.id, False)
    assert bridge.sink.deliveries == ["actionable", "actionable"]
    reminder = (await bridge.remote.async_list())[0]
    snoozed = await bridge.remote.async_snooze(reminder.id, duration=timedelta(days=1))
    bridge.backend._call = AsyncMock(wraps=bridge.backend._call)
    assert await bridge.backend.async_reconcile_all()
    assert not [c for c in bridge.backend._call.call_args_list if c.args[0] == "update"]
    latest = (await bridge.remote.async_list())[0]
    assert latest.id == snoozed.id and latest.due == snoozed.due


async def test_remote_dismiss_across_reload_and_transition(hass, bridge, freezer):
    record = await bridge.local.async_create_item(item(days=16, warning_thresholds=[]))
    reminder = next(r for r in await bridge.remote.async_list() if r.source_event == "actionable")
    await bridge.remote.async_acknowledge(reminder.id)
    await hass.async_block_till_done()
    assert bridge.local.get_item(record.id).acknowledged
    await async_cleanup_reminders(hass, remove_remote=False)
    freezer.move_to("2026-12-27 20:00:00+00:00")
    loaded = ExpiryTrackerManager(bridge.storage, lambda: None, local_date)
    await loaded.async_load()
    unsub = await async_setup_reminders(hass, bridge.entry, loaded)
    assert unsub
    try:
        backend = hass.data["expiry_tracker_reminders_backend"]
        assert await backend.async_reconcile_all()
        assert loaded.get_item(record.id).acknowledged
        assert bridge.sink.deliveries == ["actionable"]
        urgent = next(r for r in await bridge.remote.async_list() if r.source_event == "urgent")
        freezer.move_to(urgent.due)
        await bridge.remote._async_process_due(dt_util.utcnow())
        assert await backend.async_reconcile_all()
        assert bridge.sink.deliveries == ["actionable", "urgent"]
    finally:
        unsub()


@pytest.mark.parametrize("kind", ["renew", "cancel"])
async def test_real_external_action(hass, bridge, hass_owner_user, kind):
    """Use the actual Reminders lifecycle payload and service, including occurrence IDs."""
    requests = []
    notices = []

    async def requested(event):
        requests.append(event.data)

    async def notify(call):
        notices.append(call.data)

    stop = hass.bus.async_listen(RENEWAL_REQUESTED_EVENT, requested)
    hass.services.async_register("persistent_notification", "create", notify)
    try:
        record = await bridge.local.async_create_item(
            item(days=16, warning_thresholds=[], action_type=kind, recurrence_months=12)
        )
        reminder = next(
            r for r in await bridge.remote.async_list() if r.source_event == "actionable"
        )
        await hass.services.async_call(
            "reminders",
            "external_action",
            {
                "reminder_id": reminder.id,
                "occurrence_id": reminder.current_occurrence_id,
                "external_action_id": "renewed",
            },
            context=Context(user_id=hass_owner_user.id),
            blocking=True,
        )
        await hass.async_block_till_done()
        current = bridge.local.get_item(record.id)
        assert current.expiry_date == record.expiry_date
        if kind == "cancel":
            assert current.closed and current.last_completed_at
            assert not requests and not notices
            assert not await bridge.remote.async_list()
        else:
            assert not current.closed
            assert len(requests) == len(notices) == 1
            assert requests[0]["item_id"] == record.id
            assert requests[0]["suggested_expiry_date"] > record.expiry_date.isoformat()
            assert f"?renew={record.id}" in notices[0]["message"]
    finally:
        stop()
        hass.services.async_remove("persistent_notification", "create")


async def test_changes_during_recovery_reach_companion(hass, bridge, monkeypatch):
    """Edit the collection after the full snapshot but before reconnection finishes."""
    previous = await bridge.local.async_create_item(item(warning_thresholds=[]))
    remote = hass.data.pop("reminders")
    try:
        assert not await async_recover_reminders(hass, bridge.entry)
    finally:
        hass.data["reminders"] = remote

    started, resume = asyncio.Event(), asyncio.Event()
    real_sync = bridge.backend._sync

    async def delayed(record, existing):
        if record.id == previous.id:
            started.set()
            await resume.wait()
        await real_sync(record, existing)

    monkeypatch.setattr(bridge.backend, "_sync", delayed)
    reconnect = asyncio.create_task(async_recover_reminders(hass, bridge.entry))
    await asyncio.wait_for(started.wait(), 5)
    deleted = asyncio.create_task(bridge.local.async_delete_item(previous.id))
    created = asyncio.create_task(
        bridge.local.async_create_item(item(name="New", warning_thresholds=[]))
    )
    # MemoryStorage commits without yielding. Reconciliation may queue after that.
    await asyncio.sleep(0)
    try:
        assert [x.name for x in bridge.local.list_items()] == ["New"]
    finally:
        resume.set()
    success, _, added = await asyncio.gather(reconnect, deleted, created)
    assert success
    rows = await bridge.remote.async_list()
    assert len(rows) == 3 and {row.source_id for row in rows} == {added.id}
