from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "grocery.db"

STORES = [
    (1, "Whole Foods", "19340 Rinaldi St", "https://www.wholefoodsmarket.com/stores/porterranch"),
    (2, "Walmart",     "20401 Rinaldi St",  "https://www.walmart.com/grocery"),
    (3, "Ralph's",     "19320 Rinaldi St",  "https://www.ralphs.com/stores/grocery/ca/porter-ranch/"),
    (4, "Sprouts",     "19563 Rinaldi St",  "https://shop.sprouts.com/shop"),
    (5, "Vons",        "19725 Rinaldi St",  "https://www.vons.com/stores/grocery/ca/porter-ranch/"),
]


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS stores (
            id         INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            address    TEXT,
            pickup_url TEXT
        );

        CREATE TABLE IF NOT EXISTS grocery_list (
            id        INTEGER PRIMARY KEY,
            item_name TEXT NOT NULL UNIQUE,
            quantity  REAL NOT NULL DEFAULT 1,
            unit      TEXT,
            category  TEXT
        );

        -- Price is stored per (grocery item, store) — no fuzzy matching needed.
        -- product_name is what the store actually calls it (for display/hover).
        CREATE TABLE IF NOT EXISTS item_prices (
            id              INTEGER PRIMARY KEY,
            grocery_item_id INTEGER NOT NULL REFERENCES grocery_list(id) ON DELETE CASCADE,
            store_id        INTEGER NOT NULL REFERENCES stores(id),
            product_name    TEXT,
            price           REAL NOT NULL,
            unit            TEXT,
            size            TEXT,
            source          TEXT DEFAULT 'manual',
            fetched_at      TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(grocery_item_id, store_id)
        );
    """)

    # Migration: add category column if missing
    try:
        conn.execute("SELECT category FROM grocery_list LIMIT 1")
    except sqlite3.OperationalError:
        conn.execute("ALTER TABLE grocery_list ADD COLUMN category TEXT")
        conn.commit()

    for store_id, name, address, pickup_url in STORES:
        conn.execute(
            "INSERT OR IGNORE INTO stores (id, name, address, pickup_url) VALUES (?, ?, ?, ?)",
            (store_id, name, address, pickup_url),
        )

    conn.commit()
    conn.close()


def upsert_item_price(
    conn: sqlite3.Connection,
    grocery_item_id: int,
    store_id: int,
    price: float,
    product_name: str | None = None,
    unit: str | None = None,
    size: str | None = None,
    source: str = "manual",
) -> None:
    conn.execute(
        """
        INSERT INTO item_prices
            (grocery_item_id, store_id, product_name, price, unit, size, source, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(grocery_item_id, store_id) DO UPDATE SET
            product_name = excluded.product_name,
            price        = excluded.price,
            unit         = excluded.unit,
            size         = excluded.size,
            source       = excluded.source,
            fetched_at   = excluded.fetched_at
        """,
        (grocery_item_id, store_id, product_name, price, unit, size, source),
    )
