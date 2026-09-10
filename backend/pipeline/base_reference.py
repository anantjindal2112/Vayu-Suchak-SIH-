"""
Base reference for the real-time index — pipeline/base_reference.py

The APIx is a Laspeyres index:  Index = Sum(Pt.Q0) / Sum(P0.Q0) x 100

  Q0  fixed weights = DGCA passengers per city-pair  (data/route_basket.json,
      built by scripts/build_basket.py)
  P0  base prices  = the mean fare COLLECTED in the base month, per
      (route, advance-purchase window). Derived from the fare_quotes DB, not a
      frozen file — so it works for any route we collect, and the index reads
      ~100 in the base month by construction.

Until the base month has `index_base_min_days` of collection, P0 is *provisional*
(mean of everything collected so far) and the result is flagged accordingly.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache

from config import settings

_BASKET = settings.path("data/route_basket.json")


@lru_cache(maxsize=1)
def _basket() -> dict:
    if _BASKET.exists():
        return json.loads(_BASKET.read_text())
    return {"routes": [], "q0": {}, "base_dgca_year": None}


def basket_routes() -> list[str]:
    return list(_basket().get("routes") or [])


def q0(route: str) -> float | None:
    return (_basket().get("q0") or {}).get(route)


def q0_table() -> dict[str, float]:
    return dict(_basket().get("q0") or {})


# --------------------------------------------------------------------------
#  base month + P0, from the fare-quote DB
# --------------------------------------------------------------------------
def _conn() -> sqlite3.Connection | None:
    p = settings.sqlite_path
    if not p.exists():
        return None
    c = sqlite3.connect(p)
    c.row_factory = sqlite3.Row
    return c


def base_month() -> str | None:
    """Configured base month, else the earliest month that has collected fares."""
    if settings.index_base_month:
        return settings.index_base_month
    c = _conn()
    if c is None:
        return None
    try:
        row = c.execute("SELECT MIN(collected_date) m FROM fare_quotes").fetchone()
        return row["m"][:7] if row and row["m"] else None
    finally:
        c.close()


@dataclass
class BaseP0:
    month: str | None
    by_route_window: dict[tuple[str, str], float] = field(default_factory=dict)
    by_route: dict[str, float] = field(default_factory=dict)
    provisional: bool = True
    collection_days: int = 0
    n_quotes: int = 0

    def p0(self, route: str, window: str | None = None) -> float | None:
        if window and (route, window) in self.by_route_window:
            return self.by_route_window[(route, window)]
        return self.by_route.get(route)


def build_p0(aggregator: str | None = None, k_factor: float | None = None) -> BaseP0:
    """
    Base fare per (route, window) and per route — the mean/median of the
    IQR-purified base-month quotes. Fences are computed per (route, window) so
    booking-window spread is never treated as an outlier, matching the way the
    index engine filters Pt.
    """
    from pipeline.iqr import filter_prices

    agg = aggregator or settings.index_aggregator
    k = k_factor if k_factor and k_factor > 0 else settings.k_factor_default
    month = base_month()
    res = BaseP0(month=month)
    c = _conn()
    if c is None or month is None:
        return res
    try:
        days = [r["d"] for r in c.execute(
            "SELECT DISTINCT collected_date d FROM fare_quotes WHERE collected_date LIKE ?",
            (month + "%",),
        ).fetchall()]
        res.collection_days = len(days)
        res.provisional = res.collection_days < settings.index_base_min_days

        # provisional -> use everything so far; final -> only the base month
        where = "WHERE is_sold_out = 0" if res.provisional else \
                "WHERE is_sold_out = 0 AND collected_date LIKE :m"
        params = {} if res.provisional else {"m": month + "%"}
        rows = c.execute(
            f"SELECT route, apw_bucket, total_fare, fare_class FROM fare_quotes {where}",
            params,
        ).fetchall()
    finally:
        c.close()

    econ = [r for r in rows if (r["fare_class"] or "economy") == "economy" and r["total_fare"]]
    res.n_quotes = len(econ)

    def _agg(vals: list[float]) -> float:
        vals = sorted(vals)
        n = len(vals)
        if agg == "mean":
            return sum(vals) / n
        return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2

    # group by (route, window), IQR-purify each group, then aggregate
    groups: dict[tuple[str, str], list[float]] = {}
    for r in econ:
        groups.setdefault((r["route"], r["apw_bucket"] or "?"), []).append(r["total_fare"])

    rw: dict[tuple[str, str], list[float]] = {}
    r_: dict[str, list[float]] = {}
    for (route, win), prices in groups.items():
        clean, _, _, _ = filter_prices(prices, k)
        clean = clean or prices        # never drop a whole group
        r_.setdefault(route, []).extend(clean)
        if win != "?":
            rw[(route, win)] = clean
    res.by_route = {k_: round(_agg(v), 2) for k_, v in r_.items() if v}
    res.by_route_window = {k_: round(_agg(v), 2) for k_, v in rw.items() if v}
    return res


def clear_cache() -> None:
    _basket.cache_clear()
