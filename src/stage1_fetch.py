"""Stage 1 — fetch real Shopify catalogs from public /products.json.

No auth, no key, no scraping. Every Shopify store exposes this endpoint;
it is close to what an ingesting agent would actually consume.
"""
import json
import pathlib
import sys

import httpx

# Blue Nectar and Soulflower are publicly named by HelioAI as their own customers.
# The rest are Indian D2C Shopify brands used as controls.
STORES = {
    "bluenectar": "bluenectar.co.in",       # HelioAI customer (named in their marketing)
    "soulflower": "soulflower.biz",         # HelioAI customer (named in their marketing)
    "mamaearth": "mamaearth.in",            # control
    "wowskinscience": "www.wowskinscience.com",  # control
    "plumgoodness": "plumgoodness.com",     # control
}

RAW = pathlib.Path(__file__).parent.parent / "data" / "raw"
UA = {"User-Agent": "Mozilla/5.0 (compatible; catalog-gap research; +https://github.com/BhaveshBytess)"}


def fetch_store(name: str, domain: str, max_pages: int = 2) -> list[dict]:
    products: list[dict] = []
    with httpx.Client(timeout=30, headers=UA, follow_redirects=True) as c:
        for page in range(1, max_pages + 1):
            r = c.get(f"https://{domain}/products.json", params={"limit": 250, "page": page})
            if r.status_code != 200:
                print(f"  ! {name} page {page}: HTTP {r.status_code}", file=sys.stderr)
                break
            batch = r.json().get("products", [])
            if not batch:
                break
            products.extend(batch)
    return products


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name, domain in STORES.items():
        try:
            products = fetch_store(name, domain)
        except Exception as e:  # a dead store must not kill the run
            print(f"  ! {name}: {e}", file=sys.stderr)
            continue
        (RAW / f"{name}.json").write_text(json.dumps(products), encoding="utf-8")
        print(f"{name:16s} {len(products):4d} products from {domain}")


if __name__ == "__main__":
    main()
