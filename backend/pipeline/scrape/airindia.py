"""Air India (airindia.com) adapter — RECON PENDING (see _stub.py checklist)."""

from __future__ import annotations

from pipeline.scrape._stub import StubAdapter


class AirIndiaAdapter(StubAdapter):
    name = "airindia"
    base_domain = "www.airindia.com"
    results_ready_selector = "[class*='fare'], [class*='flight-result']"
    # Air India runs an SAP/Amadeus-style engine; availability is a JSON call
    # made after the search form posts.
    search_url_template = (
        "https://www.airindia.com/in/en/booking/flight-search-results.html?"
        "tripType=O&origin={origin}&destination={destination}&departureDate={date}"
        "&adult=1&child=0&infant=0&cabinClass=ECONOMY"
    )
    date_fmt = "%Y-%m-%d"
    xhr_hints = ("air/search", "availability", "offers", "fare", "flightoffers")
