"""Collect one snapshot from Amazon India through Apify and append it to the history files.

Two Apify runs per snapshot, started in parallel:
  1. product pages for every tracked ASIN (price, MRP, BSR, badges, stock, Buy Box seller)
  2. organic search results for each keyword (search position, coupons, new entrants)

Needs the APIFY_TOKEN environment variable (a GitHub Actions secret). Standard library only.
Always exits 0: a failed run is written to data/runs.csv so the dashboard can show it,
and the last good data stays on the page.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from common import (PRODUCT_FIELDS, PRODUCTS_CSV, RUN_FIELDS, RUNS_CSV, SEARCH_CSV,
                    SEARCH_FIELDS, append_csv, load_config, now_ist, num)

ACTOR = "alfalfa~amazon-product-scraper"
API = "https://api.apify.com/v2"
TIMEOUT_S = 600


def api(method, path, token, body=None, params=None):
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def start(token, actor_input, max_usd):
    res = api("POST", f"/acts/{ACTOR}/runs", token, actor_input,
              {"maxTotalChargeUsd": max_usd})
    return res["data"]["id"]


def wait(token, run_id):
    t0 = time.time()
    while True:
        run = api("GET", f"/actor-runs/{run_id}", token)["data"]
        if run["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            return run
        if time.time() - t0 > TIMEOUT_S:
            api("POST", f"/actor-runs/{run_id}/abort", token)
            run["status"] = "TIMED-OUT"
            return run
        time.sleep(10)


def items(token, dataset_id):
    return api("GET", f"/datasets/{dataset_id}/items", token, params={"clean": "true", "format": "json"})


def val(d, key):
    v = d.get(key)
    if isinstance(v, dict):
        return v.get("value")
    return v


def net_grams(attrs):
    for a in attrs or []:
        if a.get("key") in ("Net Quantity", "Unit Count"):
            v = num(str(a.get("value", "")).split()[0])
            unit = str(a.get("value", "")).lower()
            if v:
                return v * 1000 if "kilo" in unit else v
    return None


def product_row(it, meta):
    ranks = it.get("bestsellerRanks") or []
    # The all-grocery rank is the one whose link is the top-level grocery Best Sellers list.
    # (Some listings rank in "Amazon Launchpad > Grocery" instead; that is a different list.)
    grocery = next((r for r in ranks if str(r.get("url", "")).rstrip("/").endswith("/gp/bestsellers/grocery")), None)
    leaf = next((r for r in reversed(ranks) if r is not grocery), None)
    seller = it.get("seller") or {}
    return dict(meta,
                asin=it.get("asin"), brand=it.get("brand"), title=it.get("title"),
                price=val(it, "price"), list_price=val(it, "listPrice"),
                discount_pct=it.get("discountPercent"), stars=it.get("stars"),
                reviews=it.get("reviewsCount"),
                bsr_grocery=grocery.get("rank") if grocery else None,
                bsr_leaf=leaf.get("rank") if leaf else None,
                bsr_leaf_category=leaf.get("category") if leaf else None,
                bought_past_month=it.get("monthlyPurchaseVolume"),
                best_seller=bool(it.get("isBestSeller")),
                amazons_choice=bool(it.get("isAmazonChoice")),
                in_stock=it.get("inStock"), seller=seller.get("name"),
                net_g=net_grams(it.get("attributes")))


def search_row(it, meta):
    return dict(meta,
                term=it.get("input"), position=it.get("position"), asin=it.get("asin"),
                title=it.get("title"), price=val(it, "price"), list_price=val(it, "listPrice"),
                coupon=it.get("coupon"), stars=it.get("stars"), reviews=it.get("reviewsCount"),
                bought_past_month=it.get("monthlyPurchaseVolume"),
                best_seller=bool(it.get("isBestSeller")),
                amazons_choice=bool(it.get("isAmazonChoice")))


def main():
    run_type = sys.argv[1] if len(sys.argv) > 1 else "manual"
    cfg = load_config()
    ts = now_ist()
    meta = {"run_id": ts.strftime("%Y-%m-%dT%H:%M"), "run_ts_ist": ts.strftime("%Y-%m-%d %H:%M"),
            "run_type": run_type}
    token = os.environ.get("APIFY_TOKEN", "").strip()
    status, message, prows, srows = "FAILED", "", [], []
    try:
        if not token:
            raise RuntimeError("APIFY_TOKEN secret is not set")
        # Safe diagnostics: shape only, never the value.
        print(f"[collect] token check: length {len(token)}, starts with 'apify_api_': {token.startswith('apify_api_')}")
        try:
            me = api("GET", "/users/me", token)["data"]
            print(f"[collect] token accepted for Apify user '{me.get('username')}', plan {(me.get('plan') or {}).get('id') if isinstance(me.get('plan'), dict) else me.get('plan')}")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Apify rejected the token (HTTP {e.code}); copy the Personal API token from Apify > Settings > API & Integrations") from e
        asins = [p["asin"] for p in cfg["products"]]
        budget = float(cfg.get("max_charge_usd_per_run", 0.10))
        r1 = start(token, {"asins": asins, "domain": cfg["marketplace"]}, round(budget * 0.6, 3))
        r2 = start(token, {"keywords": cfg["keywords"], "domain": cfg["marketplace"],
                           "maxItems": int(cfg.get("search_depth", 30)), "scrapeDetails": False,
                           "includeSponsored": False}, round(budget * 0.4, 3))
        run1, run2 = wait(token, r1), wait(token, r2)
        for it in items(token, run1["defaultDatasetId"]):
            if it.get("asin"):
                prows.append(product_row(it, meta))
        for it in items(token, run2["defaultDatasetId"]):
            if it.get("asin") and not it.get("isSponsored"):
                srows.append(search_row(it, meta))
        ok = run1["status"] == "SUCCEEDED" and run2["status"] == "SUCCEEDED"
        status = "SUCCEEDED" if ok and prows else ("PARTIAL" if prows or srows else "FAILED")
        message = f"products run {run1['status']}, search run {run2['status']}"
    except (urllib.error.URLError, RuntimeError, KeyError, ValueError) as e:
        message = f"{type(e).__name__}: {e}"[:300]

    if prows:
        append_csv(PRODUCTS_CSV, PRODUCT_FIELDS, prows)
    if srows:
        append_csv(SEARCH_CSV, SEARCH_FIELDS, srows)
    append_csv(RUNS_CSV, RUN_FIELDS, [dict(meta, status=status, product_rows=len(prows),
                                           search_rows=len(srows), message=message)])
    print(f"[collect] {meta['run_id']} {status}: {len(prows)} product rows, {len(srows)} search rows. {message}")


if __name__ == "__main__":
    main()
