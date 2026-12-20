# Protein Oats on Amazon India: Top-10 Competitor Tracker

A self-running tracker for the top 10 protein oats listings on amazon.in. Every morning at
06:30 IST it collects price, MRP, Best Sellers Rank, "bought in past month" badges, ratings,
reviews, search position, stock and Buy Box seller. It adds the snapshot to a history file,
works out NPD metrics (₹ per 100 g of protein, estimated units and revenue, share of top-10
revenue, alerts) and republishes a dashboard on GitHub Pages.

**Live dashboard:** see the link in this repo's About panel (GitHub Pages).

## How it runs

```
GitHub Actions (daily 06:30 IST, or "Run workflow")
  -> scripts/collect.py    Apify Amazon scraper: 13 product pages + 2 keyword searches (~$0.03)
  -> data/history_*.csv    one timestamped row per product per run (the history table)
  -> scripts/transform.py  metrics, alerts, watchlist, "so what" notes -> site/data.json
  -> GitHub Pages          site/index.html reads data.json
```

Only GitHub and Apify are involved. The scripts use the Python standard library only, and the
chart library is saved in `site/vendor`. If a run fails, the page keeps the last good data and
shows a red status badge.

## Files

| Path | What it is |
|---|---|
| `config/products.json` | The frozen top 10 + reserves, keywords, protein per 100 g and pack size (edited by a person) |
| `data/history_products.csv` | Product-page history (price, MRP, BSR, badge, stock, seller) |
| `data/history_search.csv` | Search-result history (position, coupon, all organic listings) |
| `data/runs.csv` | Log of every run and its status |
| `data/day0_snapshot.csv` | Day-0 baseline (19-20 Dec 2026) |
| `site/` | The dashboard |

## Run it for another keyword or category

1. Fork this repo.
2. Settings -> Secrets and variables -> Actions -> add `APIFY_TOKEN` (from apify.com, free plan is enough).
3. Settings -> Pages -> Source: **GitHub Actions**.
4. Edit `config/products.json`: keywords, ASINs, protein per 100 g, pack size.
5. Actions -> "Daily snapshot and publish" -> Run workflow.

## Method notes

- **Units / month** = a × BSR^(−b), fitted on listings where both the grocery BSR and the
  "bought in past month" badge are visible, then lifted so the estimate sits above the badge
  floor. Shown as a range because BSR-to-sales models disagree by 2-3×.
- **₹ per 100 g protein** = price ÷ (pack g × protein per 100 g ÷ 100) × 100.
- Alerts: price move ≥10%, grocery BSR better by ≥30% week on week, out of stock, Buy Box
  seller change, untracked protein oats selling at or above the top-10 entry bar.
