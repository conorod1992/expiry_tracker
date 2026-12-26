"""Boot a temporary real Core and frontend. All users, records and deliveries are synthetic."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from homeassistant import bootstrap, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError
from panel import exercise, open_panel, options_dialog
from playwright.async_api import async_playwright

BASE = Path(__file__).resolve().parents[1]
DOM = "expiry_tracker"
_LOGGER = logging.getLogger("expiry_tracker.smoke")
_LOGGER.setLevel(logging.INFO)


async def tokens(hass, user, origin):
    refresh = await hass.auth.async_create_refresh_token(user, client_id=origin + "/")
    return {
        "hassUrl": origin,
        "clientId": origin + "/",
        "expires_in": 1800,
        "expires": int(time.time() * 1000) + 1800 * 1000,
        "access_token": hass.auth.async_create_access_token(refresh),
        "token_type": "Bearer",
        "refresh_token": refresh.token,
    }


async def options(hass, entry, origin, admin):
    url = origin + "/api/config/config_entries/options/flow"
    async with ClientSession(
        headers={"Authorization": "Bearer " + admin["access_token"]}
    ) as client:

        async def submit(endpoint, data):
            async with client.post(endpoint, json=data) as response:
                assert response.status == 200, response.status
                return await response.json()

        form = await submit(url, {"handler": entry.entry_id})
        assert form["type"] == "form"
        endpoint = url + "/" + form["flow_id"]
        args = {
            "default_urgent_days": 7,
            "default_warning_thresholds": "30,-1",
            "show_panel": True,
            "notification_service": "notify.test_expiry",
            "notification_target": "fixture",
            "assist_read": True,
            "assist_write": True,
        }
        error = await submit(endpoint, args)
        assert error["errors"] == {"default_warning_thresholds": "invalid_thresholds"}
        args["default_warning_thresholds"] = "60,12,0,60"
        saved = await submit(endpoint, args)
        assert saved["type"] == "create_entry"
        await hass.async_block_till_done()
        assert entry.options["default_warning_thresholds"] == [60, 12, 0]
        form = await submit(url, {"handler": entry.entry_id})
        assert (
            next(row for row in form["data_schema"] if row["name"] == "default_warning_thresholds")[
                "description"
            ]["suggested_value"]
            == "60, 12, 0"
        )
        args["default_warning_thresholds"] = ""
        saved = await submit(url + "/" + form["flow_id"], args)
        assert saved["type"] == "create_entry"
        await hass.async_block_till_done()
        assert entry.options["default_warning_thresholds"] == []
        _LOGGER.info("HTTP Options, reload and blank defaults passed")


async def test_tools(hass, admin, viewer):
    def context(user):
        return llm.LLMContext(
            platform="test",
            context=Context(user_id=user.id),
            language="en",
            assistant="conversation",
            device_id=None,
        )

    async def call(api, action, **args):
        result = await api.async_call_tool(
            llm.ToolInput(tool_name=f"expiry_tracker__{action}", tool_args=args)
        )
        assert isinstance(result, llm.ToolResult) and not result.error
        return result.data

    read = await llm.async_get_api(hass, "assist", context(viewer))
    assert len([t for t in read.tools if t.name.startswith("expiry_tracker__")]) == 3
    assert (await call(read, "query_expiry_items"))["total"] == 1
    assert (await call(read, "query_expiry_items", query="Vehicle"))["count"] == 1
    assert (await call(read, "query_expiry_items", query="Travel"))["count"] == 0
    management = await llm.async_get_api(hass, "homeassistant", context(admin))
    tools = [t for t in management.tools if t.name.startswith("expiry_tracker__")]
    assert len(tools) == 6 and all(t.integration == DOM for t in tools)
    merged = await llm.async_get_api(hass, ["assist", "homeassistant"], context(admin))
    assert len([t for t in merged.tools if t.name.startswith("expiry_tracker__")]) == 6
    proposed = await call(management, "add_item", name="Sample", expiry_date="2032-01-31")
    result = await call(
        await llm.async_get_api(hass, "homeassistant", context(admin)),
        "add_item",
        confirmation_id=proposed["confirmation_id"],
    )
    item_id = result["item"]["id"]
    assert item_id == proposed["after"]["id"]
    await call(read, "get_item", item_id=item_id)
    await call(read, "preview_renewal", item_id=item_id, new_expiry_date="2033-01-31")
    for action, changes in (("edit_item", {"category": "Vehicle"}), ("remove_item", {})):
        proposal = await call(management, action, item_id=item_id, **changes)
        result = await call(
            await llm.async_get_api(hass, "homeassistant", context(admin)),
            action,
            confirmation_id=proposal["confirmation_id"],
        )
        assert result.get("saved") or result.get("deleted")
    assert (await call(read, "query_expiry_items"))["total"] == 1
    _LOGGER.info("All six tools and combined API passed")
    return [
        await call(management, "add_item", name=name, expiry_date="2035-09-11")
        for name in ("Requested from Assist", "Decline this", "Let this expire")
    ]


async def fixture(hass):
    cfg = {
        "homeassistant": {
            "name": "Sample home",
            "time_zone": "Europe/Dublin",
            "unit_system": "metric",
            "country": "IE",
            "language": "en",
            "currency": "EUR",
            "latitude": 53.3,
            "longitude": -6.2,
            "elevation": 22,
        },
        "http": {"server_host": ["127.0.0.1"], "server_port": 19187},
        "frontend": {},
        "recorder": {"commit_interval": 0},
        "llm": {},
    }
    assert await bootstrap.async_from_config_dict(cfg, hass) is not None
    await hass.async_block_till_done()
    init = await hass.config_entries.flow.async_init(DOM, context={"source": "user"})
    entry = (await hass.config_entries.flow.async_configure(init["flow_id"], user_input={}))[
        "result"
    ]
    await hass.async_block_till_done()

    admin = await hass.auth.async_create_user("Local admin", group_ids=[GROUP_ID_ADMIN])
    viewer = await hass.auth.async_create_user("Local reader", group_ids=[GROUP_ID_READ_ONLY])
    await hass.async_block_till_done()
    hass.state = CoreState.running
    deliveries = []

    async def sink(call):
        deliveries.append(call.data)

    hass.services.async_register("notify", "test_expiry", sink)
    async with TestServer(hass.http.app, host="127.0.0.1") as server:
        origin = str(server.make_url("/")).rstrip("/")
        login = await tokens(hass, admin, origin)
        await options(hass, entry, origin, login)
        manager = entry.runtime_data
        today = dt_util.now().date()

        async def create(name, days, category, **values):
            return await manager.async_create_item(
                {
                    "name": name,
                    "expiry_date": (today + timedelta(days=days)).isoformat(),
                    "category": category,
                    **values,
                }
            )

        sample = await create(
            'Vehicle "insurance" & NÓRA',
            5,
            "Insurance",
            notes="Example note",
            recurrence_months=17,
            aliases=["House, car", "Policy & cover"],
            assist_shared=True,
            action_type="custom",
            custom_action_label='Check "cover"',
        )
        # A disabled record can be within its urgent date range. It must not
        # appear when following the summary's enabled-only count.
        await create("Inactive document", 4, "Other", enabled=False)
        await create("Travel pass", 530, "Identity/document")
        await create("Water filter", 45, "Custom supplies", requires_action=False)
        await hass.async_block_till_done()
        proposals = await test_tools(hass, admin, viewer)
        with (
            TestCase().assertLogs(
                "homeassistant.helpers.storage", level="ERROR"
            ) as expected_write_error,
            patch.object(
                manager._storage._store,
                "_async_write_data",
                side_effect=WriteError("simulated write failure"),
            ),
        ):
            try:
                await create("Should not be saved", 100, "Other")
            except HomeAssistantError as error:
                assert "verify" in str(error)
            else:
                raise AssertionError("Store failure did not reach caller")
        assert any("simulated write failure" in message for message in expected_write_error.output)
        assert len(manager.list_items()) == len(await manager._storage.async_load()) == 4
        _LOGGER.info("Injected write failure stayed out of memory and storage")
        await manager.async_update_item(sample.id, {"important": True})
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, executable_path=os.environ.get("EXPIRY_CHROMIUM")
            )
            _LOGGER.info("Chromium %s", browser.version)
            out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(hass.config.config_dir) / "shots"
            out.mkdir(exist_ok=True, parents=True)
            try:
                page = await open_panel(browser, origin, login, out)
                reader = await open_panel(browser, origin, await tokens(hass, viewer, origin), out)
                await exercise(page, reader, manager, sample, hass, deliveries, proposals, out)
                await options_dialog(page, origin, entry, hass, out)
            finally:
                await browser.close()
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data.get_item(sample.id).name == sample.name
        _LOGGER.info("Browser and reload passed")
        await verify_storage_recovery(hass, entry, sample.id)


async def verify_storage_recovery(hass, entry, sample_id):
    """Use only the synthetic configuration created in main, after the browser is closed."""
    from custom_components import expiry_tracker

    path = Path(entry.runtime_data._storage._store.path)
    assert path.parent == Path(hass.config.config_dir) / ".storage"
    assert await hass.config_entries.async_unload(entry.entry_id)
    backup = await asyncio.to_thread(path.read_bytes)
    legacy = {
        "version": 1,
        "minor_version": 1,
        "key": "expiry_tracker.items",
        "data": {"items": [{"name": "Broken record", "id": "invalid"}]},
    }

    with (
        TestCase().assertLogs(level="ERROR") as expected_load_errors,
        patch.object(expiry_tracker, "async_setup_reminders") as setup_reminders,
    ):
        for payload in (json.dumps(legacy).encode(), b"{}", b'{"damaged":'):
            await asyncio.to_thread(path.write_bytes, payload)
            assert not await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            assert entry.state is ConfigEntryState.SETUP_ERROR
            setup_reminders.assert_not_awaited()
            if payload == b'{"damaged":':
                # HA quarantines malformed JSON. Subsequent loads must also fail.
                quarantined = await asyncio.to_thread(
                    lambda: list(path.parent.glob(path.name + ".corrupt.*"))
                )
                assert len(quarantined) == 1
                assert await asyncio.to_thread(quarantined[0].read_bytes) == payload
                assert not await hass.config_entries.async_reload(entry.entry_id)
                assert entry.state is ConfigEntryState.SETUP_ERROR
                setup_reminders.assert_not_awaited()
            else:
                assert await asyncio.to_thread(path.read_bytes) == payload
    unexpected = [
        r.getMessage()
        for r in expected_load_errors.records
        if r.name
        not in {
            "custom_components.expiry_tracker",
            "homeassistant.helpers.storage",
            "homeassistant.util.json",
        }
    ]
    assert not unexpected, unexpected
    await asyncio.to_thread(path.write_bytes, backup)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.get_item(sample_id).id == sample_id
    assert len(entry.runtime_data.list_items()) == 4
    _LOGGER.info(
        "Damaged migration, empty and quarantined data stopped before reconciliation. Backup restored."
    )


async def main():
    with tempfile.TemporaryDirectory(prefix="et-panel-") as workdir:
        cfg = Path(workdir)
        shutil.copytree(
            BASE / "custom_components" / DOM,
            cfg / "custom_components" / DOM,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        (cfg / ".storage").mkdir()
        (cfg / ".storage" / "onboarding").write_text(
            json.dumps(
                {
                    "key": "onboarding",
                    "version": 4,
                    "minor_version": 1,
                    "data": {"done": ["user", "core_config", "analytics", "integration"]},
                }
            )
        )
        sys.path.insert(0, workdir)
        hass = HomeAssistant(workdir)
        loader.async_setup(hass)
        hass.config.skip_pip = True
        try:
            async with asyncio.timeout(240):
                await fixture(hass)
        finally:
            await hass.async_stop(force=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main())
