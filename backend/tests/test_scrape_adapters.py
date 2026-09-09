"""
Parser tests for the completed adapters, against payload shapes captured from
the real sites (2026-09, DEL->BOM).
"""

from datetime import date

from pipeline.scrape.cleartrip import CleartripAdapter
from pipeline.scrape.googleflights import _parse_label
from pipeline.scrape.ixigo import IxigoAdapter

DAY = date(2026, 9, 25)


# --- Cleartrip: real cards.J1 / subTravelOptions shape ----------------------
CLEARTRIP_PAYLOAD = {
    "cards": {
        "J1": [
            {
                "travelOptionId": "6E-322-DEL-BOM-1",
                "summary": {
                    "flights": [{"airlineCode": "6E", "flightNumber": "322"}],
                    "firstDeparture": {"airport": {"time": "2026-09-25T23:30:00.000+05:30"}},
                    "totalDuration": {"hh": 2, "mm": 15},
                    "stops": 0,
                },
                "subTravelOptionIds": ["sto-1"],
            },
            {
                "travelOptionId": "AI-441-DEL-BOM-2",
                "summary": {
                    "flights": [{"airlineCode": "AI", "flightNumber": "441"}],
                    "firstDeparture": {"airport": {"time": "2026-09-25T05:20:00.000+05:30"}},
                    "totalDuration": {"hh": 2, "mm": 10},
                    "stops": 0,
                },
                "subTravelOptionIds": ["sto-2"],
            },
        ]
    },
    "subTravelOptions": {
        "sto-1": {"cabinClassSummary": {"ECONOMY": {"minCabinPrice": 6530}}},
        "sto-2": {"cabinClassSummary": {"ECONOMY": {"minCabinPrice": 7450}}},
    },
}


def test_cleartrip_parse_xhr():
    rows = CleartripAdapter().parse_xhr(CLEARTRIP_PAYLOAD, "DEL-BOM", DAY)
    assert len(rows) == 2
    r0 = rows[0]
    assert r0["airline"] == "6E"
    assert r0["flight_no"] == "6E-322"
    assert r0["price"] == 6530
    assert r0["departure_ts"].startswith("2026-09-25T23:30")
    assert r0["duration_minutes"] == 135
    assert r0["stops"] == 0


def test_cleartrip_ignores_unpriced_cards():
    payload = {"cards": {"J1": [CLEARTRIP_PAYLOAD["cards"]["J1"][0]]}, "subTravelOptions": {}}
    assert CleartripAdapter().parse_xhr(payload, "DEL-BOM", DAY) == []


# --- Google Flights: real aria-label sentence -----------------------------
GF_LABEL = (
    "From 6,314 Indian rupees. Nonstop flight with Air India. Leaves Indira Gandhi "
    "International Airport at 5:00 AM on Friday, September 25 and arrives at Chhatrapati "
    "Shivaji Maharaj International Airport Mumbai at 7:20 AM on Friday, September 25. "
    "Total duration 2 hr 20 min.   Select flight"
)
GF_LABEL_1STOP = (
    "From 9,120 Indian rupees. 1 stop flight with IndiGo. Leaves ... at 6:05 AM on Friday, "
    "September 25 ... Total duration 5 hr 40 min. Select flight"
)


def test_googleflights_parse_label():
    r = _parse_label(GF_LABEL, "DEL-BOM", DAY)
    assert r["price"] == 6314
    assert r["airline"] == "Air India"
    assert r["stops"] == 0
    assert r["departure_ts"].startswith("2026-09-25T05:00")
    assert r["duration_minutes"] == 140
    assert r["flight_no"] is None


def test_googleflights_parse_label_with_stop():
    r = _parse_label(GF_LABEL_1STOP, "DEL-BOM", DAY)
    assert r["price"] == 9120
    assert r["stops"] == 1
    assert r["duration_minutes"] == 340


def test_googleflights_rejects_non_fare_label():
    assert _parse_label("Some tooltip about baggage", "DEL-BOM", DAY) is None


# --- Ixigo: secondary-text classifier still works -----------------------
def test_ixigo_classify_secondary():
    from pipeline.scrape.ixigo import _classify_secondary

    dur, stops = _classify_secondary(["2h 35m", "Non-stop", "DEL → BOM"])
    assert dur == 155
    assert stops == 0
