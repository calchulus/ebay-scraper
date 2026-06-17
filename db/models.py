from datetime import datetime, timedelta
from pathlib import Path
import sqlite3


class Database:
    def __init__(self, db_path: str = "data/ebay_scraper.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript(SCHEMA_SQL)

    def close(self):
        self.conn.close()

    def upsert_listing(self, listing: dict) -> bool:
        """Insert or update a listing. Returns True if new listing."""
        existing = self.conn.execute(
            "SELECT id, price FROM listings WHERE ebay_id = ?",
            (listing["ebay_id"],),
        ).fetchone()

        if existing:
            self.conn.execute(
                """UPDATE listings SET
                    title=?, price=?, shipping_cost=?, total_cost=?,
                    condition=?, seller_id=?, seller_rating=?,
                    seller_feedback_count=?, listing_date=?, end_date=?,
                    image_url=?, listing_url=?, last_seen=datetime('now'),
                    is_active=1
                WHERE ebay_id=?""",
                (
                    listing["title"], listing["price"], listing["shipping_cost"],
                    listing["price"] + listing["shipping_cost"],
                    listing.get("condition"), listing.get("seller_id"),
                    listing.get("seller_rating"), listing.get("seller_feedback_count"),
                    listing.get("listing_date"), listing.get("end_date"),
                    listing.get("image_url"), listing.get("listing_url"),
                    listing["ebay_id"],
                ),
            )
            if existing["price"] != listing["price"]:
                self.conn.execute(
                    "INSERT INTO price_history (ebay_id, price, shipping_cost) VALUES (?, ?, ?)",
                    (listing["ebay_id"], listing["price"], listing["shipping_cost"]),
                )
            self.conn.commit()
            return False
        else:
            self.conn.execute(
                """INSERT INTO listings
                    (ebay_id, title, category, price, shipping_cost, total_cost,
                     condition, seller_id, seller_rating, seller_feedback_count,
                     listing_date, end_date, image_url, listing_url, search_query)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    listing["ebay_id"], listing["title"], listing["category"],
                    listing["price"], listing["shipping_cost"],
                    listing["price"] + listing["shipping_cost"],
                    listing.get("condition"), listing.get("seller_id"),
                    listing.get("seller_rating"), listing.get("seller_feedback_count"),
                    listing.get("listing_date"), listing.get("end_date"),
                    listing.get("image_url"), listing.get("listing_url"),
                    listing.get("search_query"),
                ),
            )
            self.conn.execute(
                "INSERT INTO price_history (ebay_id, price, shipping_cost) VALUES (?, ?, ?)",
                (listing["ebay_id"], listing["price"], listing["shipping_cost"]),
            )
            self.conn.commit()
            return True

    def deactivate_stale(self, hours: int = 48):
        cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
        self.conn.execute(
            "UPDATE listings SET is_active = 0 WHERE last_seen < ? AND is_active = 1",
            (cutoff,),
        )
        self.conn.commit()

    def get_active_listings(self, category: str = None) -> list[dict]:
        query = "SELECT * FROM listings WHERE is_active = 1"
        params = []
        if category:
            query += " AND category = ?"
            params.append(category)
        query += " ORDER BY total_cost ASC"
        return [dict(row) for row in self.conn.execute(query, params).fetchall()]

    def get_price_history(self, ebay_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM price_history WHERE ebay_id = ? ORDER BY recorded_at ASC",
            (ebay_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_avg_price(self, category: str, title_keywords: str = None, days: int = 30) -> float | None:
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        query = """SELECT AVG(price) FROM listings
                   WHERE category = ? AND is_active = 1 AND first_seen >= ?"""
        params = [category, cutoff]
        if title_keywords:
            query += " AND title LIKE ?"
            params.append(f"%{title_keywords}%")
        result = self.conn.execute(query, params).fetchone()
        return result[0] if result and result[0] else None

    def log_search_run(self, category: str, query: str, method: str, listings_found: int, error: str = None):
        self.conn.execute(
            """INSERT INTO search_runs (category, query, method, listings_found, completed_at, error)
            VALUES (?, ?, ?, ?, datetime('now'), ?)""",
            (category, query, method, listings_found, error),
        )
        self.conn.commit()

    def insert_deal(self, deal: dict):
        self.conn.execute(
            """INSERT INTO deals (ebay_id, category, deal_type, score, estimated_market_price, suggested_action)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (
                deal["ebay_id"], deal["category"], deal["deal_type"],
                deal["score"], deal.get("estimated_market_price"),
                deal.get("suggested_action"),
            ),
        )
        self.conn.commit()

    def get_unnotified_deals(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT d.*, l.title, l.listing_url FROM deals d JOIN listings l ON d.ebay_id = l.ebay_id WHERE d.notified = 0 ORDER BY d.score DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_deal_notified(self, deal_id: int):
        self.conn.execute("UPDATE deals SET notified = 1 WHERE id = ?", (deal_id,))
        self.conn.commit()

    def upsert_market_baseline(self, baseline: dict):
        """Store a Terapeak market baseline. Updates if query+days combo exists within 24h."""
        existing = self.conn.execute(
            """SELECT id FROM market_baselines
            WHERE query = ? AND days = ? AND fetched_at > datetime('now', '-24 hours')""",
            (baseline["query"], baseline.get("days", 90)),
        ).fetchone()

        if existing:
            self.conn.execute(
                """UPDATE market_baselines SET
                    avg_sold_price=?, median_price=?, total_sold=?,
                    sell_through_rate=?, active_listings=?, total_listings=?,
                    price_min=?, price_max=?, total_revenue=?,
                    fetched_at=datetime('now')
                WHERE id=?""",
                (
                    baseline.get("avg_sold_price"), baseline.get("median_price"),
                    baseline.get("total_sold"), baseline.get("sell_through_rate"),
                    baseline.get("active_listings"), baseline.get("total_listings"),
                    baseline.get("price_min"), baseline.get("price_max"),
                    baseline.get("total_revenue"), existing["id"],
                ),
            )
        else:
            self.conn.execute(
                """INSERT INTO market_baselines
                    (query, avg_sold_price, median_price, total_sold, sell_through_rate,
                     active_listings, total_listings, price_min, price_max, total_revenue,
                     source, days)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    baseline["query"], baseline.get("avg_sold_price"),
                    baseline.get("median_price"), baseline.get("total_sold"),
                    baseline.get("sell_through_rate"), baseline.get("active_listings"),
                    baseline.get("total_listings"), baseline.get("price_min"),
                    baseline.get("price_max"), baseline.get("total_revenue"),
                    baseline.get("source", "terapeak"), baseline.get("days", 90),
                ),
            )
        self.conn.commit()

    def get_market_baseline(self, query: str, max_age_hours: int = 24) -> dict | None:
        """Get cached market baseline for a query. Returns None if stale or missing."""
        row = self.conn.execute(
            """SELECT * FROM market_baselines
            WHERE query = ? AND fetched_at > datetime('now', ?)
            ORDER BY fetched_at DESC LIMIT 1""",
            (query, f"-{max_age_hours} hours"),
        ).fetchone()
        return dict(row) if row else None

    def get_listing_count(self, category: str = None) -> int:
        query = "SELECT COUNT(*) FROM listings WHERE is_active = 1"
        params = []
        if category:
            query += " AND category = ?"
            params.append(category)
        return self.conn.execute(query, params).fetchone()[0]


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ebay_id TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    price REAL,
    shipping_cost REAL DEFAULT 0,
    total_cost REAL GENERATED ALWAYS AS (price + shipping_cost) STORED,
    condition TEXT,
    seller_id TEXT,
    seller_rating REAL,
    seller_feedback_count INTEGER,
    listing_date TEXT,
    end_date TEXT,
    image_url TEXT,
    listing_url TEXT,
    search_query TEXT,
    first_seen TEXT DEFAULT (datetime('now')),
    last_seen TEXT DEFAULT (datetime('now')),
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ebay_id TEXT NOT NULL,
    price REAL NOT NULL,
    shipping_cost REAL,
    recorded_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ebay_id TEXT NOT NULL,
    category TEXT NOT NULL,
    deal_type TEXT,
    score REAL,
    estimated_market_price REAL,
    suggested_action TEXT,
    found_at TEXT DEFAULT (datetime('now')),
    notified INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS market_baselines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    avg_sold_price REAL,
    median_price REAL,
    total_sold INTEGER,
    sell_through_rate REAL,
    active_listings INTEGER,
    total_listings INTEGER,
    price_min REAL,
    price_max REAL,
    total_revenue REAL,
    source TEXT DEFAULT 'terapeak',
    days INTEGER DEFAULT 90,
    fetched_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS search_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    query TEXT NOT NULL,
    listings_found INTEGER,
    method TEXT,
    started_at TEXT DEFAULT (datetime('now')),
    completed_at TEXT,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_market_baselines_query ON market_baselines(query);
CREATE INDEX IF NOT EXISTS idx_market_baselines_fetched ON market_baselines(fetched_at);

CREATE INDEX IF NOT EXISTS idx_listings_category ON listings(category);
CREATE INDEX IF NOT EXISTS idx_listings_active ON listings(is_active);
CREATE INDEX IF NOT EXISTS idx_listings_ebay_id ON listings(ebay_id);
CREATE INDEX IF NOT EXISTS idx_price_history_ebay_id ON price_history(ebay_id);
CREATE INDEX IF NOT EXISTS idx_price_history_date ON price_history(recorded_at);
CREATE INDEX IF NOT EXISTS idx_deals_category ON deals(category);
CREATE INDEX IF NOT EXISTS idx_deals_notified ON deals(notified);
CREATE INDEX IF NOT EXISTS idx_search_runs_category ON search_runs(category);
"""
