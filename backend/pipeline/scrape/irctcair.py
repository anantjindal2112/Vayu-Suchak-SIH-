"""
IRCTC Air (air.irctc.co.in) adapter — COMPLETE (direct API).

Recon (2026-09, user-captured HAR, DEL->BOM, travel 03-Oct-2026): the search
page reads real per-itinerary fares from IRCTC's own booking backend, **no
auth, no cookie, no session mint**:

    POST https://www.air.irctc.co.in/airstqcNewUserTwo/air/search
    body {"tripType":"O","departureDate":"YYYY-MM-DD","returnDate":"",
          "noOfAdults":"1","noOfChildren":"0","noOfInfants":"0",
          "origin":"DEL","destination":"BOM","destinationCity":"Mumbai",
          "originCity":"New Delhi","classOfTravel":"Economy","airline":"",
          "src":"web","appType":null,"appTypeTxnId":null,"searchType":null,
          "isDefence":false,"originCountry":"IN","destinationCountry":"IN",
          "isSeniorCitizen":false,"isStudent":false,"bookingCategory":"0",
          "eType":"0","ltc":false}

Only header of note is `SessionId` — a millisecond epoch timestamp, not a
minted token (matches the GA `_p` param captured alongside it); a fresh one
each call is indistinguishable from a real page load.

`www.air.irctc.co.in/robots.txt` is `Allow: /` (fetched live 2026-09-13) —
clean allow-all, no ambiguity like SpiceJet's malformed disallow.

Response: `data.flights[]` — like Yatra, this is a META-source: one call
returns itineraries across every carrier flying the route (6E/AI/QP/SG/IX
all seen in one DEL-BOM response), not just IRCTC's own inventory. Each
entry is flat and fully named (no protobuf, no obfuscation):

    flight.departureCityWithCode / arrivalCityWithCode   leg endpoints — can
                                                            be an alt airport
                                                            (DXN/NMI) for the
                                                            same metro, same
                                                            convention as the
                                                            other adapters
    flight.carrier / carrierName                          IATA code / name
    flight.flightNumber                                    "5119" or, for a
                                                            connection,
                                                            "5119/5146"
    flight.price                                           total fare (₹)
    flight.stops                                           0 = nonstop
    flight.departureDate / departureTime                   "03-Oct-2026" /
                                                            "05:10"
    flight.duration                                        "4h 25m"
    flight.lstFareDetails[]                                 the entry with
                                                            baseType==true
                                                            carries
                                                            baseFare/tax/total
                                                            for the itinerary

Ground-truth check (user, 2026-09-13, DEL->BOM travel Oct 3, 1 adult economy):
₹6,090-18,142 on-site — matches this endpoint's fare range (₹6,090-19,489
across all 225 itineraries in the captured response; the on-site UI likely
caps the visible list a little short of the true max).
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime
from typing import Any

import httpx

from pipeline.geo import city_name, same_metro
from pipeline.scrape.apibase import ApiSourceAdapter

_URL = "https://www.air.irctc.co.in/airstqcNewUserTwo/air/search"
_DURATION_RE = re.compile(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?", re.IGNORECASE)


class IrctcAirAdapter(ApiSourceAdapter):
    name = "irctcair"
    base_domain = "www.air.irctc.co.in"
    # IRCTC's edge never implemented RFC 5746 secure renegotiation — a normal
    # OpenSSL 3.x handshake gets refused outright ("unsafe legacy
    # renegotiation disabled"). See apibase._LEGACY_TLS_CTX.
    LEGACY_TLS = True

    async def fetch_raw(
        self, client: httpx.AsyncClient, corridor: str, day: date
    ) -> list[dict]:
        o, d = corridor.upper().split("-")
        resp = await client.post(
            _URL,
            json={
                "tripType": "O", "departureDate": day.isoformat(), "returnDate": "",
                "noOfAdults": "1", "noOfChildren": "0", "noOfInfants": "0",
                "origin": o, "destination": d,
                "destinationCity": city_name(d), "originCity": city_name(o),
                "classOfTravel": "Economy", "airline": "", "src": "web",
                "appType": None, "appTypeTxnId": None, "searchType": None,
                "isDefence": False, "originCountry": "IN", "destinationCountry": "IN",
                "isSeniorCitizen": False, "isStudent": False,
                "bookingCategory": "0", "eType": "0", "ltc": False,
            },
            headers={
                "origin": "https://www.air.irctc.co.in",
                "referer": f"https://www.air.irctc.co.in/onewaytrip?type=O&origin={o}"
                           f"&destination={d}&flight_depart_date={day.isoformat()}&ADT=1&CHD=0",
                "sessionid": str(int(time.time() * 1000)),
            },
        )
        self._raise_if_blocked(resp)
        resp.raise_for_status()
        return parse_search_response(resp.json(), corridor)


# --------------------------------------------------------------------------
#  pure parser — unit-tested against a captured payload
# --------------------------------------------------------------------------
def _duration_minutes(raw: str | None) -> int | None:
    if not raw:
        return None
    m = _DURATION_RE.search(raw)
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def _iso(date_str: str | None, time_str: str | None) -> str | None:
    """'03-Oct-2026' + '05:10' -> '2026-10-03T05:10:00+05:30'."""
    if not (date_str and time_str):
        return None
    try:
        dt = datetime.strptime(f"{date_str} {time_str}", "%d-%b-%Y %H:%M")
        return dt.isoformat() + "+05:30"
    except ValueError:
        return None


def _base_fare_and_tax(fare_details: list[dict] | None) -> tuple[float | None, float | None]:
    """The entry flagged `baseType: true` carries the itinerary-level split.
    Some carriers (Akasa/QP, confirmed 2026-09-13 against a live 225-fare
    capture — every one of its 18 itineraries) never set that flag on any
    entry, even though every entry's baseFare+tax already equals the total
    for a 1-adult search — so entry [0] is a safe fallback, not a guess."""
    entries = fare_details or []
    fd = next((e for e in entries if e.get("baseType")), entries[0] if entries else None)
    if not fd:
        return None, None
    try:
        return float(fd.get("baseFare")), float(fd.get("tax"))
    except (TypeError, ValueError):
        return None, None


def parse_search_response(payload: Any, corridor: str) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("status") != "SUCCESS":
        return []
    o_want, d_want = corridor.upper().split("-")
    flights = (payload.get("data") or {}).get("flights") or []

    rows: list[dict] = []
    for f in flights:
        origin, dest = f.get("departureCityWithCode"), f.get("arrivalCityWithCode")
        if not (origin and dest and same_metro(origin, o_want) and same_metro(dest, d_want)):
            continue  # alt-airport routing for a different metro pair, not ours

        dep = _iso(f.get("departureDate"), f.get("departureTime"))
        try:
            price = float(f.get("price"))  # IRCTC sends this as a string, unlike every other adapter
        except (TypeError, ValueError):
            price = None
        if not (price and dep):
            continue

        carrier = f.get("carrier") or "NA"
        fn = f.get("flightNumber")
        base, tax = _base_fare_and_tax(f.get("lstFareDetails"))
        rows.append({
            "route": corridor,
            "carrier": carrier,
            "flight_no": f"{carrier}-{fn}" if fn else None,
            "departure_ts": dep,
            "price": price,
            "base_fare": base,
            "taxes": tax,
            "cabin": "economy",  # request is always classOfTravel=Economy
            "stops": f.get("stops"),
            "duration_minutes": _duration_minutes(f.get("duration")),
            "source": "irctcair",
            "source_type": "ota",
        })
    return rows
