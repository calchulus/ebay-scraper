import asyncio
import logging
import random
import re

logger = logging.getLogger(__name__)


class BrowserScraper:
    """Playwright-based scraper as fallback when API is unavailable."""

    def __init__(self, headless: bool = True, timeout_ms: int = 30000, request_delay: float = 3.0):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.request_delay = request_delay
        self._browser = None
        self._context = None

    async def _ensure_browser(self):
        if self._browser:
            return
        from playwright.async_api import async_playwright
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=self.headless)
        self._context = await self._browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            viewport={"width": 1440, "height": 900},
        )

    async def close(self):
        if self._browser:
            await self._browser.close()
            await self._pw.stop()
            self._browser = None

    async def search(self, query: str, max_price: float = None, sort: str = "BestMatch") -> list[dict]:
        await self._ensure_browser()

        page = await self._context.new_page()
        listings = []

        try:
            url = self._build_url(query, max_price, sort)
            logger.info("Browser navigating to: %s", url)
            await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            await page.wait_for_selector(".srp-results", timeout=10000)

            # Scroll to load lazy images
            for _ in range(3):
                await page.evaluate("window.scrollBy(0, 800)")
                await asyncio.sleep(0.5)

            items = await page.query_selector_all(".s-item")
            logger.info("Found %d item elements on page", len(items))

            for item in items:
                try:
                    listing = await self._parse_item(item)
                    if listing:
                        listings.append(listing)
                except Exception as e:
                    logger.debug("Failed to parse item: %s", e)

        except Exception as e:
            logger.error("Browser search failed for '%s': %s", query, e)
        finally:
            await page.close()

        # Random delay between requests
        await asyncio.sleep(self.request_delay + random.uniform(0, 1))
        return listings

    def _build_url(self, query: str, max_price: float = None, sort: str = "BestMatch") -> str:
        from urllib.parse import urlencode
        params = {"_nkw": query, "_sop": self._sort_map(sort)}
        if max_price:
            params["_udhi"] = str(int(max_price))
        params["LH_BIN"] = "1"  # Buy It Now
        return f"https://www.ebay.com/sch/i.html?{urlencode(params)}"

    @staticmethod
    def _sort_map(sort: str) -> str:
        return {
            "BestMatch": "12",
            "PricePlusShippingLowest": "15",
            "PricePlusShippingHighest": "16",
            "EndTimeSoonest": "1",
            "DistanceNearest": "2",
        }.get(sort, "12")

    async def _parse_item(self, element) -> dict | None:
        title_el = await element.query_selector(".s-item__title span[role='heading']")
        if not title_el:
            title_el = await element.query_selector(".s-item__title")
        title = await title_el.inner_text() if title_el else None

        if not title or title.lower() in ("shop on ebay", ""):
            return None

        price_el = await element.query_selector(".s-item__price")
        price_text = await price_el.inner_text() if price_el else "0"
        price = self._parse_price(price_text)

        shipping_el = await element.query_selector(".s-item__shipping, .s-item__freeXDays")
        shipping_text = await shipping_el.inner_text() if shipping_el else "0"
        shipping_cost = self._parse_shipping(shipping_text)

        link_el = await element.query_selector(".s-item__link")
        listing_url = await link_el.get_attribute("href") if link_el else None

        img_el = await element.query_selector(".s-item__image-img")
        image_url = await img_el.get_attribute("src") if img_el else None

        # Extract eBay item ID from URL
        ebay_id = None
        if listing_url:
            match = re.search(r"/itm/(\d+)", listing_url)
            if match:
                ebay_id = match.group(1)

        condition_el = await element.query_selector(".SECONDARY_INFO")
        condition = await condition_el.inner_text() if condition_el else None

        seller_el = await element.query_selector(".s-item__seller-info-text")
        seller_text = await seller_el.inner_text() if seller_el else None
        seller_rating = None
        if seller_text:
            match = re.search(r"(\d+\.?\d*)%", seller_text)
            if match:
                seller_rating = float(match.group(1))

        return {
            "ebay_id": ebay_id,
            "title": title.strip(),
            "price": price,
            "shipping_cost": shipping_cost,
            "condition": condition.strip() if condition else None,
            "listing_url": listing_url.split("?")[0] if listing_url else None,
            "image_url": image_url,
            "seller_rating": seller_rating,
        }

    @staticmethod
    def _parse_price(text: str) -> float:
        match = re.search(r"\$?([\d,]+\.?\d*)", text.replace(",", ""))
        return float(match.group(1)) if match else 0.0

    @staticmethod
    def _parse_shipping(text: str) -> float:
        if "free" in text.lower():
            return 0.0
        match = re.search(r"\$?([\d,]+\.?\d*)", text.replace(",", ""))
        return float(match.group(1)) if match else 0.0


def search_sync(query: str, max_price: float = None, sort: str = "BestMatch") -> list[dict]:
    """Synchronous wrapper for BrowserScraper.search()."""
    scraper = BrowserScraper()
    try:
        return asyncio.get_event_loop().run_until_complete(
            scraper.search(query, max_price, sort)
        )
    finally:
        asyncio.get_event_loop().run_until_complete(scraper.close())
