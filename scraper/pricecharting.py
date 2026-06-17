import logging
import time
import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://www.pricecharting.com"


class PriceChartingClient:
    """PriceCharting API — retro games, Pokemon, MTG, Amiibo pricing."""

    def __init__(self, api_key: str = ""):
        self.api_key = api_key
        self._request_interval = 1.0
        self._last_request = 0

    def _throttle(self):
        elapsed = time.time() - self._last_request
        if elapsed < self._request_interval:
            time.sleep(self._request_interval - elapsed)
        self._last_request = time.time()

    def _get(self, endpoint: str, params: dict = None) -> dict | None:
        self._throttle()
        url = f"{BASE_URL}/api/{endpoint}"
        if params is None:
            params = {}
        if self.api_key:
            params["t"] = self.api_key

        try:
            resp = requests.get(url, params=params, timeout=15)
            if resp.status_code == 429:
                logger.warning("PriceCharting rate limited, waiting 60s")
                time.sleep(60)
                resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error("PriceCharting API error: %s", e)
            return None

    def search(self, query: str, limit: int = 10) -> list[dict]:
        """Search for a product. Returns list of matching items."""
        data = self._get("products", {"q": query})
        if not data or "products" not in data:
            return []

        results = []
        for p in data["products"][:limit]:
            results.append({
                "source": "pricecharting",
                "source_id": str(p.get("id", "")),
                "name": p.get("product-name", ""),
                "console": p.get("console-name", ""),
                "loose_price": self._parse_price(p.get("loose-price")),
                "cib_price": self._parse_price(p.get("cib-price")),
                "new_price": self._parse_price(p.get("new-price")),
                "graded_price": self._parse_price(p.get("graded-price")),
                "sales_volume": self._parse_int(p.get("sales-volume")),
                "url": f"{BASE_URL}/game/{p.get('product-name', '').lower().replace(' ', '-')}/{p.get('id', '')}",
            })
        return results

    def get_product(self, product_id: str) -> dict | None:
        """Get detailed product info by ID."""
        data = self._get(f"product", {"id": product_id})
        if not data:
            return None

        return {
            "source": "pricecharting",
            "source_id": str(data.get("id", "")),
            "name": data.get("product-name", ""),
            "console": data.get("console-name", ""),
            "loose_price": self._parse_price(data.get("loose-price")),
            "cib_price": self._parse_price(data.get("cib-price")),
            "new_price": self._parse_price(data.get("new-price")),
            "graded_price": self._parse_price(data.get("graded-price")),
            "sales_volume": self._parse_int(data.get("sales-volume")),
            "url": f"{BASE_URL}/game/{data.get('product-name', '').lower().replace(' ', '-')}/{data.get('id', '')}",
        }

    def get_prices(self, query: str) -> dict | None:
        """Quick price lookup. Returns first match with all price tiers."""
        results = self.search(query, limit=1)
        return results[0] if results else None

    def search_batch(self, queries: list[str]) -> list[dict]:
        """Search multiple queries."""
        results = []
        for q in queries:
            item = self.get_prices(q)
            if item:
                results.append(item)
        return results

    @staticmethod
    def _parse_price(val) -> float | None:
        if val is None:
            return None
        try:
            return float(str(val).replace("$", "").replace(",", ""))
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _parse_int(val) -> int | None:
        if val is None:
            return None
        try:
            return int(str(val).replace(",", ""))
        except (ValueError, TypeError):
            return None
