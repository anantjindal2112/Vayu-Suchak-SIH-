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
from pipeline.iqr import filter_prices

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
    k_factor: float = settings.k_factor_default
    anomalies_excluded: int = 0
    anomalies_low: int = 0
    anomalies_high: int = 0
    fences: dict | None = None        # for a route-scoped point: that route's Tukey fence
    per_route: list[dict] = field(default_factory=list)

    def to_row(self) -> dict:
        return {
            "period_type": self.period_type, "period": self.period, "scope": self.scope,
            "index_value": self.index_value, "index_ex_festival": self.index_ex_festival,
            "festival_component": self.festival_component, "n_quotes": self.n_quotes,
            "routes_matched": self.routes_matched, "base_month": self.base_month,
            "provisional": int(self.provisional), "k_factor": self.k_factor,
            "anomalies_excluded": self.anomalies_excluded,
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
    sql = ("SELECT route, apw_bucket, total_fare, is_festival_season "
           f"FROM fare_quotes WHERE {' AND '.join(clauses)}")
    return c.execute(sql, params).fetchall()


def _purify(rows, k: float, exclude_festival: bool = False):
    """
    Per (route x window) Tukey fence — a fare is an outlier relative to
    comparable fares, not to the whole DB. -> (clean_prices_by_route,
    n_low, n_high, fence_by_route)
    """
    groups: dict[tuple[str, str], list[float]] = {}
    for r in rows:
        if exclude_festival and r["is_festival_season"]:
            continue
        groups.setdefault((r["route"], r["apw_bucket"] or "?"), []).append(r["total_fare"])

    by_route: dict[str, list[float]] = {}
    fence_by_route: dict[str, object] = {}
    fence_n: dict[str, int] = {}
    low = high = 0
    for (route, _win), prices in groups.items():
        clean, lo, hi, f = filter_prices(prices, k)
        clean = clean or prices                 # never drop an entire group
        by_route.setdefault(route, []).extend(clean)
        low += lo
        high += hi
        # keep the widest-sample fence per route for the histogram
        if len(prices) > fence_n.get(route, 0):
            fence_by_route[route] = f
            fence_n[route] = len(prices)
    return by_route, low, high, fence_by_route


def compute_point(
    period_type: str, period: str, collected_from: str, collected_to: str,
    scope: str = "overall", *, base: BaseP0 | None = None,
    k_factor: float | None = None,
) -> IndexPoint:
    k = k_factor if k_factor and k_factor > 0 else settings.k_factor_default
    # P0 is the frozen base — always purified at the default k. Only the current
    # period's Pt responds to the k-slider, so dragging k shows real index
    # movement (and the anomaly count / fences) rather than shifting both baskets
    # together.
    base = base or build_p0()
    weights = q0_table()
    window = scope.split(":", 1)[1] if scope.startswith("window:") else None
    p0 = {r: base.p0(r, window) for r in weights if base.p0(r, window)}

    point = IndexPoint(period_type, period, scope, None, None, None, 0, 0,
                       base.month, base.provisional, k_factor=k)
    c = _conn()
    if c is None:
        return point
    try:
        rows = _quotes(c, collected_from, collected_to, scope)
    finally:
        c.close()
    if not rows:
        return point
    point.n_quotes = len(rows)

    clean_by_route, low, high, fences = _purify(rows, k)
    point.anomalies_low, point.anomalies_high = low, high
    point.anomalies_excluded = low + high

    scope_route = scope.split(":", 1)[1] if scope.startswith("route:") else None
    if scope_route and scope_route in fences:
        point.fences = fences[scope_route].to_dict()

    pt = {r: _agg(v) for r, v in clean_by_route.items() if v}
    idx, per, matched = _laspeyres(pt, p0, weights)
    point.index_value, point.per_route, point.routes_matched = idx, per, matched

    exf_by_route, *_ = _purify(rows, k, exclude_festival=True)
    if exf_by_route and any(exf_by_route.values()):
        pt_exf = {r: _agg(v) for r, v in exf_by_route.items() if v}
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


def series(
    period_type: str, scope: str = "overall", *, k_factor: float | None = None
) -> list[IndexPoint]:
    c = _conn()
    if c is None:
        return []
    try:
        days = _collection_days(c)
    finally:
        c.close()
    if not days:
        return []
    k = k_factor if k_factor and k_factor > 0 else settings.k_factor_default
    base = build_p0()          # frozen base — default k

    if period_type == "daily":
        return [compute_point("daily", d, d, d, scope, base=base, k_factor=k) for d in days]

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
        out.append(compute_point(period_type, key, min(ds), max(ds), scope, base=base, k_factor=k))
    return out


def latest(scope: str = "overall", *, k_factor: float | None = None) -> IndexPoint | None:
    daily = series("daily", scope, k_factor=k_factor)
    return daily[-1] if daily else None


def elasticity(route: str, k_factor: float | None = None) -> list[dict]:
    """Average IQR-purified fare by advance-purchase window — the lead-time curve."""
    k = k_factor if k_factor and k_factor > 0 else settings.k_factor_default
    c = _conn()
    if c is None:
        return []
    try:
        rows = c.execute(
            "SELECT apw_bucket, total_fare FROM fare_quotes "
            "WHERE route = ? AND fare_class='economy' AND total_fare IS NOT NULL "
            "AND is_sold_out = 0 AND apw_bucket IS NOT NULL", (route,)).fetchall()
    finally:
        c.close()
    by_w: dict[str, list[float]] = {}
    for r in rows:
        by_w.setdefault(r["apw_bucket"], []).append(r["total_fare"])
    order = ["T+1", "T+7", "T+15", "T+30", "T+45"]
    for w in list(by_w):
        clean, *_ = filter_prices(by_w[w], k)
        by_w[w] = clean or by_w[w]
    return [{"window": w, "avg_fare": round(_agg(by_w[w]), 0), "n": len(by_w[w])}
            for w in order if w in by_w]


def fare_decomposition(route: str | None = None) -> dict:
    """What a fare is made of — base / tax / UDF / convenience / other — as an
    average rupee split per carrier. Only rows that actually carry a breakdown
    (base_fare IS NOT NULL) count; Air India, Akasa and Yatra populate it,
    Cleartrip and Google Flights don't. -> {carriers:[...], coverage:{...}}."""
    c = _conn()
    if c is None:
        return {"carriers": [], "coverage": {}}
    clauses = ["fare_class = 'economy'", "is_sold_out = 0", "total_fare IS NOT NULL",
               "base_fare IS NOT NULL"]
    params: dict = {}
    if route:
        clauses.append("route = :route"); params["route"] = route.upper()
    try:
        rows = c.execute(
            "SELECT carrier, source, total_fare, base_fare, taxes, udf, convenience_fee "
            f"FROM fare_quotes WHERE {' AND '.join(clauses)}", params).fetchall()
        priced = c.execute(
            "SELECT COUNT(*) n FROM fare_quotes WHERE "
            + " AND ".join(clauses[:3]) + (" AND route = :route" if route else ""),
            params).fetchone()
    finally:
        c.close()

    by_carrier: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        by_carrier.setdefault(r["carrier"], []).append(r)

    out = []
    for carrier, rs in sorted(by_carrier.items()):
        n = len(rs)
        base = _agg([x["base_fare"] for x in rs])
        tax = _agg([x["taxes"] or 0.0 for x in rs])
        udf = _agg([x["udf"] or 0.0 for x in rs])
        conv = _agg([x["convenience_fee"] or 0.0 for x in rs])
        total = _agg([x["total_fare"] for x in rs])
        other = max(0.0, round(total - base - tax - udf - conv, 2))
        out.append({
            "carrier": carrier, "n": n,
            "total": round(total, 2),
            "base": round(base, 2), "taxes": round(tax, 2),
            "udf": round(udf, 2), "convenience_fee": round(conv, 2),
            "other": other,
            "sources": sorted({x["source"] for x in rs}),
        })
    total_priced = (priced["n"] if priced else 0) or 0
    return {
        "route": route.upper() if route else "ALL",
        "carriers": out,
        "coverage": {
            "quotes_with_breakdown": len(rows),
            "quotes_priced": total_priced,
            "pct": round(100 * len(rows) / total_priced, 1) if total_priced else 0.0,
        },
    }
