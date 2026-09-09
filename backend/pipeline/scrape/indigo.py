"""
IndiGo (goindigo.in) adapter — RECON PARTIAL.

Recon (2026-09): the homepage loads fine headless (no bot wall), but IndiGo runs
a Navitaire/NSK booking engine with a multi-step SPA — there is no working
deep-link to a results page. You must drive the form: set origin/destination on
the homepage widget, submit, land on `/booking/flight-select`, then the fare
availability arrives as a JSON POST (look for `Availability/Search` or
`trip/search` in the trace).

Next step: implement `parse_dom` to fill and submit the homepage form
(Playwright `fill` / `click`), wait for the availability page, and either
intercept that POST (wire `xhr_hints` + `parse_xhr`) or read the rendered
`.fare-card` list.

Until then the pool serves IndiGo from cache. IndiGo fares also show up via the
Cleartrip and Google Flights adapters, so IndiGo carrier prices are still in the
index.
"""

from __future__ import annotations

from pipeline.scrape._stub import StubAdapter


class IndiGoAdapter(StubAdapter):
    name = "indigo"
    base_domain = "www.goindigo.in"
    results_ready_selector = ".fare-card, [class*='availability'], [class*='flight-select']"
    search_url_template = "https://www.goindigo.in/"  # form-driven; no deep link
    date_fmt = "%Y-%m-%d"
    xhr_hints = ("availability/search", "trip/search", "getavailability", "nsk/v")
    RECON_PENDING = True
