"""
EaseMyTrip (easemytrip.com) adapter — COMPLETE (direct API).

Recon (2026-09, user-captured HAR): the search UI reads real per-itinerary
fares from a Node backend, distinct from `www.easemytrip.com` (whose
robots.txt disallows the `/flight-search/listing*` results *page* — we never
call that path):

    POST https://flightservice-node.easemytrip.com/AirAvail_Lights/AirBus_New
        ?ngsw-bypass=true
    body {"org":"DEL","dept":"BOM","adt":"1","chd":"0","inf":"0",
          "deptDT":"YYYY-MM-DD","arrDT":"","isDomestic":true,"isOneway":true,
          "currCode":"INR", ... ,"TKN":"","TraceId":"<uuid>","queryname":"<uuid>"}

Verified live (2026-09-12): a captured `TKN` replays fine, and — more
importantly — an *empty* `TKN` with a fresh random `TraceId` also returns a
normal 200 with real, varied fares (confirmed against two different
corridors/dates). No cookie, no session mint, no Playwright needed — same
shape as Akasa: a plain unauthenticated POST.

`flightservice-node.easemytrip.com/robots.txt` 404s — RFC 9309 (and this
project's own convention, see the IndiGo recon: an unreachable/erroring
robots.txt is treated as "no rules" = allowed) — so this is fair game even
though the *listing page* on the main site is robots-disallowed. We never
touch that page; this is a completely separate host.

Response shape — unusually, fully NAMED fields (no protobuf, no obfuscation):

    resp["j"][0]["s"][]          one itinerary bucket per option
        .TF                      total fare (₹, what a traveller pays)
        .AP / .APT               base fare / tax (AP + APT == TF)
        .segKeyArr[]             one key per flight leg, e.g.
                                  "DELBDQSat-03Oct202618:3019:556E5014"
        .TotalJyTm               total journey minutes

    resp["dctFltDtl"]             dict of per-leg detail, keyed 0..N
        each value has .LegKey which matches a segKeyArr entry, plus named
        .OG/.DT (origin/dest of THIS leg), .DDT/.DTM (dep date/time),
        .AC/.FN (carrier code/flight number), .FlightName, .CB (cabin)

We index dctFltDtl by LegKey and look up each itinerary's first/last leg —
far more robust than parsing the concatenated segKeyArr string ourselves.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

import httpx

from pipeline.geo import same_metro
from pipeline.scrape.apibase import ApiSourceAdapter

_URL = "https://flightservice-node.easemytrip.com/AirAvail_Lights/AirBus_New"


class EaseMyTripAdapter(ApiSourceAdapter):
    name = "easemytrip"
    base_domain = "flightservice-node.easemytrip.com"

    async def fetch_raw(
        self, client: httpx.AsyncClient, corridor: str, day: date
    ) -> list[dict]:
        o, d = corridor.upper().split("-")
        trace = str(uuid.uuid4())
        resp = await client.post(
            _URL,
            params={"ngsw-bypass": "true"},
            json={
                "org": o, "dept": d, "adt": "1", "chd": "0", "inf": "0",
                "deptDT": day.isoformat(), "arrDT": "", "userid": "",
                "IsDoubelSeat": False, "isDomestic": True, "isOneway": True,
                "airline": "undefined", "Cabin": 0, "currCode": "INR",
                "appType": 1, "isSingleView": False, "ResType": 2, "IsNBA": False,
                "CouponCode": "", "IsArmedForce": False, "AgentCode": "",
                "IsWLAPP": False, "IsFareFamily": False, "serviceid": "EMTSERVICE;",
                "serviceDepatment": "", "IpAddress": "", "LoginKey": "", "UUID": "",
                "TKN": "", "TraceId": trace, "queryname": trace, "FareTypeUI": 0,
            },
            headers={"origin": "https://www.easemytrip.com",
                     "referer": "https://www.easemytrip.com/"},
        )
        self._raise_if_blocked(resp)
        resp.raise_for_status()
        return parse_air_avail(resp.json(), corridor)


# --------------------------------------------------------------------------
#  pure parser — unit-tested against a captured payload
# --------------------------------------------------------------------------
def _iso(ddt: str, dtm: str) -> str | None:
    """'Sat-03Oct2026' + '15:35' -> '2026-10-03T15:35:00+05:30'."""
    try:
        _, day_part = ddt.split("-", 1)          # 'Sat-03Oct2026' -> '03Oct2026'
        d = datetime.strptime(day_part + dtm, "%d%b%Y%H:%M")
        return d.isoformat() + "+05:30"
    except (ValueError, AttributeError):
        return None


def parse_air_avail(payload: Any, corridor: str) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("err"):
        return []
    o_want, d_want = corridor.upper().split("-")

    by_legkey: dict[str, dict] = {}
    for v in (payload.get("dctFltDtl") or {}).values():
        key = v.get("LegKey")
        if key:
            by_legkey[key] = v

    rows: list[dict] = []
    for bucket in payload.get("j") or []:
        for it in bucket.get("s") or []:
            seg_keys = it.get("segKeyArr") or []
            if not seg_keys:
                continue
            first = by_legkey.get(seg_keys[0])
            last = by_legkey.get(seg_keys[-1])
            if not first or not last:
                continue
            origin, dest = first.get("OG"), last.get("DT")
            if not (origin and dest and same_metro(origin, o_want) and same_metro(dest, d_want)):
                continue  # a routing that isn't this city pair (or a leg we can't verify)

            price = it.get("TF")
            dep = _iso(first.get("DDT", ""), first.get("DTM", ""))
            if not (price and dep):
                continue

            carrier = first.get("AC") or "NA"
            fn = first.get("FN")
            base, tax = it.get("AP"), it.get("APT")
            rows.append({
                "route": corridor,
                "carrier": carrier,
                "flight_no": f"{carrier}-{fn}" if fn else None,
                "departure_ts": dep,
                "price": price,
                "base_fare": base,
                "taxes": tax,
                "cabin": (first.get("CB") or "economy").lower(),
                "stops": max(0, len(seg_keys) - 1),
                "duration_minutes": it.get("TotalJyTm"),
                "source": "easemytrip",
                "source_type": "ota",
            })
    return rows
