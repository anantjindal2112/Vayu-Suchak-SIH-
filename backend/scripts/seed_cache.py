"""
Seed data/cache/ so the pipeline runs on day one with zero live scraping.

Sources, in priority order:
  1. data/kaggle/*.csv    — real historical Indian fares, if present
  2. data/samples/*.csv   — the small hand-made extracts in the repo

Each corridor gets one snapshot per synthetic "source" so the pool's
merge/dedupe and the fallback chain have realistic multi-source input.

    python -m scripts.seed_cache
    python -m scripts.seed_cache --corridor DEL-BOM --rows 40
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta

import pandas as pd

from config import REPO_ROOT, settings
from pipeline.contract import normalise_many
from pipeline.scrape import cache

SYNTHETIC_SOURCES = ["ixigo", "makemytrip", "cleartrip", "indigo", "airindia", "googleflights"]
SAMPLE_DIR = REPO_ROOT / "data" / "samples"
KAGGLE_DIR = REPO_ROOT / "data" / "kaggle"


def _load_frames() -> list[pd.DataFrame]:
    frames: list[pd.DataFrame] = []
    for csv in sorted(KAGGLE_DIR.glob("*.csv")):
        frames.append(pd.read_csv(csv, dtype=str, keep_default_na=False))
        print(f"  kaggle: {csv.name}")
    if not frames:
        for csv in sorted(SAMPLE_DIR.glob("*.csv")):
            frames.append(pd.read_csv(csv, dtype=str, keep_default_na=False))
            print(f"  sample: {csv.name}")
    return frames


def _rows_for_corridor(frames: list[pd.DataFrame], corridor: str) -> list[dict]:
    rows: list[dict] = []
    for df in frames:
        cols = {c.lower(): c for c in df.columns}
        rcol = cols.get("route") or cols.get("corridor")
        for raw in df.to_dict("records"):
            g = {k.lower(): v for k, v in raw.items()}
            route = str(g.get("route") or g.get("corridor") or "").upper().replace("_", "-")
            if rcol and route and route != corridor:
                continue
            g.setdefault("route", corridor)
            rows.append(g)
    return rows


def seed(corridor: str, target_rows: int, seed_val: int = 42) -> int:
    rng = random.Random(seed_val)
    frames = _load_frames()
    raw = _rows_for_corridor(frames, corridor)
    # validate the base rows once so we don't seed garbage
    base_records, rejected = normalise_many(raw, ingestion_source="cache")
    if rejected:
        print(f"  {len(rejected)} rows rejected (e.g. {rejected[0]['reason']})")
    if not base_records:
        print(f"  !! no usable rows for {corridor}")
        return 0
    good_raw = [r for r in raw if _ok(r)]

    # spread the pool across synthetic sources; pad by jittering if sparse
    written = 0
    for src in SYNTHETIC_SOURCES:
        bucket = [_jitter(r, rng) for r in good_raw]
        while len(bucket) < min(target_rows, 15):
            bucket.append(_jitter(rng.choice(good_raw), rng, wide=True))
        recs, _ = normalise_many(bucket, ingestion_source="cache")
        for r in recs:
            r.source = src
        path = cache.write(src, corridor, recs[:target_rows])
        written += len(recs[:target_rows])
        print(f"  {src:<14} -> {path.name}  ({len(recs[:target_rows])} fares)")
    return written


def _ok(raw_row: dict) -> bool:
    from pipeline.contract import ContractError, normalise

    try:
        normalise(raw_row, ingestion_source="cache")
        return True
    except ContractError:
        return False


def _jitter(row: dict, rng: random.Random, *, wide: bool = False) -> dict:
    out = dict(row)
    try:
        base = float(str(out.get("price") or out.get("fare") or "5000").replace("₹", "").replace(",", ""))
    except ValueError:
        base = 5000.0
    spread = 0.25 if wide else 0.06
    out["price"] = round(base * (1 + rng.uniform(-spread, spread)), 0)
    out.pop("fare", None)
    ts = str(out.get("departure_ts") or out.get("departure") or "")
    try:
        dt = datetime.fromisoformat(ts) + timedelta(minutes=rng.choice([-45, -15, 0, 20, 55]))
        out["departure_ts"] = dt.isoformat()
    except ValueError:
        pass
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corridor", default=None, help="one corridor; default = all in base_year_reference")
    ap.add_argument("--rows", type=int, default=settings.scrape_target_flights)
    args = ap.parse_args()

    import json

    base = json.loads(settings.base_reference.read_text())["routes"]
    corridors = [args.corridor.upper()] if args.corridor else list(base.keys())

    total = 0
    for c in corridors:
        print(f"\n{c}")
        total += seed(c, args.rows)
    print(f"\nseeded {total} fares across {len(corridors)} corridor(s) into {settings.cache_dir}/")


if __name__ == "__main__":
    main()
