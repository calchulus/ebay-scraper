import logging
import time
import requests

logger = logging.getLogger(__name__)

SUBREDDITS = ["hardwareswap", "GameSale", "buildapcsales"]


class RedditClient:
    """Reddit API — r/hardwareswap, r/GameSale, r/buildapcsales deal monitoring."""

    BASE_URL = "https://www.reddit.com"
    HEADERS = {
        "User-Agent": "ebay-scraper/1.0 (price monitor)",
    }

    def __init__(self):
        self._request_interval = 2.0
        self._last_request = 0

    def _throttle(self):
        elapsed = time.time() - self._last_request
        if elapsed < self._request_interval:
            time.sleep(self._request_interval - elapsed)
        self._last_request = time.time()

    def _get(self, endpoint: str, params: dict = None) -> dict | None:
        self._throttle()
        url = f"{self.BASE_URL}{endpoint}.json"
        if params is None:
            params = {}
        params.setdefault("limit", 100)
        params.setdefault("raw_json", 1)

        try:
            resp = requests.get(url, params=params, headers=self.HEADERS, timeout=15)
            if resp.status_code == 429:
                logger.warning("Reddit rate limited, waiting 60s")
                time.sleep(60)
                resp = requests.get(url, params=params, headers=self.HEADERS, timeout=15)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error("Reddit API error: %s", e)
            return None

    def get_subreddit_posts(
        self,
        subreddit: str,
        sort: str = "new",
        time_filter: str = "day",
        limit: int = 100,
    ) -> list[dict]:
        """Get posts from a subreddit."""
        data = self._get(f"/r/{subreddit}/{sort}", {
            "t": time_filter,
            "limit": limit,
        })
        if not data:
            return []

        posts = []
        children = data.get("data", {}).get("children", [])
        for child in children:
            post = child.get("data", {})
            if post.get("stickied"):
                continue

            price = self._extract_price(post.get("title", "") + " " + post.get("selftext", ""))

            posts.append({
                "source": "reddit",
                "source_id": post.get("id", ""),
                "subreddit": subreddit,
                "title": post.get("title", ""),
                "author": post.get("author", ""),
                "url": f"https://reddit.com{post.get('permalink', '')}",
                "created_utc": post.get("created_utc"),
                "score": post.get("score", 0),
                "num_comments": post.get("num_comments", 0),
                "selftext": post.get("selftext", "")[:500],
                "price_extracted": price,
                "flair": post.get("link_flair_text", ""),
            })
        return posts

    def search_posts(
        self,
        subreddit: str,
        query: str,
        sort: str = "new",
        time_filter: str = "week",
        limit: int = 50,
    ) -> list[dict]:
        """Search within a subreddit."""
        data = self._get(f"/r/{subreddit}/search.json", {
            "q": query,
            "sort": sort,
            "t": time_filter,
            "limit": limit,
            "restrict_sr": "true",
        })
        if not data:
            return []

        posts = []
        children = data.get("data", {}).get("children", [])
        for child in children:
            post = child.get("data", {})
            price = self._extract_price(post.get("title", "") + " " + post.get("selftext", ""))

            posts.append({
                "source": "reddit",
                "source_id": post.get("id", ""),
                "subreddit": subreddit,
                "title": post.get("title", ""),
                "author": post.get("author", ""),
                "url": f"https://reddit.com{post.get('permalink', '')}",
                "created_utc": post.get("created_utc"),
                "score": post.get("score", 0),
                "num_comments": post.get("num_comments", 0),
                "selftext": post.get("selftext", "")[:500],
                "price_extracted": price,
                "flair": post.get("link_flair_text", ""),
            })
        return posts

    def find_gpu_deals(self, keywords: list[str] = None) -> list[dict]:
        """Find GPU deals across r/hardwareswap and r/buildapcsales."""
        if keywords is None:
            keywords = ["rtx 5090", "rtx 5080", "rtx 4090", "rx 9070", "4080", "5070"]

        all_posts = []
        for sub in ["hardwareswap", "buildapcsales"]:
            for kw in keywords:
                posts = self.search_posts(sub, kw, time_filter="day")
                for p in posts:
                    if p["price_extracted"]:
                        all_posts.append(p)

        all_posts.sort(key=lambda x: x.get("price_extracted", float("inf")))
        return all_posts

    def find_retro_game_deals(self, keywords: list[str] = None) -> list[dict]:
        """Find retro game deals on r/GameSale."""
        if keywords is None:
            keywords = ["gameboy", "n64", "ps1", "ps2", "snes", "nes", "gamecube", "dreamcast"]

        all_posts = []
        for kw in keywords:
            posts = self.search_posts("GameSale", kw, time_filter="day")
            all_posts.extend(posts)

        return all_posts

    @staticmethod
    def _extract_price(text: str) -> float | None:
        """Extract price from post title/text. Looks for common patterns."""
        import re
        patterns = [
            r"\$(\d+(?:\.\d{2})?)",          # $150, $150.00
            r"(\d+(?:\.\d{2})?)\s*(?:obo|firm|shipped)",  # 150 obo, 150 firm
            r"[Ff]or\s+\$?(\d+(?:\.\d{2})?)",  # for $150, for 150
            r"[Ss]elling\s+.*?\$?(\d+(?:\.\d{2})?)",  # selling ... 150
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                try:
                    price = float(match.group(1))
                    if 1 <= price <= 10000:
                        return price
                except ValueError:
                    continue
        return None

    def search_batch(self, subreddit: str, queries: list[str]) -> list[dict]:
        """Search multiple queries in a subreddit."""
        results = []
        for q in queries:
            posts = self.search_posts(subreddit, q)
            results.extend(posts)
        return results
