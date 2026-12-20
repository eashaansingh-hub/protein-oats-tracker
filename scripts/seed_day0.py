"""One-off: turn the day-0 snapshot (19-20 Dec 2026, collected for Task 1) into the first run
in the history files. Safe to re-run: it skips if the day-0 run is already present."""
import os

from common import (DATA, PRODUCT_FIELDS, PRODUCTS_CSV, RUN_FIELDS, RUNS_CSV, SEARCH_CSV,
                    SEARCH_FIELDS, append_csv, boolish, load_config, read_csv)

RUN_ID = "2026-12-20T00:00"
META = {"run_id": RUN_ID, "run_ts_ist": "2026-12-20 00:00", "run_type": "day0"}


def main():
    if any(r["run_id"] == RUN_ID for r in read_csv(RUNS_CSV)):
        print("[seed] day-0 already present")
        return
    cfg = load_config()
    tracked = {p["asin"]: p for p in cfg["products"]}
    rows = read_csv(os.path.join(DATA, "day0_snapshot.csv"))
    prows, srows, seen = [], [], set()
    for r in rows:
        srows.append(dict(META, term=r["search_term"], position=r["search_position"], asin=r["asin"],
                          title=r["title"], price=r["price_inr"], list_price="", coupon="",
                          stars=r["stars"], reviews=r["reviews"],
                          bought_past_month=r["bought_past_month"],
                          best_seller=boolish(r["best_seller"]),
                          amazons_choice=boolish(r["amazons_choice"])))
        if r["asin"] in tracked and r["asin"] not in seen:
            seen.add(r["asin"])
            prows.append(dict(META, asin=r["asin"], brand=r["brand"], title=r["title"],
                              price=r["price_inr"], list_price="", discount_pct="",
                              stars=r["stars"], reviews=r["reviews"],
                              bsr_grocery=r["bsr_grocery"], bsr_leaf=r["bsr_oatmeal"],
                              bsr_leaf_category="Oatmeal" if r["bsr_oatmeal"] else "",
                              bought_past_month=r["bought_past_month"],
                              best_seller=boolish(r["best_seller"]),
                              amazons_choice=boolish(r["amazons_choice"]),
                              in_stock=boolish(r["in_stock"]), seller="", net_g=""))
    append_csv(PRODUCTS_CSV, PRODUCT_FIELDS, prows)
    append_csv(SEARCH_CSV, SEARCH_FIELDS, srows)
    append_csv(RUNS_CSV, RUN_FIELDS, [dict(META, status="SUCCEEDED", product_rows=len(prows),
                                           search_rows=len(srows),
                                           message="Day-0 baseline snapshot (19-20 Dec 2026, Task 1)")])
    print(f"[seed] day-0: {len(prows)} tracked products, {len(srows)} search rows; "
          f"missing tracked: {sorted(set(tracked) - seen)}")


if __name__ == "__main__":
    main()
