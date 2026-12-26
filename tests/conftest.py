from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.expiry_tracker.manager import ExpiryTrackerManager


class MemoryStorage:
    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self.records = list(records or [])
        self.save_count = 0

    async def async_load(self):
        return list(self.records)

    async def async_save(self, records):
        self.records = list(records)
        self.save_count += 1


@pytest.fixture
async def manager():
    value = ExpiryTrackerManager(MemoryStorage(), lambda: None)
    await value.async_load()
    return value


def item_data(**changes: Any) -> dict[str, Any]:
    return {
        "name": "Passport",
        "expiry_date": "2027-08-19",
        "category": "Identity/document",
        **changes,
    }


def lifecycle_event(adapter, item, *, external=False):
    """Match the real companion's persisted occurrence and current event identity."""
    details = {
        "reminder_id": "reminder",
        "occurrence_id": "occurrence",
        "user_id": adapter.owner_user_id,
    }
    occurrence = {
        "id": details["occurrence_id"],
        "status": "awaiting_acknowledgement" if external else "acknowledged",
        "external_action_id": "renewed" if external else None,
    }
    row = {
        **adapter._milestones(item)["actionable"],
        "id": details["reminder_id"],
        "current_occurrence_id": details["occurrence_id"],
        "user_id": adapter.owner_user_id,
        "occurrence_history": [occurrence],
    }
    adapter._list = AsyncMock(return_value=[row])
    return details
