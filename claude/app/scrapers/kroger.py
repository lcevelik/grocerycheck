"""Kroger API client for Ralph's Porter Ranch (store chain: Ralphs)."""
from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent.parent / ".env")

BASE_URL = "https://api-ce.kroger.com/v1"   # Certification Environment
RALPHS_ZIP = "91326"
RALPHS_CHAIN = "Ralphs"
PORTER_RANCH_LOCATION_ID = "70300127"      # Ralphs Fresh Fare - Porter Ranch, 19781 Rinaldi St


class KrogerClient:
    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: str | None = None
        self._token_expires = datetime.min
        self._location_id: str = os.getenv("KROGER_LOCATION_ID", PORTER_RANCH_LOCATION_ID)

    async def _get_token(self) -> str:
        if self._token and datetime.now() < self._token_expires:
            return self._token

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{BASE_URL}/connect/oauth2/token",
                data={"grant_type": "client_credentials", "scope": "product.compact"},
                auth=(self.client_id, self.client_secret),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()

        self._token = data["access_token"]
        self._token_expires = datetime.now() + timedelta(seconds=data.get("expires_in", 1800) - 60)
        return self._token  # type: ignore[return-value]

    async def search_products(self, query: str) -> list[dict]:
        token = await self._get_token()

        params: dict = {
            "filter.term": query,
            "filter.limit": 10,
        }
        # locationId gives store-specific prices; optional — search still works without it
        if self._location_id:
            params["filter.locationId"] = self._location_id

        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{BASE_URL}/products",
                params=params,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json().get("data", [])


def get_kroger_client() -> KrogerClient | None:
    client_id = os.getenv("KROGER_CLIENT_ID", "")
    client_secret = os.getenv("KROGER_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return None
    return KrogerClient(client_id, client_secret)


_FILLER = re.compile(
    r"\b(various|all|sizes?|types?|variants?|assorted|organic|natural|fresh|tray)\b", re.I
)
_QTY_UNIT = re.compile(
    r"\b\d+\.?\d*[-\s]*(?:fl\.?\s*oz|oz|lbs?|lb|gal(?:lon)?|each|bunch|count|ct|pk|pack)\b", re.I
)


def _normalize(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", s.lower())


def _clean_query(name: str) -> str:
    name = re.sub(r"\([^)]*\)", "", name)   # strip parentheticals
    name = _QTY_UNIT.sub("", name)          # strip "1 bunch", "0.88lb", "26.5oz", etc.
    name = _FILLER.sub("", name)            # strip filler words
    return re.sub(r"\s+", " ", name).strip()


def _relevance(query: str, product: str) -> int:
    q_words = set(_normalize(query).split())
    p_words = set(_normalize(product).split())
    return len(q_words & p_words)


async def fetch_prices_for_list(
    client: KrogerClient, item_names: list[str]
) -> dict[str, dict | None]:
    results: dict[str, dict | None] = {}

    for name in item_names:
        try:
            clean_q = _clean_query(name)
            products = await client.search_products(clean_q)
            price_data = None
            best_score = 0

            # Require 2+ matching words when cleaned query has 3+ words
            clean_words = set(_normalize(clean_q).split())
            min_score = 2 if len(clean_words) >= 3 else 1

            for product in products:
                desc = product.get("description", "")
                score = _relevance(name, desc)
                if score < min_score or score < best_score:
                    continue
                items = product.get("items", [])
                if not items:
                    continue
                item = items[0]
                price_info = item.get("price", {})
                price = price_info.get("regular") or price_info.get("promo")
                if price:
                    best_score = score
                    price_data = {
                        "product_name": desc,
                        "price": float(price),
                        "unit": item.get("soldBy", "each"),
                        "size": item.get("size", ""),
                    }

            results[name] = price_data
        except Exception:
            results[name] = None

        await asyncio.sleep(0.5)  # Kroger rate limiting

    return results
