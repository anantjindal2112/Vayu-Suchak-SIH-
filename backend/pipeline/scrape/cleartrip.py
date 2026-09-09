"""Cleartrip adapter — RECON PENDING (see pipeline/scrape/_stub.py checklist)."""

from __future__ import annotations

from pipeline.scrape._stub import StubAdapter


class CleartripAdapter(StubAdapter):
    name = "cleartrip"
    base_domain = "www.cleartrip.com"
    results_ready_selector = "[data-testid='flight-card'], .SearchResult"
    # e.g. https://www.cleartrip.com/flights/results?adults=1&childs=0&infants=0&class=Economy
    #        &depart_date=08/11/2026&from=DEL&to=BOM&intl=n
    search_url_template = (
        "https://www.cleartrip.com/flights/results?"
        "adults=1&childs=0&infants=0&class=Economy"
        "&depart_date={date}&from={origin}&to={destination}&intl=n"
    )
    date_fmt = "%d/%m/%Y"
    xhr_hints = ("air-search", "flight/search", "results", "fare", "itin")
