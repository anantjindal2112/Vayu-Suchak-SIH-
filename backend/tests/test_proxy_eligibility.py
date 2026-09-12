"""
Proxy-pool eligibility — pipeline/scrape/apibase.py

PROXY_ELIGIBLE is opt-in, per-adapter, and off by default. It exists so a
source robots.txt already permits (Air India, Akasa) can get egress-IP
diversity as a resilience measure against their own bot-management
over-flagging legitimate traffic — never as a way to keep hitting a source
robots.txt disallows. See config.py's `proxy_pool` docstring.
"""

from __future__ import annotations

from pipeline.scrape.airindia import AirIndiaAdapter
from pipeline.scrape.akasa import AkasaAdapter
from pipeline.scrape.apibase import ApiSourceAdapter
from pipeline.scrape.indigo import IndiGoAdapter
from pipeline.scrape.makemytrip import MakeMyTripAdapter
from pipeline.scrape.yatra import YatraAdapter

# IndiGo/MakeMyTrip are Playwright StubAdapters (robots-disallowed), a
# completely different class hierarchy from ApiSourceAdapter — they don't
# even have a PROXY_ELIGIBLE attribute to set, structurally can't reach
# _pick_proxy() at all. That's the real guarantee; assert it explicitly.


class _NotEligible(ApiSourceAdapter):
    name = "testsrc"
    base_domain = "example.test"

    async def fetch_raw(self, client, corridor, day):  # noqa: ARG002
        return []


class _Eligible(_NotEligible):
    PROXY_ELIGIBLE = True


def test_ineligible_adapter_never_picks_a_proxy(monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "proxy_pool", "http://p1:8080,http://p2:8080")
    assert _NotEligible()._pick_proxy() is None


def test_eligible_adapter_picks_nothing_when_pool_empty(monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "proxy_pool", "")
    assert _Eligible()._pick_proxy() is None


def test_eligible_adapter_picks_from_the_configured_pool(monkeypatch):
    from config import settings
    pool = ["http://p1:8080", "http://p2:8080"]
    monkeypatch.setattr(settings, "proxy_pool", ",".join(pool))
    for _ in range(10):
        assert _Eligible()._pick_proxy() in pool


def test_default_is_off_for_every_adapter_unless_explicitly_opted_in():
    assert ApiSourceAdapter.PROXY_ELIGIBLE is False


def test_only_air_india_and_akasa_are_opted_in():
    assert AirIndiaAdapter.PROXY_ELIGIBLE is True
    assert AkasaAdapter.PROXY_ELIGIBLE is True
    # Yatra is an ApiSourceAdapter too (robots-permitted) but simply doesn't
    # need this — it isn't degrading, so it stays at the default (off)
    assert YatraAdapter.PROXY_ELIGIBLE is False


def test_robots_disallowed_sources_cannot_reach_a_proxy_at_all():
    # a robots-disallowed source must never be eligible — a proxy there would
    # mean defeating an explicit "no", not adding resilience to a "yes". They
    # aren't even ApiSourceAdapter subclasses, so there's no PROXY_ELIGIBLE
    # attribute (and no _pick_proxy method) to accidentally flip on.
    assert not isinstance(IndiGoAdapter(), ApiSourceAdapter)
    assert not isinstance(MakeMyTripAdapter(), ApiSourceAdapter)
    assert not hasattr(IndiGoAdapter, "PROXY_ELIGIBLE")
    assert not hasattr(MakeMyTripAdapter, "PROXY_ELIGIBLE")
