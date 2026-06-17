import json
import logging
import requests

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, methods: list[str] = None, webhook_url: str = None):
        self.methods = methods or ["console"]
        self.webhook_url = webhook_url

    def notify_deals(self, deals: list[dict]):
        if not deals:
            return

        for deal in deals:
            msg = self._format_deal(deal)
            for method in self.methods:
                if method == "console":
                    self._console_notify(msg)
                elif method == "webhook" and self.webhook_url:
                    self._webhook_notify(deal, msg)

    def notify_summary(self, category: str, total_listings: int, new_listings: int, deals_found: int):
        summary = (
            f"\n{'='*60}\n"
            f"  SCRAPE COMPLETE: {category}\n"
            f"  Total active: {total_listings} | New: {new_listings} | Deals: {deals_found}\n"
            f"{'='*60}"
        )
        if "console" in self.methods:
            print(summary)

    def _format_deal(self, deal: dict) -> str:
        score_bar = "█" * int(deal["score"] / 10) + "░" * (10 - int(deal["score"] / 10))
        return (
            f"\n  🎯 DEAL FOUND [{score_bar}] {deal['score']:.0f}/100\n"
            f"  Category: {deal['category']}\n"
            f"  Type: {deal['deal_type']}\n"
            f"  {deal.get('suggested_action', 'N/A')}\n"
            f"  Item: {deal.get('title', 'N/A')}\n"
            f"  URL: {deal.get('listing_url', 'N/A')}\n"
        )

    def _console_notify(self, msg: str):
        print(msg)

    def _webhook_notify(self, deal: dict, msg: str):
        try:
            payload = {
                "text": msg,
                "deal": {
                    "ebay_id": deal["ebay_id"],
                    "category": deal["category"],
                    "deal_type": deal["deal_type"],
                    "score": deal["score"],
                    "url": deal.get("listing_url"),
                },
            }
            requests.post(self.webhook_url, json=payload, timeout=10)
        except Exception as e:
            logger.error("Webhook notification failed: %s", e)
