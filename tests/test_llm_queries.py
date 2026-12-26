from datetime import date

from custom_components.expiry_tracker.assist_queries import QUERY_SCHEMA, query
from custom_components.expiry_tracker.models import ExpiryItem
from custom_components.expiry_tracker.queries import matches_search as _matches_search

from .conftest import item_data


def _view_items(items, today, view, *, recent_days=90):
    values = {"view": view}
    if view == "recently_completed":
        values["recent_completed_days"] = recent_days
    return query(items, today, QUERY_SCHEMA(values))["items"]


def _item(name: str, expiry_date: str, **changes):
    return ExpiryItem.create(
        item_data(name=name, expiry_date=expiry_date, assist_shared=True, **changes)
    )


def test_next_expiry_returns_upcoming_active_items_in_date_order():
    today = date(2026, 8, 28)
    items = [
        _item("Later", "2026-10-01"),
        _item("Next", "2026-09-01"),
        _item("Expired", "2026-08-20"),
        _item("Disabled", "2026-08-29", enabled=False),
        _item("Closed", "2026-08-30", closed=True),
    ]

    result = _view_items(items, today, "next_expiry")

    assert [row["name"] for row in result] == ["Next", "Later"]


def test_next_actionable_prioritizes_ready_work_then_future_action_date():
    today = date(2026, 8, 28)
    items = [
        _item(
            "Future first",
            "2026-10-01",
            actionable_mode="date",
            actionable_from="2026-09-05",
        ),
        _item(
            "Ready later expiry",
            "2026-09-20",
            actionable_mode="immediate",
        ),
        _item(
            "Ready sooner expiry",
            "2026-09-10",
            actionable_mode="immediate",
        ),
        _item(
            "Passive",
            "2026-09-01",
            requires_action=False,
            actionable_mode="immediate",
        ),
    ]

    result = _view_items(items, today, "next_actionable")

    assert [row["name"] for row in result] == [
        "Ready sooner expiry",
        "Ready later expiry",
        "Future first",
    ]


def test_recently_completed_uses_history_and_includes_completed_cancellation():
    today = date(2026, 8, 28)
    renewed = _item(
        "Renewed",
        "2027-08-28",
        history=[{"type": "renewed", "at": "2026-08-27T12:00:00Z"}],
    )
    cancelled = _item(
        "Cancelled",
        "2026-08-30",
        action_type="cancel",
        closed=True,
        closed_reason="Marked as cancelled",
        history=[
            {
                "type": "closed",
                "at": "2026-08-26T12:00:00Z",
                "reason": "Marked as cancelled",
            }
        ],
    )
    stale = _item(
        "Old completion",
        "2027-01-01",
        history=[{"type": "renewed", "at": "2026-01-01T12:00:00Z"}],
    )

    result = _view_items([cancelled, stale, renewed], today, "recently_completed", recent_days=30)

    assert [row["name"] for row in result] == ["Renewed", "Cancelled"]
    assert result[0]["last_completed_at"] == "2026-08-27T12:00:00Z"


def test_historical_search_matching_includes_closed_items_and_aliases():
    cancelled = _item(
        "Driving licence",
        "2026-08-30",
        aliases=["licence renewal"],
        closed=True,
        closed_reason="Marked as cancelled",
    )

    assert _matches_search(cancelled, "driving")
    assert _matches_search(cancelled, "renewal")
    assert not _matches_search(cancelled, "passport")


def test_expiring_this_year_includes_past_and_future_dates_but_not_closed_items():
    today = date(2026, 8, 28)
    items = [
        _item("Earlier this year", "2026-02-01"),
        _item("Later this year", "2026-12-01"),
        _item("Next year", "2027-01-01"),
        _item("Closed this year", "2026-11-01", closed=True),
    ]

    result = _view_items(items, today, "expiring_this_year")

    assert [row["name"] for row in result] == ["Earlier this year", "Later this year"]


def test_dismissed_outstanding_only_returns_actionable_dismissed_work():
    today = date(2026, 8, 28)
    items = [
        _item(
            "Dismissed",
            "2026-09-10",
            actionable_mode="immediate",
            acknowledged=True,
            acknowledged_stage="actionable",
        ),
        _item("Needs attention", "2026-09-10", actionable_mode="immediate"),
        _item(
            "Future dismissed flag",
            "2026-12-01",
            actionable_mode="date",
            actionable_from="2026-11-01",
            acknowledged=True,
            acknowledged_stage="actionable",
        ),
    ]

    result = _view_items(items, today, "dismissed_outstanding")

    assert [row["name"] for row in result] == ["Dismissed"]


def test_urgent_before_window_and_current_dismissal_are_distinct():
    today = date(2026, 8, 28)
    values = {"actionable_mode": "date", "actionable_from": "2026-08-31", "urgent_days_before": 7}
    active = _item("Early", "2026-09-01", **values)
    dismissed = _item(
        "Dismissed", "2026-09-01", **values, acknowledged=True, acknowledged_stage="urgent"
    )
    records = [active, dismissed]

    def results(**options):
        return query(records, today, QUERY_SCHEMA(options))["items"]

    response = results(view="next_actionable")
    assert len(response) == 1 and response[0]["urgent_before_open"]
    assert response[0]["requires_attention"] and not response[0]["actionable"]
    assert not results(window_open_only=True)
    assert [r["name"] for r in results(view="dismissed_outstanding")] == ["Dismissed"]
    assert len(results(view="next_actionable", include_dismissed=True)) == 2


def test_immediate_and_calendar_month_boundary():
    today = date(2028, 1, 31)
    records = [
        _item("Now", "2028-02-29", actionable_mode="immediate"),
        _item("Later", "2028-03-01"),
    ]
    result = query(records, today, QUERY_SCHEMA({"due_within_months": 1}))
    assert result["total"] == 1 and result["items"][0]["actionable_date"] == "any_time"
    options = {"date_field": "actionable", "start": "2028-02-01", "end": "2028-02-28"}
    assert not query(records, today, QUERY_SCHEMA(options))["items"]
    assert (
        query(records, today, QUERY_SCHEMA({**options, "include_already_open": True}))["total"] == 2
    )


def test_completed_dates_use_ha_local_midnight_and_typed_event(monkeypatch):
    from zoneinfo import ZoneInfo

    from homeassistant.util import dt as dt_util

    monkeypatch.setattr(
        dt_util, "as_local", lambda stamp: stamp.astimezone(ZoneInfo("Europe/Dublin"))
    )
    today = date(2026, 7, 10)
    event = {"type": "closed", "at": "2026-07-08T23:30:00Z", "completion": "cancel"}
    records = [
        _item("Completed", "2026-08-01", closed=True, history=[event]),
        _item(
            "Manual",
            "2026-08-01",
            closed=True,
            history=[{**event, "completion": None, "reason": "Marked as cancelled"}],
        ),
        _item("Older", "2026-08-01", last_completed_at="2026-07-08T22:59:59Z"),
    ]
    assert [
        r["name"] for r in _view_items(records, today, "recently_completed", recent_days=1)
    ] == ["Completed"]
    bounded = query(
        records,
        today,
        QUERY_SCHEMA({"date_field": "completed", "start": "2026-07-09", "end": "2026-07-09"}),
    )
    assert [r["name"] for r in bounded["items"]] == ["Completed"]


async def test_migrate_last_completion_before_history_rollover():
    from custom_components.expiry_tracker.manager import ExpiryTrackerManager

    from .conftest import MemoryStorage

    events = [{"type": "renewed", "at": "2026-07-08T23:30:00Z"}] + [
        {"type": "reopened", "at": "2026-07-09T01:00:00Z"}
    ] * 49
    record = _item("Renewed", "2028-08-01", history=events)
    storage = MemoryStorage([record.to_dict()])
    manager = ExpiryTrackerManager(storage, lambda: None)
    await manager.async_load()
    archived = await manager.async_close(record.id, "Manual")
    assert not any(e["type"] == "renewed" for e in archived.history)
    assert archived.last_completed_at == "2026-07-08T23:30:00Z"
