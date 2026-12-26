"""Bounded projections for shared expiry records. Never serialize whole models here."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .calculations import ExpiryState, add_months, calculate_state, renewal_preview
from .compat import vol
from .helpers import parse_date
from .manager import ExpiryTrackerManager
from .models import ExpiryItem, ItemNotFoundError
from .queries import VIEWS, ItemQuery, completion_at

QUERY_SCHEMA = vol.Schema(
    {
        vol.Optional("view", default="all"): vol.In(VIEWS),
        vol.Optional("query", default=""): str,
        vol.Optional("category"): str,
        vol.Optional("important_only", default=False): bool,
        vol.Optional("actionable_only", default=False): bool,
        vol.Optional("window_open_only", default=False): bool,
        vol.Optional("urgent_only", default=False): bool,
        vol.Optional("expired_only", default=False): bool,
        vol.Optional("include_dismissed"): bool,
        vol.Optional("include_overdue"): bool,
        vol.Optional("include_already_open", default=False): bool,
        vol.Optional("date_field"): vol.In(["expiry", "actionable", "completed"]),
        vol.Optional("start"): str,
        vol.Optional("end"): str,
        vol.Optional("due_within_days"): vol.All(int, vol.Range(min=0, max=36500)),
        vol.Optional("due_within_months"): vol.All(int, vol.Range(min=0, max=1200)),
        vol.Optional("recent_completed_days"): vol.All(int, vol.Range(min=1, max=3650)),
        vol.Optional("limit", default=25): vol.All(int, vol.Range(min=1, max=100)),
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
    }
)


def shared_item(manager: ExpiryTrackerManager, item_id: str, *, active: bool = False) -> ExpiryItem:
    """Do not reveal the existence of an unavailable ID."""
    try:
        item = manager.get_item(item_id)
    except ItemNotFoundError:
        item = None
    if item is None or not item.assist_shared or not item.enabled or (active and item.closed):
        raise ValueError("No matching shared item is available")
    return item


def summary(item: ExpiryItem, state: ExpiryState, *, completion: bool = False) -> dict[str, Any]:
    action = item.requires_action and not item.closed
    row: dict[str, Any] = {
        "id": item.id,
        "name": item.name,
        "category": item.category,
        "expiry_date": item.expiry_date.isoformat(),
        "days_until_expiry": state.days_until_expiry,
        "status": "archived" if item.closed else state.status.value,
        "actionable_date": (
            "any_time" if item.actionable_mode == "immediate" else state.actionable_date.isoformat()
        )
        if action
        else None,
        "actionable": action and state.actionable,
        "requires_attention": state.requires_attention,
        "attention_stage": state.attention_stage.value
        if action and state.attention_stage
        else None,
        "urgent_before_open": action and state.status == "urgent" and not state.actionable,
        "dismissed": state.acknowledged,
        "next_action": (item.custom_action_label or item.action_type) if action else None,
        "important": item.important,
    }
    if completion and (completed := completion_at(item)):
        row["last_completed_at"] = completed.isoformat().replace("+00:00", "Z")
    return row


def detail(item: ExpiryItem, today: date) -> dict[str, Any]:
    state = calculate_state(item, today)
    return {
        **summary(item, state, completion=True),
        "urgent_date": state.urgent_date.isoformat()
        if item.requires_action and not item.closed
        else None,
        "recurrence_months": item.recurrence_months,
        "requires_action": item.requires_action,
        "action_type": item.action_type if item.requires_action else None,
    }


def preview(item: ExpiryItem, today: date, args: dict[str, Any]) -> dict[str, Any]:
    if not item.requires_action:
        raise ValueError("This item only tracks an expiry")
    if item.action_type == "cancel":
        if "new_expiry_date" in args or "new_actionable_from" in args:
            raise ValueError("A cancellation cannot set a new date")
        return {"action": "cancel", "would_archive": True, "new_expiry_date": None}
    return renewal_preview(
        item,
        today,
        parse_date(args["new_expiry_date"], "new_expiry_date")
        if "new_expiry_date" in args
        else None,
        parse_date(args["new_actionable_from"], "new_actionable_from")
        if "new_actionable_from" in args
        else None,
    )


def filters(args: dict[str, Any], today: date) -> ItemQuery:
    view = args["view"]
    field = args.get("date_field", "completed" if view == "recently_completed" else "expiry")
    start = parse_date(args["start"], "start") if "start" in args else None
    end = parse_date(args["end"], "end") if "end" in args else None
    if "due_within_days" in args or "due_within_months" in args:
        if (
            start
            or end
            or field != "expiry"
            or ("due_within_days" in args and "due_within_months" in args)
        ):
            raise ValueError("Use one expiry horizon or a date range")
        start = None if args.get("include_overdue") else today
        end = (
            today + timedelta(days=args["due_within_days"])
            if "due_within_days" in args
            else add_months(today, args["due_within_months"])
        )
    if "recent_completed_days" in args and view != "recently_completed":
        raise ValueError("recent_completed_days requires view=recently_completed")
    if args["include_already_open"] and field != "actionable":
        raise ValueError("include_already_open requires date_field=actionable")
    if field == "completed" and view not in ("all", "recently_completed"):
        raise ValueError("Use view=all or recently_completed for completion dates")
    if view == "dismissed_outstanding" and (
        args.get("include_dismissed") is False or args["actionable_only"]
    ):
        raise ValueError("Dismissed items do not require attention")
    return ItemQuery(
        view=view,
        search=args["query"],
        category=args.get("category"),
        important_only=args["important_only"],
        actionable_only=args["actionable_only"],
        window_open_only=args["window_open_only"],
        urgent_only=args["urgent_only"],
        expired_only=args["expired_only"],
        include_dismissed=args.get("include_dismissed"),
        include_overdue=args.get("include_overdue"),
        include_already_open=args["include_already_open"],
        closed=None if view == "recently_completed" or field == "completed" else False,
        date_field=field,
        start=start,
        end=end,
        recent_days=args.get("recent_completed_days", 90),
    )


def query(items: list[ExpiryItem], today: date, args: dict[str, Any]) -> dict[str, Any]:
    selection = filters(args, today)
    matches = selection.select((i for i in items if i.assist_shared), today)
    offset, limit = args["offset"], args["limit"]
    history = selection.view == "recently_completed" or selection.date_field == "completed"
    rows = [
        summary(item, state, completion=history) for item, state in matches[offset : offset + limit]
    ]
    more = offset + len(rows) < len(matches)
    return {
        "view": selection.view,
        "date_field": selection.date_field,
        "items": rows,
        "count": len(rows),
        "total": len(matches),
        "offset": offset,
        "has_more": more,
        "next_offset": offset + len(rows) if more else None,
    }
