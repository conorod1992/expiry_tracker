"""Short-lived, single-use change proposals shared by Assist and the admin panel."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import date
from time import monotonic
from typing import Any

from homeassistant.core import HomeAssistant

from .assist_queries import detail, shared_item
from .compat import vol
from .helpers import creation_payload, get_manager, local_today
from .models import ACTION_TYPES, ExpiryItem, RevisionConflict

_TTL_SECONDS = 300
_MAX_PENDING = 64
_EDITABLE = {
    "name": str,
    "expiry_date": str,
    "category": str,
    "important": bool,
    "requires_action": bool,
    "action_type": vol.In(sorted(ACTION_TYPES)),
    "custom_action_label": str,
    "actionable_mode": vol.In(["immediate", "offset", "date"]),
    "actionable_from": str,
    "actionable_offset_value": vol.All(int, vol.Range(min=0, max=36500)),
    "actionable_offset_unit": vol.In(["days", "months"]),
    "urgent_days_before": vol.All(int, vol.Range(min=0, max=36500)),
    "recurrence_months": vol.All(int, vol.Range(min=0, max=1200)),
}
WRITES = ("add_item", "edit_item", "remove_item")


def change_schema(action: str) -> vol.Schema:
    # Confirmation uses the very same tool with confirmation_id alone.
    fields: dict[Any, Any] = {vol.Optional("confirmation_id"): str}
    if action != "add_item":
        fields[vol.Optional("item_id")] = str
    if action != "remove_item":
        fields.update({vol.Optional(k): v for k, v in _EDITABLE.items()})
    return vol.Schema(fields)


@dataclass(frozen=True, slots=True)
class Proposal:
    action: str
    user_id: str
    context_id: str
    expires: float
    before: ExpiryItem | None
    after: ExpiryItem | None
    changes: dict[str, Any]

    def response(self, token: str, today: date, *, panel: bool) -> dict[str, Any]:
        previous = self.before.to_dict() if self.before and self.after else {}
        return {
            "confirmation_required": True,
            "previous": {k: previous[k] for k in self.changes if k in _EDITABLE and k in previous},
            "resets_dismissal": bool(
                self.before
                and self.before.acknowledged
                and self.after
                and not self.after.acknowledged
            ),
            "confirmation_id": token,
            "expires_in_seconds": max(0, round(self.expires - monotonic())),
            "action": self.action,
            "before": detail(self.before, today) if self.before else None,
            "after": detail(self.after, today) if self.after else None,
            "changes": {k: v for k, v in self.changes.items() if k != "id"},
            "permanent": self.action == "remove_item",
            "review_path": f"/expiry-tracker?proposal={token}" if panel else None,
            "instruction": "Show the changes. Wait for explicit approval from this administrator in a later turn, then call this same tool with confirmation_id only. The administrator may instead approve in the panel.",
        }


class PendingChanges:
    """One instance per loaded entry. No authority is stored in the token itself."""

    def __init__(self) -> None:
        self._proposals: dict[str, Proposal] = {}

    def _expire(self) -> None:
        now = monotonic()
        for key, p in list(self._proposals.items()):
            if p.expires <= now:
                del self._proposals[key]

    def propose(
        self,
        hass: HomeAssistant,
        user_id: str,
        context_id: str,
        action: str,
        args: dict[str, Any],
        *,
        panel: bool,
    ) -> dict[str, Any]:
        self._expire()
        before = after = None
        changes = {key: value for key, value in args.items() if key in _EDITABLE}
        if changes.get("recurrence_months") == 0:
            changes["recurrence_months"] = None
        if action == "add_item":
            if not {"name", "expiry_date"} <= changes.keys():
                raise ValueError("Adding an item requires name and expiry_date")
            changes = creation_payload(hass, {**changes, "assist_shared": True})
            after = ExpiryItem.create(changes)
            changes["id"] = after.id
        else:
            if not args.get("item_id"):
                raise ValueError(
                    "Use the id returned by expiry_tracker__query_expiry_items as item_id"
                )
            before = shared_item(get_manager(hass), args["item_id"], active=True)
            if action == "edit_item":
                after = before.updated(changes)
                if not any(getattr(before, key) != getattr(after, key) for key in changes):
                    raise ValueError("Provide at least one changed field")
        if after is not None:
            if "actionable_from" in changes and after.actionable_mode != "date":
                raise ValueError("A fixed opening date needs actionable_mode=date")
            if "custom_action_label" in changes and after.action_type != "custom":
                raise ValueError("A custom label needs action_type=custom")
            normalized = after.to_dict()
            changes = {k: normalized[k] for k in changes}
        proposal = Proposal(
            action, user_id, context_id, monotonic() + _TTL_SECONDS, before, after, changes
        )
        if len(self._proposals) >= _MAX_PENDING:
            self._proposals.pop(next(iter(self._proposals)))
        token = secrets.token_urlsafe(24)
        self._proposals[token] = proposal
        return proposal.response(token, local_today(), panel=panel)

    def lookup(self, token: str, user_id: str) -> Proposal:
        self._expire()
        proposal = self._proposals.get(token)
        if not proposal or proposal.user_id != user_id:
            raise ValueError("Change is unavailable or expired. Request a new preview.")
        return proposal

    def cancel(self, token: str, user_id: str) -> None:
        self.lookup(token, user_id)
        del self._proposals[token]

    async def confirm(
        self,
        hass: HomeAssistant,
        token: str,
        user_id: str,
        *,
        action: str | None = None,
        context_id: str | None = None,
    ) -> dict[str, Any]:
        proposal = self.lookup(token, user_id)
        if action is not None and (action != proposal.action or context_id == proposal.context_id):
            raise ValueError("Wait for explicit approval in a later turn of the same tool")
        # Consume before the first await so parallel confirmations cannot replay it.
        del self._proposals[token]
        manager = get_manager(hass)
        before = proposal.before
        if before is None:
            record = await manager.async_create_item(proposal.changes)
        else:
            current = shared_item(manager, before.id, active=True)
            if current.revision != before.revision:
                raise RevisionConflict("The item has changed. Request a new preview.")
            if proposal.action == "remove_item":
                await manager.async_delete_item(before.id, expected_revision=before.revision)
                return {"action": proposal.action, "deleted": True, "item_id": before.id}
            record = await manager.async_update_item(
                before.id, proposal.changes, expected_revision=before.revision
            )
        return {"action": proposal.action, "saved": True, "item": detail(record, local_today())}
