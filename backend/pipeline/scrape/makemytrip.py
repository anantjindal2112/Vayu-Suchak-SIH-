"""MakeMyTrip adapter — RECON PENDING (see pipeline/scrape/_stub.py checklist)."""

from __future__ import annotations

from pipeline.scrape._stub import StubAdapter


class MakeMyTripAdapter(StubAdapter):
    name = "makemytrip"
    base_domain = "www.makemytrip.com"
    results_ready_selector = "[data-cy='listingCard'], .listingCard"
    # e.g. https://www.makemytrip.com/flight/search?itinerary=DEL-BOM-08/11/2026&tripType=O&paxType=A-1_C-0_I-0&cabinClass=E
    search_url_template = (
        "https://www.makemytrip.com/flight/search?"
        "itinerary={origin}-{destination}-{date}&tripType=O&paxType=A-1_C-0_I-0&cabinClass=E"
    )
    date_fmt = "%d/%m/%Y"
    xhr_hints = ("clientbackend/flight/v", "listing", "search", "fare")
