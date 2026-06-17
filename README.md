# eBay Scraper

Scrape, track, and find deals on eBay listings across cards, GPUs, PCs, collectibles, and retro games.

## Setup

```bash
cd ebay-scraper
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

## eBay API Credentials

1. Go to https://developer.ebay.com/
2. Create an app, get your **Client ID** and **Client Secret**
3. Edit `config/settings.yaml` and fill in `client_id` and `client_secret`

Without API credentials, the scraper runs in browser-only mode (slower, more fragile).

## Usage

```bash
# Scrape all categories
python main.py scrape

# Scrape a specific category
python main.py scrape -c gpus
python main.py scrape -c pokemon_cards
python main.py scrape -c retro_games

# One-off search
python main.py search "rtx 5090" --max-price 2000
python main.py search "charizard psa 10" --sort PricePlusShippingLowest

# Scan existing listings for deals
python main.py scan
python main.py scan --min-score 80

# View active listings
python main.py list
python main.py list -c gpus
python main.py list --limit 50

# View pending deals
python main.py deals

# View stats
python main.py stats

# Terapeak (sold-price data)
python main.py login --email YOUR_EMAIL --password YOUR_PASS
python main.py terapeak lookup "charizard psa 10"
python main.py terapeak refresh
python main.py terapeak baselines

# PriceCharting (retro games, Pokemon, MTG)
python main.py pricecharting lookup "pokemon red"
python main.py pricecharting refresh

# TCGPlayer (card market prices)
python main.py tcgplayer lookup "Black Lotus" --category magic
python main.py tcgplayer lookup "charizard" --category pokemon
python main.py tcgplayer refresh

# Reddit (deal monitoring)
python main.py reddit search hardwareswap "rtx 5090"
python main.py reddit scan --category gpus
python main.py reddit refresh

# PCPartPicker (component prices)
python main.py pcpartpicker search gpu --query "5090"
python main.py pcpartpicker gpus
python main.py pcpartpicker refresh

# Aggregated price lookup (all sources)
python main.py prices "charizard psa 10" --category pokemon_cards
python main.py prices "rtx 5090" --category gpus
```

## Categories

| ID | Label |
|---|---|
| `pokemon_cards` | Pokemon Cards |
| `mtg_cards` | Magic: The Gathering |
| `sports_cards` | Sports Cards |
| `gpus` | Graphics Cards |
| `cpus` | Processors |
| `pc_builds` | PC Builds / Systems |
| `figurines` | Collectible Figures |
| `retro_games` | Retro Games & Consoles |

## Deal Detection

The scraper flags deals using 5 strategies, with market prices from 6 data sources:

- **below_market**: Price >20% below market average (uses best available source)
- **price_drop**: >15% price decrease on a tracked listing
- **below_msrp**: GPU priced below official MSRP
- **high_value_cheap**: Known keywords at suspiciously low prices vs actual sold data
- **auction_pressure**: Auction ending soon with price well below market

### Data Sources (by reliability)

| Source | Type | Best For |
|---|---|---|
| **Terapeak** | Sold prices | eBay items — most accurate |
| **PriceCharting** | Sold prices | Retro games, Pokemon, MTG |
| **TCGPlayer** | Market prices | MTG, Pokemon, Yu-Gi-Oh |
| **PCPartPicker** | Retail prices | GPUs, CPUs, components |
| **Reddit** | Community deals | Used hardware, local deals |
| **eBay API** | Active listings | Real-time inventory |

Deal scores range 0-100. Default alert threshold is 60. Source reliability weights: Terapeak 1.5x, PriceCharting/TCGPlayer 1.4x, PCPartPicker 1.3x, DB avg 1.0x.

## Configuration

Edit `config/searches.yaml` to add/remove search phrases per category.
Edit `config/settings.yaml` for API credentials, rate limits, and alert settings.

## Data

All data is stored in `data/ebay_scraper.db` (SQLite). The database tracks:
- Active listings with deduplication by eBay item ID
- Price history over time
- **Market baselines** — aggregated sold prices from Terapeak, PriceCharting, TCGPlayer, PCPartPicker
- Reddit deal listings (imported from r/hardwareswap, r/GameSale)
- Detected deals and notification state
- Search run audit log

## Configuration

Edit `config/searches.yaml` to add/remove search phrases per category.
Edit `config/settings.yaml` for API credentials, rate limits, and alert settings.
