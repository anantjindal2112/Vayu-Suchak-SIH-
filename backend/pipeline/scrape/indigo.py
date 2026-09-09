"""IndiGo (goindigo.in) adapter — RECON PENDING (see _stub.py checklist)."""

from __future__ import annotations

from pipeline.scrape._stub import StubAdapter


class IndiGoAdapter(StubAdapter):
    name = "indigo"
    base_domain = "www.goindigo.in"
    results_ready_selector = ".fare-card, [class*='availability']"
    # IndiGo uses a Navitaire/NSK booking engine; the fare availability call is
    # typically a POST to /api/.../Availability/Search returning JSON.
    search_url_template = (
        "https://www.goindigo.in/booking/flight-select?"
        "origin={origin}&destination={destination}&departureDate={date}"
        "&adultCount=1&childCount=0&infantCount=0"
    )
    date_fmt = "%Y-%m-%d"
    xhr_hints = ("availability/search", "trip/search", "getavailability", "fare")
