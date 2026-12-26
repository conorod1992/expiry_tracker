from unittest.mock import AsyncMock

import pytest

from custom_components.expiry_tracker.storage import ExpiryTrackerStorage, _migrate


async def test_storage_v1_migration_preserves_records():
    record = {
        "id": "b74e6aa6-73cc-4905-adc5-7db4ce8dcaec",
        "name": "Passport",
        "expiry_date": "2028-04-04",
    }
    result = await _migrate(1, 0, {"items": [record]})
    assert result["schema_version"] == 2
    assert result["items"][0]["name"] == "Passport"
    assert result["items"][0]["history"] == []
    assert "history" not in record
    for bad in ([{"id": "x"}], [record, record], [None]):
        with pytest.raises(ValueError):
            await _migrate(1, 0, {"items": bad})


async def test_unknown_or_corrupt_migration_fails_safely():
    with pytest.raises(ValueError):
        await _migrate(1, 0, {"items": "bad"})
    with pytest.raises(ValueError):
        await _migrate(99, 0, {})


async def test_existing_unreadable_or_quarantined_files_are_not_first_installs(tmp_path):
    """The Core store may return None in all three cases."""
    path = tmp_path / "expiry_tracker.items"
    store = object.__new__(ExpiryTrackerStorage)
    store._store = AsyncMock(path=str(path))
    store._store.async_load.return_value = None
    store._hass = AsyncMock()
    store._hass.async_add_executor_job.side_effect = lambda func, *args: func(*args)
    assert await store.async_load() == []
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="existing"):
        await store.async_load()
    path.rename(path.with_suffix(".items.corrupt.example"))
    with pytest.raises(ValueError, match="quarantined"):
        await store.async_load()
    store._store.async_load.return_value = {"schema_version": 2, "items": []}
    assert await store.async_load() == []
