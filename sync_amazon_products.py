import json
import os
from datetime import datetime, timezone
import requests

CREDENTIAL_ID = os.environ["AMAZON_CREDENTIAL_ID"]
CREDENTIAL_SECRET = os.environ["AMAZON_CREDENTIAL_SECRET"]
PARTNER_TAG = os.environ.get("AMAZON_PARTNER_TAG", "razorreserve-20")
MARKETPLACE = "www.amazon.com"

SEARCH_TOPICS = [
    ("Tech Toys", "tech toys under 100"),
    ("Gadgets", "cool desk gadgets"),
    ("Retro Gaming", "retro handheld console"),
    ("Smart Home", "smart home mini gadget"),
]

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
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
        },
        timeout=20,
    )
    if not resp.ok:
        print(f"Token request failed ({resp.status_code}): {resp.text}")
        resp.raise_for_status()
    return resp.json()["access_token"]

def search_category(token, category, keywords):
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "x-marketplace": MARKETPLACE,
    }
    payload = {
        "keywords": keywords,
        "partnerTag": PARTNER_TAG,
        "marketplace": MARKETPLACE,
        "maxPrice": 10000,  # $100.00 in cents
        "itemCount": 6,
        "resources": [
            "images.primary.large",
            "itemInfo.title",
            "offersV2.listings.price",
        ],
    }
    resp = requests.post(
        "https://creatorsapi.amazon/catalog/v1/searchItems",
        headers=headers,
        json=payload,
        timeout=20,
    )
    if not resp.ok:
        print(f"Search failed ({resp.status_code}) for '{keywords}': {resp.text}")
        resp.raise_for_status()
    items = []
    for raw in resp.json().get("searchResult", {}).get("items", []):
        price_obj = (
            raw.get("offersV2", {})
            .get("listings", [{}])[0]
            .get("price", {})
        )
        amount = price_obj.get("money", {}).get("amount") or price_obj.get("amount")
        if amount is None or amount > 100:
            continue
        items.append({
            "asin": raw.get("asin"),
            "title": raw.get("itemInfo", {}).get("title", {}).get("displayValue", ""),
            "price": float(amount),
            "category": category,
            "image": raw.get("images", {}).get("primary", {}).get("large", {}).get("url", ""),
            "url": raw.get("detailPageURL") or f"https://www.amazon.com/dp/{raw.get('asin')}?tag={PARTNER_TAG}",
            "blurb": f"Curated {category.lower()} find under $100.",
        })
    return items

def main():
    token = get_access_token()
    all_items = []
    seen = set()
    for category, keywords in SEARCH_TOPICS:
        for item in search_category(token, category, keywords):
            if item["asin"] and item["asin"] not in seen:
                seen.add(item["asin"])
                all_items.append(item)

    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "items": all_items,
    }
    with open("products.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

if __name__ == "__main__":
    main()
