"""
On-disk cache — tier-2 fallback and the day-one data source.

Every successful scrape / API response is written here, timestamped. When live
acquisition and Travelpayouts are both unreachable, the newest snapshot for
`source_corridor` serves. Files:

    data/cache/<source>__<CORRIDOR>__<YYYYMMDDTHHMMSS>.json
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from config import settings
from pipeline.contract import FareRecord, normalise

_TS_FMT = "%Y%m%dT%H%M%S"


def _dir() -> Path:
    p = settings.cache_path
    p.mkdir(parents=True, exist_ok=True)
    return p


def _stem(source: str, corridor: str) -> str:
    return f"{source.lower()}__{corridor.upper()}"


def write(source: str, corridor: str, records: list[FareRecord]) -> Path:
    ts = datetime.now(timezone.utc).strftime(_TS_FMT)
    path = _dir() / f"{_stem(source, corridor)}__{ts}.json"
    payload = {
        "source": source,
        "corridor": corridor.upper(),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "count": len(records),
        "records": [r.to_dict() for r in records],
    }
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path


def newest(source: str, corridor: str) -> tuple[list[FareRecord], str | None]:
    """-> (records, scraped_at_iso) for the freshest snapshot, or ([], None)."""
    matches = sorted(_dir().glob(f"{_stem(source, corridor)}__*.json"))
    if not matches:
        return [], None
    data = json.loads(matches[-1].read_text())
    scraped_at = data.get("scraped_at")
    records = [
        normalise(row, ingestion_source="cache", collected_at=scraped_at)
        for row in data.get("records", [])
    ]
    return records, scraped_at


def newest_any(corridor: str) -> tuple[list[FareRecord], dict[str, str]]:
    """
    Union of the newest snapshot per source for a corridor.
    -> (records, {source: scraped_at})
    """
    out: list[FareRecord] = []
    stamps: dict[str, str] = {}
    for path in _dir().glob(f"*__{corridor.upper()}__*.json"):
        source = path.name.split("__", 1)[0]
        if source in stamps:
            continue
        recs, ts = newest(source, corridor)
        if recs:
            out.extend(recs)
            stamps[source] = ts or "unknown"
    return out, stamps


def has_any(corridor: str) -> bool:
    return any(_dir().glob(f"*__{corridor.upper()}__*.json"))
