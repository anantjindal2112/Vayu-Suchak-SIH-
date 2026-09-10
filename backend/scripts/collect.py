"""
One collection cycle — scripts/collect.py

For every route in the basket, scrape fares for each advance-purchase window
(T+1 … T+45 from today), tag them, and write them to the `fare_quotes`
database. Logs one `collection_runs` row.

This is the unit the daily scheduler (Phase 1) will call. Run it by hand now to
seed the database and to accumulate the back-test history.

    python -m scripts.collect                       # full basket, live
    python -m scripts.collect --routes DEL-BOM,BLR-DEL
    python -m scripts.collect --mode cache          # from the on-disk cache
    python -m scripts.collect --windows 7,30        # subset of APW windows
"""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from datetime import date, datetime, timezone

from config import settings
from pipeline import festival
from pipeline.apw import DEFAULT_WINDOWS, target_departure_dates
from pipeline.laspeyres import load_base_reference
from pipeline.scrape import cache as cache_mod
from pipeline.scrape.pool import scrape_pool
from pipeline.quotes import record_collection_run, store_quotes


def _basket() -> list[str]:
    base, _ = load_base_reference(settings.base_reference)
    return sorted(base.keys())


async def _collect_route(route: str, windows: tuple[int, ...], mode: str) -> tuple[list, dict]:
    today = date.today()
    targets = target_departure_dates(today, windows)
    days = sorted(set(targets.values()))

    if mode == "cache":
        recs, stamps = cache_mod.newest_any(route)
        want = set(d.isoformat() for d in days)
        recs = [r for r in recs if str(r.departure_ts)[:10] in want]
        summary = {"cache": {"status": "ok", "fares": len(recs)}}
    else:
        pool = await scrape_pool(route, days)
        recs = list(pool.records)
        summary = {s.source: {"status": s.status, "fares": s.fares,
                              "latency_ms": s.latency_ms} for s in pool.statuses}

    # festival flag in place (schema stores it per quote)
    recs, _, _ = festival.flag(recs, window_days=settings.festival_window_days)
    return recs, summary


async def run(routes: list[str], windows: tuple[int, ...], mode: str) -> dict:
    run_id = str(uuid.uuid4())
    started = datetime.now(timezone.utc)
    print(f"collection {run_id[:8]} · {len(routes)} routes · windows {list(windows)} · mode={mode}")

    written = seen = 0
    all_summary: dict = {}
    status = "ok"
    for i, route in enumerate(routes, 1):
        try:
            recs, summary = await _collect_route(route, windows, mode)
        except Exception as exc:  # noqa: BLE001 — one route must not kill the cycle
            print(f"  [{i}/{len(routes)}] {route:<9} ERROR {type(exc).__name__}: {exc}")
            status = "partial"
            continue
        n = store_quotes(recs, collection_run_id=run_id)
        written += n
        seen += len(recs)
        for k, v in summary.items():
            agg = all_summary.setdefault(k, {"fares": 0})
            agg["fares"] += v.get("fares", 0)
            agg["status"] = v.get("status", agg.get("status"))
        by_apw: dict[str, int] = {}
        for r in recs:
            by_apw[r.apw_bucket or "—"] = by_apw.get(r.apw_bucket or "—", 0) + 1
        print(f"  [{i}/{len(routes)}] {route:<9} {n:>4} quotes  "
              + " ".join(f"{k}:{v}" for k, v in sorted(by_apw.items())))

    finished = datetime.now(timezone.utc)
    record_collection_run({
        "run_id": run_id,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "trigger": "manual",
        "routes_count": len(routes),
        "apw_windows": list(windows),
        "quotes_written": written,
        "quotes_seen": seen,
        "sources_summary": all_summary,
        "status": status if written else "failed",
    })
    dur = (finished - started).total_seconds()
    print(f"\n{written} quotes written ({seen} seen) in {dur:.0f}s · sources {json.dumps(all_summary)}")
    return {"run_id": run_id, "written": written}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--routes", default=None, help="comma list; default = full basket")
    ap.add_argument("--windows", default=None, help="comma list of days; default 1,7,15,30,45")
    ap.add_argument("--mode", choices=["auto", "live", "cache"], default="auto")
    args = ap.parse_args()

    routes = [r.strip().upper() for r in args.routes.split(",")] if args.routes else _basket()
    windows = (tuple(int(w) for w in args.windows.split(",")) if args.windows else DEFAULT_WINDOWS)
    asyncio.run(run(routes, windows, args.mode))


if __name__ == "__main__":
    main()
