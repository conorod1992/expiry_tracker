"""Pagination must never copy full histories or silently cap the summary."""

from dataclasses import replace
from datetime import date

import pytest

from custom_components.expiry_tracker.models import ExpiryItem
from custom_components.expiry_tracker.panel_data import categories, page

from .conftest import item_data


@pytest.mark.parametrize("size", [500, 501, 2000])
def test_totals_and_stable_pages_without_detail_projection(monkeypatch, size):
    from custom_components.expiry_tracker import panel_data

    history = [{"type": "renewed", "at": "2026-01-01T04:30:00Z"}] * 50
    record = ExpiryItem.create(
        item_data(name="Same", history=history, notes="Private", category="Custom")
    )
    items = [replace(record, id=str(i).zfill(6)) for i in reversed(range(size))]
    items.extend(replace(record, id=f"archive-{i}", closed=True) for i in range(207))
    items.append(replace(record, id="disabled", enabled=False, category="CUSTOM"))
    assert [c for c in categories(items) if c.casefold() == "custom"] == ["Custom"]
    monkeypatch.setattr(
        ExpiryItem, "to_dict", lambda self: pytest.fail("List copied an entire history")
    )
    projected = []
    original = panel_data._row

    def track(pair):
        projected.append(pair)
        return original(pair)

    monkeypatch.setattr(panel_data, "_row", track)

    def read(offset, **args):
        return page(items, date(2027, 8, 17), {"offset": offset, "limit": 100, **args}, admin=True)

    result = read(0, enabled=True, category="CUSTOM")
    assert result["summary"]["attention"] == size
    assert result["summary"]["open"] == size + 1
    assert result["summary"]["archived"] == 207
    assert result["pagination"]["total"] == size
    assert len(projected) == 102
    assert all("notes" not in row and "history" not in row for row in result["items"])
    if size > 500:
        sixth = read(500, enabled=True)
        assert sixth["items"][0]["id"] == "000500"
        assert sixth["pagination"]["has_more"] == (size > 600)
    archives = read(200, closed=True)
    assert len(archives["items"]) == 7 and not archives["pagination"]["has_more"]
    assert archives["summary"] == result["summary"]
