"""
Fallback chain — live pool empty -> Travelpayouts skipped (no token) -> cache.
Each tier is logged in `notes`. (feature list 1.15-1.21, test 11.5)
"""

import pytest

from pipeline import ingest
from pipeline.contract import FareRecord
from pipeline.scrape import cache
from pipeline.scrape.pool import PoolResult


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "cache_dir", str(tmp_path))
    monkeypatch.setattr(settings, "travelpayouts_token", "")
    return tmp_path


def _fake_record(price, i):
    return FareRecord(
        flight_id=f"6E-{i}-x", route="DEL-BOM", price=price, currency="INR",
        departure_ts="2026-11-08T06:15:00+05:30", airline="6E", source="cache",
        ingestion_source="cache",
    )


@pytest.mark.asyncio
async def test_falls_through_to_cache_when_pool_empty(cache_dir, monkeypatch):
    # seed a cache snapshot
    cache.write("ixigo", "DEL-BOM", [_fake_record(4800 + i * 10, i) for i in range(30)])

    async def empty_pool(corridor, days):
        return PoolResult(records=[], statuses=[], duplicates_dropped=0)

    monkeypatch.setattr(ingest, "scrape_pool", empty_pool)

    from datetime import date
    res = await ingest.fetch_fares("DEL-BOM", [date(2026, 11, 8)], mode="auto")
    assert res.records
    assert res.ingestion_source == "cache"
    assert "cache" in res.tiers_used
    assert any("cache" in n for n in res.notes)


@pytest.mark.asyncio
async def test_cache_only_mode(cache_dir):
    cache.write("indigo", "DEL-BOM", [_fake_record(5000, i) for i in range(12)])
    from datetime import date
    res = await ingest.fetch_fares("DEL-BOM", [date(2026, 11, 8)], mode="cache")
    assert res.ingestion_source == "cache"
    assert res.tiers_used == ["cache"]
    assert len(res.records) == 12
