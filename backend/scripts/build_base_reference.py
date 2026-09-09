"""
Rebuild data/base_year_reference.json from real sources.

    P0  = mean base-year economy fare per route
          <- data/kaggle/*.csv  (Kaggle 'Flight Price Prediction (India)')
    Q0  = base-year domestic passengers per airport-pair
          <- data/dgca/airport_pair_passengers.csv  (data.gov.in / DGCA — NOT scraped)

Run:  python -m scripts.build_base_reference --base-year 2022

Without the input files this script does nothing destructive — it prints what it
would need and leaves the existing seed file in place.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

from config import REPO_ROOT, settings

KAGGLE_DIR = REPO_ROOT / "data" / "kaggle"
DGCA_CSV = REPO_ROOT / "data" / "dgca" / "airport_pair_passengers.csv"

_ROUTE_RE = re.compile(r"([A-Z]{3})\s*[-_ ]\s*([A-Z]{3})")


def _route_key(*parts: str) -> str | None:
    for p in parts:
        m = _ROUTE_RE.search(str(p).upper())
        if m:
            return f"{m.group(1)}-{m.group(2)}"
    return None


def build_p0(base_year: int) -> dict[str, float]:
    csvs = sorted(KAGGLE_DIR.glob("*.csv"))
    if not csvs:
        print(f"  P0: no CSVs in {KAGGLE_DIR} — skipping")
        return {}
    frames = [pd.read_csv(c) for c in csvs]
    df = pd.concat(frames, ignore_index=True)
    df.columns = [c.lower().strip() for c in df.columns]

    src = next((c for c in df.columns if c in ("source_city", "source", "from", "origin")), None)
    dst = next((c for c in df.columns if c in ("destination_city", "destination", "to", "dest")), None)
    price = next((c for c in df.columns if "price" in c or "fare" in c), None)
    if not (src and dst and price):
        print(f"  P0: could not find source/dest/price columns in {list(df.columns)}")
        return {}

    df["route"] = [_route_key(s, d) or f"{s}-{d}" for s, d in zip(df[src], df[dst])]
    df[price] = pd.to_numeric(df[price], errors="coerce")
    p0 = df.groupby("route")[price].mean().round(0)
    print(f"  P0: {len(p0)} routes from {len(df)} rows")
    return p0.to_dict()


def build_q0() -> dict[str, float]:
    if not DGCA_CSV.exists():
        print(f"  Q0: {DGCA_CSV} not found — download from data.gov.in (airport-pair passengers)")
        return {}
    df = pd.read_csv(DGCA_CSV)
    df.columns = [c.lower().strip() for c in df.columns]
    pair = next((c for c in df.columns if "pair" in c or "route" in c or "sector" in c), df.columns[0])
    pax = next((c for c in df.columns if "pass" in c or "pax" in c or "traffic" in c), df.columns[-1])
    df["route"] = df[pair].map(lambda x: _route_key(x))
    df = df.dropna(subset=["route"])
    df[pax] = pd.to_numeric(df[pax], errors="coerce")
    q0 = df.groupby("route")[pax].sum()
    print(f"  Q0: {len(q0)} routes from DGCA")
    return q0.to_dict()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-year", type=int, default=int(settings.base_period))
    ap.add_argument("--write", action="store_true", help="overwrite base_year_reference.json")
    args = ap.parse_args()

    p0 = build_p0(args.base_year)
    q0 = build_q0()
    if not (p0 and q0):
        print("\nmissing inputs — existing seed file left untouched.")
        return

    routes = {
        r: {"P0": round(float(p0[r]), 0), "Q0": round(float(q0[r]), 0)}
        for r in sorted(set(p0) & set(q0))
    }
    payload = {
        "base_period": str(args.base_year),
        "provenance": {"P0": "Kaggle mean fare", "Q0": "DGCA airport-pair passengers"},
        "routes": routes,
    }
    out = Path(settings.base_reference)
    if args.write:
        out.write_text(json.dumps(payload, indent=2))
        print(f"\nwrote {len(routes)} routes -> {out}")
    else:
        print(f"\n{len(routes)} routes ready. Re-run with --write to overwrite {out.name}.")
        print(json.dumps(payload, indent=2)[:800])


if __name__ == "__main__":
    main()
