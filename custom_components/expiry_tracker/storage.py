"""Versioned, fail-safe Home Assistant storage."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_MINOR_VERSION, STORAGE_VERSION
from .models import ExpiryItem


def _verify_new_store(path: str) -> None:
    """Distinguish a first install from a quarantined or unreadable collection."""
    file = Path(path)
    if any(file.parent.glob(file.name + ".corrupt.*")):
        raise ValueError(
            "Expiry Tracker data was quarantined by Home Assistant. Restore a backup before enabling tracking."
        )
    # Core also returns None for an existing empty JSON object. Treating that
    # as a new installation could cause recovery to prune all remote reminders.
    if file.exists():
        raise ValueError(
            "An existing Expiry Tracker file contains no usable records. Check backups."
        )


async def _migrate(old_major: int, old_minor: int, old_data: dict[str, Any]) -> dict[str, Any]:
    """Migrate the public storage envelope without discarding records."""
    if old_major == 1:
        records = old_data.get("items")
        if not isinstance(records, list):
            raise ValueError("Expiry Tracker v1 storage is malformed")
        items = []
        seen: set[str] = set()
        for row in records:
            if not isinstance(row, dict):
                raise ValueError("Expiry Tracker v1 record is malformed")
            migrated = {"history": [], "last_notifications": {}, **row}
            item = ExpiryItem.from_dict(migrated)
            if item.id in seen:
                raise ValueError("Duplicate stored item ID")
            seen.add(item.id)
            items.append(migrated)
        return {"schema_version": 2, "items": items}
    raise ValueError(f"Unsupported Expiry Tracker storage version {old_major}.{old_minor}")


class _ExpiryStore(Store[dict[str, Any]]):
    """Store subclass using Home Assistant's migration hook."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        return await _migrate(old_major_version, old_minor_version, old_data)


class ExpiryTrackerStorage:
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store = _ExpiryStore(
            hass,
            STORAGE_VERSION,
            STORAGE_KEY,
            minor_version=STORAGE_MINOR_VERSION,
            atomic_writes=True,
            serialize_in_event_loop=False,
        )

    async def async_load(self) -> list[dict[str, Any]]:
        data = await self._store.async_load()
        if data is None:
            await self._hass.async_add_executor_job(_verify_new_store, self._store.path)
            return []
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("Expiry Tracker storage has an invalid top-level structure")
        if not all(isinstance(row, dict) for row in data["items"]):
            raise ValueError("Expiry Tracker storage contains a non-object record")
        return cast(list[dict[str, Any]], data["items"])

    async def async_save(self, records: list[dict[str, Any]]) -> None:
        if self._hass.state is CoreState.stopping:
            raise HomeAssistantError("Home Assistant is stopping. Retry after startup.")
        payload = {
            "schema_version": STORAGE_VERSION,
            "items": sorted(records, key=lambda row: row["id"]),
        }
        await self._store.async_save(payload)
        # Store logs certain write failures instead of raising. Its public
        # read path is invalidated on save, so verify before publishing.
        if await self._store.async_load() != payload:
            raise HomeAssistantError(
                "Expiry Tracker could not verify the saved data. Check storage and retry."
            )
