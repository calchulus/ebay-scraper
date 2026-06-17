#!/usr/bin/env python3
"""eBay Scraper CLI — scrape, scan, search, and report on eBay listings."""

import argparse
import logging
import sys

from db.models import Database
from scraper.scheduler import ScraperScheduler
from scraper.terapeak import TerapeakScraper
from alerts.deal_finder import DealFinder


def setup_logging(level: str = "INFO", log_file: str = None):
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    handlers = [logging.StreamHandler()]
    if log_file:
        handlers.append(logging.FileHandler(log_file))
    logging.basicConfig(level=getattr(logging, level), format=fmt, handlers=handlers)


def cmd_scrape(args, scheduler: ScraperScheduler):
    """Scrape listings for one or all categories."""
    if args.category:
        result = scheduler.run_category(args.category, force_full=args.full)
        print(f"\nResult: {result}")
    else:
        results = scheduler.run_all(force_full=args.full)
        for cat, res in results.items():
            print(f"\n{cat}: {res}")


def cmd_scan(args, scheduler: ScraperScheduler):
    """Scan existing listings for deals."""
    db = scheduler.db
    deal_finder = DealFinder(db)
    deals = deal_finder.scan_all_active(min_score=args.min_score)

    if not deals:
        print("No deals found above threshold.")
        return

    print(f"\nFound {len(deals)} deals:\n")
    for d in sorted(deals, key=lambda x: -x["score"]):
        score_bar = "█" * int(d["score"] / 10) + "░" * (10 - int(d["score"] / 10))
        print(f"  [{score_bar}] {d['score']:.0f} | {d['deal_type']:20s} | {d['category']}")
        print(f"    {d['suggested_action']}")
        listing = db.conn.execute(
            "SELECT title, listing_url FROM listings WHERE ebay_id = ?",
            (d["ebay_id"],),
        ).fetchone()
        if listing:
            print(f"    {listing[0]}")
            print(f"    {listing[1]}")
        print()


def cmd_search(args, scheduler: ScraperScheduler):
    """Run a one-off search."""
    listings = scheduler._search(args.query, {
        "filters": {"max_price": args.max_price},
        "sort": args.sort,
        "label": "custom",
    })

    if not listings:
        print("No results found.")
        return

    print(f"\nFound {len(listings)} listings:\n")
    for item in listings[:args.limit]:
        total = item["price"] + item.get("shipping_cost", 0)
        print(f"  ${total:>8.2f}  {item['title'][:70]}")
        if item.get("listing_url"):
            print(f"           {item['listing_url']}")
        print()


def cmd_list(args, scheduler: ScraperScheduler):
    """List active listings from DB."""
    listings = scheduler.db.get_active_listings(args.category)
    if not listings:
        print("No active listings found.")
        return

    print(f"\n{len(listings)} active listings" + (f" in {args.category}" if args.category else "") + ":\n")
    for item in listings[:args.limit]:
        total = item["price"] + item.get("shipping_cost", 0)
        print(f"  ${total:>8.2f}  [{item['category']:15s}] {item['title'][:60]}")
    print()


def cmd_deals(args, scheduler: ScraperScheduler):
    """Show unnotified deals."""
    deals = scheduler.db.get_unnotified_deals()
    if not deals:
        print("No pending deals.")
        return

    print(f"\n{len(deals)} pending deals:\n")
    for d in deals:
        score_bar = "█" * int(d["score"] / 10) + "░" * (10 - int(d["score"] / 10))
        print(f"  [{score_bar}] {d['score']:.0f} | {d['deal_type']} | {d['category']}")
        print(f"    {d.get('title', 'N/A')}")
        print(f"    {d.get('listing_url', 'N/A')}")
        print()


def cmd_stats(args, scheduler: ScraperScheduler):
    """Show scraper statistics."""
    db = scheduler.db
    cats = scheduler.searches["categories"].keys()

    print("\n=== Scraper Stats ===\n")
    for cat in cats:
        count = db.get_listing_count(cat)
        label = scheduler.searches["categories"][cat].get("label", cat)
        print(f"  {label:30s}  {count:>5d} active listings")

    total = db.get_listing_count()
    print(f"\n  {'TOTAL':30s}  {total:>5d} active listings")

    # Baselines by source
    sources = db.conn.execute(
        "SELECT source, COUNT(*), MIN(fetched_at), MAX(fetched_at) FROM market_baselines GROUP BY source"
    ).fetchall()
    if sources:
        print("\n  Market Baselines:")
        for s in sources:
            print(f"    {s[0]:20s}  {s[1]:>5d} cached (oldest: {s[2]}, newest: {s[3]})")

    # Recent search runs
    runs = db.conn.execute(
        """SELECT category, query, listings_found, method, started_at
        FROM search_runs ORDER BY started_at DESC LIMIT 10"""
    ).fetchall()

    if runs:
        print("\n\nRecent Search Runs:")
        print(f"  {'Category':15s} {'Query':25s} {'Found':>6s} {'Method':8s} {'When'}")
        print(f"  {'-'*15} {'-'*25} {'-'*6} {'-'*8} {'-'*20}")
        for r in runs:
            print(f"  {r[0]:15s} {r[1]:25s} {r[2]:>6d} {r[3]:8s} {r[4]}")


def cmd_login(args, scheduler: ScraperScheduler):
    """Authenticate with eBay for Terapeak access."""
    terapeak = scheduler.terapeak
    success = terapeak.authenticate_sync(args.email, args.password)
    if success:
        print("Authenticated successfully. Terapeak data is now available.")
    else:
        print("Authentication failed. Check your credentials.")
        print("You can also manually log in via browser and try again — cookies may persist.")


def cmd_terapeak(args, scheduler: ScraperScheduler):
    """Terapeak sold-price operations."""
    if args.tp_command == "lookup":
        terapeak = scheduler.terapeak
        if not terapeak._authenticated:
            print("Not authenticated. Run: python main.py login --email YOU --password PASS")
            return
        result = terapeak.lookup_sold_price_sync(args.query, args.days)
        if result:
            print(f"\nTerapeak: '{args.query}' (last {args.days} days)\n")
            print(f"  Avg sold price:   ${result.get('avg_sold_price', 0):>10.2f}")
            print(f"  Median price:     ${result.get('median_price', 0):>10.2f}")
            print(f"  Total sold:       {result.get('total_sold', 0):>10d}")
            print(f"  Sell-through:     {result.get('sell_through_rate', 0):>9.1f}%")
            print(f"  Active listings:  {result.get('active_listings', 0):>10d}")
            print(f"  Price range:      ${result.get('price_min', 0):.2f} — ${result.get('price_max', 0):.2f}")
            print(f"  Total revenue:    ${result.get('total_revenue', 0):>10.2f}")
            # Cache it
            scheduler.db.upsert_market_baseline(result)
            print(f"\n  (Cached to market_baselines)")
        else:
            print("No data found. Try a different query or check your Terapeak access.")

    elif args.tp_command == "refresh":
        results = scheduler.refresh_terapeak(args.category, args.days)
        print(f"\nRefreshed {len(results)} Terapeak baselines.")
        for query, data in results.items():
            print(f"  {query}: avg=${data.get('avg_sold_price', 0):.2f}, sold={data.get('total_sold', 0)}")

    elif args.tp_command == "baselines":
        rows = scheduler.db.conn.execute(
            "SELECT * FROM market_baselines ORDER BY fetched_at DESC LIMIT ?",
            (args.limit,),
        ).fetchall()
        if not rows:
            print("No cached baselines. Run: python main.py terapeak refresh")
            return
        print(f"\n{len(rows)} cached baselines:\n")
        print(f"  {'Query':30s} {'Avg Price':>10s} {'Sold':>8s} {'S/T':>6s} {'Fetched'}")
        print(f"  {'-'*30} {'-'*10} {'-'*8} {'-'*6} {'-'*20}")
        for r in rows:
            print(f"  {r['query']:30s} ${r['avg_sold_price'] or 0:>9.2f} {r['total_sold'] or 0:>8d} {r['sell_through_rate'] or 0:>5.1f}% {r['fetched_at']}")

    else:
        print("Specify: lookup, refresh, or baselines")


def cmd_pricecharting(args, scheduler: ScraperScheduler):
    """PriceCharting price lookups."""
    if args.pcg_command == "lookup":
        results = scheduler.pricecharting.search(args.query, args.limit)
        if not results:
            print("No results found.")
            return
        print(f"\nPriceCharting: '{args.query}'\n")
        for item in results:
            print(f"  {item['name']} ({item['console']})")
            if item.get("loose_price"):
                print(f"    Loose:    ${item['loose_price']:>8.2f}")
            if item.get("cib_price"):
                print(f"    CIB:      ${item['cib_price']:>8.2f}")
            if item.get("new_price"):
                print(f"    New:      ${item['new_price']:>8.2f}")
            if item.get("graded_price"):
                print(f"    Graded:   ${item['graded_price']:>8.2f}")
            if item.get("sales_volume"):
                print(f"    Volume:   {item['sales_volume']:>8d} sales")
            print()

    elif args.pcg_command == "refresh":
        results = scheduler.refresh_pricecharting(args.category)
        print(f"\nRefreshed {len(results)} PriceCharting baselines.")
        for query, data in results.items():
            print(f"  {query}: ${data.get('avg_sold_price', 0):.2f}")

    else:
        print("Specify: lookup or refresh")


def cmd_tcgplayer(args, scheduler: ScraperScheduler):
    """TCGPlayer card price lookups."""
    if args.tcg_command == "lookup":
        result = scheduler.tcgplayer.get_prices(args.query, args.category)
        if not result:
            print("No results found.")
            return
        print(f"\nTCGPlayer: '{args.query}' ({args.category})\n")
        print(f"  {result.get('name', 'N/A')}")
        print(f"  Set: {result.get('set_name', 'N/A')}")
        if result.get("market_price"):
            print(f"  Market Price:  ${result['market_price']:>8.2f}")
        if result.get("low_price"):
            print(f"  Lowest:        ${result['low_price']:>8.2f}")
        if result.get("lowest_listing"):
            print(f"  Lowest Listed: ${result['lowest_listing']:>8.2f}")
        if result.get("total_listings"):
            print(f"  Total Listings: {result['total_listings']:>7d}")
        print()

    elif args.tcg_command == "refresh":
        results = scheduler.refresh_tcgplayer(args.category)
        print(f"\nRefreshed {len(results)} TCGPlayer baselines.")
        for query, data in results.items():
            print(f"  {query}: market=${data.get('avg_sold_price', 0):.2f}")

    else:
        print("Specify: lookup or refresh")


def cmd_reddit(args, scheduler: ScraperScheduler):
    """Reddit deal monitoring."""
    if args.reddit_command == "search":
        posts = scheduler.reddit.search_posts(args.subreddit, args.query, limit=args.limit)
        if not posts:
            print("No posts found.")
            return
        print(f"\nReddit r/{args.subreddit}: '{args.query}'\n")
        for post in posts:
            price_str = f"${post['price_extracted']:.2f}" if post.get("price_extracted") else "no price"
            print(f"  [{post['score']:>3d} pts] {post['title'][:60]}")
            print(f"           {price_str} | u/{post['author']} | {post['url']}")
            print()

    elif args.reddit_command == "scan":
        if args.category == "gpus" or not args.category:
            posts = scheduler.reddit.find_gpu_deals()
            print(f"\nGPU Deals from Reddit:\n")
            for post in posts[:20]:
                print(f"  ${post.get('price_extracted', 0):>8.2f}  r/{post['subreddit']} | {post['title'][:55]}")
                print(f"           {post['url']}")
                print()
        if args.category == "retro_games" or not args.category:
            posts = scheduler.reddit.find_retro_game_deals()
            print(f"\nRetro Game Deals from Reddit:\n")
            for post in posts[:20]:
                print(f"  r/{post['subreddit']:15s}  {post['title'][:55]}")
                print(f"           {post['url']}")
                print()

    elif args.reddit_command == "refresh":
        results = scheduler.refresh_reddit(args.category)
        print(f"\nImported {len(results)} Reddit listings.")

    else:
        print("Specify: search, scan, or refresh")


def cmd_pcpartpicker(args, scheduler: ScraperScheduler):
    """PCPartPicker component lookups."""
    if args.ppc_command == "search":
        items = scheduler.pcpartpicker.search_category(args.category, args.query)
        if not items:
            print("No results found.")
            return
        print(f"\nPCPartPicker {args.category.upper()}s" + (f" matching '{args.query}'" if args.query else "") + ":\n")
        for item in items[:args.limit]:
            price_str = f"${item['price']:>8.2f}" if item.get("price") else "    N/A"
            rating_str = f" ({item['rating']:.1f}★)" if item.get("rating") else ""
            print(f"  {price_str}  {item['name'][:55]}{rating_str}")
            if item.get("url"):
                print(f"           {item['url']}")
            print()

    elif args.ppc_command == "gpus":
        items = scheduler.pcpartpicker.get_gpu_prices()
        print(f"\nGPU Prices from PCPartPicker:\n")
        for item in items[:args.limit]:
            price_str = f"${item['price']:>8.2f}" if item.get("price") else "    N/A"
            print(f"  {price_str}  {item['name'][:55]}")
        print()

    elif args.ppc_command == "refresh":
        results = scheduler.refresh_pcpartpicker(args.category)
        print(f"\nRefreshed {len(results)} PCPartPicker baselines.")

    else:
        print("Specify: search, gpus, or refresh")


def cmd_prices(args, scheduler: ScraperScheduler):
    """Aggregate prices across all sources."""
    print(f"\nPrice Lookup: '{args.query}'\n")
    found_any = False

    # eBay
    print("  eBay (active listings):")
    listings = scheduler._search(args.query, {
        "filters": {"max_price": 5000},
        "sort": "PricePlusShippingLowest",
        "label": args.category or "custom",
    })
    if listings:
        prices = [l["price"] + l.get("shipping_cost", 0) for l in listings if l["price"] > 0]
        if prices:
            print(f"    {len(prices)} listings, lowest ${min(prices):.2f}, avg ${sum(prices)/len(prices):.2f}")
            found_any = True
        else:
            print(f"    {len(listings)} listings, no price data")
    else:
        print("    No results")
    print()

    # PriceCharting
    pcg = scheduler.pricecharting.get_prices(args.query)
    if pcg:
        print("  PriceCharting (sold data):")
        if pcg.get("loose_price"):
            print(f"    Loose: ${pcg['loose_price']:.2f}")
        if pcg.get("cib_price"):
            print(f"    CIB:   ${pcg['cib_price']:.2f}")
        if pcg.get("new_price"):
            print(f"    New:   ${pcg['new_price']:.2f}")
        found_any = True
        print()

    # TCGPlayer (for cards)
    if args.category in ("mtg_cards", "pokemon_cards"):
        tcg_cat = "magic" if args.category == "mtg_cards" else "pokemon"
        tcg = scheduler.tcgplayer.get_prices(args.query, tcg_cat)
        if tcg:
            print("  TCGPlayer (market prices):")
            if tcg.get("market_price"):
                print(f"    Market: ${tcg['market_price']:.2f}")
            if tcg.get("low_price"):
                print(f"    Low:    ${tcg['low_price']:.2f}")
            found_any = True
            print()

    # Cached baselines
    baseline = scheduler.db.get_market_baseline(args.query)
    if baseline:
        print(f"  Cached Baseline ({baseline.get('source', 'unknown')}):")
        print(f"    Price: ${baseline.get('avg_sold_price', 0):.2f}")
        print(f"    Updated: {baseline.get('fetched_at', 'N/A')}")
        found_any = True
        print()

    if not found_any:
        print("  No price data found from any source.")


def main():
    parser = argparse.ArgumentParser(description="eBay Scraper")
    parser.add_argument("--settings", default="config/settings.yaml", help="Settings YAML path")
    parser.add_argument("--searches", default="config/searches.yaml", help="Searches YAML path")

    sub = parser.add_subparsers(dest="command")

    # scrape
    p_scrape = sub.add_parser("scrape", help="Scrape eBay listings")
    p_scrape.add_argument("-c", "--category", help="Category to scrape (default: all)")
    p_scrape.add_argument("--full", action="store_true", help="Force full refresh")

    # scan
    p_scan = sub.add_parser("scan", help="Scan for deals")
    p_scan.add_argument("--min-score", type=float, default=60, help="Min deal score (0-100)")

    # search
    p_search = sub.add_parser("search", help="One-off search")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--max-price", type=float, help="Max price filter")
    p_search.add_argument("--sort", default="BestMatch", help="Sort order")
    p_search.add_argument("--limit", type=int, default=20, help="Max results")

    # list
    p_list = sub.add_parser("list", help="List active listings from DB")
    p_list.add_argument("-c", "--category", help="Filter by category")
    p_list.add_argument("--limit", type=int, default=30, help="Max results")

    # deals
    p_deals = sub.add_parser("deals", help="Show pending deals")

    # stats
    p_stats = sub.add_parser("stats", help="Show scraper statistics")

    # login
    p_login = sub.add_parser("login", help="Authenticate with eBay (for Terapeak)")
    p_login.add_argument("--email", help="eBay email/username")
    p_login.add_argument("--password", help="eBay password")

    # terapeak
    p_terapeak = sub.add_parser("terapeak", help="Terapeak sold-price operations")
    tp_sub = p_terapeak.add_subparsers(dest="tp_command")

    tp_lookup = tp_sub.add_parser("lookup", help="Look up sold prices for a query")
    tp_lookup.add_argument("query", help="Search query")
    tp_lookup.add_argument("--days", type=int, default=90, help="Days of history")

    tp_refresh = tp_sub.add_parser("refresh", help="Refresh baselines for all categories")
    tp_refresh.add_argument("-c", "--category", help="Single category to refresh")
    tp_refresh.add_argument("--days", type=int, default=90, help="Days of history")

    tp_baselines = tp_sub.add_parser("baselines", help="Show cached baselines")
    tp_baselines.add_argument("--limit", type=int, default=20, help="Max results")

    # pricecharting
    p_pcg = sub.add_parser("pricecharting", help="PriceCharting price lookups")
    pcg_sub = p_pcg.add_subparsers(dest="pcg_command")

    pcg_lookup = pcg_sub.add_parser("lookup", help="Look up game/card prices")
    pcg_lookup.add_argument("query", help="Search query")
    pcg_lookup.add_argument("--limit", type=int, default=5, help="Max results")

    pcg_refresh = pcg_sub.add_parser("refresh", help="Refresh baselines for categories")
    pcg_refresh.add_argument("-c", "--category", help="Single category")

    # tcgplayer
    p_tcg = sub.add_parser("tcgplayer", help="TCGPlayer card price lookups")
    tcg_sub = p_tcg.add_subparsers(dest="tcg_command")

    tcg_lookup = tcg_sub.add_parser("lookup", help="Look up card prices")
    tcg_lookup.add_argument("query", help="Card name")
    tcg_lookup.add_argument("--category", default="magic", choices=["magic", "pokemon", "yugioh"])

    tcg_refresh = tcg_sub.add_parser("refresh", help="Refresh card baselines")
    tcg_refresh.add_argument("-c", "--category", help="Single category")

    # reddit
    p_reddit = sub.add_parser("reddit", help="Reddit deal monitoring")
    reddit_sub = p_reddit.add_subparsers(dest="reddit_command")

    reddit_search = reddit_sub.add_parser("search", help="Search subreddit for deals")
    reddit_search.add_argument("subreddit", help="Subreddit name")
    reddit_search.add_argument("query", help="Search query")
    reddit_search.add_argument("--limit", type=int, default=20, help="Max results")

    reddit_scan = reddit_sub.add_parser("scan", help="Scan for GPU/game deals")
    reddit_scan.add_argument("--category", help="Category: gpus, retro_games, etc.")

    reddit_refresh = reddit_sub.add_parser("refresh", help="Import Reddit deals as listings")
    reddit_refresh.add_argument("-c", "--category", help="Single category")

    # pcpartpicker
    p_ppc = sub.add_parser("pcpartpicker", help="PCPartPicker component lookups")
    ppc_sub = p_ppc.add_subparsers(dest="ppc_command")

    ppc_search = ppc_sub.add_parser("search", help="Search for components")
    ppc_search.add_argument("category", choices=["gpu", "cpu", "motherboard", "ram", "ssd", "psu", "case", "cooler"])
    ppc_search.add_argument("--query", help="Filter query")
    ppc_search.add_argument("--limit", type=int, default=20, help="Max results")

    ppc_gpus = ppc_sub.add_parser("gpus", help="Get GPU prices")
    ppc_gpus.add_argument("--limit", type=int, default=20, help="Max results")

    ppc_refresh = ppc_sub.add_parser("refresh", help="Refresh component baselines")
    ppc_refresh.add_argument("-c", "--category", help="Single category")

    # prices (aggregated)
    p_prices = sub.add_parser("prices", help="Aggregate prices across all sources")
    p_prices.add_argument("query", help="Search query")
    p_prices.add_argument("--category", help="Category for context")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    setup_logging(level="INFO")

    scheduler = ScraperScheduler(args.settings, args.searches)
    try:
        commands = {
            "scrape": cmd_scrape,
            "scan": cmd_scan,
            "search": cmd_search,
            "list": cmd_list,
            "deals": cmd_deals,
            "stats": cmd_stats,
            "login": cmd_login,
            "terapeak": cmd_terapeak,
            "pricecharting": cmd_pricecharting,
            "tcgplayer": cmd_tcgplayer,
            "reddit": cmd_reddit,
            "pcpartpicker": cmd_pcpartpicker,
            "prices": cmd_prices,
        }
        commands[args.command](args, scheduler)
    finally:
        scheduler.close()


if __name__ == "__main__":
    main()
