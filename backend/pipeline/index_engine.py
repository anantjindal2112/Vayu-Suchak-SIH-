"""
Real-time Airfare Price Index (APIx) — pipeline/index_engine.py

Computes the index FROM the fare_quotes database (collection and index
construction are separate concerns — this never scrapes).

    Index = Sum(Pt . Q0) / Sum(P0 . Q0) x 100

  Pt  current per-route fare  = median (outlier-robust) of the economy quotes
      in the period, per route
  P0  base per-route fare     = pipeline/base_reference.build_p0()  (base month)
  Q0  fixed weight            = DGCA passengers per city-pair

Frequencies: a point per collection **day**, rolled up to ISO **week** and
calendar **month**. Sub-indices by route / carrier / advance-purchase window.
Every point is also computed ex-festival (drop is_festival_season quotes).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from config import settings
from pipeline.base_reference import BaseP0, build_p0, q0_table
from pipeline.festival import build_festival_dates

AGG = settings.index_aggregator


@dataclass
class IndexPoint:
    period_type: str            # daily | weekly | monthly
    period: str                 # 2026-10-05 | 2026-W41 | 2026-10
    scope: str                  # overall | route:DEL-BOM | carrier:6E | window:T+7
    index_value: float | None
    index_ex_festival: float | None
    festival_component: float | None
    n_quotes: int
    routes_matched: int
    base_month: str | None
    provisional: bool
    per_route: list[dict] = field(default_factory=list)

    def to_row(self) -> dict:
        return {
            "period_type": self.period_type, "period": self.period, "scope": self.scope,
            "index_value": self.index_value, "index_ex_festival": self.index_ex_festival,
            "festival_component": self.festival_component, "n_quotes": self.n_quotes,
            "routes_matched": self.routes_matched, "base_month": self.base_month,
            "provisional": int(self.provisional),
            "computed_at": datetime.now(timezone.utc).isoformat(),
        }


def _conn() -> sqlite3.Connection | None:
    p = settings.sqlite_path
    if not p.exists():
        return None
    c = sqlite3.connect(p)
    c.row_factory = sqlite3.Row
    return c


def _agg(vals: list[float]) -> float:
    vals = sorted(vals)
    n = len(vals)
    if AGG == "mean":
        return sum(vals) / n
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2


def _laspeyres(pt: dict[str, float], p0: dict[str, float], weights: dict[str, float]):
    routes = [r for r in pt if r in p0 and r in weights and p0[r] and weights[r]]
    if not routes:
        return None, [], 0
    num = sum(pt[r] * weights[r] for r in routes)
    den = sum(p0[r] * weights[r] for r in routes)
    idx = 100.0 * num / den if den else None
    per = [{"route": r, "Pt": round(pt[r], 2), "P0": round(p0[r], 2),
            "Q0": weights[r], "rel": round(100 * pt[r] / p0[r], 1)} for r in sorted(routes)]
    return (round(idx, 2) if idx is not None else None), per, len(routes)


# --------------------------------------------------------------------------
def _quotes(c, collected_from: str, collected_to: str, scope: str) -> list[sqlite3.Row]:
    clauses = ["collected_date >= :f", "collected_date <= :t",
               "fare_class = 'economy'", "total_fare IS NOT NULL", "is_sold_out = 0"]
    params = {"f": collected_from, "t": collected_to}
    kind, _, val = scope.partition(":")
    if kind == "route":
        clauses.append("route = :route"); params["route"] = val
    elif kind == "carrier":
        clauses.append("carrier = :carrier"); params["carrier"] = val
    elif kind == "window":
        clauses.append("apw_bucket = :w"); params["w"] = val
    sql = f"SELECT route, total_fare, is_festival_season FROM fare_quotes WHERE {' AND '.join(clauses)}"
    return c.execute(sql, params).fetchall()


def compute_point(
    period_type: str, period: str, collected_from: str, collected_to: str,
    scope: str = "overall", *, base: BaseP0 | None = None,
) -> IndexPoint:
    base = base or build_p0()
    weights = q0_table()
    window = scope.split(":", 1)[1] if scope.startswith("window:") else None
    p0 = {r: base.p0(r, window) for r in weights if base.p0(r, window)}

    c = _conn()
    point = IndexPoint(period_type, period, scope, None, None, None, 0, 0,
                       base.month, base.provisional)
    if c is None:
        return point
    try:
        rows = _quotes(c, collected_from, collected_to, scope)
    finally:
        c.close()
    if not rows:
        return point
    point.n_quotes = len(rows)

    by_route: dict[str, list[float]] = {}
    by_route_exf: dict[str, list[float]] = {}
    for r in rows:
        by_route.setdefault(r["route"], []).append(r["total_fare"])
        if not r["is_festival_season"]:
            by_route_exf.setdefault(r["route"], []).append(r["total_fare"])

    pt = {k: _agg(v) for k, v in by_route.items()}
    idx, per, matched = _laspeyres(pt, p0, weights)
    point.index_value, point.per_route, point.routes_matched = idx, per, matched

    if by_route_exf and len(by_route_exf) != 0:
        pt_exf = {k: _agg(v) for k, v in by_route_exf.items()}
        exf, _, _ = _laspeyres(pt_exf, p0, weights)
        point.index_ex_festival = exf
        if idx is not None and exf is not None:
            point.festival_component = round(idx - exf, 2)
    return point


# --------------------------------------------------------------------------
#  frequency series
# --------------------------------------------------------------------------
def _collection_days(c) -> list[str]:
    return [r["d"] for r in c.execute(
        "SELECT DISTINCT collected_date d FROM fare_quotes ORDER BY d").fetchall()]


def series(period_type: str, scope: str = "overall") -> list[IndexPoint]:
    c = _conn()
    if c is None:
        return []
    try:
        days = _collection_days(c)
    finally:
        c.close()
    if not days:
        return []
    base = build_p0()

    if period_type == "daily":
        return [compute_point("daily", d, d, d, scope, base=base) for d in days]

    buckets: dict[str, list[str]] = {}
    for d in days:
        dt = date.fromisoformat(d)
        if period_type == "weekly":
            iso = dt.isocalendar()
            key = f"{iso[0]}-W{iso[1]:02d}"
        else:  # monthly
            key = d[:7]
        buckets.setdefault(key, []).append(d)

    out = []
    for key, ds in sorted(buckets.items()):
        out.append(compute_point(period_type, key, min(ds), max(ds), scope, base=base))
    return out


def latest(scope: str = "overall") -> IndexPoint | None:
    daily = series("daily", scope)
    return daily[-1] if daily else None


def elasticity(route: str) -> list[dict]:
    """Average fare by advance-purchase window for a route — the lead-time curve."""
    c = _conn()
    if c is None:
        return []
    try:
        rows = c.execute(
            "SELECT apw_bucket, total_fare FROM fare_quotes "
            "WHERE route = ? AND fare_class='economy' AND total_fare IS NOT NULL "
            "AND apw_bucket IS NOT NULL", (route,)).fetchall()
    finally:
        c.close()
    by_w: dict[str, list[float]] = {}
    for r in rows:
        by_w.setdefault(r["apw_bucket"], []).append(r["total_fare"])
    order = ["T+1", "T+7", "T+15", "T+30", "T+45"]
    return [{"window": w, "avg_fare": round(_agg(by_w[w]), 0), "n": len(by_w[w])}
            for w in order if w in by_w]
