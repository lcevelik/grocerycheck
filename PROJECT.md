# Grocery Price Checker — Porter Ranch, CA

Personal grocery price comparison tool for 5 stores in Porter Ranch (91326).
Compares prices across Whole Foods, Walmart, Ralph's, Sprouts, and Vons to find the cheapest basket.

**Tech Stack:** Python 3.12 · FastAPI · SQLite · Playwright · Kroger API · Vanilla JS

---

## Goals

- [x] Build a local web app that compares grocery prices across 5 Porter Ranch stores
- [x] Automate price fetching where possible (Kroger API for Ralph's, Playwright scraper for Whole Foods)
- [x] Support manual price entry for stores without API/scraping (Walmart, Sprouts, Vons)
- [x] Grocery list with xlsx import, categories, search/filter
- [x] Daily automated Whole Foods price scrape at 3 AM
- [x] Live scrape progress tracking in UI
- [ ] Price history tracking and trend charts
- [ ] "Best route" suggestions (which 2 stores cover the most savings)
- [ ] Export grocery list as text/CSV

## In Progress

- _(none)_

## To Do

### High Priority
- [ ] **Add tests** — No test files exist. Need unit tests for database.py, kroger.py scraping logic, and API endpoint integration tests
- [ ] **Add price history table** — Current schema overwrites prices (ON CONFLICT UPDATE). Add a `price_history` table to track changes over time
- [ ] **Fix seed.py breakage** — seed.py imports `upsert_price` and references a `products` table that no longer exist in the schema. Must be updated to use `upsert_item_price` and the current `grocery_list`/`item_prices` tables
- [ ] **Add CORS/origin restrictions** — Currently open to all origins. Fine for localhost but should add CORS middleware if ever exposed beyond loopback

### Medium Priority
- [ ] **Refactor database connections** — Every endpoint does `get_db()` + manual `close()` in a try/finally. Should use a context manager or FastAPI dependency injection pattern
- [ ] **Extract shared utilities** — `_normalize()`, `_clean_query()`, `_relevance()` are duplicated identically in kroger.py and playwright_stores.py. Extract to a shared `utils.py` module
- [ ] **Add async DB access** — All database calls are synchronous (blocking). For FastAPI, consider `aiosqlite` or run sync calls in thread pool
- [ ] **Add error handling to frontend** — The `refreshAll()` and `fullScrape()` functions lack proper error state handling when one of the parallel requests fails
- [ ] **Rate limiting / abuse protection** — No API rate limiting. Add slowapi or similar to prevent accidental overload during scrape operations
- [ ] **Add Dockerfile** — For reproducible local setup with Playwright browsers pre-installed

### Low Priority
- [ ] **Add price alerts** — Notify when a tracked item drops below a threshold price
- [ ] **Mobile responsive layout** — Current sidebar layout breaks on narrow screens
- [ ] **Dark mode** — Simple CSS toggle
- [ ] **Export comparison table as CSV/PDF**
- [ ] **Recipe-based shopping** — Import recipes, auto-populate grocery list

## Done

- [x] **SQLite schema** — stores, grocery_list, item_prices with proper foreign keys and WAL mode
- [x] **FastAPI REST API** — Full CRUD for grocery list, stores, prices, comparison endpoint
- [x] **Kroger API integration** — OAuth2 client_credentials flow, product search with relevance scoring
- [x] **Playwright Whole Foods scraper** — Headless Chrome scraping with rate limiting and time budget
- [x] **Manual price entry** — UI form for stores without automation
- [x] **XLSX import** — Custom XML parser (no openpyxl dependency) to import grocery lists from spreadsheets
- [x] **Comparison table UI** — Vanilla JS with cheapest-per-item highlighting and store totals
- [x] **Category filtering** — Tab-based category filter with item counts
- [x] **Store toggles** — Show/hide stores in comparison table (persisted in localStorage)
- [x] **Daily scheduler** — 3 AM asyncio background task for automated Whole Foods scraping
- [x] **Scrape progress** — Real-time progress bar during full scrape operations
- [x] **Search** — Client-side filtering of comparison table by item name
- [x] **.gitignore** — Properly excludes .env, .db, __pycache__, IDE files

## Blocked

- **Sprouts scraping** — Instacart store-selector dialog intercepts headless browser clicks
- **Vons scraping** — Requires Albertsons CIAM authentication (login wall)
- **Walmart scraping** — Akamai bot detection blocks headless requests

## Releases

### v1.0.0 — Initial Release (2026-05-26)
- Working price comparison across 5 Porter Ranch stores
- Kroger API integration for Ralph's
- Playwright scraper for Whole Foods
- Manual entry fallback for Walmart, Sprouts, Vons
- Grocery list management with xlsx import
- Daily automated scraping

## Notes

### Architecture
```
grocerycheck/
├── .gitignore
├── grocery.txt              # Original build prompt / spec
├── claude/                  # Application root
│   ├── .env.example         # Kroger API credentials template
│   ├── requirements.txt     # Python dependencies
│   ├── seed.py              # Sample data seeder (BROKEN — needs update)
│   ├── grocery.db           # SQLite database (git-ignored)
│   ├── static/
│   │   ├── index.html       # Single-page frontend
│   │   └── app.js           # Vanilla JS application logic
│   └── app/
│       ├── __init__.py
│       ├── main.py          # FastAPI routes + scheduler (601 lines)
│       ├── database.py      # Schema, migrations, helpers (100 lines)
│       └── scrapers/
│           ├── __init__.py
│           ├── kroger.py    # Kroger/Ralph's API client (145 lines)
│           └── playwright_stores.py  # Whole Foods headless scraper (200 lines)
```

### Data Flow
1. User adds items to grocery list (UI → POST /api/grocery-list)
2. User triggers price refresh (UI → POST /api/prices/refresh/*)
3. Backend fetches prices via Kroger API (Ralph's) and Playwright (Whole Foods)
4. Prices stored in item_prices table (upsert by item+store)
5. UI loads comparison via GET /api/comparison, renders table with cheapest highlighting

### Store Coverage
| Store      | Store ID | Data Source      | Status |
|------------|----------|------------------|--------|
| Whole Foods| 1        | Playwright scrape| ✅ Automated |
| Walmart    | 2        | Manual entry     | ❌ Akamai blocks |
| Ralph's    | 3        | Kroger API       | ✅ Automated |
| Sprouts    | 4        | Manual entry     | ❌ Instacart blocks |
| Vons       | 5        | Manual entry     | ❌ CIAM auth required |

### Security Considerations
- .env contains Kroger API credentials — properly git-ignored
- No authentication on API endpoints (acceptable for localhost personal use)
- SQL uses parameterized queries throughout (no injection risk)
- No input validation/sanitization beyond basic strip() on item names
- Scraping uses a single fixed User-Agent string (detectable at scale)
