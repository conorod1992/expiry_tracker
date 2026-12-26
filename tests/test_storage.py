import pytest

from custom_components.expiry_tracker.storage import _migrate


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
