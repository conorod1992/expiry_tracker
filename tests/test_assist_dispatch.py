"""Exercise real API discovery, raw ToolInputs and response serialization."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.expiry_tracker import assist_changes
from custom_components.expiry_tracker.const import DOMAIN
from custom_components.expiry_tracker.llm import async_get_tools
from custom_components.expiry_tracker.models import ExpiryItem
from custom_components.expiry_tracker.queries import VIEWS

from .conftest import item_data

ADMIN_API = getattr(llm, "LLM_API_HOME_ASSISTANT", "expiry_tracker_management")
READS = {"query_expiry_items", "get_item", "preview_renewal"}
WRITES = {"add_item", "edit_item", "remove_item"}


@pytest.fixture
async def enabled(
    hass, enable_custom_integrations, hass_admin_user, hass_owner_user, hass_read_only_user
):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(
        domain=DOMAIN, data={}, options={"assist_write": True, "assist_read": True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert await async_setup_component(hass, "llm", {})
    await hass.async_block_till_done()
    yield entry
    if hasattr(entry, "runtime_data"):
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def context(user):
    return llm.LLMContext(
        platform="test",
        context=Context(user_id=user.id) if user else None,
        language="en",
        assistant="conversation",
        device_id=None,
    )


def names(api):
    return {
        t.name.removeprefix("expiry_tracker__")
        for t in api.tools
        if t.name.startswith("expiry_tracker__")
    }


async def call(api, tool="query_expiry_items", **args):
    original = args.copy()
    result = await api.async_call_tool(
        llm.ToolInput(tool_name=f"expiry_tracker__{tool}", tool_args=args)
    )
    assert args == original
    if hasattr(llm, "ToolResult"):
        assert isinstance(result, llm.ToolResult) and not result.error
        result = result.data
    json.dumps(result)
    return result


def check_schema(tool, api):
    if type(tool.parameters).__module__.startswith("probatio"):
        import probatio

        schema = probatio.to_openapi(
            tool.parameters, custom_serializer=api.custom_serializer, openapi_version="3.1.0"
        )
    else:
        from voluptuous_openapi import convert

        schema = convert(tool.parameters, custom_serializer=api.custom_serializer)
    assert schema["type"] == "object" and schema["properties"]
    json.dumps(schema)


async def test_discovery_permissions_and_compatibility(
    hass, enabled, hass_admin_user, hass_owner_user, hass_read_only_user
):
    for user in (hass_owner_user, hass_admin_user, hass_read_only_user):
        assert names(await llm.async_get_api(hass, "assist", context(user))) == READS
    assert async_get_tools(hass, context(None), "assist") is None
    assert async_get_tools(hass, context(hass_admin_user), "unknown") is None
    assert async_get_tools(hass, context(hass_read_only_user), ADMIN_API) is None
    with pytest.raises(Unauthorized):
        await llm.async_get_api(hass, ADMIN_API, context(hass_read_only_user))
    admin = await llm.async_get_api(hass, ADMIN_API, context(hass_admin_user))
    assert names(admin) == READS | WRITES
    for tool in admin.tools:
        if not tool.name.startswith("expiry_tracker__"):
            continue
        check_schema(tool, admin)
        assert tool.integration == DOMAIN
        if hasattr(llm, "ToolAnnotations"):
            assert tool.annotations.read_only == (tool.action in READS)
            assert not tool.annotations.open_world
            assert tool.annotations.destructive == (tool.action in {"remove_item", "edit_item"})
    cached = next(t for t in admin.tools if t.name.endswith("__remove_item"))
    with pytest.raises(Unauthorized):
        await cached.async_call(
            hass, llm.ToolInput(tool_name=cached.name, tool_args={}), context(hass_read_only_user)
        )
    await hass.config_entries.async_unload(enabled.entry_id)
    assert not names(await llm.async_get_api(hass, "assist", context(hass_owner_user)))
    with pytest.raises(HomeAssistantError):
        await call(admin)


async def test_defaults_opt_in_and_revocation(hass, enabled, hass_admin_user):
    old = await llm.async_get_api(hass, ADMIN_API, context(hass_admin_user))
    hass.config_entries.async_update_entry(enabled, options={})
    await hass.async_block_till_done()
    assert async_get_tools(hass, context(hass_admin_user), ADMIN_API) is None
    if not hasattr(llm, "LLM_API_HOME_ASSISTANT"):
        assert ADMIN_API not in [api.id for api in llm.async_get_apis(hass)]
    with pytest.raises(HomeAssistantError):
        await call(old, "add_item", name="blocked", expiry_date="2027-01-01")
    fresh = await llm.async_get_api(hass, "assist", context(hass_admin_user))
    assert names(fresh) == READS
    hass.config_entries.async_update_entry(enabled, options={"assist_read": False})
    await hass.async_block_till_done()
    assert not names(await llm.async_get_api(hass, "assist", context(hass_admin_user)))
    with pytest.raises(HomeAssistantError):
        await call(fresh)


async def test_minimal_raw_queries_privacy_and_dates(hass, enabled, hass_read_only_user):
    manager = enabled.runtime_data
    today = dt_util.now().date()

    def plus(days):
        return (today + timedelta(days=days)).isoformat()

    for name, days in (("Late", -1), ("Today", 0), ("Soon", 2), ("Later", 300)):
        await manager.async_create_item(
            item_data(
                name=name,
                expiry_date=plus(days),
                notes="secret text",
                category="Vehicle",
                aliases=["auto"],
                assist_shared=True,
                recurrence_months=12,
                expose_entity=False,
            )
        )
    hidden = await manager.async_create_item(item_data(name="hidden", expiry_date=plus(1)))
    disabled = await manager.async_create_item(
        item_data(name="disabled", enabled=False, assist_shared=True)
    )
    api = await llm.async_get_api(hass, "assist", context(hass_read_only_user))
    result = await call(api)
    assert result["total"] == 4 and result["count"] == 4 and not result["has_more"]
    assert result["as_of"] == today.isoformat() and result["timezone"] == hass.config.time_zone
    assert (await call(api, query="Soon"))["count"] == 1
    assert (await call(api, query="hidden"))["count"] == 0
    assert (await call(api, query="auto", category="vehicle"))["count"] == 4
    for view in VIEWS:
        assert (await call(api, view=view))["view"] == view
    for payload in (
        {"view": "unknown"},
        {"limit": 0},
        {"limit": 101},
        {"limit": True},
        {"offset": -1},
        {"end": "oops"},
        {"start": plus(2), "end": plus(1)},
        {"due_within_days": 7, "due_within_months": 1},
        {"category": []},
        {"include_private": True},
    ):
        with pytest.raises(HomeAssistantError):
            await call(api, **payload)
    for view in ("all", "next_expiry"):
        response = await call(api, view=view, due_within_days=7)
        assert [x["name"] for x in response["items"]] == ["Today", "Soon"]
    assert (await call(api, due_within_days=0))["total"] == 1
    assert (await call(api, due_within_days=7, include_overdue=True))["count"] == 3
    assert (await call(api, view="next_actionable", urgent_only=True))["count"] == 2
    page = await call(api, limit=1)
    assert page["has_more"] and page["next_offset"] == 1
    assert (await call(api, offset=page["next_offset"]))["count"] == 3
    for record in (hidden, disabled):
        for tool in ("get_item", "preview_renewal"):
            with pytest.raises(HomeAssistantError, match="No matching shared"):
                await call(api, tool, item_id=record.id)
    soon = (await call(api, query="soon"))["items"][0]
    detail = (await call(api, "get_item", item_id=soon["id"]))["item"]
    preview = await call(api, "preview_renewal", item_id=soon["id"])
    assert preview["preview"]["new_expiry_date"] > plus(2)
    assert manager.get_item(soon["id"]).expiry_date.isoformat() == plus(2)
    for value in (detail, soon, preview["preview"]):
        assert (
            not {
                "notes",
                "history",
                "aliases",
                "last_notifications",
                "acknowledged_at",
                "closed_reason",
            }
            & value.keys()
        )
        assert "secret text" not in json.dumps(value)


async def test_search_after_500_and_window_filters(hass, enabled, hass_read_only_user):
    manager = enabled.runtime_data
    today = dt_util.now().date()
    records = [
        ExpiryItem.create(
            item_data(name=f"Item {i:03}", expiry_date=today.isoformat(), assist_shared=True)
        )
        for i in range(500)
    ]
    target = ExpiryItem.create(
        item_data(
            name="Zed", expiry_date=(today + timedelta(days=300)).isoformat(), assist_shared=True
        )
    )
    # Seed one snapshot without producing 501 separate disk writes.
    await manager._storage.async_save([i.to_dict() for i in [*records, target]])
    await manager.async_load()
    api = await llm.async_get_api(hass, "assist", context(hass_read_only_user))
    assert (await call(api, query="Zed"))["items"][0]["id"] == target.id
    assert (await call(api, offset=500))["items"][0]["id"] == target.id
    opening = (target.expiry_date - timedelta(days=30)).isoformat()
    result = await call(api, date_field="actionable", start=opening, end=opening)
    assert result["total"] == 1
    assert result["items"][0]["name"] == "Zed"


async def test_confirmed_add_edit_remove_with_replay_and_user_checks(
    hass, enabled, hass_admin_user, hass_owner_user
):
    async def turn(tool, user=hass_admin_user, **args):
        return await call(await llm.async_get_api(hass, ADMIN_API, context(user)), tool, **args)

    manager = enabled.runtime_data
    api = await llm.async_get_api(hass, ADMIN_API, context(hass_admin_user))
    draft = await call(
        api, "add_item", name="Travel", expiry_date="2030-07-12", recurrence_months=6
    )
    assert draft["confirmation_required"] and draft["changes"]["assist_shared"]
    assert not manager.list_items()
    confirm = {"confirmation_id": draft["confirmation_id"]}
    with pytest.raises(HomeAssistantError):
        await call(api, "add_item", **confirm)
    with pytest.raises(HomeAssistantError):
        await turn("add_item", hass_owner_user, **confirm)
    with pytest.raises(HomeAssistantError):
        await turn("edit_item", **confirm)
    with pytest.raises(HomeAssistantError):
        await turn("add_item", **confirm, name="Substituted")
    created = await turn("add_item", **confirm)
    key = created["item"]["id"]
    assert key == draft["after"]["id"] and manager.get_item(key).name == "Travel"
    with pytest.raises(HomeAssistantError):
        await turn("add_item", **confirm)
    edit = await turn("edit_item", item_id=key, category="Trips", name="New travel")
    assert edit["before"]["name"] == "Travel"
    assert manager.get_item(key).name == "Travel"
    changed = await turn("edit_item", confirmation_id=edit["confirmation_id"])
    assert changed["item"]["category"] == "Trips" and manager.get_item(key).recurrence_months == 6
    remove = await turn("remove_item", item_id=key)
    assert remove["permanent"] and manager.get_item(key).name == "New travel"
    results = await asyncio.gather(
        *(turn("remove_item", confirmation_id=remove["confirmation_id"]) for _ in range(2)),
        return_exceptions=True,
    )
    assert len([r for r in results if isinstance(r, dict) and r["deleted"]]) == 1
    assert len([r for r in results if isinstance(r, HomeAssistantError)]) == 1
    assert not manager.list_items()


async def test_reject_stale_expired_unshared_and_invalid_changes(
    hass, enabled, hass_admin_user, monkeypatch
):
    async def turn(tool, **args):
        return await call(
            await llm.async_get_api(hass, ADMIN_API, context(hass_admin_user)), tool, **args
        )

    manager = enabled.runtime_data
    record = await manager.async_create_item(item_data(assist_shared=True))
    private = await manager.async_create_item(item_data())
    with pytest.raises(
        HomeAssistantError, match="id returned by expiry_tracker__query_expiry_items as item_id"
    ):
        await turn("remove_item")
    for name, args in [
        ("remove_item", {"item_id": private.id}),
        ("edit_item", {"item_id": private.id, "name": "X"}),
        ("remove_item", {"name": "Passport"}),
        ("edit_item", {"item_id": record.id, "assist_shared": True}),
        ("edit_item", {"item_id": record.id, "history": []}),
        ("edit_item", {"item_id": record.id}),
        ("add_item", {"name": "Missing date"}),
        ("add_item", {"name": "New", "expiry_date": "2027-02-29"}),
        ("add_item", {"name": "New", "expiry_date": "2027-02-28", "confirmed": True}),
    ]:
        with pytest.raises(HomeAssistantError):
            await turn(name, **args)
    pending = await turn("edit_item", item_id=record.id, name="Conflict")
    await manager.async_update_item(record.id, {"name": "Latest"})
    with pytest.raises(HomeAssistantError, match="changed"):
        await turn("edit_item", confirmation_id=pending["confirmation_id"])
    pending = await turn("remove_item", item_id=record.id)
    now = assist_changes.monotonic()
    monkeypatch.setattr(assist_changes, "monotonic", lambda: now + 301)
    with pytest.raises(HomeAssistantError, match="expired"):
        await turn("remove_item", confirmation_id=pending["confirmation_id"])
    assert manager.get_item(record.id).name == "Latest"


async def test_panel_approval_bound_to_requesting_administrator(
    hass, enabled, hass_admin_user, hass_ws_client
):
    api = await llm.async_get_api(hass, ADMIN_API, context(hass_admin_user))
    refresh = await hass.auth.async_create_refresh_token(
        hass_admin_user, client_id="https://test.local/"
    )
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    for decision in ("cancel", "approve"):
        draft = await call(api, "add_item", name="Draft", expiry_date="2029-03-08")

        async def panel(action, confirmation_id=draft["confirmation_id"]):
            await ws.send_json_auto_id(
                {
                    "type": "expiry_tracker/proposal",
                    "confirmation_id": confirmation_id,
                    "action": action,
                }
            )
            return await ws.receive_json()

        response = await panel("review")
        assert response["result"]["after"]["name"] == "Draft"
        assert (await panel(decision))["success"]
        assert not (await panel("approve"))["success"]
    assert len(enabled.runtime_data.list_items()) == 1


async def test_edit_proposal_predicts_reset_before_confirm(hass, enabled, hass_admin_user):
    async def turn(**fields):
        api = await llm.async_get_api(hass, ADMIN_API, context(hass_admin_user))
        return await call(api, "edit_item", **fields)

    manager = enabled.runtime_data
    record = await manager.async_create_item(
        item_data(
            assist_shared=True,
            expiry_date="2035-09-10",
            actionable_mode="immediate",
            notes="Private draft",
        )
    )
    await manager.async_acknowledge(record.id)
    proposal = await turn(item_id=record.id, expiry_date="2035-10-10")
    assert proposal["previous"] == {"expiry_date": "2035-09-10"}
    assert "Private draft" not in json.dumps(proposal)
    assert proposal["resets_dismissal"] and proposal["before"]["dismissed"]
    assert not proposal["after"]["dismissed"] and proposal["after"]["requires_attention"]
    assert manager.get_item(record.id).acknowledged
    saved = await turn(confirmation_id=proposal["confirmation_id"])
    assert saved["item"] == proposal["after"]
