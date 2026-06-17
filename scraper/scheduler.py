import asyncio
import logging
import time
import yaml

from db.models import Database
from scraper.api_client import EbayAPIClient, RateLimitError
from scraper.browser_client import BrowserScraper
from scraper.terapeak import TerapeakScraper
from scraper.pricecharting import PriceChartingClient
from scraper.tcgplayer import TCGPlayerClient
from scraper.reddit_client import RedditClient
from scraper.pcpartpicker import PCPartPickerClient
from scraper.parser import parse_api_listing, parse_browser_listing
from alerts.deal_finder import DealFinder
from alerts.notifier import Notifier

logger = logging.getLogger(__name__)


class ScraperScheduler:
    def __init__(self, settings_path: str = "config/settings.yaml", searches_path: str = "config/searches.yaml"):
        self.settings = self._load_yaml(settings_path)
        self.searches = self._load_yaml(searches_path)

        self.db = Database(self.settings["database"]["path"])

        api_cfg = self.settings["ebay_api"]
        if api_cfg.get("client_id") and api_cfg.get("client_secret"):
            self.api_client = EbayAPIClient(api_cfg["client_id"], api_cfg["client_secret"])
        else:
            logger.warning("No eBay API credentials configured — browser-only mode")
            self.api_client = None

        browser_cfg = self.settings["browser"]
        self.browser = BrowserScraper(
            headless=browser_cfg.get("headless", True),
            timeout_ms=browser_cfg.get("timeout_ms", 30000),
            request_delay=browser_cfg.get("request_delay", 3.0),
        )

        self.terapeak = TerapeakScraper(
            headless=browser_cfg.get("headless", True),
            timeout_ms=browser_cfg.get("timeout_ms", 30000),
            request_delay=5.0,
        )

        pc_cfg = self.settings.get("pricecharting", {})
        self.pricecharting = PriceChartingClient(api_key=pc_cfg.get("api_key", ""))

        self.tcgplayer = TCGPlayerClient()
        self.reddit = RedditClient()
        self.pcpartpicker = PCPartPickerClient()

        self.deal_finder = DealFinder(self.db, terapeak=self.terapeak)

        alert_cfg = self.settings.get("alerts", {})
        self.notifier = Notifier(
            methods=alert_cfg.get("methods", ["console"]),
            webhook_url=alert_cfg.get("webhook_url"),
        )

        self.strategy = self.settings["scraper"].get("strategy", "hybrid")

    @staticmethod
    def _load_yaml(path: str) -> dict:
        with open(path) as f:
            return yaml.safe_load(f)

    def run_category(self, category: str, force_full: bool = False):
        config = self.searches["categories"].get(category)
        if not config:
            logger.error("Unknown category: %s", category)
            return

        label = config.get("label", category)
        logger.info("=== Scraping: %s (%d searches) ===", label, len(config["searches"]))

        total_new = 0
        total_found = 0
        all_deals = []

        for query in config["searches"]:
            logger.info("  Searching: '%s'", query)
            listings = self._search(query, config)
            total_found += len(listings)

            new_count = 0
            for item in listings:
                item["category"] = category
                is_new = self.db.upsert_listing(item)
                if is_new:
                    new_count += 1

            total_new += new_count
            logger.info("    Found %d, %d new", len(listings), new_count)

            self.db.log_search_run(
                category=category,
                query=query,
                method="api" if self.api_client else "browser",
                listings_found=len(listings),
            )

        # Scan for deals
        logger.info("  Scanning for deals...")
        deals = self.deal_finder.scan_all_active(
            min_score=self.settings["alerts"].get("min_deal_score", 60)
        )
        all_deals.extend([d for d in deals if d["category"] == category])

        # Deactivate stale listings
        self.db.deactivate_stale(hours=48)

        total_active = self.db.get_listing_count(category)
        self.notifier.notify_summary(label, total_active, total_new, len(all_deals))
        self.notifier.notify_deals(all_deals)

        return {
            "category": category,
            "total_found": total_found,
            "new_listings": total_new,
            "active_listings": total_active,
            "deals": len(all_deals),
        }

    def _search(self, query: str, config: dict) -> list[dict]:
        filters = config.get("filters", {})
        max_price = filters.get("max_price")
        sort = config.get("sort", "BestMatch")
        condition_ids = self._map_conditions(filters.get("condition", []))

        # Try API first
        if self.api_client and self.strategy in ("api", "hybrid"):
            try:
                raw_items = self.api_client.search_all(
                    query=query,
                    condition_ids=condition_ids,
                    max_price=max_price,
                    sort=sort,
                    max_results=200,
                )
                return [
                    p for item in raw_items
                    if (p := parse_api_listing(item, config.get("label", ""), query))
                ]
            except RateLimitError as e:
                logger.warning("API rate limited, waiting %ds then retrying", e.retry_after)
                time.sleep(e.retry_after)
                try:
                    raw_items = self.api_client.search_all(
                        query=query, condition_ids=condition_ids,
                        max_price=max_price, sort=sort, max_results=200,
                    )
                    return [
                        p for item in raw_items
                        if (p := parse_api_listing(item, config.get("label", ""), query))
                    ]
                except Exception as e2:
                    logger.error("API retry failed: %s", e2)
            except Exception as e:
                logger.error("API search failed: %s", e)
                if self.strategy == "api":
                    return []

        # Fall back to browser
        if self.strategy in ("browser", "hybrid"):
            try:
                raw_items = asyncio.get_event_loop().run_until_complete(
                    self.browser.search(query, max_price, sort)
                )
                return [
                    p for item in raw_items
                    if (p := parse_browser_listing(item, config.get("label", ""), query))
                ]
            except Exception as e:
                logger.error("Browser search failed: %s", e)

        return []

    def run_all(self, force_full: bool = False):
        results = {}
        for category in self.searches["categories"]:
            results[category] = self.run_category(category, force_full)
        return results

    def refresh_terapeak(self, category: str = None, days: int = 90):
        """Refresh Terapeak sold-price baselines for search queries."""
        if not self.terapeak._authenticated:
            logger.error("Not authenticated with eBay. Run: python main.py login")
            return {}

        categories = {category: self.searches["categories"][category]} if category else self.searches["categories"]
        results = {}

        for cat, config in categories.items():
            queries = config.get("searches", [])
            logger.info("Refreshing Terapeak baselines for %s (%d queries)", cat, len(queries))

            for query in queries:
                baseline = self.terapeak.lookup_sold_price_sync(query, days)
                if baseline:
                    self.db.upsert_market_baseline(baseline)
                    results[query] = baseline
                    logger.info("  %s: avg=$%.2f, sold=%d", query,
                        baseline.get("avg_sold_price", 0), baseline.get("total_sold", 0))

        return results

    def refresh_pricecharting(self, category: str = None):
        """Refresh PriceCharting sold-price baselines for game/collectible queries."""
        categories = {category: self.searches["categories"][category]} if category else self.searches["categories"]
        results = {}

        for cat, config in categories.items():
            queries = config.get("searches", [])
            logger.info("Refreshing PriceCharting baselines for %s (%d queries)", cat, len(queries))

            for query in queries:
                item = self.pricecharting.get_prices(query)
                if item and (item.get("loose_price") or item.get("new_price")):
                    price = item.get("loose_price") or item.get("new_price") or 0
                    baseline = {
                        "query": query,
                        "avg_sold_price": price,
                        "median_price": price,
                        "source": "pricecharting",
                        "days": 90,
                    }
                    self.db.upsert_market_baseline(baseline)
                    results[query] = baseline
                    logger.info("  %s: $%.2f (%s)", query, price, item.get("console", ""))

        return results

    def refresh_tcgplayer(self, category: str = None):
        """Refresh TCGPlayer market prices for card queries."""
        # Map our categories to TCGPlayer categories
        cat_map = {
            "mtg_cards": "magic",
            "pokemon_cards": "pokemon",
            "sports_cards": None,  # TCGPlayer doesn't cover sports cards
        }

        categories = {category: self.searches["categories"][category]} if category else self.searches["categories"]
        results = {}

        for cat, config in categories.items():
            tcg_cat = cat_map.get(cat)
            if not tcg_cat:
                continue

            queries = config.get("searches", [])
            logger.info("Refreshing TCGPlayer baselines for %s (%d queries)", cat, len(queries))

            for query in queries:
                item = self.tcgplayer.get_prices(query, tcg_cat)
                if item and item.get("market_price"):
                    baseline = {
                        "query": query,
                        "avg_sold_price": item["market_price"],
                        "median_price": item.get("low_price"),
                        "source": "tcgplayer",
                        "days": 30,
                    }
                    self.db.upsert_market_baseline(baseline)
                    results[query] = baseline
                    logger.info("  %s: market=$%.2f, low=$%.2f", query,
                        item["market_price"], item.get("low_price") or 0)

        return results

    def refresh_reddit(self, category: str = None):
        """Scan Reddit for deals and insert as listings."""
        cat_map = {
            "gpus": ["hardwareswap", "buildapcsales"],
            "cpus": ["hardwareswap", "buildapcsales"],
            "retro_games": ["GameSale"],
            "pc_builds": ["hardwareswap"],
        }

        categories = {category: self.searches["categories"][category]} if category else self.searches["categories"]
        all_found = []

        for cat, config in categories.items():
            subreddits = cat_map.get(cat, [])
            if not subreddits:
                continue

            queries = config.get("searches", [])
            for sub in subreddits:
                for query in queries:
                    posts = self.reddit.search_posts(sub, query, time_filter="day")
                    for post in posts:
                        if post.get("price_extracted"):
                            listing = {
                                "ebay_id": f"reddit_{post['source_id']}",
                                "title": post["title"][:200],
                                "category": cat,
                                "price": post["price_extracted"],
                                "shipping_cost": 0,
                                "condition": None,
                                "seller_id": post.get("author"),
                                "seller_rating": None,
                                "seller_feedback_count": post.get("score"),
                                "listing_date": None,
                                "end_date": None,
                                "image_url": None,
                                "listing_url": post["url"],
                                "search_query": query,
                            }
                            is_new = self.db.upsert_listing(listing)
                            if is_new:
                                all_found.append(listing)

                    if posts:
                        self.db.log_search_run(
                            category=cat, query=f"reddit:{sub}:{query}",
                            method="reddit", listings_found=len(posts),
                        )

        logger.info("Reddit: found %d new listings", len(all_found))
        return all_found

    def refresh_pcpartpicker(self, category: str = None):
        """Refresh PCPartPicker prices for PC component categories."""
        cat_map = {
            "gpus": "gpu",
            "cpus": "cpu",
        }

        categories = {category: self.searches["categories"][category]} if category else self.searches["categories"]
        results = {}

        for cat, config in categories.items():
            ppc_cat = cat_map.get(cat)
            if not ppc_cat:
                continue

            queries = config.get("searches", [])
            logger.info("Refreshing PCPartPicker prices for %s (%d queries)", cat, len(queries))

            for query in queries:
                items = self.pcpartpicker.search_category(ppc_cat, query)
                for item in items:
                    if item.get("price"):
                        # Use product name as the key
                        key = f"pcpartpicker:{item['name'][:50]}"
                        baseline = {
                            "query": key,
                            "avg_sold_price": item["price"],
                            "median_price": item["price"],
                            "source": "pcpartpicker",
                            "days": 7,
                        }
                        self.db.upsert_market_baseline(baseline)
                        results[key] = baseline
                        logger.info("  %s: $%.2f", item["name"][:40], item["price"])

        return results

    def close(self):
        self.db.close()
        asyncio.get_event_loop().run_until_complete(self.terapeak.close())
