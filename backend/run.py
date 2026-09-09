"""
Entry point — `python run.py`.

Starts uvicorn serving app.main:app. The browser console at http://HOST:PORT is
the operator shell; pywebview is an optional ~15-line wrapper for later (kept out
so a fresh machine needs nothing but pip + `playwright install chromium`).
"""

from __future__ import annotations

import uvicorn

from config import settings

if __name__ == "__main__":
    print(f"VAYU-SUCHAK 2.0  ·  http://{settings.host}:{settings.port}")
    print(f"  postgres      : {'on' if settings.postgres_enabled else 'off (SQLite fallback)'}")
    print(f"  travelpayouts : {'on' if settings.travelpayouts_enabled else 'off (cache tier only)'}")
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )
