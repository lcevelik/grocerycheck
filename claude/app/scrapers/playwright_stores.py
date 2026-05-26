"""
Playwright-based price scrapers.

Status per store:
  Whole Foods  — fully automated (product links contain name + price)
  Sprouts      — blocked: Instacart store-selector dialog intercepts headless clicks
  Vons         — blocked: requires Albertsons CIAM authentication
  Walmart      — blocked: Akamai bot detection

Run scrapers with fetch_all_playwright([item_names]) to get prices for all
available stores.  Unavailable stores are silently skipped (manual entry
remains the fallback).
"""
from __future__ import annotations

import asyncio
import re
import time
import urllib.parse

PAGE_TIMEOUT = 20_000   # ms per page load
NETWORK_WAIT = 5_000    # ms to let JS render after domcontentloaded
INTER_ITEM   = 1.0      # seconds between item searches (rate limiting)
SCRAPE_BUDGET = 75      # total seconds before stopping early

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# store_id in our DB → scraper function name
SCRAPERS: dict[int, str] = {
    1: "whole_foods",   # Whole Foods
    # 4: "sprouts",     # disabled — store selector dialog blocks headless
    # 5: "vons",        # disabled — requires CIAM auth
    # 2: "walmart",     # disabled — Akamai bot detection
}


# ── shared browser factory ─────────────────────────────────────────────────────

async def _make_context(playwright):
    browser = await playwright.chromium.launch(
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    ctx = await browser.new_context(
        user_agent=UA,
        viewport={"width": 1280, "height": 900},
        locale="en-US",
    )
    return browser, ctx


# ── shared helpers ─────────────────────────────────────────────────────────────

def _normalize(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", s.lower())


_FILLER = re.compile(
    r"\b(various|all|sizes?|types?|variants?|assorted|organic|natural|fresh|tray)\b", re.I
)
_QTY_UNIT = re.compile(
    r"\b\d+\.?\d*[-\s]*(?:fl\.?\s*oz|oz|lbs?|lb|gal(?:lon)?|each|bunch|count|ct|pk|pack)\b", re.I
)


def _clean_query(name: str) -> str:
    name = re.sub(r"\([^)]*\)", "", name)
    name = _QTY_UNIT.sub("", name)
    name = _FILLER.sub("", name)
    return re.sub(r"\s+", " ", name).strip()


def _relevance(query: str, product: str) -> int:
    """Count query words found in product name."""
    q_words = set(_normalize(query).split())
    p_words = set(_normalize(product).split())
    return len(q_words & p_words)


def _parse_price(text: str) -> float | None:
    m = re.search(r"\$(\d+\.\d{2})", text)
    return float(m.group(1)) if m else None


def _parse_size(text: str) -> str | None:
    m = re.search(
        r"(\d+\.?\d*\s*(?:fl\.?\s*oz|oz|lb|lbs|gal|ct|count|liter|ml|kg|g)\.?\b)",
        text, re.I,
    )
    return m.group(1).strip() if m else None


# ── Whole Foods scraper ────────────────────────────────────────────────────────
# Product links at wholefoodsmarket.com contain brand, name+size, and price
# as three newline-separated text nodes.  We pick the best-matching result.

async def _wf_search_one(page, item_name: str) -> dict | None:
    q = urllib.parse.quote(_clean_query(item_name))
    await page.goto(
        f"https://www.wholefoodsmarket.com/grocery/search?k={q}",
        wait_until="domcontentloaded",
        timeout=PAGE_TIMEOUT,
    )
    await page.wait_for_timeout(NETWORK_WAIT)

    raw_links: list[str] = await page.evaluate("""() => {
        const res = [];
        document.querySelectorAll('a[href*="/product"]').forEach(a => {
            const t = a.innerText.trim();
            if (t && t.includes('$')) res.push(t);
        });
        return res;
    }""")

    # Require at least 2 matching words when the query has 3+ meaningful words
    clean_words = set(_normalize(_clean_query(item_name)).split())
    min_score = 2 if len(clean_words) >= 3 else 1

    best: dict | None = None
    best_score = 0

    for link_text in raw_links:
        lines = [l.strip() for l in link_text.split("\n") if l.strip()]
        if len(lines) < 2:
            continue

        # Price: first line that contains $X.XX
        price = next((_parse_price(l) for l in lines if _parse_price(l) is not None), None)
        if price is None:
            continue

        # Non-price, non-rating text lines: first is brand, second is product name+size
        text_lines = [l for l in lines if _parse_price(l) is None and not l.startswith("★") and len(l) > 5]
        name_candidate = text_lines[1] if len(text_lines) >= 2 else text_lines[0] if text_lines else None

        if name_candidate:
            score = _relevance(item_name, name_candidate)
            if score > best_score:
                best_score = score
                best = {
                    "product_name": name_candidate,
                    "price": price,
                    "unit": "each",
                    "size": _parse_size(name_candidate),
                }

    return best if best_score >= min_score else None


async def fetch_whole_foods(
    item_names: list[str],
    deadline: float | None = None,
    on_progress=None,  # Callable[[int, int, str], None] — (done, total, item_name)
) -> dict[str, dict | None]:
    from playwright.async_api import async_playwright

    total = len(item_names)
    results: dict[str, dict | None] = {}
    async with async_playwright() as p:
        browser, ctx = await _make_context(p)
        page = await ctx.new_page()
        for i, name in enumerate(item_names):
            if deadline and time.monotonic() > deadline:
                break
            try:
                results[name] = await _wf_search_one(page, name)
            except Exception:
                results[name] = None
            if on_progress:
                on_progress(i + 1, total, name)
            await asyncio.sleep(INTER_ITEM)
        await browser.close()
    return results


# ── dispatcher ─────────────────────────────────────────────────────────────────

async def fetch_all_playwright(
    item_names: list[str],
    budget: int | None = SCRAPE_BUDGET,
    on_progress=None,
) -> dict[int, dict[str, dict | None]]:
    """
    Returns {store_id: {item_name: price_data | None}} for all enabled stores.
    budget=None means no time limit (used by the daily scheduler).
    on_progress: optional callback(done, total, item_name) for progress tracking.
    """
    results: dict[int, dict[str, dict | None]] = {}
    deadline = (time.monotonic() + budget) if budget is not None else None

    for store_id, fn_name in SCRAPERS.items():
        fn = {"whole_foods": fetch_whole_foods}.get(fn_name)
        if fn:
            store_results = await fn(item_names, deadline=deadline, on_progress=on_progress)
            results[store_id] = store_results

    return results
