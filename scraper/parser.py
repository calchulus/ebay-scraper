import logging
import re
from datetime import datetime

logger = logging.getLogger(__name__)

CONDITION_MAP = {
    "New": "New",
    "Like New": "Like New",
    "Very Good": "Very Good",
    "Good": "Good",
    "Acceptable": "Acceptable",
    "Used": "Used",
    "Refurbished": "Refurbished",
    "Open box": "Open box",
}


def parse_api_listing(item: dict, category: str, search_query: str) -> dict | None:
    """Parse an eBay Browse API item_summary into a normalized listing dict."""
    try:
        item_id = item.get("itemId")
        if not item_id:
            return None

        title = item.get("title", "").strip()
        if not title:
            return None

        price_info = item.get("price", {})
        price = float(price_info.get("value", 0))
        if price <= 0:
            return None

        shipping_options = item.get("shippingOptions", [])
        shipping_cost = 0.0
        for opt in shipping_options:
            ship_cost = opt.get("shippingCost", {})
            val = float(ship_cost.get("value", 0))
            if val > 0:
                shipping_cost = val
                break

        condition = item.get("condition", "")
        condition_text = item.get("conditionDescription", "")
        if condition_text:
            condition = condition_text

        seller = item.get("seller", {})
        seller_id = seller.get("username")
        seller_rating = None
        seller_feedback = None
        seller_info = seller.get("feedbackPercentage")
        if seller_info:
            match = re.search(r"([\d.]+)", str(seller_info))
            if match:
                seller_rating = float(match.group(1))

        feedback_score = seller.get("feedbackScore")
        if feedback_score:
            seller_feedback = int(feedback_score)

        image = item.get("thumbnailImages", [{}])[0] if item.get("thumbnailImages") else {}
        if not image:
            image = item.get("image", {})
        image_url = image.get("imageUrl")

        item_web_url = item.get("itemWebUrl", "")

        listing_date = item.get("itemCreationDate")

        return {
            "ebay_id": item_id,
            "title": title,
            "category": category,
            "price": price,
            "shipping_cost": shipping_cost,
            "condition": condition,
            "seller_id": seller_id,
            "seller_rating": seller_rating,
            "seller_feedback_count": seller_feedback,
            "listing_date": listing_date,
            "end_date": None,
            "image_url": image_url,
            "listing_url": item_web_url,
            "search_query": search_query,
        }
    except Exception as e:
        logger.warning("Failed to parse API listing: %s", e)
        return None


def parse_browser_listing(item: dict, category: str, search_query: str) -> dict | None:
    """Parse a browser-scraped listing dict into normalized format."""
    if not item.get("ebay_id") or not item.get("title"):
        return None

    price = float(item.get("price", 0))
    if price <= 0:
        return None

    return {
        "ebay_id": str(item["ebay_id"]),
        "title": item["title"].strip(),
        "category": category,
        "price": price,
        "shipping_cost": float(item.get("shipping_cost", 0)),
        "condition": item.get("condition"),
        "seller_id": None,
        "seller_rating": item.get("seller_rating"),
        "seller_feedback_count": None,
        "listing_date": None,
        "end_date": None,
        "image_url": item.get("image_url"),
        "listing_url": item.get("listing_url"),
        "search_query": search_query,
    }


def normalize_condition(raw: str) -> str:
    """Normalize condition string to standard values."""
    if not raw:
        return "Unknown"
    raw_lower = raw.lower().strip()
    for standard, _ in CONDITION_MAP.items():
        if standard.lower() in raw_lower:
            return standard
    return raw.strip()
