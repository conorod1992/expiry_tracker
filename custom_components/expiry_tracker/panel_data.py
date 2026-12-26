"""Lightweight list projections and collection totals for the management panel."""

from __future__ import annotations

from datetime import date
from typing import Any

from .calculations import calculate_state
from .const import BUILT_IN_CATEGORIES
from .models import ExpiryItem
from .queries import ItemQuery, Row


def _row(pair: Row | None) -> dict[str, Any] | None:
    if pair is None:
        return None
    item, state = pair
    return {
        "id": item.id,
        "revision": item.revision,
        "name": item.name,
        "category": item.category,
        "expiry_date": item.expiry_date.isoformat(),
        "enabled": item.enabled,
        "closed": item.closed,
        "important": item.important,
        "requires_action": item.requires_action,
        "action_type": item.action_type,
        "custom_action_label": item.custom_action_label,
        "actionable_mode": item.actionable_mode,
        "recurrence_months": item.recurrence_months,
        **state.to_dict(),
        "actionable_date": state.actionable_date.isoformat()
        if item.requires_action and item.actionable_mode != "immediate"
        else None,
    }


def _summary(rows: list[Row]) -> dict[str, Any]:
    active = [(i, s) for i, s in rows if i.enabled and not i.closed]
    upcoming = min(
        ((i, s) for i, s in active if s.days_until_expiry >= 0),
        key=lambda r: (r[0].expiry_date, r[0].name.casefold(), r[0].id),
        default=None,
    )
    work = min(
        ((i, s) for i, s in active if i.requires_action and not s.acknowledged),
        key=lambda r: (
            not r[1].actionable,
            r[0].expiry_date if r[1].actionable else r[1].actionable_date,
            r[0].expiry_date,
            r[0].name.casefold(),
            r[0].id,
        ),
        default=None,
    )
    archived = sum(i.closed for i, _ in rows)
    return {
        "open": len(rows) - archived,
        "archived": archived,
        "enabled": len(active),
        "attention": sum(s.requires_attention for _, s in active),
        "urgent": sum(s.status == "urgent" for _, s in active),
        "expired": sum(s.status == "expired" for _, s in active),
        "next": _row(upcoming),
        "next_actionable": _row(work),
    }


def categories(items: list[ExpiryItem]) -> list[str]:
    seen = {c.casefold(): c for c in BUILT_IN_CATEGORIES}
    for item in items:
        seen.setdefault(item.category.casefold(), item.category)
    return list(seen.values())


def page(
    items: list[ExpiryItem], today: date, msg: dict[str, Any], *, admin: bool
) -> dict[str, Any]:
    """Filter the complete snapshot without copying private data or histories."""
    rows = [(i, calculate_state(i, today)) for i in items]
    selection = ItemQuery(
        search=msg.get("search", ""),
        search_aliases=admin,
        category=msg.get("category"),
        status=msg.get("status"),
        actionable_only=msg.get("actionable_only", False),
        important_only=msg.get("important_only", False),
        enabled=msg.get("enabled"),
        closed=msg.get("closed", False),
        sort=msg.get("sort", "expiry"),
        descending=msg.get("direction") == "desc",
    )
    matches = selection.filter_rows(rows, today)
    offset, limit = msg["offset"], msg["limit"]
    more = offset + limit < len(matches)
    return {
        "today": today.isoformat(),
        "summary": _summary(rows),
        "items": [_row(row) for row in matches[offset : offset + limit]],
        "pagination": {
            "offset": offset,
            "limit": limit,
            "total": len(matches),
            "has_more": more,
            "next_offset": offset + limit if more else None,
        },
    }
