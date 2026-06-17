import logging
import re
import time
import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://pcpartpicker.com"


class PCPartPickerClient:
    """PCPartPicker scraper — GPU/PC component prices across retailers."""

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    }

    # Category slugs
    CATEGORIES = {
        "gpu": "video-card",
        "cpu": "cpu",
        "motherboard": "motherboard",
        "ram": "memory",
        "ssd": "internal-hard-drive",
        "psu": "power-supply",
        "case": "case",
        "cooler": "cpu-cooler",
    }

    def __init__(self):
        self._request_interval = 3.0
        self._last_request = 0

    def _throttle(self):
        elapsed = time.time() - self._last_request
        if elapsed < self._request_interval:
            time.sleep(self._request_interval - elapsed)
        self._last_request = time.time()

    def _get(self, url: str) -> str | None:
        self._throttle()
        try:
            resp = requests.get(url, headers=self.HEADERS, timeout=15)
            if resp.status_code == 429:
                logger.warning("PCPartPicker rate limited, waiting 60s")
                time.sleep(60)
                resp = requests.get(url, headers=self.HEADERS, timeout=15)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            logger.error("PCPartPicker error: %s", e)
            return None

    def search_gpu(self, query: str = None) -> list[dict]:
        """Search for GPUs. If no query, get all available."""
        url = f"{BASE_URL}/products/video-card/"
        if query:
            url += f"?search={query.replace(' ', '+')}"
        return self._parse_product_list(url, "gpu")

    def search_category(self, category: str, query: str = None) -> list[dict]:
        """Search a component category."""
        slug = self.CATEGORIES.get(category)
        if not slug:
            logger.error("Unknown category: %s", category)
            return []

        url = f"{BASE_URL}/products/{slug}/"
        if query:
            url += f"?search={query.replace(' ', '+')}"
        return self._parse_product_list(url, category)

    def _parse_product_list(self, url: str, category: str) -> list[dict]:
        """Parse PCPartPicker product list page."""
        html = self._get(url)
        if not html:
            return []

        products = []
        # Extract product rows using regex (no BS4 dependency)
        # Each product is in a <tr> with class tr__product
        rows = re.findall(r'<tr[^>]*class="[^"]*tr__product[^"]*"[^>]*>(.*?)</tr>', html, re.DOTALL)

        for row in rows:
            product = self._parse_product_row(row, category)
            if product:
                products.append(product)

        return products

    def _parse_product_row(self, html: str, category: str) -> dict | None:
        """Parse a single product row."""
        # Name
        name_match = re.search(r'class="[^"]*td__name[^"]*"[^>]*>.*?<a[^>]*>(.*?)</a>', html, re.DOTALL)
        name = name_match.group(1).strip() if name_match else None
        if not name:
            return None

        name = re.sub(r'<[^>]+>', '', name).strip()

        # URL
        url_match = re.search(r'class="[^"]*td__name[^"]*"[^>]*>.*?<a[^>]*href="([^"]*)"', html, re.DOTALL)
        url = url_match.group(1).strip() if url_match else None
        if url and not url.startswith("http"):
            url = BASE_URL + url

        # Price (lowest)
        price_match = re.search(r'class="[^"]*td__price[^"]*"[^>]*>\s*\$?([\d,]+(?:\.\d{2})?)', html, re.DOTALL)
        price = None
        if price_match:
            try:
                price = float(price_match.group(1).replace(",", ""))
            except ValueError:
                pass

        # Rating
        rating_match = re.search(r'class="[^"]*td__rating[^"]*"[^>]*>\s*(\d+(?:\.\d+)?)', html, re.DOTALL)
        rating = None
        if rating_match:
            try:
                rating = float(rating_match.group(1))
            except ValueError:
                pass

        # Reviews count
        review_match = re.search(r'class="[^"]*td__rating__count[^"]*"[^>]*>\s*\((\d+)\)', html, re.DOTALL)
        reviews = None
        if review_match:
            try:
                reviews = int(review_match.group(1))
            except ValueError:
                pass

        return {
            "source": "pcpartpicker",
            "name": name,
            "category": category,
            "price": price,
            "rating": rating,
            "reviews": reviews,
            "url": url,
        }

    def get_gpu_prices(self, models: list[str] = None) -> list[dict]:
        """Get prices for specific GPU models."""
        if models is None:
            models = [
                "RTX 5090", "RTX 5080", "RTX 5070 Ti", "RTX 5070",
                "RX 9070 XT", "RX 9070",
                "RTX 4090", "RTX 4080 Super", "RTX 4070 Ti Super",
            ]

        all_gpus = []
        for model in models:
            gpus = self.search_gpu(model)
            all_gpus.extend(gpus)
        return all_gpus

    def search_batch(self, category: str, queries: list[str]) -> list[dict]:
        """Search multiple queries in a category."""
        results = []
        for q in queries:
            items = self.search_category(category, q)
            results.extend(items)
        return results
