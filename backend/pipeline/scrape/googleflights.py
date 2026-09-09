"""
Google Flights adapter — RECON PENDING (see _stub.py checklist).

Google Flights has no clean public fare JSON — the results come back as an
obfuscated batchexecute RPC. Realistically this adapter will need `parse_dom`
with CSS selectors on the rendered result list rather than `parse_xhr`.
Matches the `gflights` source already present in data/samples/.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pipeline.scrape._stub import StubAdapter


class GoogleFlightsAdapter(StubAdapter):
    name = "googleflights"
    base_domain = "www.google.com"
    results_ready_selector = "[role='main'] li, .pIav2d"
    # Google Flights encodes the query in the path; the simplest stable form:
    search_url_template = (
        "https://www.google.com/travel/flights?q=Flights%20from%20{origin}%20to%20"
        "{destination}%20on%20{date}%20oneway"
    )
    date_fmt = "%Y-%m-%d"
    xhr_hints = ("batchexecute", "GetShoppingResults")

    async def parse_dom(self, page: Any, corridor: str, day: date) -> list[dict]:  # noqa: ARG002
        # RECON PENDING — Google Flights needs DOM extraction; wire selectors here.
        return []
