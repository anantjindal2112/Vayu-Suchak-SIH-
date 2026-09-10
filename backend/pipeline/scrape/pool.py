"""
Scraper pool — concurrent fan-out across the six adapters.

    scrape_pool(corridor, days) -> PoolResult

Runs adapters under a concurrency cap, writes each source's fares to the cache,
merges + dedupes, and returns per-source status. Never raises: a per-adapter
failure becomes a `degraded` / `blocked` status line and the run continues.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date

from config import settings
from pipeline.contract import FareRecord, dedupe
from pipeline.scrape import cache
from pipeline.scrape.base import SourceStatus, get_adapters


@dataclass
class PoolResult:
    records: list[FareRecord] = field(default_factory=list)
    statuses: list[SourceStatus] = field(default_factory=list)
    duplicates_dropped: int = 0

    @property
    def sources_ok(self) -> list[str]:
        return [s.source for s in self.statuses if s.status == "ok"]

    @property
    def sources_degraded(self) -> list[str]:
        return [s.source for s in self.statuses if s.status in ("degraded", "blocked", "error", "unavailable")]

    def to_dict(self) -> dict:
        return {
            "records": len(self.records),
            "duplicates_dropped": self.duplicates_dropped,
            "sources": {s.source: s.to_dict() for s in self.statuses},
            "sources_ok": self.sources_ok,
            "sources_degraded": self.sources_degraded,
        }


async def scrape_pool(
    corridor: str, days: list[date], *, skip: set[str] | None = None
) -> PoolResult:
    adapters = [a for a in get_adapters() if not skip or a.name not in skip]
    sem = asyncio.Semaphore(settings.scrape_concurrency)

    async def _run(adapter):
        async with sem:
            out = await adapter.scrape(corridor, days)
        if out.records:
            try:
                cache.write(adapter.name, corridor, out.records)
            except OSError:
                pass
        return out

    outputs = await asyncio.gather(*(_run(a) for a in adapters), return_exceptions=True)

    merged: list[FareRecord] = []
    statuses: list[SourceStatus] = []
    for adapter, out in zip(adapters, outputs):
        if isinstance(out, Exception):
            statuses.append(
                SourceStatus(source=adapter.name, status="error", detail=str(out))
            )
            continue
        merged.extend(out.records)
        statuses.append(out.status or SourceStatus(source=adapter.name))

    unique, dropped = dedupe(merged)
    return PoolResult(records=unique, statuses=statuses, duplicates_dropped=dropped)
