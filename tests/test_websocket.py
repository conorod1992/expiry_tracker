from uuid import uuid4

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.expiry_tracker.const import (
    CONF_DEFAULT_URGENT_DAYS,
    CONF_DEFAULT_WARNING_THRESHOLDS,
    CONF_NOTIFICATION_SERVICE,
    CONF_NOTIFICATION_TARGET,
    CONF_USE_REMINDERS,
    DOMAIN,
)
from custom_components.expiry_tracker.manager import ExpiryTrackerManager
from custom_components.expiry_tracker.websocket_api import async_register_websocket_commands

from .conftest import MemoryStorage, item_data


async def setup(hass, hass_ws_client, token=None, *, options=None, records=None):
    manager = ExpiryTrackerManager(MemoryStorage(records), lambda: None)
    await manager.async_load()
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options or {})
    entry.runtime_data = manager
    entry.add_to_hass(hass)
    client = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    async_register_websocket_commands(hass)
    return client


async def test_admin_crud_renew_ack_and_filters(hass, hass_ws_client):
    client = await setup(hass, hass_ws_client)
    await client.send_json_auto_id(
        {
            "type": "expiry_tracker/create",
            "name": "Passport",
            "expiry_date": "2027-08-19",
            "aliases": ["travel document"],
            "actionable_mode": "immediate",
        }
    )
    created = await client.receive_json()
    assert created["success"]
    item_id = created["result"]["id"]
    await client.send_json_auto_id(
        {"type": "expiry_tracker/list", "search": "travel", "actionable_only": True}
    )
    assert (await client.receive_json())["result"]["items"][0]["id"] == item_id
    await client.send_json_auto_id({"type": "expiry_tracker/acknowledge", "item_id": item_id})
    assert (await client.receive_json())["result"]["acknowledged"]
    await client.send_json_auto_id(
        {"type": "expiry_tracker/renew", "item_id": item_id, "new_expiry_date": "2037-08-19"}
    )
    assert (await client.receive_json())["result"]["expiry_date"] == "2037-08-19"


async def test_create_uses_configured_collection_defaults_when_omitted(hass, hass_ws_client):
    client = await setup(
        hass,
        hass_ws_client,
        options={
            CONF_DEFAULT_WARNING_THRESHOLDS: [45, 10],
            CONF_DEFAULT_URGENT_DAYS: 4,
        },
    )
    await client.send_json_auto_id(
        {
            "type": "expiry_tracker/create",
            "name": "Passport",
            "expiry_date": "2027-08-19",
        }
    )
    created = await client.receive_json()
    assert created["success"]
    assert created["result"]["warning_thresholds"] == [45, 10]
    assert created["result"]["urgent_days_before"] == 4


async def test_search_filters_before_limit_and_can_include_closed(hass, hass_ws_client):
    records = [
        {
            **item_data(name=f"Item {index:03d}", category="Other"),
            "id": str(uuid4()),
        }
        for index in range(500)
    ]
    target_id = str(uuid4())
    records.append(
        {
            **item_data(name="Item ZZZ", category="Target", closed=True),
            "id": target_id,
        }
    )
    client = await setup(hass, hass_ws_client, records=records)

    await client.send_json_auto_id(
        {
            "type": "expiry_tracker/list",
            "search": "item",
            "category": "Target",
            "closed": True,
        }
    )
    result = await client.receive_json()
    assert result["success"]
    assert result["result"]["pagination"]["total"] == 1
    assert [item["id"] for item in result["result"]["items"]] == [target_id]


async def test_non_admin_reads_but_cannot_mutate(hass, hass_ws_client, hass_read_only_access_token):
    await setup(hass, hass_ws_client)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "expiry_tracker/list"})
    assert (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {"type": "expiry_tracker/create", "name": "No", "expiry_date": "2027-01-01"}
    )
    denied = await client.receive_json()
    assert not denied["success"] and denied["error"]["code"] == "unauthorized"


async def test_non_admin_settings_hide_notification_identifiers(
    hass, hass_ws_client, hass_read_only_access_token
):
    await setup(
        hass,
        hass_ws_client,
        options={
            CONF_DEFAULT_WARNING_THRESHOLDS: [45, 10],
            CONF_DEFAULT_URGENT_DAYS: 4,
            CONF_USE_REMINDERS: False,
            CONF_NOTIFICATION_SERVICE: "notify.mobile_app_personal_phone",
            CONF_NOTIFICATION_TARGET: "private-target-id",
        },
    )
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "expiry_tracker/settings"})
    result = await client.receive_json()

    assert result["success"]
    options = result["result"]["options"]
    assert options == {
        CONF_DEFAULT_WARNING_THRESHOLDS: [45, 10],
        CONF_DEFAULT_URGENT_DAYS: 4,
        CONF_USE_REMINDERS: False,
    }
    assert CONF_NOTIFICATION_SERVICE not in options
    assert CONF_NOTIFICATION_TARGET not in options
    assert "personal_phone" not in repr(result)
    assert "private-target-id" not in repr(result)


async def test_settings_reports_native_delivery_when_reminders_are_inactive(hass, hass_ws_client):
    client = await setup(hass, hass_ws_client)
    await client.send_json_auto_id({"type": "expiry_tracker/settings"})
    result = await client.receive_json()
    assert result["success"]
    assert result["result"]["capabilities"]["delivery_backend"] == "native"
    assert not result["result"]["capabilities"]["reminders_available"]


async def test_settings_reports_reminders_as_the_active_delivery_backend(hass, hass_ws_client):
    client = await setup(hass, hass_ws_client)
    for service in ("create", "list", "update", "delete", "external_action"):
        hass.services.async_register("reminders", service, lambda call: None)
    hass.data["expiry_tracker_reminders_active"] = True
    await client.send_json_auto_id({"type": "expiry_tracker/settings"})
    result = await client.receive_json()
    assert result["success"]
    assert result["result"]["capabilities"]["delivery_backend"] == "reminders"


async def test_settings_and_delivery_update_use_existing_reminders_option(hass, hass_ws_client):
    client = await setup(hass, hass_ws_client)
    for service in ("create", "list", "update", "delete", "external_action"):
        hass.services.async_register("reminders", service, lambda call: None)
    await client.send_json_auto_id({"type": "expiry_tracker/settings"})
    available = await client.receive_json()
    assert available["result"]["capabilities"]["reminders_available"]
    await client.send_json_auto_id(
        {"type": "expiry_tracker/update_delivery", CONF_USE_REMINDERS: True}
    )
    updated = await client.receive_json()
    assert updated["success"]
    assert updated["result"]["options"][CONF_USE_REMINDERS] is True
    assert updated["result"]["updated"] is True
    assert "capabilities" not in updated["result"]
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.options == {CONF_USE_REMINDERS: True}


async def _call(client, command, **args):
    await client.send_json_auto_id({"type": "expiry_tracker/" + command, **args})
    return await client.receive_json()


async def test_non_admin_projections_and_all_new_commands(
    hass, hass_ws_client, hass_read_only_access_token
):
    key = str(uuid4())
    item = item_data(
        id=key,
        notes="admin-only",
        aliases=["alternate"],
        closed_reason="hidden",
        closed=True,
        history=[{"type": "closed", "reason": "admin-only"}],
    )
    client = await setup(hass, hass_ws_client, hass_read_only_access_token, records=[item])
    detail = (await _call(client, "get", item_id=key))["result"]
    page = (await _call(client, "list", closed=True))["result"]
    for row in [detail, page["items"][0]]:
        assert row["name"] == "Passport"
        assert (
            not {"history", "notes", "aliases", "closed_reason", "last_notifications"} & row.keys()
        )
    for command, payload in [
        ("test_notification", {}),
        ("preview_renewal", {"item_id": key}),
        ("complete", {"item_id": key}),
        ("proposal", {"action": "review", "confirmation_id": "other"}),
    ]:
        result = await _call(client, command, **payload)
        assert not result["success"] and result["error"]["code"] == "unauthorized"


async def test_revision_and_preview_agree_with_completed_cycle(hass, hass_ws_client):
    client = await setup(hass, hass_ws_client)
    created = (
        await _call(
            client,
            "create",
            name='Confirm "Quotes"',
            expiry_date="2020-12-31",
            actionable_mode="date",
            actionable_from="2020-12-01",
            recurrence_months=12,
        )
    )["result"]
    expected = {"item_id": created["id"], "expected_revision": created["revision"]}
    preview = (await _call(client, "preview_renewal", **expected))["result"]
    assert preview["new_expiry_date"].endswith("-12-31")
    assert preview["actionable_from"].endswith("-12-01")
    renewed = (await _call(client, "complete", **expected))["result"]
    assert renewed["expiry_date"] == preview["new_expiry_date"]
    assert renewed["actionable_from"] == preview["actionable_from"]
    for command in ("update", "renew", "preview_renewal", "delete", "close", "acknowledge"):
        response = await _call(client, command, **expected)
        assert not response["success"] and response["error"]["code"] == "conflict"
    assert (await _call(client, "get", item_id=created["id"]))["result"]["revision"] == renewed[
        "revision"
    ]


async def test_notification_status_and_saved_target_only(hass, hass_ws_client):
    client = await setup(
        hass, hass_ws_client, options={"notification_service": "notify.send_message"}
    )

    async def status():
        return (await _call(client, "settings"))["result"]["capabilities"]["native_status"]

    assert await status() == "unavailable"
    calls = []

    async def send(call):
        calls.append(call.data)
        if len(calls) == 1:
            raise RuntimeError("sink unavailable")

    hass.services.async_register("notify", "send_message", send)
    assert await status() == "missing_target"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "notification_target": "notify.test"}
    )
    assert await status() == "target_unavailable"
    hass.states.async_set("notify.test", "unavailable")
    assert await status() == "target_unavailable"
    hass.states.async_set("notify.test", "unknown")
    assert await status() == "ready"
    assert not (await _call(client, "test_notification", target="notify.other"))["success"]
    assert not calls
    assert not (await _call(client, "test_notification"))["success"]
    assert await status() == "failed"
    assert (await _call(client, "test_notification"))["result"] == {"sent": True}
    assert await status() == "ready"
    assert len(calls) == 2 and all(c["entity_id"] == "notify.test" for c in calls)


async def test_subscription_contains_only_change_or_renew_id(hass, hass_ws_client):
    from homeassistant.helpers.dispatcher import async_dispatcher_send

    from custom_components.expiry_tracker.const import RENEWAL_REQUESTED_EVENT, SIGNAL_UPDATED

    client = await setup(hass, hass_ws_client)
    subscribed = await _call(client, "subscribe")
    async_dispatcher_send(hass, SIGNAL_UPDATED)
    assert (await client.receive_json())["event"] == {"type": "changed"}
    hass.bus.async_fire(RENEWAL_REQUESTED_EVENT, {"item_id": "a", "secret": "no"})
    assert (await client.receive_json())["event"] == {"type": "renew", "item_id": "a"}
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": subscribed["id"]})
    assert (await client.receive_json())["success"]


async def test_missing_notify_entity_does_not_consume_a_delivery(hass, hass_ws_client):
    from homeassistant.components.notify import DATA_COMPONENT, NotifyEntity
    from homeassistant.setup import async_setup_component
    from homeassistant.util import dt as dt_util

    from custom_components.expiry_tracker.notifications import async_process_notifications

    assert await async_setup_component(hass, "notify", {})
    assert hass.services.has_service("notify", "send_message")
    key = str(uuid4())
    client = await setup(
        hass,
        hass_ws_client,
        options={
            "notification_service": "notify.send_message",
            "notification_target": "notify.previous_phone",
        },
        records=[item_data(id=key, expiry_date=dt_util.now().date().isoformat())],
    )
    manager = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    await async_process_notifications(hass)
    assert not manager.get_item(key).last_notifications
    assert (await _call(client, "settings"))["result"]["capabilities"][
        "native_status"
    ] == "target_unavailable"
    assert not (await _call(client, "test_notification"))["success"]

    delivered = []

    class TestDestination(NotifyEntity):
        _attr_name = "Previous phone"
        _attr_unique_id = "expiry-test-phone"

        async def async_send_message(self, message, title=None):
            delivered.append(message)

    target = TestDestination()
    await hass.data[DATA_COMPONENT].async_add_entities([target])
    await hass.async_block_till_done()
    assert target.entity_id == "notify.previous_phone"
    await async_process_notifications(hass)
    await async_process_notifications(hass)
    assert len(delivered) == 1 and "expires today" in delivered[0]
    assert set(manager.get_item(key).last_notifications) == {"expiry"}


async def test_delivery_health_change_refreshes_an_open_panel(hass, hass_ws_client, monkeypatch):
    from custom_components.expiry_tracker import reminder_recovery
    from custom_components.expiry_tracker.helpers import get_entry

    client = await setup(
        hass,
        hass_ws_client,
        options={
            CONF_NOTIFICATION_SERVICE: "notify.send_message",
            CONF_NOTIFICATION_TARGET: "notify.destination",
        },
    )
    hass.services.async_register("notify", "send_message", lambda _: None)
    entry = get_entry(hass)
    monkeypatch.setattr(
        reminder_recovery, "async_track_time_interval", lambda _, tick, interval: tick
    )
    tick = reminder_recovery.async_setup_reminder_recovery(hass, entry)
    assert (await _call(client, "subscribe"))["success"]
    assert (await _call(client, "settings"))["result"]["capabilities"][
        "native_status"
    ] == "target_unavailable"

    for state, expected in (("unknown", "ready"), ("unavailable", "target_unavailable")):
        hass.states.async_set("notify.destination", state)
        await tick(None)
        await tick(None)  # No duplicate signal while status stays the same.
        await hass.async_block_till_done()
        await client.send_json_auto_id({"type": "expiry_tracker/settings"})
        assert (await client.receive_json()).get("event") == {"type": "changed"}
        assert (await client.receive_json())["result"]["capabilities"]["native_status"] == expected
