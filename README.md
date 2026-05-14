# eBay Seller Data Scraper

## Overview

A Python-based web scraper that extracts seller information from eBay product listings across categories and subcategories. The scraper runs in three stages: product extraction, seller enrichment, and seller detail completion with automatic caching to minimize hCaptcha challenges.

## Requirements

- Python 3.8+
- MySQL 5.7+
- Google Chrome + ChromeDriver

## Data Extraction Criteria

- Extract minimum **30,000 product records per subcategory**
- Filter sellers with **150,000 or more items sold**
- Target **UK-based sellers only**
- Extract seller data: page, product link, username, seller link, items sold, location, member since, business name, business address, phone, email, VAT number, company registration number

> Internal columns are stripped before final client delivery.

## Installation

```bash
# Clone the repository
git clone <repo_url>
cd ebay_scraper

# Install dependencies
pip install -r requirements.txt

# Set environment variables
export DB_USER="your_db_user"
export DB_PASSWORD="your_db_password"
export DB_HOST="your_rds_host"
export DB_NAME="ebay_scraper"

# Create the database and tables
mysql -u your_db_user -p < db/ebay_scraper.sql
```

## Configuration

### Stage 1

```python
CHROMEDRIVER_PATH = "~/chromedriver"
BASE_PATH = "categories/scraped_data/"
INSTANCE_ID = "LOCAL-1"
HEADLESS = False
SUBCATEGORY_MAX_RETRIES = 3
STAGE = 1
```

The `INSTANCE_ID` and `STAGE` should match the `instance_id` and `stage` columns in the database `categories` table so that this instance processes the correct categories.

### Stage 2 & 3

Use the same configuration structure for Stages 2 and 3.

Batch CSV writing is configurable to improve performance and reduce memory usage.


## Three-Stage Pipeline

### Stage 1: Product Extraction
```bash
python product_scraper.py config/product/instance_1.py
```
Extracts product records from eBay category listing pages (minimum 30,000 per subcategory).

**Output:** `{BASE_PATH}/{category}/products/{subcategory}.csv`

### Stage 2: Seller Enrichment
```bash
python partial_seller_scraper.py config/partial_seller/instance_1.py
```
Extracts seller information from product detail pages. Uses in-memory cache to avoid re-opening seller pages for duplicate sellers.

**Output:** Enriches Stage 1 CSV with seller columns

### Stage 3: Full Seller Details
```bash
python seller_scraper.py config/seller/instance_1.py
```
Opens seller detail pages and retrieves complete seller profile data. Uses cache from Stage 2 to skip already-extracted sellers.

**Output:** `{BASE_PATH}/{category}/sellers/{subcategory}.csv`

## hCaptcha Solving

eBay triggers hCaptcha challenges every 6 minutes on seller detail pages.

**Primary:** Custom perceptual hash (pHash) based image matching
- Pre-computed hashes of known captcha images
- Matches and automatically clicks correct images
- No API costs

**Fallback:** hCaptcha paid API (commented out, can be enabled if needed)

### Custom Solver Setup

Before running the scraper, generate the pHash lookup files:

```bash
python captcha_image_collector.py  # collect and categorize captcha images
python phash_generator.py          # generate hash CSV files
```

> The supported captcha challenge types (dogs, pens, sparrow, fish & birds) are hardcoded in both `captcha_image_collector.py` and `captcha_solver.py`. If eBay introduces a new challenge type, add it to the code in both files, collect images for the new category, and re-run both scripts.

## Output Files

```
{BASE_PATH}/
├── {category}/
│   ├── products/
│   │   └── {subcategory}.csv
│   └── sellers/
│       └── {subcategory}.csv
└── logs/
    ├── products/
    │   └── scraper_{instance_id}.log
    ├── partial_seller/
    │   └── scraper_{instance_id}.log
    └── seller/
        └── scraper_{instance_id}.log
```

## Running Multiple Instances

To run multiple instances, copy `instance_1.py` into the relevant config folder and update the `INSTANCE_ID` in the new config file. Also update the `instance_id` field in the database `categories` table so that each instance processes its configured categories.

```bash
# Stage 1
python product_scraper.py config/product/instance_1.py &
python product_scraper.py config/product/instance_2.py &

# Stage 2
python partial_seller_scraper.py config/partial_seller/instance_1.py &
python partial_seller_scraper.py config/partial_seller/instance_2.py &

# Stage 3
python seller_scraper.py config/seller/instance_1.py &
python seller_scraper.py config/seller/instance_2.py &
```

Database automatically allocates different categories to each instance.

## Error Recovery

Stale connections auto-reconnect. Failed categories reset to NEW for retry. Check logs in `{BASE_PATH}/logs/` for errors.