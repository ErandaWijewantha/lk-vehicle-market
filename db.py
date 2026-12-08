"""SQLite storage.

ads            one row per ad (detail_status: pending -> done, or gone if the ad was removed)
snapshots      price per ad per scrape day
images         image URLs per ad
backfill_state per category: where the rolling sweep of all listing pages continues next time
site_totals    the site's own "Over N ads" count per category per day, for coverage checks
runs           one row per scraper run: times, result, what it added, and its log
"""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "vehicles.db"

# Categories that are scraped and shown in the UI.
CATEGORIES = ["cars", "suvs", "vans", "motorcycles", "pickups"]
# Not scraped or shown for now. Their ads already collected stay in the database:
# move a category back to CATEGORIES to resume it from where it stopped.
PAUSED = ["three-wheels", "lorries", "heavy-duties"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS ads (
    ad_id        TEXT PRIMARY KEY,
    source       TEXT NOT NULL,
    category     TEXT NOT NULL,
    url          TEXT NOT NULL,
    title        TEXT,
    make         TEXT,
    model        TEXT,
    manufacture_year INTEGER,
    register_year    INTEGER,
    mileage_km   INTEGER,
    gear         TEXT,
    fuel         TEXT,
    engine_cc    INTEGER,
    condition    TEXT,
    location     TEXT,
    options      TEXT,
    description  TEXT,
    ad_date      TEXT,
    thumbnail    TEXT,
    price        INTEGER,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    detail_status TEXT NOT NULL DEFAULT 'pending',
    delisted     TEXT,             -- date we found it no longer listed (NULL = still listed)
    -- seller claims from the ad text (claims.py); NULL = not mentioned
    owners INTEGER, accident_free INTEGER, original_paint INTEGER, service_records INTEGER,
    on_finance INTEGER, leasing_offered INTEGER, documents_clear INTEGER, urgent INTEGER,
    negotiable INTEGER, seller_type TEXT, colour TEXT, variant TEXT, modifications TEXT, sell_reason TEXT
);
CREATE TABLE IF NOT EXISTS snapshots (
    ad_id       TEXT NOT NULL,
    scrape_date TEXT NOT NULL,
    price       INTEGER,
    PRIMARY KEY (ad_id, scrape_date)
);
CREATE TABLE IF NOT EXISTS images (
    ad_id TEXT NOT NULL,
    url   TEXT NOT NULL,
    PRIMARY KEY (ad_id, url)
);
CREATE TABLE IF NOT EXISTS backfill_state (
    category  TEXT PRIMARY KEY,
    next_page INTEGER NOT NULL DEFAULT 1,
    shift_ads INTEGER NOT NULL DEFAULT 0,  -- new ads added on top since last backfill
    done      INTEGER NOT NULL DEFAULT 0,  -- 1 once the first full pass (the backfill) has finished
    cycle     INTEGER NOT NULL DEFAULT 0,  -- full passes finished
    cycle_started TEXT,                    -- date the current pass started at page 1
    updated   TEXT
);
CREATE TABLE IF NOT EXISTS site_totals (
    scrape_date TEXT NOT NULL,
    category    TEXT NOT NULL,
    total       INTEGER,
    PRIMARY KEY (scrape_date, category)
);
CREATE TABLE IF NOT EXISTS runs (
    run_id       INTEGER PRIMARY KEY,
    started      TEXT NOT NULL,   -- Sri Lanka time
    finished     TEXT,
    status       TEXT NOT NULL,   -- running, finished, blocked, stopped, failed
    args         TEXT,
    ads_added    INTEGER,
    details_done INTEGER,
    ads_gone     INTEGER,
    requests     INTEGER,
    log          TEXT NOT NULL DEFAULT '',
    pid          INTEGER          -- scraper process id, to tell a live run from one that was killed
);
CREATE INDEX IF NOT EXISTS ix_ads_cat ON ads(category);
CREATE INDEX IF NOT EXISTS ix_snap_date ON snapshots(scrape_date);
"""


CLAIM_COLUMNS = {c: "INTEGER" for c in ("owners", "accident_free", "original_paint", "service_records", "on_finance",
                                         "leasing_offered", "documents_clear", "urgent", "negotiable")}
CLAIM_COLUMNS.update({c: "TEXT" for c in ("seller_type", "colour", "variant", "modifications", "sell_reason")})


def connect():
    DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)  # wait for the scraper's writes instead of failing
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(ads)")}
    if "detail_status" not in cols:  # upgrade databases created by the first version
        con.execute("ALTER TABLE ads ADD COLUMN detail_status TEXT NOT NULL DEFAULT 'pending'")
        con.execute("UPDATE ads SET detail_status='done' WHERE make IS NOT NULL")
        con.commit()
    if "delisted" not in cols:
        con.execute("ALTER TABLE ads ADD COLUMN delisted TEXT")
        con.execute("UPDATE ads SET delisted=last_seen WHERE detail_status='gone'")
        con.commit()
    for col, kind in CLAIM_COLUMNS.items():
        if col not in cols:
            con.execute(f"ALTER TABLE ads ADD COLUMN {col} {kind}")
    con.commit()
    if "pid" not in {r["name"] for r in con.execute("PRAGMA table_info(runs)")}:
        con.execute("ALTER TABLE runs ADD COLUMN pid INTEGER")
        con.commit()
    bcols = {r["name"] for r in con.execute("PRAGMA table_info(backfill_state)")}
    if "cycle" not in bcols:
        con.execute("ALTER TABLE backfill_state ADD COLUMN cycle INTEGER NOT NULL DEFAULT 0")
        con.execute("ALTER TABLE backfill_state ADD COLUMN cycle_started TEXT")
        con.commit()
    con.execute("CREATE INDEX IF NOT EXISTS ix_ads_status ON ads(detail_status)")
    return con
