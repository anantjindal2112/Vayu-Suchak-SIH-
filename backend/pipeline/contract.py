"""
The fare-record contract.

Every acquisition path — live scrape, Travelpayouts API, on-disk cache, CSV
import — must emit records in this exact shape before anything downstream
(festival flagging, IQR, Laspeyres) touches them. If you change this, you change
the whole pipeline, so it lives alone in one small file.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Iterable

ROUTE_RE = re.compile(r"^[A-Z]{3}-[A-Z]{3}$")

# where a record came from — tagged on every row and every run
INGESTION_SOURCES = ("live_scrape", "travelpayouts", "cache", "imported_csv")


@dataclass(slots=True)
class FareRecord:
    flight_id: str            # e.g. "6E-2341-20261108"  (airline-flightno-date)
    route: str                # "DEL-BOM"
    price: float              # INR, plain number
    currency: str             # always "INR" after normalisation
    departure_ts: str         # ISO 8601, e.g. "2026-11-08T06:15:00+05:30"
    airline: str              # IATA code, e.g. "6E"
    source: str               # "ixigo" | "makemytrip" | ... | "cache" | "csv"

    # optional / filled by later stages -------------------------------------
    flight_number: str | None = None
    duration_minutes: int | None = None
    stops: int | None = None
    ingestion_source: str | None = None       # one of INGESTION_SOURCES

    # stage annotations (set in place, never dropped) ----------------------
    is_festival_season: int = 0
    festival_matched: str | None = None
    exclusion_reason: str | None = None       # set by IQR / integrity model
    integrity_score: float | None = None
    ml_flag: int = 0
    imputed: int = 0

    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ContractError(ValueError):
    """Raised when a record cannot be coerced into the contract."""


def _clean_price(value: Any) -> float:
    """'₹4,820' / '4820' / 4820.0 -> 4820.0 . Raises on non-numeric."""
    if isinstance(value, (int, float)):
        return float(value)
    digits = re.sub(r"[^\d.]", "", str(value))
    if not digits:
        raise ContractError(f"price has no digits: {value!r}")
    return float(digits)


def _normalise_ts(value: Any) -> str:
    """Accept a datetime or a parseable string; emit ISO 8601."""
    if isinstance(value, datetime):
        return value.isoformat()
    s = str(value).strip()
    # tolerate a bare "YYYY-MM-DDTHH:MM"
    try:
        return datetime.fromisoformat(s).isoformat()
    except ValueError:
        return s  # leave as-is; downstream festival flag parses defensively


def normalise(raw: dict[str, Any], *, ingestion_source: str | None = None) -> FareRecord:
    """
    Coerce one loosely-shaped dict into a FareRecord.

    Required keys (any casing / synonyms handled): route, price, airline,
    departure_ts | departure | date. Everything else is best-effort.
    """
    g = {k.lower().strip(): v for k, v in raw.items()}

    route = str(g.get("route") or g.get("corridor") or "").upper().replace("_", "-")
    if not ROUTE_RE.match(route):
        raise ContractError(f"bad route {route!r} (want e.g. DEL-BOM)")

    airline = str(g.get("airline") or g.get("carrier") or "").strip()
    flight_number = g.get("flight_number") or g.get("flight_no") or g.get("flightnum")
    ts = g.get("departure_ts") or g.get("departure") or g.get("dep_ts") or g.get("date")
    if ts is None:
        raise ContractError("missing departure timestamp")

    price = _clean_price(g.get("price") if g.get("price") is not None else g.get("fare"))

    dep_iso = _normalise_ts(ts)
    date_tag = re.sub(r"[^\d]", "", dep_iso[:10]) or "na"
    flight_id = str(
        g.get("flight_id")
        or (f"{airline}-{flight_number}-{date_tag}" if flight_number else f"{airline}-{int(price)}-{date_tag}")
    )

    return FareRecord(
        flight_id=flight_id,
        route=route,
        price=price,
        currency="INR",
        departure_ts=dep_iso,
        airline=airline or "NA",
        source=str(g.get("source") or "unknown"),
        flight_number=str(flight_number) if flight_number else None,
        duration_minutes=_maybe_int(g.get("duration_minutes")),
        stops=_maybe_int(g.get("stops") if g.get("stops") is not None else g.get("stops_count")),
        ingestion_source=ingestion_source,
    )


def _maybe_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def normalise_many(
    rows: Iterable[dict[str, Any]], *, ingestion_source: str | None = None
) -> tuple[list[FareRecord], list[dict[str, Any]]]:
    """Returns (good_records, rejected_rows_with_reason)."""
    good: list[FareRecord] = []
    bad: list[dict[str, Any]] = []
    for row in rows:
        try:
            good.append(normalise(row, ingestion_source=ingestion_source))
        except ContractError as exc:
            bad.append({"row": row, "reason": str(exc)})
    return good, bad


def dedupe(records: list[FareRecord]) -> tuple[list[FareRecord], int]:
    """
    Merge key = airline + flight_number (or flight_id) + departure_ts.
    Keeps the first occurrence; returns (unique, dropped_count).
    """
    seen: set[tuple[str, str, str]] = set()
    out: list[FareRecord] = []
    for r in records:
        key = (r.airline, r.flight_number or r.flight_id, r.departure_ts)
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out, len(records) - len(out)
