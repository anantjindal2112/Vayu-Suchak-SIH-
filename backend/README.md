# backend/ — VAYU-SUCHAK 2.0

FastAPI, one process, port 8000. Serves the frontend (`../frontend/index.html`)
and the API. `pipeline/` is pure functions; `app/` is the only layer that knows
about HTTP / streaming / DB / logging.

## Layout ↔ spec (docs/backend-feature-list.html)

| Path | Feature-list § | Status |
|---|---|---|
| `config.py` | 0.3 config layer (`pydantic-settings`) | done |
| `app/models.py` → `AuditParams` | 0.4 boundary validation (422) | done |
| `app/orchestrator.py` → `run_audit` | 0.5 async SSE orchestrator | done |
| `app/main.py` | 09 API contract (`/`, `/api/corridors`, `/api/execute-audit`, `/api/runs`, `/api/import-csv`, `/api/report/{id}`) | done |
| `pipeline/contract.py` | 1.6 normalise contract, 1.7 merge+dedupe | done |
| `pipeline/scrape/base.py` | 1.1–1.14 adapter ABC, browser pool, XHR intercept, CSS fallback, retry/backoff, block detection | done |
| `pipeline/scrape/ixigo.py` | per-source adapter | **done (only complete source)** |
| `pipeline/scrape/{makemytrip,cleartrip,indigo,airindia,googleflights}.py` | per-source adapters | **stub — needs DevTools XHR recon (see `_stub.py`)** |
| `pipeline/scrape/ratelimit.py` | 1.8 rate limiter, 1.9 robots.txt, 1.10 rotating UA | done |
| `pipeline/scrape/travelpayouts.py` | 1.15–1.16 tier-1 fallback | done (needs token to fire) |
| `pipeline/scrape/cache.py` | 1.17–1.18 tier-2 cache | done |
| `pipeline/ingest.py` | 1.20–1.21 fallback tagging + graceful degradation | done |
| `pipeline/festival.py` | 02 festival flag engine | done |
| `pipeline/iqr.py` | 03 two-tailed IQR purifier | done |
| `pipeline/ml/integrity.py` | 04 IsolationForest integrity model | code done · artifact needs Kaggle |
| `pipeline/ml/nowcast.py` | 05 gradient-boost nowcast/imputation | code done · artifact needs Kaggle |
| `pipeline/laspeyres.py` | 06 weighted Laspeyres + festival decomposition | done |
| `pipeline/explain.py` | 07 rule-based explainability annotator | done |
| `pipeline/persistence.py` + `db/schema.sql` | 08 Postgres→SQLite WAL failover | done (Postgres path needs `PG_DSN`) |
| `scripts/seed_cache.py` | 1.19 cache seed | done |
| `scripts/build_base_reference.py` | 10.1–10.3 P0/Q0 build | done (needs source CSVs) |
| `scripts/train_{integrity,nowcast}.py` | 4.3 / 5.5 self-training | done (needs Kaggle corpus) |
| `tests/` | 11 golden-number + e2e + fallback tests | 23 passing |

## Build-order position (feature-list "Build order")

Stages **1–6, 8, 10** are implemented. Stage **7** (live scraper pool) is
implemented for Ixigo + the full framework; the other five adapters are recon
stubs. Stage **9** (AI models) has the training + inference code; the `.joblib`
artifacts are intentionally absent until a real corpus exists — inference runs
in transparent pass-through until then, so the index is still valid.

## Turning a stub adapter into a real one

1. Search a route on the site with DevTools → Network → XHR.
2. Find the JSON response with the fare list → put its URL fragment in
   `xhr_hints`, map its fields in `parse_xhr`.
3. Put the address-bar URL in `search_url_template`.
4. Delete `RECON_PENDING = True`.
5. If the site has no clean fare JSON, implement `parse_dom` instead (see
   `ixigo.py`).
