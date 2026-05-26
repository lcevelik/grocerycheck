#!/usr/bin/env python3
"""Seed the database with sample grocery list and test prices.

Run once to verify the app works before adding real prices:
    python seed.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from app.database import get_db, init_db, upsert_price

# store_id, product_name, price, unit, size
SAMPLE_PRICES = [
    (1, "365 Organic Whole Milk",              7.49, "each", "1 gal"),
    (2, "Great Value Organic Whole Milk",       5.98, "each", "1 gal"),
    (3, "Simple Truth Organic Whole Milk",      6.49, "each", "1 gal"),
    (4, "Organic Valley Whole Milk",            7.29, "each", "1 gal"),
    (5, "Lucerne Organic Whole Milk",           6.79, "each", "1 gal"),

    (1, "365 Organic Large Brown Eggs",         5.99, "each", "12 ct"),
    (2, "Great Value Large White Eggs",         3.78, "each", "12 ct"),
    (3, "Simple Truth Organic Free Range Eggs", 5.49, "each", "12 ct"),
    (4, "Vital Farms Pasture Raised Eggs",      8.49, "each", "12 ct"),
    (5, "Lucerne Grade A Large Eggs",           4.29, "each", "12 ct"),

    (1, "365 Organic Baby Spinach",             4.99, "each", "5 oz"),
    (2, "Marketside Organic Baby Spinach",      3.98, "each", "5 oz"),
    (3, "Earthbound Farm Baby Spinach",         4.49, "each", "5 oz"),
    (4, "Organic Girl Super Greens",            4.79, "each", "5 oz"),
    (5, "Open Nature Organic Baby Spinach",     4.19, "each", "5 oz"),

    (1, "365 Organic Whole Wheat Bread",        3.99, "each", "20 oz"),
    (2, "Nature's Own Whole Wheat Bread",       2.98, "each", "20 oz"),
    (3, "Dave's Killer Bread 21 Whole Grains",  5.29, "each", "27 oz"),
    (4, "Dave's Killer Bread Whole Wheat",      5.49, "each", "27 oz"),
    (5, "Oroweat Whole Wheat Bread",            4.49, "each", "24 oz"),

    (1, "365 Organic Boneless Chicken Breast",  9.99, "lb",   "per lb"),
    (2, "Great Value Boneless Chicken Breast",  2.98, "lb",   "per lb"),
    (3, "Simple Truth Organic Chicken Breast",  8.99, "lb",   "per lb"),
    (4, "Nature's Rancher Organic Chicken",     9.49, "lb",   "per lb"),
    (5, "Signature Farms Chicken Breast",       4.99, "lb",   "per lb"),

    (1, "365 Organic Bananas",                  0.79, "lb",   "per lb"),
    (2, "Organic Bananas",                      0.57, "lb",   "per lb"),
    (3, "Organic Bananas",                      0.69, "lb",   "per lb"),
    (4, "Organic Bananas",                      0.79, "lb",   "per lb"),
    (5, "Organic Bananas",                      0.69, "lb",   "per lb"),

    (1, "365 Unsalted Butter",                  6.49, "each", "1 lb"),
    (2, "Great Value Unsalted Butter",          4.98, "each", "1 lb"),
    (3, "Kroger Unsalted Butter",               5.29, "each", "1 lb"),
    (4, "Organic Valley Unsalted Butter",       7.99, "each", "1 lb"),
    (5, "Lucerne Unsalted Butter",              5.49, "each", "1 lb"),
]

SAMPLE_LIST = [
    ("Organic Whole Milk",   1,   "gal"),
    ("Eggs",                 2,   "dozen"),
    ("Baby Spinach",         1,   None),
    ("Whole Wheat Bread",    1,   None),
    ("Chicken Breast",       2,   "lb"),
    ("Bananas",              3,   "lb"),
    ("Unsalted Butter",      1,   "lb"),
]


def normalize(name: str) -> str:
    return re.sub(r"\s+", " ", name.lower().strip())


def main() -> None:
    init_db()
    db = get_db()

    for item_name, qty, unit in SAMPLE_LIST:
        db.execute(
            "INSERT OR IGNORE INTO grocery_list (item_name, quantity, unit) VALUES (?, ?, ?)",
            (item_name, qty, unit),
        )

    for store_id, product_name, price, unit, size in SAMPLE_PRICES:
        norm = normalize(product_name)
        db.execute(
            "INSERT OR IGNORE INTO products (name, normalized_name) VALUES (?, ?)",
            (product_name, norm),
        )
        product = db.execute(
            "SELECT id FROM products WHERE normalized_name = ?", (norm,)
        ).fetchone()
        upsert_price(db, store_id, product["id"], price, unit, size)

    db.commit()
    db.close()
    print(f"Seeded {len(SAMPLE_LIST)} grocery list items and {len(SAMPLE_PRICES)} price entries.")
    print("Open http://localhost:8000 after starting the server.")


if __name__ == "__main__":
    main()
