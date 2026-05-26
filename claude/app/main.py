from __future__ import annotations

import asyncio
import datetime as dt
import io
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .database import get_db, init_db, upsert_item_price

STATIC_DIR = Path(__file__).parent.parent / "static"

app = FastAPI(title="Grocery Price Checker")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
log = logging.getLogger("grocerycheck")


async def _daily_scrape_loop() -> None:
    """Background task: scrape Whole Foods daily at 3 AM with no time limit."""
    while True:
        now = dt.datetime.now()
        target = now.replace(hour=3, minute=0, second=0, microsecond=0)
        if now >= target:
            target += dt.timedelta(days=1)
        wait_secs = (target - now).total_seconds()
        log.info("Daily WF scrape scheduled for %s (%.0f min from now)", target, wait_secs / 60)
        await asyncio.sleep(wait_secs)

        try:
            from .scrapers.playwright_stores import fetch_all_playwright

            db = get_db()
            try:
                items = [dict(r) for r in db.execute("SELECT * FROM grocery_list").fetchall()]
                if not items:
                    continue
                name_to_id = {i["item_name"]: i["id"] for i in items}
                item_names = [i["item_name"] for i in items]

                def on_progress(done, total, item):
                    _scrape_progress.update(active=True, done=done, total=total, item=item)

                _scrape_progress.update(active=True, done=0, total=len(item_names), item="")
                log.info("Daily WF scrape starting for %d items (no time limit)", len(item_names))
                store_results = await fetch_all_playwright(item_names, budget=None, on_progress=on_progress)

                total = 0
                for store_id, results in store_results.items():
                    for item_name, price_data in results.items():
                        if price_data and item_name in name_to_id:
                            upsert_item_price(
                                db, name_to_id[item_name], store_id,
                                price_data["price"],
                                product_name=price_data.get("product_name"),
                                unit=price_data.get("unit"),
                                size=price_data.get("size"),
                                source="playwright",
                            )
                            total += 1
                db.commit()
                _scrape_progress.update(active=False, done=0, total=0, item="")
                log.info("Daily WF scrape done: %d prices updated", total)
            finally:
                db.close()
        except Exception:
            log.exception("Daily WF scrape failed")


# ── scrape progress tracking ─────────────────────────────────────────────────

_scrape_progress: dict = {"active": False, "done": 0, "total": 0, "item": ""}


@app.on_event("startup")
def startup() -> None:
    init_db()
    asyncio.create_task(_daily_scrape_loop())


@app.get("/")
def root() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


# ── stores ────────────────────────────────────────────────────────────────────

@app.get("/api/stores")
def get_stores():
    db = get_db()
    rows = db.execute("SELECT * FROM stores ORDER BY id").fetchall()
    db.close()
    return [dict(r) for r in rows]


class StoreUpdate(BaseModel):
    pickup_url: Optional[str] = None
    name: Optional[str] = None
    address: Optional[str] = None


@app.put("/api/stores/{store_id}")
def update_store(store_id: int, payload: StoreUpdate):
    db = get_db()
    try:
        if payload.pickup_url is not None:
            db.execute("UPDATE stores SET pickup_url = ? WHERE id = ?", (payload.pickup_url, store_id))
        if payload.name is not None:
            db.execute("UPDATE stores SET name = ? WHERE id = ?", (payload.name, store_id))
        if payload.address is not None:
            db.execute("UPDATE stores SET address = ? WHERE id = ?", (payload.address, store_id))
        db.commit()
        row = db.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Store not found")
        return dict(row)
    finally:
        db.close()


# ── grocery list ──────────────────────────────────────────────────────────────

class GroceryItemIn(BaseModel):
    item_name: str
    quantity: float = 1.0
    unit: Optional[str] = None
    category: Optional[str] = None


@app.get("/api/grocery-list")
def list_grocery_items():
    db = get_db()
    rows = db.execute("SELECT * FROM grocery_list ORDER BY item_name").fetchall()
    db.close()
    return [dict(r) for r in rows]


@app.post("/api/grocery-list", status_code=201)
def add_grocery_item(item: GroceryItemIn):
    name = item.item_name.strip()
    if not name:
        raise HTTPException(400, "item_name is required")
    db = get_db()
    try:
        db.execute(
            "INSERT OR IGNORE INTO grocery_list (item_name, quantity, unit, category) VALUES (?, ?, ?, ?)",
            (name, item.quantity, item.unit, item.category),
        )
        db.commit()
        row = db.execute("SELECT * FROM grocery_list WHERE item_name = ?", (name,)).fetchone()
        return dict(row)
    finally:
        db.close()


@app.put("/api/grocery-list/{item_id}")
def update_grocery_item(item_id: int, item: GroceryItemIn):
    db = get_db()
    try:
        db.execute(
            "UPDATE grocery_list SET item_name = ?, quantity = ?, unit = ? WHERE id = ?",
            (item.item_name.strip(), item.quantity, item.unit, item_id),
        )
        db.commit()
        row = db.execute("SELECT * FROM grocery_list WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Item not found")
        return dict(row)
    finally:
        db.close()


@app.delete("/api/grocery-list/{item_id}")
def delete_grocery_item(item_id: int):
    db = get_db()
    try:
        db.execute("DELETE FROM grocery_list WHERE id = ?", (item_id,))
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@app.delete("/api/grocery-list")
def clear_grocery_list():
    db = get_db()
    try:
        db.execute("DELETE FROM grocery_list")
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/categories")
def get_categories():
    db = get_db()
    try:
        rows = db.execute(
            "SELECT category, COUNT(*) as cnt FROM grocery_list WHERE category IS NOT NULL AND category != '' GROUP BY category ORDER BY category"
        ).fetchall()
        return [{"name": r["category"], "count": r["cnt"]} for r in rows]
    finally:
        db.close()


@app.get("/api/grocery-list/search")
def search_grocery_items(q: str = ""):
    db = get_db()
    try:
        if not q.strip():
            rows = db.execute("SELECT * FROM grocery_list ORDER BY item_name").fetchall()
        else:
            pattern = f"%{q.strip()}%"
            rows = db.execute(
                "SELECT * FROM grocery_list WHERE item_name LIKE ? ORDER BY item_name",
                (pattern,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()


@app.post("/api/grocery-list/bulk", status_code=201)
def bulk_add_grocery_items(items: list[GroceryItemIn]):
    db = get_db()
    try:
        added = 0
        for item in items:
            name = item.item_name.strip()
            if not name:
                continue
            db.execute(
                "INSERT OR IGNORE INTO grocery_list (item_name, quantity, unit) VALUES (?, ?, ?)",
                (name, item.quantity, item.unit),
            )
            if db.execute("SELECT changes()").fetchone()[0]:
                added += 1
        db.commit()
        return {"added": added, "total": len(items)}
    finally:
        db.close()


def _parse_xlsx(data: bytes) -> list[tuple[str, str | None]]:
    """Extract (item_name, category) from an xlsx file."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        with z.open("xl/sharedStrings.xml") as f:
            ss = ET.parse(f)
        shared = [
            "".join(t.text or "" for t in si.iter(f"{ns}t"))
            for si in ss.iter(f"{ns}si")
        ]

        sheet_name = next(
            (n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
            None,
        )
        if not sheet_name:
            return []
        with z.open(sheet_name) as f:
            ws = ET.parse(f)

    rows = ws.findall(f".//{ns}row")
    if not rows:
        return []

    header_row = rows[0]
    name_col: str | None = None
    cat_col: str | None = None
    for cell in header_row.findall(f"{ns}c"):
        v = cell.find(f"{ns}v")
        if v is not None and cell.get("t") == "s":
            val = shared[int(v.text)].strip().lower()
            col_letter = re.match(r"([A-Z]+)", cell.get("r", "")).group(1)
            if val in ("item name", "item", "name", "product", "product name"):
                name_col = col_letter
            elif val in ("category", "cat", "type"):
                cat_col = col_letter

    if not name_col:
        return []

    items: list[tuple[str, str | None]] = []
    for row in rows[1:]:
        item_name: str | None = None
        category: str | None = None
        for cell in row.findall(f"{ns}c"):
            col_letter = re.match(r"([A-Z]+)", cell.get("r", "")).group(1)
            v = cell.find(f"{ns}v")
            if v is not None and cell.get("t") == "s":
                val = shared[int(v.text)].strip()
                if col_letter == name_col and val:
                    item_name = val
                elif col_letter == cat_col and val:
                    category = val
        if item_name:
            items.append((item_name, category))
    return items


@app.post("/api/grocery-list/upload-xlsx", status_code=201)
async def upload_grocery_xlsx(file: UploadFile):
    data = await file.read()
    try:
        names = _parse_xlsx(data)
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {e}")

    if not names:
        raise HTTPException(400, 'No "Item Name" column found in the first sheet')

    db = get_db()
    try:
        added = 0
        for name, category in names:
            db.execute(
                "INSERT OR IGNORE INTO grocery_list (item_name, quantity, unit, category) VALUES (?, ?, ?, ?)",
                (name, 1.0, None, category),
            )
            if db.execute("SELECT changes()").fetchone()[0]:
                added += 1
        db.commit()
        return {"added": added, "total": len(names)}
    finally:
        db.close()


# ── prices ────────────────────────────────────────────────────────────────────

class ManualPriceIn(BaseModel):
    grocery_item_id: int
    store_id: int
    price: float
    product_name: Optional[str] = None
    unit: Optional[str] = None
    size: Optional[str] = None


@app.post("/api/prices/manual")
def add_manual_price(entry: ManualPriceIn):
    if entry.price <= 0:
        raise HTTPException(400, "price must be > 0")
    db = get_db()
    try:
        if not db.execute("SELECT id FROM grocery_list WHERE id = ?", (entry.grocery_item_id,)).fetchone():
            raise HTTPException(404, "Grocery item not found")
        upsert_item_price(
            db, entry.grocery_item_id, entry.store_id, entry.price,
            product_name=entry.product_name,
            unit=entry.unit,
            size=entry.size,
            source="manual",
        )
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@app.post("/api/prices/refresh/kroger")
async def refresh_kroger_prices():
    from .scrapers.kroger import fetch_prices_for_list, get_kroger_client

    client = get_kroger_client()
    if not client:
        raise HTTPException(
            400,
            "Kroger API credentials not configured. "
            "Copy .env.example to .env and add KROGER_CLIENT_ID / KROGER_CLIENT_SECRET.",
        )

    db = get_db()
    try:
        items = [dict(r) for r in db.execute("SELECT * FROM grocery_list").fetchall()]
        if not items:
            return {"updated": 0, "message": "Grocery list is empty"}

        name_to_id = {i["item_name"]: i["id"] for i in items}
        results = await fetch_prices_for_list(client, [i["item_name"] for i in items])

        updated = 0
        for item_name, price_data in results.items():
            if price_data and item_name in name_to_id:
                upsert_item_price(
                    db,
                    name_to_id[item_name],
                    3,  # Ralph's store_id
                    price_data["price"],
                    product_name=price_data.get("product_name"),
                    unit=price_data.get("unit"),
                    size=price_data.get("size"),
                    source="kroger_api",
                )
                updated += 1

        db.commit()
        return {"updated": updated}
    finally:
        db.close()


@app.post("/api/prices/refresh/scrape")
async def refresh_scraped_prices():
    from .scrapers.playwright_stores import fetch_all_playwright

    db = get_db()
    try:
        items = [dict(r) for r in db.execute("SELECT * FROM grocery_list").fetchall()]
        if not items:
            return {"updated": 0, "stores": {}}

        name_to_id = {i["item_name"]: i["id"] for i in items}

        # Unpriced Whole Foods items go first so each 75s run covers new items
        wf_priced_ids = {
            r[0] for r in db.execute(
                "SELECT grocery_item_id FROM item_prices WHERE store_id = 1"
            ).fetchall()
        }
        unpriced = [i["item_name"] for i in items if i["id"] not in wf_priced_ids]
        priced   = [i["item_name"] for i in items if i["id"] in wf_priced_ids]
        item_names = unpriced + priced

        store_results = await fetch_all_playwright(item_names)

        store_map = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM stores").fetchall()}
        summary: dict[str, int] = {}

        for store_id, results in store_results.items():
            updated = 0
            for item_name, price_data in results.items():
                if price_data and item_name in name_to_id:
                    upsert_item_price(
                        db,
                        name_to_id[item_name],
                        store_id,
                        price_data["price"],
                        product_name=price_data.get("product_name"),
                        unit=price_data.get("unit"),
                        size=price_data.get("size"),
                        source="playwright",
                    )
                    updated += 1
            summary[store_map.get(store_id, str(store_id))] = updated

        db.commit()
        total = sum(summary.values())
        return {"updated": total, "stores": summary}
    finally:
        db.close()


@app.post("/api/prices/refresh/scrape-full")
async def refresh_scraped_prices_full():
    """Run full Whole Foods scrape with no time limit (like the 3 AM scheduler)."""
    from .scrapers.playwright_stores import fetch_all_playwright

    db = get_db()
    try:
        items = [dict(r) for r in db.execute("SELECT * FROM grocery_list").fetchall()]
        if not items:
            return {"updated": 0, "stores": {}}
        name_to_id = {i["item_name"]: i["id"] for i in items}
        item_names = [i["item_name"] for i in items]

        def on_progress(done, total, item):
            _scrape_progress.update(active=True, done=done, total=total, item=item)

        _scrape_progress.update(active=True, done=0, total=len(item_names), item="")
        log.info("Full WF scrape triggered manually for %d items", len(item_names))
        store_results = await fetch_all_playwright(item_names, budget=None, on_progress=on_progress)

        store_map = {r["id"]: r["name"] for r in db.execute("SELECT id, name FROM stores").fetchall()}
        summary: dict[str, int] = {}
        for store_id, results in store_results.items():
            updated = 0
            for item_name, price_data in results.items():
                if price_data and item_name in name_to_id:
                    upsert_item_price(
                        db, name_to_id[item_name], store_id,
                        price_data["price"],
                        product_name=price_data.get("product_name"),
                        unit=price_data.get("unit"),
                        size=price_data.get("size"),
                        source="playwright",
                    )
                    updated += 1
            summary[store_map.get(store_id, str(store_id))] = updated
        db.commit()
        _scrape_progress.update(active=False, done=0, total=0, item="")
        log.info("Full WF scrape done: %s", summary)
        total = sum(summary.values())
        return {"updated": total, "stores": summary}
    finally:
        db.close()


@app.get("/api/prices/refresh/status")
def refresh_status():
    now = dt.datetime.now()
    target = now.replace(hour=3, minute=0, second=0, microsecond=0)
    if now >= target:
        target += dt.timedelta(days=1)
    mins_until = int((target - now).total_seconds() / 60)
    return {
        "automated": [
            {"store_id": 1, "name": "Whole Foods",  "method": "playwright"},
            {"store_id": 3, "name": "Ralph's",       "method": "kroger_api"},
        ],
        "manual_only": [
            {"store_id": 2, "name": "Walmart",  "reason": "Bot detection (Akamai)"},
            {"store_id": 4, "name": "Sprouts",  "reason": "Instacart store-selector blocks headless browser"},
            {"store_id": 5, "name": "Vons",     "reason": "Requires Albertsons account login"},
        ],
        "scheduler": {
            "next_run": target.strftime("%Y-%m-%d %H:%M"),
            "minutes_until": mins_until,
        },
        "scrape": dict(_scrape_progress),
    }


@app.get("/api/prices/scrape-progress")
def scrape_progress():
    return dict(_scrape_progress)


# ── comparison ────────────────────────────────────────────────────────────────

@app.get("/api/comparison")
def get_comparison():
    db = get_db()
    try:
        stores = [dict(s) for s in db.execute("SELECT * FROM stores ORDER BY id").fetchall()]
        items  = [dict(i) for i in db.execute("SELECT * FROM grocery_list ORDER BY item_name").fetchall()]

        if not items:
            return {"stores": stores, "items": [], "store_totals": []}

        price_rows = db.execute("SELECT * FROM item_prices").fetchall()
        price_index: dict[tuple[int, int], dict] = {
            (r["grocery_item_id"], r["store_id"]): dict(r) for r in price_rows
        }

        store_totals:    dict[int, float] = {s["id"]: 0.0 for s in stores}
        missing_per_store: dict[int, int] = {s["id"]: 0   for s in stores}
        result_items = []

        for item in items:
            item_prices = []
            for store in stores:
                row = price_index.get((item["id"], store["id"]))
                if row:
                    store_totals[store["id"]] += row["price"] * item["quantity"]
                    item_prices.append({
                        "store_id":     store["id"],
                        "store_name":   store["name"],
                        "price":        row["price"],
                        "product_name": row["product_name"],
                        "unit":         row["unit"],
                        "size":         row["size"],
                        "fetched_at":   row["fetched_at"],
                        "unavailable":  False,
                    })
                else:
                    missing_per_store[store["id"]] += 1
                    item_prices.append({
                        "store_id":    store["id"],
                        "store_name":  store["name"],
                        "price":       None,
                        "unavailable": True,
                    })

            result_items.append({"grocery_item": item, "prices": item_prices})

        store_total_list = []
        for store in stores:
            sid = store["id"]
            total = round(store_totals[sid], 2)
            store_total_list.append({
                "store_id":      sid,
                "store_name":    store["name"],
                "total":         total,
                "missing_items": missing_per_store[sid],
            })

        return {"stores": stores, "items": result_items, "store_totals": store_total_list}
    finally:
        db.close()
