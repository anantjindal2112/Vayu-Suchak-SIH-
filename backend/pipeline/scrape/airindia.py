"""
Air India (airindia.com) adapter — RECON PARTIAL.

Recon (2026-09): the homepage loads fine headless (no bot wall) and has a
FROM/TO/One-Way search form, but there is no working results deep-link
(`/in/en/book/flight-search.html?...` 404s). Air India runs a custom booking
engine; the availability call fires as JSON after the form submits.

Next step: implement `parse_dom` to fill + submit the homepage form, wait for
the results view, and intercept the availability JSON (watch for `air/search`,
`availability`, `flightoffers` in the trace) or read the rendered fare cards.

Until then the pool serves Air India from cache; AI carrier fares are also
picked up by the Cleartrip and Google Flights adapters.
"""

from __future__ import annotations

from pipeline.scrape._stub import StubAdapter


class AirIndiaAdapter(StubAdapter):
    name = "airindia"
    base_domain = "www.airindia.com"
    results_ready_selector = "[class*='fare'], [class*='flight-result'], [class*='fltCard']"
    search_url_template = "https://www.airindia.com/"  # form-driven; no deep link
    date_fmt = "%Y-%m-%d"
    xhr_hints = ("air/search", "availability", "flightoffers", "offers")
    RECON_PENDING = True
