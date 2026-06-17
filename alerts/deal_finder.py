import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# Category-specific keywords that signal high value when priced low
HIGH_VALUE_KEYWORDS = {
    "pokemon_cards": ["charizard", "base set", "1st edition", "holographic", "psa 10", "sealed"],
    "mtg_cards": ["black lotus", "mox", "dual land", "reserved list", "alpha", "beta", "power nine"],
    "sports_cards": ["rookie", "auto", "1/1", "psa 10", "bgs 10", "prizm silver", "chrome refractor"],
    "gpus": ["rtx 5090", "rtx 5080", "rtx 4090", "rx 9070", "founders edition"],
    "retro_games": ["cib", "complete in box", "factory sealed", "graded", "nintendo"],
}

# MSRP reference prices for GPUs (used for below-MSRP detection)
GPU_MSRP = {
    "rtx 5090": 1999.00,
    "rtx 5080": 999.00,
    "rtx 5070 ti": 749.00,
    "rtx 5070": 549.00,
    "rx 9070 xt": 599.00,
    "rx 9070": 549.00,
    "rtx 4090": 1599.00,
    "rtx 4080 super": 999.00,
    "rtx 4070 ti super": 799.00,
}


class DealFinder:
    def __init__(self, db, terapeak=None):
        self.db = db
        self.terapeak = terapeak

    def scan_listing(self, listing: dict) -> list[dict]:
        """Analyze a single listing for deal indicators. Returns list of deals found."""
        deals = []
        category = listing["category"]
        title = listing["title"].lower()
        price = listing["price"] + listing.get("shipping_cost", 0)

        # 1. Price below market average
        deal = self._check_below_market(listing, price)
        if deal:
            deals.append(deal)

        # 2. Significant price drop
        deal = self._check_price_drop(listing, price)
        if deal:
            deals.append(deal)

        # 3. Below MSRP (GPU-specific)
        deal = self._check_below_msrp(listing, title, price)
        if deal:
            deals.append(deal)

        # 4. High-value keyword + low price
        deal = self._check_high_value_cheap(listing, category, title, price)
        if deal:
            deals.append(deal)

        # 5. Auction ending soon with few bids
        deal = self._check_auction_pressure(listing, price)
        if deal:
            deals.append(deal)

        return deals

    def _get_market_price(self, listing: dict) -> tuple[float | None, str]:
        """Get market price from any available baseline source. Returns (price, source)."""
        title = listing["title"].lower()
        search_query = listing.get("search_query", "")

        # 1. Try exact query match in baselines (any source)
        baseline = self.db.get_market_baseline(search_query)
        if baseline and baseline.get("avg_sold_price"):
            return baseline["avg_sold_price"], baseline.get("source", "baseline")

        # 2. Try keyword-specific baselines (any source)
        keywords = HIGH_VALUE_KEYWORDS.get(listing["category"], [])
        for kw in keywords:
            if kw in title:
                baseline = self.db.get_market_baseline(kw)
                if baseline and baseline.get("avg_sold_price"):
                    return baseline["avg_sold_price"], f"{baseline.get('source', 'baseline')}:{kw}"

        # 3. Fall back to DB rolling average
        avg_price = self.db.get_avg_price(listing["category"], days=30)
        if avg_price and avg_price > 0:
            return avg_price, "db_avg"

        return None, "none"

    def _check_below_market(self, listing: dict, price: float) -> dict | None:
        market_price, source = self._get_market_price(listing)
        if not market_price or market_price <= 0:
            return None

        discount = (market_price - price) / market_price * 100
        if discount < 20:
            return None

        # Source reliability multiplier
        multiplier = 1.0
        if "terapeak" in source:
            multiplier = 1.5  # Actual sold prices — highest confidence
        elif "pricecharting" in source or "tcgplayer" in source:
            multiplier = 1.4  # Market prices from trusted sources
        elif "pcpartpicker" in source:
            multiplier = 1.3  # New retail prices
        elif "baseline" in source:
            multiplier = 1.2  # Generic baseline
        else:
            multiplier = 1.0  # DB average only

        score = min(100, discount * multiplier)

        source_label = "sold avg" if "terapeak" in source else "market price" if "pricecharting" in source or "tcgplayer" in source else "30-day avg"
        return {
            "ebay_id": listing["ebay_id"],
            "category": listing["category"],
            "deal_type": "below_market",
            "score": round(score, 1),
            "estimated_market_price": round(market_price, 2),
            "suggested_action": f"${price:.2f} is {discount:.0f}% below {source_label} (${market_price:.2f} via {source})",
        }

    def _check_price_drop(self, listing: dict, price: float) -> dict | None:
        history = self.db.get_price_history(listing["ebay_id"])
        if len(history) < 2:
            return None

        prev_price = history[-2]["price"]
        if prev_price <= 0:
            return None

        drop_pct = (prev_price - price) / prev_price * 100
        if drop_pct < 15:
            return None

        score = min(100, drop_pct * 2)
        return {
            "ebay_id": listing["ebay_id"],
            "category": listing["category"],
            "deal_type": "price_drop",
            "score": round(score, 1),
            "estimated_market_price": round(prev_price, 2),
            "suggested_action": f"Price dropped {drop_pct:.0f}% from ${prev_price:.2f}",
        }

    def _check_below_msrp(self, listing: dict, title: str, price: float) -> dict | None:
        if listing["category"] != "gpus":
            return None

        for model, msrp in GPU_MSRP.items():
            if model in title:
                if price < msrp * 0.9:
                    discount = (msrp - price) / msrp * 100
                    return {
                        "ebay_id": listing["ebay_id"],
                        "category": listing["category"],
                        "deal_type": "below_msrp",
                        "score": min(100, 70 + discount),
                        "estimated_market_price": msrp,
                        "suggested_action": f"${price:.2f} is {discount:.0f}% below MSRP ${msrp:.2f} for {model}",
                    }
        return None

    def _check_high_value_cheap(self, listing: dict, category: str, title: str, price: float) -> dict | None:
        keywords = HIGH_VALUE_KEYWORDS.get(category, [])
        for kw in keywords:
            if kw in title:
                # Try Terapeak first
                baseline = self.db.get_market_baseline(kw)
                if baseline and baseline.get("avg_sold_price"):
                    avg = baseline["avg_sold_price"]
                    if price < avg * 0.4:
                        return {
                            "ebay_id": listing["ebay_id"],
                            "category": category,
                            "deal_type": "high_value_cheap",
                            "score": 90,
                            "estimated_market_price": round(avg, 2),
                            "suggested_action": f"'{kw}' at ${price:.2f} vs sold avg ${avg:.2f} — verify authenticity",
                        }
                # Fall back to DB avg
                avg = self.db.get_avg_price(category, kw, days=30)
                if avg and price < avg * 0.4:
                    return {
                        "ebay_id": listing["ebay_id"],
                        "category": category,
                        "deal_type": "high_value_cheap",
                        "score": 85,
                        "estimated_market_price": round(avg, 2),
                        "suggested_action": f"'{kw}' listing at ${price:.2f} vs avg ${avg:.2f} — verify authenticity",
                    }
        return None

    def _check_auction_pressure(self, listing: dict, price: float) -> dict | None:
        end_date = listing.get("end_date")
        if not end_date:
            return None

        try:
            ends = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            now = datetime.utcnow().replace(tzinfo=ends.tzinfo)
            hours_left = (ends - now).total_seconds() / 3600
        except (ValueError, TypeError):
            return None

        if hours_left < 2 and hours_left > 0:
            avg = self.db.get_avg_price(listing["category"], days=30)
            if avg and price < avg * 0.7:
                return {
                    "ebay_id": listing["ebay_id"],
                    "category": listing["category"],
                    "deal_type": "auction_pressure",
                    "score": 75,
                    "estimated_market_price": round(avg, 2),
                    "suggested_action": f"Auction ends in {hours_left:.1f}h, price {((avg - price) / avg * 100):.0f}% below avg",
                }
        return None

    def scan_all_active(self, min_score: float = 60) -> list[dict]:
        """Scan all active listings for deals."""
        all_deals = []
        for listing in self.db.get_active_listings():
            deals = self.scan_listing(listing)
            for deal in deals:
                if deal["score"] >= min_score:
                    # Check if we already found this deal recently
                    existing = self.db.conn.execute(
                        """SELECT id FROM deals
                        WHERE ebay_id = ? AND deal_type = ? AND found_at > datetime('now', '-24 hours')""",
                        (deal["ebay_id"], deal["deal_type"]),
                    ).fetchone()
                    if not existing:
                        self.db.insert_deal(deal)
                        all_deals.append(deal)
        return all_deals
