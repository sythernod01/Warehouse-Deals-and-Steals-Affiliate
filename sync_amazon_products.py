import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
import requests

CREDENTIAL_ID = os.environ["AMAZON_CREDENTIAL_ID"]
CREDENTIAL_SECRET = os.environ["AMAZON_CREDENTIAL_SECRET"]
PARTNER_TAG = os.environ.get("AMAZON_PARTNER_TAG", "razorreserve-20")
MARKETPLACE = "www.amazon.com"

# Public RSS feeds that surface trending Amazon deals
RSS_FEEDS = [
    ("TechBargains", "https://www.techbargains.com/rss.xml"),
    ("Hip2Save", "https://hip2save.com/category/amazon/feed/"),
    ("Ben's Bargains", "https://bensbargains.com/rss/deals.xml"),
    ("Reddit Deals", "https://www.reddit.com/r/deals/.rss"),
]

# Require at least this % off list price and Amazon-only sellers
MIN_DISCOUNT_PCT = 40
ONLY_AMAZON_SELLER = True

ASIN_PATTERN = re.compile(
    r"(?:amazon\.com/(?:[^/]+/)?(?:dp|gp/product)/|amzn\.to/[A-Za-z0-9]+)"
    r"([A-Z0-9]{10})?",
    re.IGNORECASE,
)
DIRECT_ASIN_RE = re.compile(r"amazon\.com/(?:.*?/)?(?:dp|gp/product)/([A-Z0-9]{10})", re.IGNORECASE)
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; WarehouseDealsBot/1.0)"}


def get_access_token():
    url = "https://api.amazon.com/auth/o2/token"
    resp = requests.post(
        url,
        data={
            "grant_type": "client_credentials",
            "client_id": CREDENTIAL_ID,
            "client_secret": CREDENTIAL_SECRET,
            "scope": "creatorsapi::default",
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def extract_asins_from_feeds():
    """Read RSS feeds and extract unique 10-character Amazon ASINs."""
    found = {}  # asin -> source feed name
    for source_name, feed_url in RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=HEADERS, timeout=15)
            if not resp.ok:
                print(f"[WARN] Could not fetch {source_name}: HTTP {resp.status_code}")
                continue
            text = resp.text
            # 1) Direct amazon.com/dp/ASIN links inside the feed XML
            for m in DIRECT_ASIN_RE.finditer(text):
                asin = m.group(1).upper()
                found.setdefault(asin, source_name)
        except Exception as e:
            print(f"[WARN] Error reading {source_name}: {e}")

    print(f"Found {len(found)} candidate ASINs from RSS feeds.")
    return found


def fetch_items_batch(token, asins):
    """Call Amazon Creators API GetItems (up to 10 ASINs per request)."""
    url = "https://creatorsapi.amazon/catalog/v1/getItems"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "x-marketplace": MARKETPLACE,
    }
    payload = {
        "itemIds": asins,
        "itemIdType": "ASIN",
        "partnerTag": PARTNER_TAG,
        "partnerType": "Associates",
        "marketplace": MARKETPLACE,
        "resources": [
            "images.primary.large",
            "itemInfo.title",
            "offersV2.listings.price",
            "offersV2.listings.merchantInfo",
        ],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=20)
    if not resp.ok:
        print(f"[WARN] GetItems error {resp.status_code}: {resp.text[:300]}")
        return []
    return resp.json().get("itemsResult", {}).get("items", [])


def parse_item(raw, source_name):
    asin = raw.get("asin")
    title = raw.get("itemInfo", {}).get("title", {}).get("displayValue", "")
    image = raw.get("images", {}).get("primary", {}).get("large", {}).get("url", "")
    detail_url = raw.get("detailPageURL") or f"https://www.amazon.com/dp/{asin}?tag={PARTNER_TAG}"

    listings = raw.get("offersV2", {}).get("listings", [])
    if not listings:
        return None
    listing = listings[0]

    # Filter to Amazon-only seller
    merchant = listing.get("merchantInfo", {}).get("name", "")
    if ONLY_AMAZON_SELLER and "amazon" not in merchant.lower():
        return None

    # Parse price and savings from offersV2
    price_obj = listing.get("price", {})
    money = price_obj.get("money", {})
    amount = money.get("amount")
    if amount is None:
        return None

    savings_obj = price_obj.get("savings", {})
    discount_pct = savings_obj.get("percentage") or 0
    if discount_pct < MIN_DISCOUNT_PCT:
        return None

    return {
        "asin": asin,
        "title": title,
        "price": float(amount),
        "discount_pct": int(discount_pct),
        "merchant": merchant,
        "category": f"{int(discount_pct)}% Off",
        "source": source_name,
        "image": image,
        "url": detail_url,
    }


def main():
    asin_map = extract_asins_from_feeds()
    if not asin_map:
        print("No ASINs found; keeping existing products.json.")
        return

    token = get_access_token()
    all_asins = list(asin_map.keys())
    items = []

    # Amazon GetItems allows up to 10 ASINs per call
    for i in range(0, len(all_asins), 10):
        batch = all_asins[i : i + 10]
        raw_items = fetch_items_batch(token, batch)
        for raw in raw_items:
            asin = raw.get("asin")
            parsed = parse_item(raw, asin_map.get(asin, "Trending"))
            if parsed:
                items.append(parsed)
        time.sleep(1.1)  # respect 1 req/sec rate limit

    # Sort biggest discounts first
    items.sort(key=lambda x: x["discount_pct"], reverse=True)

    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "count": len(items),
        "items": items,
    }

    with open("products.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print(f"Saved {len(items)} verified Amazon deals ({MIN_DISCOUNT_PCT}%+ off) to products.json.")


if __name__ == "__main__":
    main()
