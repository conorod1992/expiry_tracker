"""Exercise Home Assistant's real serializers, service dispatch and permissions."""

import threading
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.expiry_tracker.config_flow import parse_thresholds
from custom_components.expiry_tracker.const import DOMAIN


@pytest.fixture
async def installed(hass, enable_custom_integrations):
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("raw", "expected"), [("", []), ("0", [0]), ("30, 0, 7,30", [30, 7, 0]), (" 36500 ", [36500])]
)
def test_thresholds(raw, expected):
    assert parse_thresholds(raw) == expected


@pytest.mark.parametrize("raw", ["30,,1", "-1", "1.5", "36501", "abc", "4,"])
def test_invalid_thresholds(raw):
    with pytest.raises(ValueError):
        parse_thresholds(raw)


async def test_real_options_http(hass, installed, hass_client, hass_ws_client):
    calls = []

    async def sink(call):
        calls.append(call.data)

    hass.services.async_register("notify", "example", sink)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "expiry_tracker/settings"})
    assert (await ws.receive_json())["result"]["capabilities"]["native_status"] == "unconfigured"
    client = await hass_client()
    url = "/api/config/config_entries/options/flow"

    async def open_options():
        response = await client.post(url, json={"handler": installed.entry_id})
        assert response.status == 200
        form = await response.json()
        assert form["type"] == "form"
        return form

    form = await open_options()
    target = url + "/" + form["flow_id"]
    data = {
        "show_panel": True,
        "default_warning_thresholds": "-10",
        "default_urgent_days": 5,
        "notification_service": "notify.example",
        "notification_target": "",
        "assist_read": True,
        "assist_write": False,
    }
    failed = await client.post(target, json=data)
    assert (await failed.json())["errors"] == {"default_warning_thresholds": "invalid_thresholds"}
    data["default_warning_thresholds"] = " 0, 30, 7, 30 "
    invalid = await client.post(target, json={**data, "notification_service": "other.service"})
    assert "notification_service" in (await invalid.json())["errors"]
    saved = await client.post(target, json=data)
    assert (await saved.json())["type"] == "create_entry"
    await hass.async_block_till_done()
    assert installed.options["notification_service"] == "notify.example"
    assert installed.options["default_warning_thresholds"] == [30, 7, 0]
    again = await open_options()
    assert (
        next(f for f in again["data_schema"] if f["name"] == "default_warning_thresholds")[
            "description"
        ]["suggested_value"]
        == "30, 7, 0"
    )
    saved = await client.post(
        url + "/" + again["flow_id"], json={**data, "default_warning_thresholds": ""}
    )
    assert (await saved.json())["type"] == "create_entry"
    await hass.async_block_till_done()
    assert installed.options["default_warning_thresholds"] == []
    await ws.send_json_auto_id({"type": "expiry_tracker/settings"})
    assert (await ws.receive_json())["result"]["capabilities"]["native_status"] == "ready"
    await ws.send_json_auto_id({"type": "expiry_tracker/test_notification"})
    assert (await ws.receive_json())["success"]
    assert len(calls) == 1 and "Test notification" in calls[0]["message"]

    # A real frontend removes cleared text fields from the submitted mapping.
    clear_form = await open_options()
    submitted = {
        key: value
        for key, value in data.items()
        if key not in {"default_warning_thresholds", "notification_service", "notification_target"}
    }
    cleared = await client.post(url + "/" + clear_form["flow_id"], json=submitted)
    assert (await cleared.json())["type"] == "create_entry"
    await hass.async_block_till_done()
    assert installed.options["notification_service"] == ""
    assert installed.options["notification_target"] == ""
    assert installed.options["default_warning_thresholds"] == []


async def test_query_handlers_run_on_loop(hass, installed, monkeypatch):
    from custom_components.expiry_tracker import services

    expected = threading.current_thread()
    original = services.get_manager
    seen = []

    def lookup(runtime):
        seen.append(threading.current_thread())
        return original(runtime)

    monkeypatch.setattr(services, "get_manager", lookup)
    today = dt_util.now().date()
    tomorrow = (today + timedelta(days=1)).isoformat()
    created = await hass.services.async_call(
        DOMAIN,
        "create_item",
        {"name": "Sample", "expiry_date": tomorrow},
        blocking=True,
        return_response=True,
    )
    for name in services.QUERIES:
        data = {
            "search_items": {"query": "Sample"},
            "get_between": {"start": today.isoformat(), "end": tomorrow},
        }.get(name, {})
        result = await hass.services.async_call(
            DOMAIN, name, data, blocking=True, return_response=True
        )
        if name in {"get_between", "get_upcoming", "search_items"}:
            assert [i["id"] for i in result["items"]] == [created["item"]["id"]]
    assert len(seen) >= 7 and all(thread is expected for thread in seen)


async def test_action_metadata_covers_registered_schemas(hass, installed):
    from pathlib import Path

    import yaml
    from homeassistant.helpers.selector import selector

    from custom_components.expiry_tracker import services
    from custom_components.expiry_tracker.compat import vol

    path = Path(services.__file__).with_name("services.yaml")
    metadata = yaml.safe_load(await hass.async_add_executor_job(path.read_text))
    registered = hass.services.async_services()[DOMAIN]
    assert set(registered) == set(metadata)
    for service, definition in registered.items():
        fields = metadata[service]["fields"]
        schema = definition.schema.schema
        assert {k.schema for k in schema} == set(fields), service
        for key in schema:
            field = fields[key.schema]
            assert field.get("required", False) == isinstance(key, vol.Required), (service, key)
            assert selector(field["selector"]) and field["description"]


async def test_viewer_search_matches_only_visible_fields(
    hass, installed, hass_read_only_user, hass_admin_user
):
    from homeassistant.core import Context

    record = await installed.runtime_data.async_create_item(
        {
            "name": "Policy",
            "category": "Insurance",
            "expiry_date": "2032-05-01",
            "aliases": ["Private nickname"],
            "notes": "private memo",
        }
    )

    async def lookup(user, query):
        return await hass.services.async_call(
            DOMAIN,
            "search_items",
            {"query": query},
            blocking=True,
            return_response=True,
            context=Context(user_id=user.id) if user else Context(),
        )

    for user in (None, hass_admin_user):
        assert (await lookup(user, "nickname"))["items"][0]["id"] == record.id
    for term in ("Policy", "Insurance"):
        public = (await lookup(hass_read_only_user, term))["items"][0]
        assert public["id"] == record.id and "aliases" not in public and "notes" not in public
    assert (await lookup(hass_read_only_user, "nickname"))["count"] == 0
