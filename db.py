"""SQLite storage. One row per ad, one price snapshot per ad per day, image URLs per ad."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "vehicles.db"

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
    last_seen    TEXT NOT NULL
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
CREATE INDEX IF NOT EXISTS ix_ads_cat ON ads(category);
CREATE INDEX IF NOT EXISTS ix_snap_date ON snapshots(scrape_date);
"""


def connect():
    DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con
