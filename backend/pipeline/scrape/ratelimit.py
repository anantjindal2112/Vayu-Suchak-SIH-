"""
Per-domain politeness — token-bucket rate limiter + robots.txt honouring.

Shared across all adapters so concurrent scrapes of the same domain still
respect one request every `rate_limit_per_domain_sec`.
"""

from __future__ import annotations

import asyncio
import time
import urllib.robotparser
from urllib.parse import urlparse

import httpx

from config import settings

_locks: dict[str, asyncio.Lock] = {}
_last_hit: dict[str, float] = {}
_robots_cache: dict[str, urllib.robotparser.RobotFileParser] = {}

# a small pool of realistic desktop UAs, rotated per session
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]


def _domain(url: str) -> str:
    return urlparse(url).netloc.lower()


async def acquire(url: str) -> None:
    """Block until it is polite to hit `url`'s domain again."""
    d = _domain(url)
    lock = _locks.setdefault(d, asyncio.Lock())
    min_gap = settings.rate_limit_per_domain_sec
    async with lock:
        wait = min_gap - (time.monotonic() - _last_hit.get(d, 0.0))
        if wait > 0:
            await asyncio.sleep(wait)
        _last_hit[d] = time.monotonic()


async def allowed_by_robots(url: str, user_agent: str = "*") -> bool:
    """Fetch + cache robots.txt for the domain, return whether `url` is allowed."""
    if not settings.respect_robots_txt:
        return True
    d = _domain(url)
    rp = _robots_cache.get(d)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        robots_url = f"{urlparse(url).scheme}://{d}/robots.txt"
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(robots_url)
            rp.parse(resp.text.splitlines() if resp.status_code == 200 else [])
        except (httpx.HTTPError, OSError):
            rp.parse([])  # unreachable robots.txt -> do not block
        _robots_cache[d] = rp
    return rp.can_fetch(user_agent, url)


def pick_user_agent(seed: int = 0) -> str:
    return USER_AGENTS[seed % len(USER_AGENTS)]
