"""
Acquisition entry point + 3-tier fallback chain — pipeline/ingest.py

    fetch_fares(corridor, days, mode=...) -> IngestResult

Tier 0  live scrape pool          (the differentiator)
Tier 1  Travelpayouts data API    (a route is blocked / empty)
Tier 2  newest on-disk cache      (fully offline)

Every record and the run itself is tagged with `ingestion_source`. The chain
never raises for a recoverable condition — worst case it returns whatever the
cache holds with `ingestion_source="cache"` and `degraded=True`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from pipeline.contract import FareRecord, dedupe
from pipeline.scrape import cache
from pipeline.scrape.pool import PoolResult, scrape_pool
from pipeline.scrape.travelpayouts import TravelpayoutsError, fetch as tp_fetch

Mode = Literal["auto", "live", "cache"]


@dataclass
class IngestResult:
    records: list[FareRecord]
    ingestion_source: str                     # dominant tier used
    tiers_used: list[str] = field(default_factory=list)
    pool: PoolResult | None = None
    notes: list[str] = field(default_factory=list)
    degraded: bool = False

    def summary(self) -> str:
        return (
            f"{len(self.records)} fares · tier={self.ingestion_source}"
            + (f" · via {'+'.join(self.tiers_used)}" if self.tiers_used else "")
        )

    def to_dict(self) -> dict:
        return {
            "records": len(self.records),
            "ingestion_source": self.ingestion_source,
            "tiers_used": self.tiers_used,
            "degraded": self.degraded,
            "notes": self.notes,
            "pool": self.pool.to_dict() if self.pool else None,
        }


def _dep_date(ts: str | None) -> date | None:
    """Departure calendar date from an ISO timestamp; None if unparseable."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts).date()
    except ValueError:
        try:
            return datetime.strptime(str(ts)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def _within_window(
    records: list[FareRecord], start: date, end: date
) -> tuple[list[FareRecord], int]:
    """
    Keep only fares that depart inside [start, end]. Records with no parseable
    departure date are kept (conservative) rather than silently dropped.
    -> (kept, dropped_count)
    """
    kept: list[FareRecord] = []
    dropped = 0
    for r in records:
        d = _dep_date(r.departure_ts)
        if d is None or start <= d <= end:
            kept.append(r)
        else:
            dropped += 1
    return kept, dropped


async def fetch_fares(
    corridor: str, start: date, end: date, *, mode: Mode = "auto"
) -> IngestResult:
    corridor = corridor.upper()
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    notes: list[str] = []
    tiers: list[str] = []

    # ---- Tier 2 only -------------------------------------------------------
    if mode == "cache":
        recs, stamps = cache.newest_any(corridor)
        held = len(recs)
        recs, _ = _within_window(recs, start, end)
        return IngestResult(
            records=recs,
            ingestion_source="cache",
            tiers_used=["cache"],
            notes=[
                f"cache-only mode · sources {sorted(stamps)}",
                f"window {start.isoformat()}..{end.isoformat()} · "
                f"{len(recs)}/{held} cached fares depart in range",
            ],
            degraded=not recs,
        )

    # ---- Tier 0 · live scrape pool --------------------------------------
    pool: PoolResult | None = None
    records: list[FareRecord] = []
    if mode in ("auto", "live"):
        # a monthly CPI input doesn't need every day live-scraped — sample up to
        # 3 evenly-spaced days from the window, keep the run to ~30s
        sample = days if len(days) <= 3 else [days[0], days[len(days) // 2], days[-1]]
        pool = await scrape_pool(corridor, sample)
        records = list(pool.records)
        tiers.append("live_scrape")
        notes.append(f"live: {len(records)} fares from {pool.sources_ok or 'no source'}")

    # ---- Tier 1 · Travelpayouts for the gap ---------------------------
    degraded_sources = pool.sources_degraded if pool else ["all"]
    if mode == "auto" and degraded_sources and len(records) < 20:
        try:
            tp_records, tp_note = await tp_fetch(corridor, days)
            records.extend(tp_records)
            tiers.append("travelpayouts")
            notes.append(tp_note)
        except TravelpayoutsError as exc:
            notes.append(f"travelpayouts skipped: {exc}")

    # ---- Tier 2 · cache backstop --------------------------------------
    if not records:
        cached, stamps = cache.newest_any(corridor)
        records = cached
        tiers.append("cache")
        notes.append(f"fell through to cache · sources {sorted(stamps)}")

    # ---- date window: keep only fares that depart in [start, end] -----
    before = len(records)
    records, out_of_window = _within_window(records, start, end)
    if out_of_window:
        notes.append(
            f"window {start.isoformat()}..{end.isoformat()} · "
            f"{len(records)}/{before} fares depart in range"
        )

    records, dropped = dedupe(records)
    if dropped:
        notes.append(f"{dropped} cross-tier duplicates dropped")

    dominant = _dominant_tier(records)
    return IngestResult(
        records=records,
        ingestion_source=dominant,
        tiers_used=tiers,
        pool=pool,
        notes=notes,
        degraded=dominant != "live_scrape" or len(records) < 20,
    )


def _dominant_tier(records: list[FareRecord]) -> str:
    counts: dict[str, int] = {}
    for r in records:
        key = r.ingestion_source or "unknown"
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return "none"
    return max(counts, key=counts.get)
