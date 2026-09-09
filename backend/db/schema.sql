-- VAYU-SUCHAK 2.0 — audit_runs
-- One DDL file, applied verbatim to both Postgres and the SQLite fallback.
-- (SQLite ignores the type widths; Postgres honours them. TEXT timestamps keep
--  the two stores byte-identical so rows can be reconciled later.)

CREATE TABLE IF NOT EXISTS audit_runs (
    run_id                      TEXT PRIMARY KEY,
    corridor                    TEXT NOT NULL,
    date_range_start            TEXT,
    date_range_end              TEXT,
    index_value                 REAL,
    index_ex_festival           REAL,
    festival_component          REAL,
    k_factor_used               REAL,
    base_period                 TEXT,
    records_ingested            INTEGER,
    festival_flagged_count      INTEGER,
    festival_breakdown          TEXT,      -- json: {"Diwali": 31, ...}
    anomalies_excluded_count    INTEGER,
    ml_flagged_count            INTEGER,
    imputed_route_days          INTEGER,
    routes_matched              INTEGER,
    scrape_sources              TEXT,      -- json: {"ixigo": {...}, ...}
    ingestion_source            TEXT,      -- live_scrape | travelpayouts | cache | imported_csv
    tiers_used                  TEXT,      -- json: ["live_scrape", "cache"]
    sources_degraded            INTEGER,
    annotation                  TEXT,      -- explainability one-liner
    db_target                   TEXT,      -- postgres | sqlite_fallback
    created_at                  TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_audit_runs_corridor_created
    ON audit_runs (corridor, created_at DESC);
