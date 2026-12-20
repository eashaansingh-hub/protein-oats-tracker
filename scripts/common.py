"""Shared helpers: paths, CSV schemas, small parsers. Standard library only."""
import csv
import json
import os
import re
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config", "products.json")
DATA = os.path.join(ROOT, "data")
SITE = os.path.join(ROOT, "site")

PRODUCTS_CSV = os.path.join(DATA, "history_products.csv")
SEARCH_CSV = os.path.join(DATA, "history_search.csv")
RUNS_CSV = os.path.join(DATA, "runs.csv")

IST = timezone(timedelta(hours=5, minutes=30))

PRODUCT_FIELDS = [
    "run_id", "run_ts_ist", "run_type", "asin", "brand", "title", "price", "list_price",
    "discount_pct", "stars", "reviews", "bsr_grocery", "bsr_leaf", "bsr_leaf_category",
    "bought_past_month", "best_seller", "amazons_choice", "in_stock", "seller", "net_g",
]
SEARCH_FIELDS = [
    "run_id", "run_ts_ist", "run_type", "term", "position", "asin", "title", "price",
    "list_price", "coupon", "stars", "reviews", "bought_past_month", "best_seller",
    "amazons_choice",
]
RUN_FIELDS = ["run_id", "run_ts_ist", "run_type", "status", "product_rows", "search_rows", "message"]


def now_ist():
    return datetime.now(IST)


def load_config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def append_csv(path, fields, rows):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})


def num(x):
    """'1,234' / '485.0' / '' -> float or None."""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).replace(",", "").strip()
    if s == "" or s.lower() in ("nan", "none", "null"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def boolish(x):
    if isinstance(x, bool):
        return x
    return str(x).strip().lower() in ("true", "1", "yes")


def badge_floor(text):
    """'50K+ bought in past month' -> 50000; '400+ bought...' -> 400; '' -> None."""
    if not text:
        return None
    m = re.search(r"([\d.]+)\s*([KkMm]?)\+", str(text))
    if not m:
        return None
    v = float(m.group(1))
    mult = {"k": 1_000, "m": 1_000_000}.get(m.group(2).lower(), 1)
    return int(v * mult)


_PROTEIN_CLAIM = re.compile(r"(\d{2})\s?(?:g|%|gm)\s*(?:of\s*)?(?:high\s*|hi\s*|plant\s*)?protein", re.I)
_PLAIN_OAT = re.compile(r"rolled oats|steel cut|white oats|oats pouch|instant oats", re.I)


def is_protein_oats(title):
    """Rule used to spot new entrants: a protein-oats product, not plain oats or muesli."""
    t = title or ""
    tl = t.lower()
    if "oat" not in tl or "muesli" in tl or "granola" in tl:
        return False
    m = _PROTEIN_CLAIM.search(t)
    if m and int(m.group(1)) >= 18:
        return True
    if re.search(r"hi(gh)?[\s-]*protein\s+oats", tl) and not _PLAIN_OAT.search(t):
        return True
    return False
