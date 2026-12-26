"""Black-box checks in the real HA shell. Block every off-origin request."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from homeassistant.util import dt as dt_util
from playwright.async_api import expect

_LOGGER = logging.getLogger("expiry_tracker.smoke")
PANEL = "expiry-tracker-panel"


async def open_panel(browser, origin, data, out):
    ctx = await browser.new_context(
        viewport={"width": 1440, "height": 975},
        locale="en-IE",
        timezone_id="Europe/Dublin",
        service_workers="block",
    )

    async def local_only(route):
        if route.request.url.startswith(origin + "/"):
            await route.continue_()
        else:
            await route.abort()

    await ctx.route("**/*", local_only)
    await ctx.add_init_script(
        "if(location.origin === "
        + json.dumps(origin)
        + ")localStorage.setItem('hassTokens',"
        + json.dumps(json.dumps(data))
        + ");"
    )
    page = await ctx.new_page()
    page.set_default_timeout(10000)
    await page.add_init_script(
        """addEventListener('unhandledrejection', event => console.warn('Unhandled',event.reason?.code, event.reason?.message))"""
    )
    page.on(
        "console",
        lambda msg: (
            _LOGGER.warning("%s", msg.text[:180]) if msg.text.startswith("Unhandled") else None
        ),
    )
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.on(
        "response",
        lambda r: (
            _LOGGER.warning("HTTP %s at %s", r.status, urlsplit(r.url).path)
            if r.status >= 400
            else None
        ),
    )
    try:
        await page.goto(origin + "/expiry-tracker", wait_until="domcontentloaded")
        await page.locator(PANEL + " .item-card").first.wait_for(timeout=30000)
        pending = page.locator("dialog-http-pending-config")
        if await pending.count():
            await pending.get_by_role("button", name="Confirm", exact=True).click()
            await pending.wait_for(state="hidden")
        return page
    except Exception:
        await diagnostic(page, out)
        raise


async def diagnostic(page, out):
    await page.screenshot(path=out / "diagnostic.png")
    if await page.locator(PANEL).count():
        info = await page.locator(PANEL).evaluate("""el=>({
            view:el.view,busy:el.busy,draft:el.draft?.name,
            fields:el.shadowRoot.querySelector('form')?.elements?.length,
            errors:[...el.shadowRoot.querySelectorAll('[role=alert]')].map(e=>e.textContent),
        })""")
        _LOGGER.error("Panel diagnostic %s", info)
    _LOGGER.error(
        "Browser errors %s. Screen: %s",
        page.errors,
        (await page.locator("body").aria_snapshot())[:1500],
    )


async def widths(page, admin, out):
    panel = page.locator(PANEL)
    for width, height in [(1440, 975), (768, 1024), (390, 844), (320, 740)]:
        await page.set_viewport_size({"width": width, "height": height})
        await expect(panel.locator(".title-button").first).to_be_visible()
        search = panel.locator("[data-filter=search]")
        hint = await search.evaluate("""input => {
          const style = getComputedStyle(input, '::placeholder');
          const context = document.createElement('canvas').getContext('2d');
          context.font = style.font;
          const box = getComputedStyle(input);
          const room = input.clientWidth - parseFloat(box.paddingLeft) - parseFloat(box.paddingRight);
          return [input.placeholder, context.measureText(input.placeholder).width, room];
        }""")
        assert ("alias" in hint[0]) == admin and hint[1] <= hint[2], (width, hint)
        await page.screenshot(path=out / f"{'admin' if admin else 'viewer'}-{width}.png")
        bounds = await panel.evaluate("""el=>{
          const root=el.shadowRoot, title=root.querySelector('.item-title');
          const scroll=root.querySelector('.scroll');
          return [scroll.clientWidth,scroll.scrollWidth,title.clientWidth,title.getBoundingClientRect().y];
        }""")
        assert bounds[1] <= bounds[0] + 1 and bounds[2] >= 115 and bounds[3] < height, bounds
    await page.set_viewport_size({"width": 1440, "height": 975})


async def exercise(page, reader, manager, sample, hass, deliveries, proposals, out):
    try:
        await widths(page, True, out)
        await widths(reader, False, out)
        await editor_checks(page, reader, manager, sample, hass, deliveries, out)
        await batches(page, manager, hass, out)
        await search_and_dates(page, reader, manager, sample, hass, proposals, out)
        await rejected_edits(page, manager)
        await large_lists(page, manager, out)
        assert not page.errors and not reader.errors, (page.errors, reader.errors)
    except Exception:
        await diagnostic(page, out)
        raise


async def editor_checks(page, reader, manager, sample, hass, deliveries, out):
    panel = page.locator(PANEL)
    viewer = reader.locator(PANEL)
    await expect(viewer.locator("[data-select-item],[data-action=add]")).to_have_count(0)
    await viewer.locator(".title-button").first.click()
    await expect(viewer.locator(".detail")).to_be_visible()
    await expect(viewer.locator(".detail")).not_to_contain_text("Example note")
    await expect(viewer.locator("[data-action=edit],[data-action=delete]")).to_have_count(0)
    await viewer.locator("[data-action=back]").click()
    urgent = panel.locator("[data-action=urgent]")
    await expect(urgent.locator("strong")).to_have_text("1")
    await urgent.click()
    await expect(panel.locator(".title-button")).to_have_text([sample.name])
    await expect(panel.locator("[data-filter=enabled]")).to_have_value("true")
    await panel.locator("[data-action=attention]").click()
    await expect(panel.locator("[data-filter=actionable]")).to_be_checked()
    await expect(panel.locator(".title-button")).to_have_text([sample.name])
    await panel.locator("[data-action=view-archive]").click()
    await expect(panel.locator("[data-filter=actionable]")).to_be_disabled()
    await panel.locator("[data-action=view-cards]").click()
    await expect(panel.locator("[data-filter=actionable]")).to_be_enabled()
    await panel.locator("[data-action=clear-filters]").click()
    await expect(panel.locator(".item-card")).to_have_count(4)
    await panel.locator("[data-action=filters]").click()
    await panel.locator("details.delivery summary").click()
    await panel.locator("[data-action=test-delivery]").click()
    await expect(panel.locator("#toasts")).to_contain_text("Test notification sent")
    assert len(deliveries) == 1 and deliveries[0]["target"] == "fixture"
    await panel.locator("details.delivery summary").click()
    row = panel.locator(f'article[data-id="{sample.id}"]')
    selection = row.locator("[data-select-item]")
    await selection.press("Space")
    await expect(selection).to_be_checked()
    await expect(panel.locator(".detail")).to_have_count(0)
    await selection.press("Space")
    await expect(selection).not_to_be_checked()
    dismiss = row.locator("[data-item-action=ack]")
    await dismiss.focus()
    await dismiss.press("Enter")
    await expect(panel.locator("dialog")).to_contain_text("Dismiss this reminder?")
    await page.keyboard.press("Escape")
    await expect(panel.locator("dialog")).to_have_count(0)
    await expect(dismiss).to_be_focused()
    await row.locator(".title-button").press("Enter")
    await expect(panel.locator(".detail")).to_contain_text("Example note")
    edit = panel.locator("[data-action=edit]")
    await edit.click()
    form = panel.locator("#item-form")
    await expect(form.locator("[name=name]")).to_have_value(sample.name)
    await expect(form.locator("[name=aliases]")).to_have_value("House, car\nPolicy & cover")
    await expect(form.locator("[name=recurrence]")).to_have_value("custom")
    await expect(form.locator("[name=recurrence_months]")).to_have_value("17")
    await page.screenshot(path=out / "editor.png")
    save = form.locator("[type=submit]")
    await save.click()
    await expect(panel.locator(".detail")).to_be_visible()
    unchanged = manager.get_item(sample.id)
    assert unchanged.revision == 2
    await edit.click()
    await form.locator("[name=notes]").fill("First line\nSecond line")
    await save.click()
    await expect(panel.locator(".detail")).to_contain_text("First line")
    saved = manager.get_item(sample.id)
    assert saved.notes == "First line\nSecond line" and saved.revision == unchanged.revision + 1
    assert (saved.name, saved.recurrence_months, saved.aliases, saved.custom_action_label) == (
        sample.name,
        17,
        sample.aliases,
        sample.custom_action_label,
    )
    await edit.click()
    await form.locator("[name=notes]").fill("Draft during renewal")
    await expect(panel.locator("#toasts")).to_have_text("", timeout=8000)
    await expect(form.locator("[name=notes]")).to_have_value("Draft during renewal")
    renewed = await manager.async_renew(sample.id, sample.expiry_date + timedelta(days=365))
    await expect(form.locator(".editor-banner")).to_contain_text("another session")
    await save.click()
    await expect(panel.locator(".detail")).to_contain_text("Draft during renewal")
    assert manager.get_item(sample.id).expiry_date == renewed.expiry_date
    await edit.click()
    name = form.locator("[name=name]")
    await name.fill("Local draft")
    await manager.async_update_item(sample.id, {"name": "Remote change"})
    await save.click()
    await expect(form.locator(".inline-error")).to_contain_text("changed")
    await expect(name).to_have_value("Local draft")
    await form.locator("[data-action=review-latest]").click()
    await expect(form.locator(".editor-banner")).to_contain_text("Remote change")
    await form.locator("[data-action=reload-item]").click()
    await expect(panel.locator(".detail")).to_contain_text("Remote change")
    await manager.async_update_item(sample.id, {"name": sample.name, "important": False})
    await expect(panel.locator(".detail")).to_contain_text(sample.name)
    await panel.locator("[data-action=back]").click()
    await panel.locator("[data-action=add]").click()
    await name.fill('A new "draft" & 日本語')
    await form.locator("[name=expiry_date]").fill("2035-09-10")
    await form.locator("[name=actionable_mode]").select_option("date")
    await save.click()
    await expect(form.locator(".inline-error")).to_contain_text("Choose the date")
    await expect(form.locator("[name=actionable_from]")).to_be_focused()
    await expect(name).to_have_value('A new "draft" & 日本語')
    await form.locator("[name=actionable_from]").fill("2035-09-08")
    await form.locator("[name=actionable_mode]").select_option("immediate")
    await form.locator("[name=expiry_date]").fill("2034-01-01")
    await form.locator("[name=requires_action]").select_option("false")
    await expect(form.locator("[name=actionable_from]")).to_be_disabled()
    await form.locator("[data-action=back]").first.click()
    await expect(panel.locator("dialog")).to_contain_text("Discard unsaved")
    await panel.locator("dialog [data-action=close-modal]").click()
    await expect(name).to_have_value('A new "draft" & 日本語')
    await save.click()
    await expect(panel.locator(".detail")).to_contain_text("Expiry only")
    await expect(panel.locator("[data-action=ack],[data-action=renew]")).to_have_count(0)
    created = next(row for row in manager.list_items() if "draft" in row.name)
    assert (
        not created.requires_action
        and created.actionable_from is None
        and not created.assist_shared
    )
    await panel.locator("[data-action=delete]").click()
    await panel.locator("dialog [type=submit]").click()
    await expect(panel.locator("dialog")).to_have_count(0)
    assert all(row.id != created.id for row in manager.list_items())
    assert len(manager.list_items()) == 4
    _LOGGER.info("Viewer privacy, keyboard, conflict, draft and edit checks passed")


async def batches(page, manager, hass, out):
    panel = page.locator(PANEL)
    await expect(panel.locator(".item-card")).to_have_count(4)
    inactive = next(item for item in manager.list_items() if not item.enabled)
    await panel.locator("[data-group=later]").click()
    await expect(panel.locator(".item-card")).to_have_count(1)
    await panel.locator("[data-action=select-visible]").click()
    await panel.locator("[data-action=bulk-close]").click()
    dialog = panel.locator("dialog")
    await expect(dialog).to_contain_text("Water filter")
    await expect(dialog).not_to_contain_text("Inactive document")
    await dialog.locator("[type=submit]").click()
    await expect(panel.locator("#undo")).to_be_visible()
    assert [r.name for r in manager.list_items() if r.closed] == ["Water filter"]
    await panel.locator("[data-action=view-archive]").click()
    await expect(panel.locator(".item-card")).to_have_count(1)
    await expect(panel.locator(".item-card")).not_to_contain_text("Expired")
    await panel.locator(".title-button").click()
    await expect(panel.locator(".detail")).to_contain_text("History")
    await expect(panel.locator(".detail [data-action=reopen]")).to_be_visible()
    await panel.locator("[data-action=back]").click()
    await panel.locator("[data-action=undo]").click()
    await expect(panel.locator(".item-card")).to_have_count(0)
    assert not any(i.closed for i in manager.list_items())
    await panel.locator("[data-action=view-timeline]").click()
    await expect(panel.locator(".timeline-row")).to_have_count(3)
    await expect(panel.locator("[data-select-item]")).to_have_count(3)
    await expect(
        panel.locator(".timeline-row").filter(has_text="Water filter")
    ).not_to_contain_text("Renew")
    await panel.locator("[data-action=select-visible]").click()
    await panel.locator("[data-action=bulk-close]").click()
    await expect(dialog.locator("li")).to_have_count(3)
    await expect(dialog).not_to_contain_text(inactive.name)
    await page.screenshot(path=out / "bulk-confirm.png")
    await dialog.locator("[type=submit]").click()
    await expect(panel.locator("#undo")).to_contain_text("3 of 3")
    assert len([r for r in manager.list_items() if r.closed]) == 3
    assert not manager.get_item(inactive.id).closed
    await panel.locator("[data-action=undo]").click()
    await expect(panel.locator(".timeline-row")).to_have_count(3)
    await panel.locator("[data-action=view-cards]").click()
    await expect(panel.locator(".item-card")).to_have_count(4)
    await panel.locator("[data-action=select-visible]").click()
    await panel.locator("[data-action=filters]").click()
    selector = panel.locator("[data-filter=category]")
    await selector.select_option("Custom supplies")
    await expect(panel.locator(".item-card")).to_have_count(1)
    await expect(panel.locator("[data-action=bulk-close]")).to_have_count(0)
    # A remote edit can remove the last member of the category being viewed.
    # The select must still describe the filter that produced zero rows.
    concurrent = next(i for i in manager.list_items() if i.name == "Water filter")
    await manager.async_update_item(concurrent.id, {"category": "Temporary category"})
    await expect(panel.locator("#results-count")).to_have_text("0 items")
    await expect(selector).to_have_value("Custom supplies")
    await selector.select_option("")
    await expect(selector.locator('option[value="Custom supplies"]')).to_have_count(0)
    await expect(panel.locator(".item-card")).to_have_count(4)
    await manager.async_update_item(concurrent.id, {"category": concurrent.category})
    await expect(selector.locator('option[value="Temporary category"]')).to_have_count(0)
    await panel.locator("[data-action=clear-filters]").click()
    await expect(panel.locator(".item-card")).to_have_count(4)
    await panel.locator("[data-action=select-visible]").click()
    await panel.locator("[data-action=bulk-disable]").click()
    await expect(dialog.locator("li")).to_have_count(3)
    await manager.async_update_item(concurrent.id, {"notes": "new revision"})
    await dialog.locator("[type=submit]").click()
    await expect(panel.locator("#notice")).to_contain_text("1 failed")
    await expect(panel.locator("#undo")).to_contain_text("2 of 3")
    assert manager.get_item(concurrent.id).enabled
    await expect(panel.locator("[data-select-item]:checked")).to_have_count(1)
    await panel.locator("[data-action=undo]").click()
    await expect(panel.locator(".item-card .badge.muted")).to_have_count(1)
    assert not manager.get_item(inactive.id).enabled
    assert sum(i.enabled for i in manager.list_items()) == 3
    _LOGGER.info("Cards, timeline, archive, undo and partial failures passed")


async def search_and_dates(page, reader, manager, sample, hass, proposals, out):
    panel = page.locator(PANEL)
    search = panel.locator("[data-filter=search]")
    await panel.evaluate("""el=>{
      const original=el.call;
      el.call=async(command,args={})=>{
        const values=await original(command,args);
        if (command==="list" && args.search==="Wat") {
          await new Promise(resolve=>{el.releaseFirstQuery=resolve;el.setAttribute('data-held','true');});
        }
        return values;
      };
    }""")
    await search.fill("Wat")
    await expect(panel).to_have_attribute("data-held", "true")
    await expect(panel.locator("[data-action=bulk-close]")).to_have_count(0)
    await search.fill("Travel")
    await search.press("ArrowLeft")
    await expect(panel.locator(".title-button")).to_have_text(["Travel pass"])
    await panel.evaluate("el=>el.releaseFirstQuery()")
    await expect(search).to_be_focused()
    assert await search.evaluate("input=>input.selectionStart") == 5
    await expect(panel.locator(".title-button")).to_have_text(["Travel pass"])
    await search.clear()
    await expect(panel.locator(".item-card")).to_have_count(4)

    await panel.locator("[data-action=add]").click()
    await panel.locator("[name=name]").fill("Do not interrupt")
    hass.bus.async_fire(
        "expiry_tracker_renewal_requested",
        {"item_id": sample.id, "suggested_expiry_date": "1999-01-01"},
    )
    await expect(panel.locator("#pending")).to_be_visible()
    await expect(panel.locator("[name=name]")).to_have_value("Do not interrupt")
    await expect(panel.locator("dialog")).to_have_count(0)
    await panel.locator("#item-form [data-action=back]").first.click()
    await panel.locator("dialog [type=submit]").click()
    await panel.locator("[data-action=requested]").click()
    await expect(panel.locator("dialog [name=new_expiry_date]")).not_to_have_value("")
    await expect(panel.locator("dialog [data-renew-preview]")).to_contain_text("Urgent")
    assert (
        await panel.locator("dialog [name=new_expiry_date]").input_value()
        > manager.get_item(sample.id).expiry_date.isoformat()
    )
    await page.keyboard.press("Escape")
    assert not await reader.locator(PANEL + " dialog").count()
    old = await manager.async_create_item(
        {
            "name": "Late annual item",
            "expiry_date": "2023-08-31",
            "actionable_mode": "date",
            "actionable_from": "2023-08-01",
            "recurrence_months": 12,
        }
    )
    await expect(panel.locator(".item-card")).to_have_count(5)
    hass.bus.async_fire("expiry_tracker_renewal_requested", {"item_id": old.id})
    await expect(panel.locator("dialog")).to_be_visible()
    expiry = panel.locator("[name=new_expiry_date]")
    await expect(expiry).not_to_have_value("")
    assert await expiry.input_value() > dt_util.now().date().isoformat()
    await expiry.fill("2024-08-31")
    await expect(panel.locator("[data-historical]")).to_be_visible()
    await panel.locator("dialog [type=submit]").click()
    await expect(panel.locator("dialog .inline-error")).to_contain_text("historical")
    await expiry.fill("2037-08-31")
    await panel.locator("[name=new_actionable_from]").fill("2037-07-12")
    await expect(panel.locator("dialog [type=submit]")).to_be_enabled()
    await page.screenshot(path=out / "renewal.png")
    await panel.locator("dialog [type=submit]").click()
    await expect(panel.locator("dialog")).to_have_count(0)
    assert manager.get_item(old.id).actionable_from.isoformat() == "2037-07-12"
    origin = page.url.split("/expiry-tracker")[0]
    await cold_renewals(page, reader, manager, origin, old)
    await manager.async_delete_item(old.id)
    await expect(panel.locator(".item-card")).to_have_count(4)
    proposal, declined, expired = proposals
    await page.goto(origin + proposal["review_path"])
    await expect(panel.locator("dialog")).to_contain_text("Requested from Assist", timeout=20000)
    await expect(panel.locator("dialog")).to_contain_text("shared with Assist")
    await panel.locator("dialog [type=submit]").click()
    await expect(panel.locator("dialog")).to_have_count(0)
    assert manager.get_item(proposal["after"]["id"]).assist_shared
    await manager.async_delete_item(proposal["after"]["id"])
    await expect(panel.locator(".item-card")).to_have_count(4)
    await decline_requests(page, manager, origin, declined, expired)
    _LOGGER.info(
        "Search race, caret, renewal events, deliberate backfill and Assist approval passed"
    )


async def cold_renewals(page, reader, manager, origin, old):
    """Cold links require admin rights and a currently renewable record."""
    url = f"{origin}/expiry-tracker?renew={old.id}"
    await reader.goto(url)
    await expect(reader.locator(PANEL + " #notice")).to_contain_text(
        "An administrator is required", timeout=20000
    )
    await expect(reader.locator(PANEL + " dialog")).to_have_count(0)
    panel = page.locator(PANEL)
    await page.goto(url)
    expiry = panel.locator("dialog [name=new_expiry_date]")
    await expect(expiry).to_have_value("2038-08-31", timeout=20000)
    assert "renew=" not in page.url
    await manager.async_close(old.id, "Closed while reviewing")
    await page.keyboard.press("Escape")
    await expect(panel.locator(".item-card")).to_have_count(4)
    await page.goto(url)
    await expect(panel.locator("#notice")).to_contain_text("no active action", timeout=20000)
    await expect(panel.locator("dialog")).to_have_count(0)
    _LOGGER.info("Cold renewal links checked for an admin, viewer and archived record")


async def decline_requests(page, manager, origin, declined, expired):
    """Escape revokes the proposal. Closing an expired request must never trap the user."""
    panel = page.locator(PANEL)
    dialog = panel.locator("dialog")
    url = origin + declined["review_path"]
    await page.goto(url)
    await expect(dialog).to_contain_text("Decline this", timeout=20000)
    assert "proposal=" not in page.url
    await page.keyboard.press("Escape")
    await expect(dialog).to_have_count(0)
    await expect(panel.locator("#toasts")).to_contain_text("Assist request declined")
    await page.goto(url)
    await expect(panel.locator("#notice")).to_contain_text("unavailable or expired", timeout=20000)
    await expect(dialog).to_have_count(0)
    await page.goto(origin + expired["review_path"])
    await expect(dialog).to_contain_text("Let this expire", timeout=20000)
    with patch(
        "custom_components.expiry_tracker.assist_changes.monotonic", return_value=float("inf")
    ):
        await dialog.locator("[type=submit]").click()
        await expect(dialog.locator(".inline-error")).to_contain_text("unavailable or expired")
    await dialog.locator("[data-action=close-modal]").click()
    await expect(dialog).to_have_count(0)
    await expect(panel.locator("#notice")).to_contain_text("unavailable or expired")
    assert len(manager.list_items()) == 4
    _LOGGER.info("Assist cancellation, replay and expired approval checks passed")


async def rejected_edits(page, manager):
    """Preserve edits through a backend failure, a missing response, archive and deletion."""
    panel = page.locator(PANEL)
    record = await manager.async_create_item(
        {"name": "Temporary concurrent item", "expiry_date": "2035-09-10"}
    )
    await panel.locator(f'article[data-id="{record.id}"] .title-button').click()
    await panel.locator("[data-action=edit]").click()
    form = panel.locator("#item-form")
    name = form.locator("[name=name]")
    draft = "Keep my changes"
    await name.fill(draft)
    save = form.locator("[type=submit]")
    error = form.locator(".inline-error")
    with patch.object(
        manager, "async_update_item", side_effect=ValueError("Rejected by test backend")
    ):
        await save.click()
        await expect(error).to_contain_text("Rejected by test backend")
    await expect(name).to_have_value(draft)
    # Drop one update before it reaches the server. Speed up only the request timeout.
    await panel.evaluate("""el=>{
      const original=el.call;
      el.call=(command,args)=>{
        if(command!=='update') return original(command,args);
        el.call=original;
        const hass=el._hass,timer=window.setTimeout;
        try {
          el._hass={callWS:()=>new Promise(()=>{})};
          window.setTimeout=(cb,ms,...a)=>timer(cb,ms===20000?40:ms,...a);
          return original(command,args);
        } finally {el._hass=hass;window.setTimeout=timer;}
      };
    }""")
    await save.click()
    await expect(error).to_contain_text("did not respond")
    await expect(name).to_have_value(draft)
    assert manager.get_item(record.id).name == record.name
    await manager.async_close(record.id, "Concurrent archive")
    await expect(form.locator(".editor-banner")).to_contain_text("another session")
    await save.click()
    await form.locator("[data-action=review-latest]").click()
    await expect(form.locator(".editor-banner")).to_contain_text("was archived")
    await expect(name).to_have_value(draft)
    assert manager.get_item(record.id).closed
    await manager.async_delete_item(record.id)
    await form.locator("[data-action=save-copy]").click()
    await expect(name).to_have_value(draft)
    await expect(form.locator("[name=assist_shared]")).not_to_be_checked()
    await form.locator("[data-action=back]").first.click()
    await panel.locator("dialog [type=submit]").click()
    await expect(panel.locator(".item-card")).to_have_count(4)
    _LOGGER.info("Draft survived server rejection, timeout, archive and deletion")


async def large_lists(page, manager, out):
    """Cover both sides of the old 500-item limit without hundreds of individual writes."""
    panel = page.locator(PANEL)
    original = {i.id: i for i in manager.list_items()}
    seed = next(i for i in original.values() if i.name == "Travel pass")
    records = dict(original)
    for n in range(602):
        row = replace(
            seed,
            id=str(uuid4()),
            name=f"Paged {n:03} " + ("LongTitle" * 11 if n == 0 else "entry"),
            closed=n >= 501,
            closed_at=seed.created_at if n >= 501 else None,
            closed_reason="Finished" if n >= 501 else None,
        )
        records[row.id] = row
    async with manager._lock:
        await manager._commit(records)
    try:
        count = panel.locator("#results-count")
        await expect(count).to_contain_text("of 505 items")
        await panel.locator("[data-filter=search]").fill("Paged")
        await expect(count).to_have_text("1\u2013100 of 501 items")
        await page.set_viewport_size({"width": 320, "height": 740})
        await page.evaluate("document.documentElement.style.fontSize='20px'")
        await expect(panel.locator(".title-button").first).to_contain_text("LongTitle")
        await panel.locator("[data-action=dates]").click()
        await expect(panel.locator(".summary-item").first).to_be_visible()
        await panel.locator("[data-action=dates]").click()
        await panel.locator(".title-button").first.scroll_into_view_if_needed()
        await page.screenshot(path=out / "long-title-320.png")
        bounds = await panel.evaluate("""el=>['.scroll','.item-card','.title-button'].map(s=>{
            const node=el.shadowRoot.querySelector(s);
            return node.scrollWidth-node.clientWidth;
        })""")
        assert max(bounds) <= 1, bounds
        await page.evaluate("document.documentElement.style.removeProperty('font-size')")
        await page.set_viewport_size({"width": 1440, "height": 975})
        titles = panel.locator(".title-button")
        for start in range(0, 501, 100):
            if start:
                await panel.locator("[data-action=next]").click()
            end = min(501, start + 100)
            await expect(count).to_have_text(f"{start + 1}\u2013{end} of 501 items")
            await expect(titles).to_have_count(end - start)
            await expect(titles.first).to_contain_text(f"Paged {start:03}")
        await panel.locator("[data-action=view-archive]").click()
        await expect(count).to_have_text("1\u2013100 of 101 archived items")
        await panel.locator("[data-action=next]").click()
        await expect(count).to_have_text("101\u2013101 of 101 archived items")
        await expect(titles).to_have_text(["Paged 601 entry"])
        await titles.click()
        await expect(panel.locator(".detail")).to_contain_text("Finished")
        _LOGGER.info(
            "Browsed 501 active and 101 archived matches, long titles at 320px with enlarged text"
        )
    finally:
        async with manager._lock:
            await manager._commit(original)


async def options_dialog(page, origin, entry, hass, out):
    """Check that the actual HA integration page leads to a usable options dialog."""
    await page.goto(origin + "/expiry-tracker", wait_until="domcontentloaded")
    delivery = page.locator(PANEL + " #delivery")
    await delivery.locator("summary").click(timeout=30000)
    await delivery.get_by_role("link", name="Open settings").click()

    configure = page.get_by_role("button", name="Configure", exact=True)
    threshold = page.locator("input[name=default_warning_thresholds]")
    service = page.locator("input[name=notification_service]")
    target = page.locator("input[name=notification_target]")
    urgent = page.get_by_role("spinbutton", name="Default urgent threshold")
    submit = page.get_by_role("button", name="Submit", exact=True)
    finish = page.get_by_role("button", name="Finish", exact=True)
    await configure.click(timeout=20000)
    await expect(service).to_have_value("notify.test_expiry")
    await expect(target).to_have_value("fixture")
    await expect(threshold).to_have_value("")
    await threshold.fill("0, 7, 30")
    await urgent.fill("0")
    await service.clear()
    await target.clear()
    await submit.click()
    await finish.click()
    await hass.async_block_till_done()
    assert entry.options["default_warning_thresholds"] == [30, 7, 0]
    assert entry.options["notification_service"] == entry.options["notification_target"] == ""
    await configure.click()
    await expect(threshold).to_have_value("30, 7, 0")
    await expect(urgent).to_have_value("0")
    await expect(service).to_have_value("")
    await expect(target).to_have_value("")
    await threshold.clear()
    await page.screenshot(path=out / "options.png")
    await submit.click()
    await finish.click()
    await hass.async_block_till_done()
    assert entry.options["default_warning_thresholds"] == []
    assert entry.options["default_urgent_days"] == 0
    assert entry.options["assist_read"] and entry.options["assist_write"]
    await page.goto(origin + "/expiry-tracker", wait_until="domcontentloaded")
    await expect(delivery).to_contain_text("No notification service configured", timeout=30000)
    assert not page.errors, page.errors
    _LOGGER.info("Sidebar to Configure, omitted fields, zero thresholds and ready status passed")
