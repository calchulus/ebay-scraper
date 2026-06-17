import base64
import logging
import time
import requests

logger = logging.getLogger(__name__)


class EbayAPIClient:
    """eBay Browse API (OAuth client-credentials, no user auth needed)."""

    BASE_URL = "https://api.ebay.com"
    BROWSE_URL = f"{BASE_URL}/buy/browse/v1/item_summary/search"
    OAUTH_URL = f"{BASE_URL}/identity/v1/oauth2/token"

    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self._access_token = None
        self._token_expiry = 0
        self._request_interval = 0.5  # 2 req/sec
        self._last_request_time = 0

    def _get_access_token(self) -> str:
        if self._access_token and time.time() < self._token_expiry:
            return self._access_token

        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()

        resp = requests.post(
            self.OAUTH_URL,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": f"Basic {credentials}",
            },
            data={
                "grant_type": "client_credentials",
                "scope": "https://api.ebay.com/oauth/api_scope",
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        self._access_token = data["access_token"]
        self._token_expiry = time.time() + data["expires_in"] - 60
        logger.info("Obtained fresh eBay OAuth token, expires in %ds", data["expires_in"])
        return self._access_token

    def _throttle(self):
        elapsed = time.time() - self._last_request_time
        if elapsed < self._request_interval:
            time.sleep(self._request_interval - elapsed)
        self._last_request_time = time.time()

    def search(
        self,
        query: str,
        category_ids: list[str] = None,
        condition_ids: list[str] = None,
        max_price: float = None,
        free_shipping: bool = False,
        sort: str = "BestMatch",
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Search eBay Browse API. Returns raw API response."""
        self._throttle()
        token = self._get_access_token()

        params = {
            "q": query,
            "limit": min(limit, 200),
            "offset": offset,
            "sort": sort,
        }

        if category_ids:
            params["category_ids"] = ",".join(category_ids)
        if condition_ids:
            params["filter"] = ",".join(
                f"conditionIds:{{{cid}}}" for cid in condition_ids
            )
        if max_price:
            filter_parts = params.get("filter", [])
            price_filter = f"price:[0..{max_price}],priceCurrency:USD"
            if isinstance(filter_parts, list):
                filter_parts.append(price_filter)
            else:
                filter_parts = [filter_parts, price_filter] if filter_parts else [price_filter]
            params["filter"] = ",".join(filter_parts)
        if free_shipping:
            filter_parts = params.get("filter", [])
            if isinstance(filter_parts, list):
                filter_parts.append("shippingOptions:{EXPRESS|FREE_STANDARD}")
            params["filter"] = ",".join(filter_parts)

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            "X-EBAY-C-ENDUSERCTX": "affiliateCampaignId=<eBayCampaignId>",
        }

        resp = requests.get(self.BROWSE_URL, params=params, headers=headers, timeout=15)

        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 60))
            logger.warning("Rate limited. Retry after %ds", retry_after)
            raise RateLimitError(retry_after)

        resp.raise_for_status()
        return resp.json()

    def search_all(
        self,
        query: str,
        category_ids: list[str] = None,
        condition_ids: list[str] = None,
        max_price: float = None,
        sort: str = "BestMatch",
        max_results: int = 500,
    ) -> list[dict]:
        """Paginate through all results up to max_results."""
        all_items = []
        offset = 0
        page_size = 50

        while len(all_items) < max_results:
            remaining = max_results - len(all_items)
            data = self.search(
                query=query,
                category_ids=category_ids,
                condition_ids=condition_ids,
                max_price=max_price,
                sort=sort,
                limit=min(page_size, remaining),
                offset=offset,
            )
            items = data.get("itemSummaries", [])
            if not items:
                break
            all_items.extend(items)
            offset += len(items)

            total = data.get("total", 0)
            if offset >= total:
                break

        return all_items


class RateLimitError(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__(f"Rate limited, retry after {retry_after}s")
