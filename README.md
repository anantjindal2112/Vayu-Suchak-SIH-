# VAYU-SUCHAK 2.0

Real-time airfare price index for India, built by **automated web scraping of
airline & OTA portals** (SIH26056 · Team Chakravyuh).

Live-first: real headless-browser scraping is the primary acquisition path.
Travelpayouts (Aviasales) data API is a formal tier-1 fallback; an on-disk cache
snapshot is tier 2. No external AI APIs — the two ML models are trained in-house.

```
Vayu-Suchak/
├── backend/        FastAPI + pipeline + scrapers + AI models + tests   (this is the app)
├── frontend/       the operator dashboard (single-page, no build step)
├── docs/           spec + interview material
│   ├── backend-feature-list.html   ← authoritative backend spec
│   └── reference/vayu-suchak-engineering-deepdive.html   ← the "why" behind each module
└── README.md
```

## Quick start

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium            # only needed for live scraping
cp .env.example .env                   # fill in optional tokens / DSN
python -m scripts.seed_cache           # seed data/cache/ so the pipeline runs day one
python run.py                          # http://127.0.0.1:8000
```

Run the golden-number test suite:

```bash
cd backend && pytest -q
```

## What's wired vs what needs input

| Working now (no accounts) | Needs you to add something |
|---|---|
| Full pipeline end-to-end on seeded cache | Kaggle "Flight Price Prediction (India)" CSV in `backend/data/kaggle/` → real `P0` + ML training |
| Festival / IQR / Laspeyres + golden tests | DGCA airport-pair passenger CSV → real `Q0` |
| SSE streaming console, `/api/*` contract | `TRAVELPAYOUTS_TOKEN` in `.env` → tier-1 fallback |
| SQLite WAL persistence + failover | `PG_DSN` (Docker `postgres:16` or Neon) → primary DB |
| Ixigo scraper (async adapter) | DevTools XHR recon for MakeMyTrip / Cleartrip / IndiGo / Air India / Google Flights |

See `backend/README.md` for module-by-module status and `docs/` for the spec.

## Structure note

`docs/reference/…deepdive.html` §06 sketches a single flat repo with a `static/`
folder. We instead split **`backend/`** and **`frontend/`** as separate top-level
folders (frontend = the deep-dive's `static/`). Every module name, signature and
build-order item from `docs/backend-feature-list.html` is preserved.
