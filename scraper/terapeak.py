import asyncio
import logging
import re
import time

logger = logging.getLogger(__name__)

TERAPEAK_URL = "https://www.ebay.com/sh/terapeak"
TERAPEAK_SEARCH_URL = "https://www.ebay.com/sh/terapeak/research"


class TerapeakScraper:
    """Scrapes Terapeak sold-price data via Playwright (requires eBay seller login)."""

    def __init__(self, headless: bool = True, timeout_ms: int = 30000, request_delay: float = 5.0):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.request_delay = request_delay
        self._browser = None
        self._context = None
        self._authenticated = False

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

    async def authenticate(self, email: str = None, password: str = None):
        """Authenticate with eBay. If no credentials, checks for existing session cookies."""
        await self._ensure_browser()

        page = await self._context.new_page()
        try:
            await page.goto(TERAPEAK_URL, wait_until="domcontentloaded", timeout=self.timeout_ms)

            # Check if already logged in (redirect to terapeak = logged in)
            if "terapeak" in page.url and "signin" not in page.url:
                logger.info("Already authenticated with eBay")
                self._authenticated = True
                await page.close()
                return True

            if not email or not password:
                logger.warning("Not authenticated. Run: python main.py login --email YOU --password PASS")
                await page.close()
                return False

            # Navigate to sign-in
            await page.goto("https://signin.ebay.com/ws/eBayISAPI.dll?SignIn", wait_until="domcontentloaded", timeout=self.timeout_ms)
            await page.wait_for_selector("#userid", timeout=10000)

            await page.fill("#userid", email)
            await page.fill("#pass", password)
            await page.click("#signin")

            # Wait for redirect
            await page.wait_for_load_state("domcontentloaded", timeout=15000)

            if "signin" not in page.url:
                logger.info("Successfully authenticated")
                self._authenticated = True
                # Save cookies for future sessions
                cookies = await self._context.cookies()
                self._cookies = cookies
            else:
                logger.error("Authentication failed — check credentials")

            await page.close()
            return self._authenticated

        except Exception as e:
            logger.error("Authentication error: %s", e)
            await page.close()
            return False

    def authenticate_sync(self, email: str = None, password: str = None) -> bool:
        """Synchronous wrapper for authenticate()."""
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(self.authenticate(email, password))
        finally:
            loop.close()

    async def lookup_sold_price(self, query: str, days: int = 90) -> dict | None:
        """Look up sold price data for a query on Terapeak.

        Returns:
            {
                "query": str,
                "avg_sold_price": float,
                "total_sold": int,
                "sell_through_rate": float,  # percentage
                "active_listings": int,
                "total_listings": int,
                "price_min": float,
                "price_max": float,
                "median_price": float,
                "total_revenue": float,
            }
        """
        if not self._authenticated:
            logger.error("Not authenticated — run login first")
            return None

        await self._ensure_browser()
        page = await self._context.new_page()
        result = None

        try:
            url = f"{TERAPEAK_SEARCH_URL}?q={query.replace(' ', '+')}&days={days}"
            logger.info("Terapeak looking up: %s", query)
            await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)

            # Wait for results to load
            await page.wait_for_selector('[data-testid="terapeak-results"], .terapeak-summary, .research-results', timeout=15000)
            await asyncio.sleep(2)  # Let dynamic content settle

            # Parse the summary metrics
            result = await page.evaluate("""() => {
                const metrics = {};

                // Try multiple selectors for summary cards
                const selectors = [
                    '.terapeak-metric', '.summary-card', '.research-metric',
                    '[data-testid*="metric"]', '.sh-summary-card'
                ];

                const allText = document.body.innerText;

                // Extract avg sold price
                const priceMatch = allText.match(/Average sold price\\s*\\$?([\\d,]+\\.?\\d*)/i)
                    || allText.match(/Avg\\.?\\s*(?:sold\\s*)?price\\s*\\$?([\\d,]+\\.?\\d*)/i);
                if (priceMatch) metrics.avg_sold_price = parseFloat(priceMatch[1].replace(',', ''));

                // Extract total sold
                const soldMatch = allText.match(/Total sold\\s*([\\d,]+)/i)
                    || allText.match(/([\\d,]+)\\s*sold/i);
                if (soldMatch) metrics.total_sold = parseInt(soldMatch[1].replace(',', ''));

                // Extract sell-through rate
                const rateMatch = allText.match(/Sell[- ]?through\\s*([\\d.]+)%/i)
                    || allText.match(/([\\d.]+)%\\s*sell[- ]?through/i);
                if (rateMatch) metrics.sell_through_rate = parseFloat(rateMatch[1]);

                // Extract active listings
                const activeMatch = allText.match(/Active\\s*([\\d,]+)/i)
                    || allText.match(/([\\d,]+)\\s*active/i);
                if (activeMatch) metrics.active_listings = parseInt(activeMatch[1].replace(',', ''));

                // Extract total listings
                const totalMatch = allText.match(/Total listings\\s*([\\d,]+)/i)
                    || allText.match(/([\\d,]+)\\s*total\\s*listing/i);
                if (totalMatch) metrics.total_listings = parseInt(totalMatch[1].replace(',', ''));

                // Extract price range
                const minMatch = allText.match(/(?:Low|Min|Price low)\\s*\\$?([\\d,]+\\.?\\d*)/i);
                const maxMatch = allText.match(/(?:High|Max|Price high)\\s*\\$?([\\d,]+\\.?\\d*)/i);
                if (minMatch) metrics.price_min = parseFloat(minMatch[1].replace(',', ''));
                if (maxMatch) metrics.price_max = parseFloat(maxMatch[1].replace(',', ''));

                // Extract median
                const medianMatch = allText.match(/Median\\s*\\$?([\\d,]+\\.?\\d*)/i);
                if (medianMatch) metrics.median_price = parseFloat(medianMatch[1].replace(',', ''));

                // Extract total revenue
                const revMatch = allText.match(/(?:Total )?[Rr]evenue\\s*\\$?([\\d,]+\\.?\\d*)/i);
                if (revMatch) metrics.total_revenue = parseFloat(revMatch[1].replace(',', ''));

                return Object.keys(metrics).length > 0 ? metrics : null;
            }""")

            if result:
                result["query"] = query
                result["days"] = days
                logger.info("Terapeak: avg=$%.2f, sold=%s, sell-through=%.1f%%",
                    result.get("avg_sold_price", 0),
                    result.get("total_sold", "?"),
                    result.get("sell_through_rate", 0))
            else:
                logger.warning("No metrics parsed for '%s'", query)

        except Exception as e:
            logger.error("Terapeak lookup failed for '%s': %s", query, e)
        finally:
            await page.close()
            await asyncio.sleep(self.request_delay)

        return result

    async def lookup_batch(self, queries: list[str], days: int = 90) -> list[dict]:
        """Look up multiple queries sequentially."""
        results = []
        for query in queries:
            result = await self.lookup_sold_price(query, days)
            if result:
                results.append(result)
        return results

    def lookup_sold_price_sync(self, query: str, days: int = 90) -> dict | None:
        """Synchronous wrapper for lookup_sold_price()."""
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(self.lookup_sold_price(query, days))
        finally:
            loop.close()

    def lookup_batch_sync(self, queries: list[str], days: int = 90) -> list[dict]:
        """Synchronous wrapper for lookup_batch()."""
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(self.lookup_batch(queries, days))
        finally:
            loop.close()

    async def close(self):
        if self._browser:
            await self._browser.close()
            await self._pw.stop()
            self._browser = None
