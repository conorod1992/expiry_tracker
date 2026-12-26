"""Shared predicates and stable ordering, before any projection or page limit."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime

from homeassistant.util import dt as dt_util

from .calculations import ExpiryState, calculate_state, subtract_days
from .models import ExpiryItem

VIEWS = (
    "all",
    "next_expiry",
    "next_actionable",
    "recently_completed",
    "expiring_this_year",
    "dismissed_outstanding",
)
_RANK = {"expired": 0, "urgent": 1, "actionable": 2, "warning": 3, "valid": 4}
type Row = tuple[ExpiryItem, ExpiryState]


def matches_search(item: ExpiryItem, query: str, *, aliases: bool = True) -> bool:
    fields = [item.name, item.category]
    if aliases:
        fields.extend(item.aliases)
    haystack = " ".join(fields).casefold()
    return all(term in haystack for term in query.casefold().split())


def completion_at(item: ExpiryItem) -> datetime | None:
    """Read typed completions and fall back to the old cancellation marker for v1 records."""
    times = (
        [item.last_completed_at]
        if item.last_completed_at
        else [
            event.get("at")
            for event in item.history
            if event.get("type") == "renewed"
            or (
                event.get("type") == "closed"
                and (
                    event.get("completion") == "cancel"
                    or ("completion" not in event and event.get("reason") == "Marked as cancelled")
                )
            )
        ]
    )
    latest = None
    for stamp in times:
        if not isinstance(stamp, str):
            continue
        try:
            value = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        value = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
        if latest is None or value > latest:
            latest = value
    return latest


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemQuery:
    """Apply one snapshot's local calendar and attention rules across all entry points."""

    view: str = "all"
    search: str = ""
    search_aliases: bool = True
    enabled: bool | None = True
    closed: bool | None = False
    category: str | None = None
    status: str | None = None
    important_only: bool = False
    actionable_only: bool = False  # Historical service name for requires_attention.
    window_open_only: bool = False
    urgent_only: bool = False
    expired_only: bool = False
    include_dismissed: bool | None = None
    include_overdue: bool | None = None
    include_already_open: bool = False
    date_field: str = "expiry"
    start: date | None = None
    end: date | None = None
    recent_days: int = 90
    sort: str = "expiry"
    descending: bool = False

    def _matches(self, item: ExpiryItem, state: ExpiryState, today: date) -> bool:
        if (
            (self.enabled is not None and self.enabled != item.enabled)
            or (self.closed is not None and self.closed != item.closed)
            or (
                self.category
                and item.category.casefold() != " ".join(self.category.split()).casefold()
            )
            or (self.status and state.status != self.status)
            or (self.important_only and not item.important)
            or (self.actionable_only and not state.requires_attention)
            or (self.window_open_only and not state.actionable)
            or (self.urgent_only and state.status != "urgent")
            or (self.expired_only and state.status != "expired")
            or (self.search and not matches_search(item, self.search, aliases=self.search_aliases))
        ):
            return False
        if self.view == "next_actionable" and not item.requires_action:
            return False
        if self.view == "expiring_this_year" and item.expiry_date.year != today.year:
            return False
        if self.view == "dismissed_outstanding" and not (
            state.acknowledged and state.attention_stage
        ):
            return False
        if state.acknowledged and (
            self.include_dismissed is False
            or (self.include_dismissed is None and self.view == "next_actionable")
        ):
            return False
        if item.expiry_date < today and (
            self.include_overdue is False
            or (self.include_overdue is None and self.view == "next_expiry")
        ):
            return False

        day = item.expiry_date
        if self.view == "recently_completed" or self.date_field == "completed":
            completed = completion_at(item)
            if completed is None:
                return False
            local = dt_util.as_local(completed).date()
            if (
                self.view == "recently_completed"
                and not subtract_days(today, self.recent_days) <= local <= today
            ):
                return False
            if self.date_field == "completed":
                day = local
        if self.date_field == "actionable":
            if not item.requires_action:
                return False
            day = state.actionable_date
            if self.include_already_open and state.actionable and self.start and day < self.start:
                return self.end is None or today <= self.end
            if item.actionable_mode == "immediate" and (self.start or self.end):
                return self.include_already_open and (self.end is None or today <= self.end)
        return not ((self.start and day < self.start) or (self.end and day > self.end))

    def _key(self, row: Row) -> tuple[object, ...]:
        item, state = row
        tie = (item.expiry_date, item.name.casefold(), item.id)
        if self.view == "recently_completed" or self.date_field == "completed":
            completed = completion_at(item)
            assert completed is not None
            return (-completed.timestamp(), *tie)
        if self.view == "next_actionable":
            return (
                not state.actionable,
                item.expiry_date if state.actionable else state.actionable_date,
                *tie,
            )
        if self.sort == "actionable" or self.date_field == "actionable":
            return (not item.requires_action, state.actionable_date, *tie)
        if self.sort == "name":
            return (item.name.casefold(), item.expiry_date, item.id)
        if self.sort == "status":
            return (_RANK[state.status], *tie)
        return tie

    def filter_rows(self, rows: Iterable[Row], today: date) -> list[Row]:
        if self.start and self.end and self.end < self.start:
            raise ValueError("End date must be on or after start date")
        result = [(item, state) for item, state in rows if self._matches(item, state, today)]
        result.sort(key=self._key, reverse=self.descending)
        return result

    def select(self, items: Iterable[ExpiryItem], today: date) -> list[Row]:
        return self.filter_rows(((item, calculate_state(item, today)) for item in items), today)
