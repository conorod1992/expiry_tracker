"""Tests for the optional public-service Reminders adapter."""

from datetime import date
from types import SimpleNamespace

import pytest

from custom_components.expiry_tracker.const import CONF_USE_REMINDERS
from custom_components.expiry_tracker.manager import ExpiryTrackerManager
from custom_components.expiry_tracker.reminder_recovery import async_recover_reminders
from custom_components.expiry_tracker.reminders import (
    CLEANUP_ON_READY,
    ReminderBackend,
    async_cleanup_reminders,
    async_setup_reminders,
    reminders_available,
    uses_reminders,
)

from .conftest import MemoryStorage, item_data, lifecycle_event


class Services:
    def __init__(self, available=True, missing=(), fail_list=False):
        self.available = available
        self.missing = set(missing)
        self.fail_list = fail_list
        self.calls = []

    def has_service(self, domain, service):
        return (
            self.available
            and domain == "reminders"
            and service in {"create", "list", "update", "delete", "external_action"}
            and service not in self.missing
        )

    async def async_call(self, domain, service, data, **kwargs):
        self.calls.append((domain, service, data, kwargs))
        self.last_call = (domain, service, data, kwargs)
        if self.fail_list and domain == "reminders" and service == "list":
            raise RuntimeError("owner access rejected")
        if domain == "reminders" and service == "list":
            return {"reminders": []}
        return None


class Bus:
    def async_fire(self, event_type, data):
        self.last_event = (event_type, data)

    def async_listen(self, event_type, listener):
        self.listener = (event_type, listener)
        return lambda: None


class Auth:
    def __init__(self, users=None):
        self.users = users or [
            SimpleNamespace(
                id="owner-user",
                is_owner=True,
                is_active=True,
                system_generated=False,
            )
        ]

    async def async_get_users(self):
        return self.users


def hass_for(*, services=None, users=None):
    return SimpleNamespace(
        services=services or Services(),
        bus=Bus(),
        auth=Auth(users),
        data={},
    )


def test_capability_requires_all_public_services():
    assert reminders_available(SimpleNamespace(services=Services()))
    assert not reminders_available(SimpleNamespace(services=Services(False)))
    assert not reminders_available(SimpleNamespace(services=Services(missing={"external_action"})))


async def test_missing_external_action_keeps_native_notifications_active():
    manager = ExpiryTrackerManager(MemoryStorage(), lambda: None)
    await manager.async_load()
    hass = hass_for(services=Services(missing={"external_action"}))
    entry = SimpleNamespace(options={CONF_USE_REMINDERS: True})
    assert await async_setup_reminders(hass, entry, manager) is None
    assert hass.data["expiry_tracker_reminders_active"] is False


async def test_setup_uses_home_assistant_owner_context_before_activating():
    manager = ExpiryTrackerManager(MemoryStorage(), lambda: None)
    await manager.async_load()
    await manager.async_create_item(item_data(expiry_date="2026-10-01"))
    services = Services()
    hass = hass_for(services=services)
    entry = SimpleNamespace(options={CONF_USE_REMINDERS: True})

    unsubscribe = await async_setup_reminders(hass, entry, manager)

    assert unsubscribe is not None
    assert hass.data["expiry_tracker_reminders_active"] is True
    reminder_calls = [call for call in services.calls if call[0] == "reminders"]
    assert reminder_calls
    assert all(call[3]["context"].user_id == "owner-user" for call in reminder_calls)
    assert manager._change_listener is not None


async def test_failed_initial_owner_reconciliation_falls_back_to_native():
    manager = ExpiryTrackerManager(MemoryStorage(), lambda: None)
    await manager.async_load()
    hass = hass_for(services=Services(fail_list=True))
    entry = SimpleNamespace(options={CONF_USE_REMINDERS: True})

    assert await async_setup_reminders(hass, entry, manager) is None
    assert hass.data["expiry_tracker_reminders_active"] is False
    assert manager._change_listener is None


async def test_missing_active_owner_falls_back_to_native():
    manager = ExpiryTrackerManager(MemoryStorage(), lambda: None)
    await manager.async_load()
    users = [
        SimpleNamespace(
            id="inactive-owner",
            is_owner=True,
            is_active=False,
            system_generated=False,
        )
    ]
    hass = hass_for(users=users)
    entry = SimpleNamespace(options={CONF_USE_REMINDERS: True})

    assert await async_setup_reminders(hass, entry, manager) is None
    assert hass.data["expiry_tracker_reminders_active"] is False


@pytest.fixture
async def backend(monkeypatch):
    manager = ExpiryTrackerManager(MemoryStorage(), lambda: None)
    await manager.async_load()
    monkeypatch.setattr(
        "custom_components.expiry_tracker.reminders.local_today", lambda: date(2026, 8, 24)
    )
    return ReminderBackend(hass_for(), manager, "owner-user"), manager


async def test_milestones_have_stable_source_identity_and_do_not_replay_past_warnings(backend):
    adapter, manager = backend
    item = await manager.async_create_item(
        item_data(
            expiry_date="2026-09-10",
            warning_thresholds=[90, 7],
            actionable_offset_value=5,
            urgent_days_before=3,
        )
    )
    milestones = adapter._milestones(item)
    assert "warning_90" not in milestones
    assert milestones["warning_7"]["source"] == "expiry_tracker"
    assert milestones["warning_7"]["source_id"] == item.id
    assert milestones["warning_7"]["source_event"] == "warning_7"
    assert milestones["warning_7"]["acknowledgement_policy"] == "not_required"
    assert milestones["warning_7"]["allow_manual_completion"] is False
    assert milestones["warning_7"]["external_actions"] == []
    assert milestones["actionable"]["external_actions"] == [{"id": "renewed", "label": "Renewed"}]
    assert milestones["actionable"]["allow_manual_completion"] is False


async def test_stage_notification_toggles_apply_to_reminders_backend(backend):
    adapter, manager = backend
    item = await manager.async_create_item(
        item_data(
            expiry_date="2026-09-10",
            warning_thresholds=[7],
            actionable_offset_value=5,
            notify_actionable=False,
            notify_urgent=False,
            notify_expiry=False,
        )
    )

    milestones = adapter._milestones(item)

    assert set(milestones) == {"warning_7"}


async def test_disabled_attention_stage_does_not_hide_same_day_warning(backend):
    adapter, manager = backend
    item = await manager.async_create_item(
        item_data(
            expiry_date="2026-09-10",
            warning_thresholds=[17],
            actionable_mode="date",
            actionable_from="2026-08-24",
            urgent_days_before=1,
            notify_actionable=False,
        )
    )

    milestones = adapter._milestones(item)

    assert "actionable" not in milestones
    assert "warning_17" in milestones


async def test_passive_expiry_toggle_applies_to_reminders_backend(backend):
    adapter, manager = backend
    item = await manager.async_create_item(
        item_data(
            expiry_date="2026-09-10",
            requires_action=False,
            warning_thresholds=[],
            notify_expiry=False,
        )
    )

    assert adapter._milestones(item) == {}


async def test_custom_completion_label_respects_reminders_external_action_limit(backend):
    adapter, manager = backend
    label = "x" * 80
    item = await manager.async_create_item(
        item_data(actionable_mode="immediate", action_type="custom", custom_action_label=label)
    )

    external_label = adapter._milestones(item)["actionable"]["external_actions"][0]["label"]

    assert external_label == "x" * 64


async def test_expiry_day_uses_expiry_attention_stage(backend, monkeypatch):
    adapter, manager = backend
    monkeypatch.setattr(
        "custom_components.expiry_tracker.reminders.local_today", lambda: date(2026, 9, 10)
    )
    item = await manager.async_create_item(item_data(expiry_date="2026-09-10"))
    milestones = adapter._milestones(item)
    assert set(milestones) == {"expiry"}
    assert milestones["expiry"]["acknowledgement_policy"] == "required"


async def test_current_attention_stage_is_reconciled_without_replaying_warnings(backend):
    adapter, manager = backend
    item = await manager.async_create_item(
        item_data(expiry_date="2026-09-10", actionable_mode="immediate", warning_thresholds=[90])
    )
    milestones = adapter._milestones(item)
    assert "warning_90" not in milestones
    assert milestones["actionable"]["due"] == "2026-08-24 09:00:00"


async def test_dismiss_lifecycle_acknowledges_only_matching_stage(backend):
    adapter, manager = backend
    adapter.hass.data["expiry_tracker_reminders_active"] = True
    item = await manager.async_create_item(item_data(actionable_mode="immediate"))
    await adapter.async_lifecycle(
        SimpleNamespace(
            data={
                "source": "other",
                "action": "dismissed",
                "source_id": item.id,
                "source_event": "actionable",
            }
        )
    )
    assert not manager.get_item(item.id).acknowledged
    await adapter.async_lifecycle(
        SimpleNamespace(
            data={
                "source": "expiry_tracker",
                "action": "dismissed",
                "source_id": item.id,
                "source_event": "warning_7",
            }
        )
    )
    assert not manager.get_item(item.id).acknowledged
    await adapter.async_lifecycle(
        SimpleNamespace(
            data={
                "source": "expiry_tracker",
                **lifecycle_event(adapter, item),
                "action": "dismissed",
                "source_id": item.id,
                "source_event": "actionable",
            }
        )
    )
    assert manager.get_item(item.id).acknowledged_stage == "actionable"


async def test_inactive_backend_ignores_stale_lifecycle_events(backend):
    adapter, manager = backend
    item = await manager.async_create_item(item_data(actionable_mode="immediate"))

    await adapter.async_lifecycle(
        SimpleNamespace(
            data={
                "source": "expiry_tracker",
                "action": "acknowledged",
                "source_id": item.id,
                "source_event": "actionable",
            }
        )
    )

    assert not manager.get_item(item.id).acknowledged


async def test_external_renewed_requests_confirmation_without_renewing(backend):
    adapter, manager = backend
    adapter.hass.data["expiry_tracker_reminders_active"] = True
    item = await manager.async_create_item(
        item_data(actionable_mode="immediate", recurrence_months=12)
    )
    await adapter.async_lifecycle(
        SimpleNamespace(
            data={
                "source": "expiry_tracker",
                **lifecycle_event(adapter, item, external=True),
                "action": "external_action_selected",
                "external_action_id": "renewed",
                "source_id": item.id,
                "source_event": "actionable",
            }
        )
    )
    assert manager.get_item(item.id).expiry_date == date(2027, 8, 19)
    assert adapter.hass.bus.last_event[0] == "expiry_tracker_renewal_requested"
    assert "?renew=" in adapter.hass.services.last_call[2]["message"]


async def test_generic_completion_cannot_renew(backend):
    adapter, manager = backend
    adapter.hass.data["expiry_tracker_reminders_active"] = True
    item = await manager.async_create_item(item_data(actionable_mode="immediate"))
    for action in ("manually_completed", "automatically_completed"):
        await adapter.async_lifecycle(
            SimpleNamespace(
                data={
                    "source": "expiry_tracker",
                    "action": action,
                    "source_id": item.id,
                    "source_event": "actionable",
                }
            )
        )
    unchanged = manager.get_item(item.id)
    assert unchanged.expiry_date == date(2027, 8, 19)
    assert not unchanged.acknowledged


async def test_reconciliation_does_not_create_duplicates_after_restart(backend):
    adapter, manager = backend
    item = await manager.async_create_item(item_data(expiry_date="2026-10-01"))
    remote: list[dict] = []
    created = 0

    async def call(service, data, *, response=False):
        nonlocal created
        if service == "list":
            return {"reminders": remote}
        if service == "create":
            created += 1
            remote.append({"id": str(created), **data})
        return None

    adapter._call = call  # type: ignore[method-assign]
    await adapter.async_reconcile(item)
    await adapter.async_reconcile(item)
    assert created == len(adapter._milestones(item))


async def test_full_snapshot_before_pruning_and_retry(backend):
    adapter, _ = backend
    rows = [
        {
            "id": str(i),
            "source": "expiry_tracker",
            "user_id": "owner-user",
            "source_id": f"orphan-{i}",
        }
        for i in range(501)
    ]
    rows.extend(
        [
            {**rows[0], "id": "other", "source": "other"},
            {**rows[0], "id": "otheruser", "user_id": "other"},
        ]
    )
    pages = []
    first = True

    async def call(service, data, *, response=False):
        nonlocal first
        if service == "list":
            offset = data["offset"]
            pages.append(offset)
            return {
                "total": len(rows),
                "offset": offset,
                "reminders": rows[offset : offset + data["limit"]],
            }
        assert service == "delete" and pages[:2] == [0, 500]
        if first:
            first = False
            raise RuntimeError("interrupted")
        rows.remove(next(r for r in rows if r["id"] == data["reminder_id"]))

    adapter._call = call
    assert await adapter.async_reconcile_all()
    assert adapter.cleanup_pending
    assert len(rows) == 3
    assert await adapter.async_reconcile_all()
    assert not adapter.needs_recovery
    assert [r["id"] for r in rows] == ["other", "otheruser"]


async def test_incomplete_remote_listing_never_prunes(backend):
    adapter, _ = backend
    calls = []

    async def call(service, data, *, response=False):
        calls.append(service)
        return {
            "total": 2,
            "reminders": [{"id": "1", "source_id": "gone", "source": "expiry_tracker"}]
            if len(calls) == 1
            else [],
        }

    adapter._call = call
    assert not await adapter.async_reconcile_all()
    assert calls == ["list", "list"]


async def test_isolate_failed_record_clear_partial_and_retry(backend):
    adapter, manager = backend
    bad, good = [await manager.async_create_item(item_data(name=name)) for name in ("Bad", "Good")]
    rows = []
    fail = True

    async def call(service, data, *, response=False):
        if service == "list":
            return {"reminders": rows.copy()}
        if service == "create":
            assert data.get("escalation", {}) is not None
            if fail and data["source_id"] == bad.id and data["source_event"] == "expiry":
                raise ValueError("Rejected")
            rows.append({"id": data["source_id"] + data["source_event"], **data})
        elif service == "delete":
            rows.remove(next(r for r in rows if r["id"] == data["reminder_id"]))
        else:
            pytest.fail(service)

    adapter._call = call
    assert await adapter.async_reconcile_all()
    assert adapter.failed_ids == adapter.fallback_ids == {bad.id}
    assert {row["source_id"] for row in rows} == {good.id}
    assert len(rows) == len({row["due"] for row in rows}) == 6
    fail = False
    assert await adapter.async_reconcile_all()
    assert not adapter.needs_recovery and not adapter.fallback_ids
    assert len(rows) == 12


async def test_late_events_cannot_dismiss_new_cycle_or_another_user(backend):
    adapter, manager = backend
    adapter.hass.data["expiry_tracker_reminders_active"] = True
    item = await manager.async_create_item(item_data(actionable_mode="immediate"))
    old = {
        "id": "old-reminder",
        "current_occurrence_id": "old-occurrence",
        "occurrence_history": [{"id": "old-occurrence", "status": "acknowledged"}],
        **adapter._milestones(item)["actionable"],
    }
    await manager.async_renew(item.id, date(2028, 8, 19))

    async def call(*args, **kwargs):
        return {"reminders": [old]}

    adapter._call = call
    event = {
        "source": "expiry_tracker",
        "source_id": item.id,
        "source_event": "actionable",
        "action": "dismissed",
        "user_id": "owner-user",
        "reminder_id": "old-reminder",
        "occurrence_id": "old-occurrence",
    }
    await adapter.async_lifecycle(SimpleNamespace(data=event))
    for override in (
        {"user_id": "other"},
        {"reminder_id": None},
        {"occurrence_id": None},
        {"source_event": "urgent", "reminder_id": None},
    ):
        await adapter.async_lifecycle(SimpleNamespace(data={**event, **override}))
    assert not manager.get_item(item.id).acknowledged


async def test_incomplete_or_uncommitted_reminder_events_do_not_change_items(backend):
    adapter, manager = backend
    adapter.hass.data["expiry_tracker_reminders_active"] = True
    item = await manager.async_create_item(
        item_data(actionable_mode="immediate", action_type="cancel")
    )
    event = {
        **lifecycle_event(adapter, item, external=True),
        "source": "expiry_tracker",
        "source_id": item.id,
        "source_event": "actionable",
        "action": "external_action",
        "external_action_id": "renewed",
    }
    for key in ("reminder_id", "occurrence_id", "user_id", "external_action_id"):
        await adapter.async_lifecycle(SimpleNamespace(data={**event, key: None}))
        assert manager.get_item(item.id) == item
    for changes in (
        {"occurrence_id": "previous"},
        {"action": "acknowledged"},
        {"user_id": "other"},
    ):
        await adapter.async_lifecycle(SimpleNamespace(data={**event, **changes}))
        assert manager.get_item(item.id) == item
    adapter._list.return_value[0]["occurrence_history"][0]["external_action_id"] = None
    await adapter.async_lifecycle(SimpleNamespace(data=event))
    assert manager.get_item(item.id) == item


async def test_partial_opt_out_holds_only_uncleared_items(backend):
    adapter, _ = backend
    hass = adapter.hass
    hass.data["expiry_tracker_reminders_active"] = True
    hass.data["expiry_tracker_reminders_backend"] = adapter
    records = [
        {"source": "expiry_tracker", "source_id": key, "id": "reminder" + key} for key in ["a", "b"]
    ]
    attempts = []

    async def call(service, data, *, response=False):
        if service == "list":
            return {"reminders": records.copy()}
        assert service == "delete"
        attempts.append(data["reminder_id"])
        if len(attempts) == 1:
            raise RuntimeError("interrupted during opt-out")
        records.remove(next(r for r in records if r["id"] == data["reminder_id"]))

    adapter._call = call
    assert not await async_cleanup_reminders(hass)
    assert attempts == ["remindera", "reminderb"]
    assert adapter.cleanup_pending
    assert uses_reminders(hass, "a")
    assert not uses_reminders(hass, "b")
    assert await async_cleanup_reminders(hass)
    assert not records and not uses_reminders(hass, "a")


async def test_disabled_on_startup_removes_late_companion_only_once(backend):
    _, manager = backend
    services = Services(available=False)
    hass = hass_for(services=services)
    entry = SimpleNamespace(options={CONF_USE_REMINDERS: False}, runtime_data=manager)
    hass.config_entries = SimpleNamespace(async_entries=lambda _: [entry])
    assert await async_setup_reminders(hass, entry, manager) is None
    assert hass.data[CLEANUP_ON_READY]
    assert await async_recover_reminders(hass, entry)
    assert not services.calls
    services.available = True
    assert await async_recover_reminders(hass, entry)
    assert await async_recover_reminders(hass, entry)
    assert [action for _, action, _, _ in services.calls] == ["list"]
    assert not hass.data.get(CLEANUP_ON_READY)


async def test_failed_edit_preserves_live_remote_occurrence_for_retry(backend):
    adapter, manager = backend
    item = await manager.async_create_item(item_data(actionable_mode="immediate"))
    existing = [{"id": "live", **adapter._milestones(item)["actionable"], "title": "Old title"}]
    calls = []

    async def call(service, data, *, response=False):
        calls.append(service)
        raise RuntimeError("update was rejected")

    adapter._call = call
    assert not await adapter._try_sync(item, existing)
    assert calls == ["update"]
    assert adapter.failed_ids == {item.id}
    assert not adapter.fallback_ids


@pytest.mark.parametrize(
    "record",
    [{"source_id": "incomplete"}, {"id": "incomplete"}, {"id": "incomplete", "source_id": ""}],
)
async def test_incomplete_owned_identity_never_prunes_or_creates(backend, record):
    adapter, manager = backend
    await manager.async_create_item(item_data())
    calls = []

    async def call(service, data, *, response=False):
        calls.append(service)
        return {"reminders": [{"source": "expiry_tracker", **record}]}

    adapter._call = call
    assert not await adapter.async_reconcile_all()
    assert calls == ["list"]


async def test_cannot_report_successful_cleanup_without_a_remote_id(backend):
    adapter, _ = backend

    async def call(service, data, *, response=False):
        assert service == "list"
        return {"reminders": [{"source": "expiry_tracker", "source_id": "local"}]}

    adapter._call = call
    assert not await adapter.async_remove_all()
    assert adapter.pending_delete_ids == {"local"}
