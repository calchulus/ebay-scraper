import logging
import time
import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://mp-search-api.tcgplayer.com/v1/search/request"


class TCGPlayerClient:
    """TCGPlayer API — MTG, Pokemon, Yu-Gi-Oh card market prices."""

    HEADERS = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    # TCGPlayer category IDs
    CATEGORIES = {
        "magic": 1,       # Magic: The Gathering
        "pokemon": 3,     # Pokemon
        "yugioh": 2,      # Yu-Gi-Oh
    }

    def __init__(self):
        self._request_interval = 1.0
        self._last_request = 0

    def _throttle(self):
        elapsed = time.time() - self._last_request
        if elapsed < self._request_interval:
            time.sleep(self._request_interval - elapsed)
        self._last_request = time.time()

    def search(
        self,
        query: str,
        category: str = "magic",
        limit: int = 20,
        min_price: float = None,
        max_price: float = None,
    ) -> list[dict]:
        """Search for cards on TCGPlayer."""
        self._throttle()
        cat_id = self.CATEGORIES.get(category, 1)

        payload = {
            "algorithm": "revenue_synonym_v2",
            "from": 0,
            "size": min(limit, 100),
            "filters": {
                "term": {
                    "productLineName": [category],
                },
                "range": {},
                "match": {},
            },
            "listingSearch": {
                "filters": {
                    "term": {},
                    "range": {},
                    "exclude": {
                        "channelExclusion": 0,
                    },
                },
            },
            "context": {
                "cart": {},
                "shippingCountry": "US",
                "userProfile": {},
            },
            "settings": {
                "useFuzzySearch": True,
                "didYouMean": {},
            },
            "query": query,
        }

        if min_price is not None:
            payload["filters"]["range"]["marketPrice"] = {"min": min_price}
        if max_price is not None:
            payload["filters"]["range"]["marketPrice"] = {"max": max_price}

        try:
            resp = requests.post(BASE_URL, json=payload, headers=self.HEADERS, timeout=15)
            if resp.status_code == 429:
                logger.warning("TCGPlayer rate limited, waiting 60s")
                time.sleep(60)
                resp = requests.post(BASE_URL, json=payload, headers=self.HEADERS, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            logger.error("TCGPlayer API error: %s", e)
            return []

        results = []
        for item in data.get("results", [{}])[0].get("results", []):
            custom = item.get("customAttributes", {})
            results.append({
                "source": "tcgplayer",
                "source_id": str(item.get("productId", "")),
                "name": item.get("productName", ""),
                "category": category,
                "set_name": item.get("setName", ""),
                "market_price": self._parse_float(item.get("marketPrice")),
                "low_price": self._parse_float(item.get("lowestPrice")),
                "lowest_listing": self._parse_float(item.get("lowestPriceWithShipping")),
                "total_listings": item.get("totalListings"),
                "listed_at": item.get("totalListings"),
                "url": item.get("url", ""),
            })
        return results

    def get_prices(self, query: str, category: str = "magic") -> dict | None:
        """Quick price lookup for a card."""
        results = self.search(query, category, limit=1)
        return results[0] if results else None

    def search_batch(self, queries: list[str], category: str = "magic") -> list[dict]:
        """Search multiple queries."""
        results = []
        for q in queries:
            item = self.get_prices(q, category)
            if item:
                results.append(item)
        return results

    @staticmethod
    def _parse_float(val) -> float | None:
        if val is None:
            return None
        try:
            return float(val)
        except (ValueError, TypeError):
            return None
