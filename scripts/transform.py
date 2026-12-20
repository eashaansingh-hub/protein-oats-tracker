"""Turn the history files into site/data.json for the dashboard.

Metrics per product per run:
  price, MRP, discount vs MRP, coupon, price per kg, Rs per 100 g protein,
  grocery BSR and change, "bought in past month" badge floor, estimated monthly units
  (range), estimated revenue, share of top-10 revenue, rating, reviews, review velocity,
  search position, badges, stock, Buy Box seller.
Plus alerts, a watchlist of new entrants and auto-written "so what" notes.
"""
import json
import math
import os
from datetime import datetime

from common import (PRODUCTS_CSV, RUNS_CSV, SEARCH_CSV, SITE, badge_floor, boolish,
                    is_protein_oats, load_config, now_ist, num, read_csv)

# A badge like "4K+" is a floor; the true monthly figure sits inside the bucket (4,000-4,999 for
# "4K+", 10,000-19,999 for "10K+"). The curve is fitted to the floors, then lifted by this factor
# so the central estimate sits above the badge, as the plan requires.
BUCKET_LIFT = 1.4
RANGE_LOW, RANGE_HIGH = 0.6, 1.6   # ~2.7x spread: commercial tools disagree by 2-3x


def ts(run_id):
    return datetime.strptime(run_id, "%Y-%m-%dT%H:%M")


def run_label(run):
    if run["run_type"] == "day0":
        return "Day 0 (19-20 Dec)"
    return ts(run["run_id"]).strftime("%d %b %H:%M")


def fit_curve(points):
    """OLS on log(units_floor) = ln a - b ln(BSR). Returns a (lifted), b, n, r2."""
    pts = [(math.log(b), math.log(u)) for b, u in points if b and u and b > 0 and u > 0]
    n = len(pts)
    if n < 4:
        return {"a": 2.0e5 * BUCKET_LIFT, "b": 0.75, "n": n, "r2": None, "fallback": True}
    mx = sum(x for x, _ in pts) / n
    my = sum(y for _, y in pts) / n
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    sxy = sum((x - mx) * (y - my) for x, y in pts)
    slope = sxy / sxx
    icpt = my - slope * mx
    ss_tot = sum((y - my) ** 2 for _, y in pts)
    ss_res = sum((y - (icpt + slope * x)) ** 2 for x, y in pts)
    return {"a": math.exp(icpt) * BUCKET_LIFT, "b": -slope, "n": n,
            "r2": round(1 - ss_res / ss_tot, 2) if ss_tot else None, "fallback": False}


def units(curve, bsr, floor):
    if bsr:
        mid = curve["a"] * bsr ** (-curve["b"])
        if floor:
            mid = max(mid, floor * 1.1)
        low = max(mid * RANGE_LOW, floor or 0)
        high = max(mid * RANGE_HIGH, low * 1.5)
        return round(low), round(mid), round(high), "BSR curve"
    if floor:
        return floor, round(floor * BUCKET_LIFT), floor * 2, "badge only"
    return None, None, None, "no signal"


def pct(a, b):
    if a is None or b in (None, 0):
        return None
    return round((a - b) / b * 100, 1)


def main():
    cfg = load_config()
    rules = cfg["alert_rules"]
    catalogue = {p["asin"]: p for p in cfg["products"]}
    prows = read_csv(PRODUCTS_CSV)
    srows = read_csv(SEARCH_CSV)
    runs_all = read_csv(RUNS_CSV)

    good_ids = {r["run_id"] for r in runs_all if r["status"] in ("SUCCEEDED", "PARTIAL")}
    runs = sorted([r for r in runs_all if r["run_id"] in good_ids], key=lambda r: r["run_id"])
    run_ids = [r["run_id"] for r in runs]
    last_attempt = max(runs_all, key=lambda r: r["run_id"]) if runs_all else None

    # Calibrate units ~ a * BSR^-b on every row that has both a grocery BSR and a badge.
    # The day-0 file (60 oats listings, plain oats included) widens the calibration range.
    calib = [(num(r["bsr_grocery"]), badge_floor(r["bought_past_month"])) for r in prows if r["run_type"] != "day0"]
    calib += [(num(r["bsr_grocery"]), badge_floor(r["bought_past_month"]))
              for r in read_csv(os.path.join(os.path.dirname(PRODUCTS_CSV), "day0_snapshot.csv"))]
    curve = fit_curve(calib)

    by = {}
    for r in prows:
        by.setdefault(r["asin"], {})[r["run_id"]] = r
    search_by = {}
    for r in srows:
        search_by.setdefault((r["run_id"], r["asin"]), []).append(r)

    products = []
    for asin, p in catalogue.items():
        series, last = [], {}
        known_mrp, known_price = None, None
        for rid in run_ids:
            r = by.get(asin, {}).get(rid)
            if not r:
                continue
            hits = search_by.get((rid, asin), [])
            price = num(r["price"])
            if price is None:  # fall back to the search-result price from the same run
                price = next((num(h["price"]) for h in hits if num(h["price"])), None)
            mrp = num(r["list_price"]) or next((num(h["list_price"]) for h in hits if num(h["list_price"])), None)
            known_mrp = mrp or known_mrp
            known_price = price or known_price
            pack = num(r["net_g"]) or p.get("pack_g")
            prot = p.get("protein_g_per_100g")
            floor = badge_floor(r["bought_past_month"])
            bsr = num(r["bsr_grocery"])
            lo, mid, hi, basis = units(curve, bsr, floor)
            use_price = price or known_price
            pos = {}
            for h in hits:
                if num(h["position"]):
                    pos[h["term"]] = int(num(h["position"]))
            coupon = next((h["coupon"] for h in hits if h.get("coupon")), "")
            in_stock = boolish(r["in_stock"]) if r["in_stock"] != "" else None
            point = {
                "run_id": rid,
                "price": price,
                "mrp": known_mrp,
                "discount_pct": round((1 - price / known_mrp) * 100, 1) if price and known_mrp else None,
                "coupon": coupon,
                "price_per_kg": round(price / pack * 1000) if price and pack else None,
                "rs_per_100g_protein": round(price * 100 / (pack * prot / 100), 1) if price and pack and prot else None,
                "bsr_grocery": int(bsr) if bsr else None,
                "bsr_leaf": int(num(r["bsr_leaf"])) if num(r["bsr_leaf"]) else None,
                "bsr_leaf_category": r["bsr_leaf_category"],
                "badge": r["bought_past_month"].replace(" bought in past month", "") if r["bought_past_month"] else "",
                "badge_floor": floor,
                "units_low": lo, "units_mid": mid, "units_high": hi, "units_basis": basis,
                "revenue_mid": round(mid * use_price) if mid and use_price else None,
                "stars": num(r["stars"]),
                "reviews": int(num(r["reviews"])) if num(r["reviews"]) else None,
                "search_pos": pos,
                "best_pos": min(pos.values()) if pos else None,
                "best_seller": boolish(r["best_seller"]),
                "amazons_choice": boolish(r["amazons_choice"]),
                "in_stock": in_stock,
                "seller": r["seller"],
            }
            series.append(point)
            last = point
        prev = series[-2] if len(series) > 1 else None
        latest = dict(last) if last else {}
        if latest and prev:
            latest["price_change_pct"] = pct(latest["price"], prev["price"])
            latest["bsr_change"] = (latest["bsr_grocery"] - prev["bsr_grocery"]) if latest["bsr_grocery"] and prev["bsr_grocery"] else None
            days = max((ts(latest["run_id"]) - ts(prev["run_id"])).total_seconds() / 86400, 0.25)
            latest["review_velocity_per_day"] = round((latest["reviews"] - prev["reviews"]) / days, 1) if latest["reviews"] and prev["reviews"] else None
        products.append({
            "asin": asin, "tier": p["tier"], "brand": p["brand"], "label": p["label"], "short": p.get("short", p["label"]),
            "flavour": p.get("flavour"), "protein_g_per_100g": p.get("protein_g_per_100g"),
            "pack_g": p.get("pack_g"), "protein_source": p.get("protein_source"),
            "url": f"https://www.{cfg['marketplace']}/dp/{asin}",
            "latest": latest, "prev": prev, "series": series,
        })

    top10 = [p for p in products if p["tier"] == "top10" and p["latest"]]
    total_rev = sum(p["latest"].get("revenue_mid") or 0 for p in top10)
    for p in top10:
        rv = p["latest"].get("revenue_mid")
        p["latest"]["revenue_share_pct"] = round(rv / total_rev * 100, 1) if rv and total_rev else None

    # ---------- alerts ----------
    alerts = []
    latest_run = run_ids[-1] if run_ids else None
    for p in products:
        L, P = p["latest"], p["prev"]
        if not L or L["run_id"] != latest_run:
            continue
        if P and L.get("price") and P.get("price"):
            ch = pct(L["price"], P["price"])
            if ch is not None and abs(ch) >= rules["price_move_pct"]:
                alerts.append({"level": "warning", "type": "Price move", "asin": p["asin"], "label": p["label"],
                               "text": f"Price {'cut' if ch < 0 else 'raised'} {abs(ch):.0f}% to ₹{L['price']:.0f} (was ₹{P['price']:.0f})"})
        # BSR: compare to the run closest to N days ago, else the previous run
        ref = None
        for s in p["series"][:-1]:
            if (ts(L["run_id"]) - ts(s["run_id"])).days >= rules["bsr_lookback_days"]:
                ref = s
        ref = ref or P
        if ref and L.get("bsr_grocery") and ref.get("bsr_grocery"):
            imp = (ref["bsr_grocery"] - L["bsr_grocery"]) / ref["bsr_grocery"] * 100
            if imp >= rules["bsr_improvement_pct"]:
                alerts.append({"level": "info", "type": "Rank jump", "asin": p["asin"], "label": p["label"],
                               "text": f"Grocery BSR improved {imp:.0f}% (#{ref['bsr_grocery']:,} to #{L['bsr_grocery']:,})"})
        if L.get("in_stock") is False:
            alerts.append({"level": "critical", "type": "Out of stock", "asin": p["asin"], "label": p["label"],
                           "text": "Listing shows out of stock"})
        if P and L.get("seller") and P.get("seller") and L["seller"] != P["seller"]:
            alerts.append({"level": "warning", "type": "Buy Box change", "asin": p["asin"], "label": p["label"],
                           "text": f"Buy Box seller changed: {P['seller']} to {L['seller']}"})

    # ---------- watchlist: protein oats in search that we don't track ----------
    floors = [p["latest"].get("badge_floor") or 0 for p in top10]
    entry_bar = min(floors) if floors else 0
    watch = {}
    known = set(catalogue) | {v for p in catalogue.values() for v in p.get("variant_asins", [])}
    for r in srows:
        if r["run_id"] != latest_run or r["asin"] in known or not is_protein_oats(r["title"]):
            continue
        f = badge_floor(r["bought_past_month"]) or 0
        w = watch.setdefault(r["asin"], {"asin": r["asin"], "title": r["title"], "price": num(r["price"]),
                                         "stars": num(r["stars"]), "reviews": num(r["reviews"]),
                                         "badge": (r["bought_past_month"] or "").replace(" bought in past month", ""),
                                         "badge_floor": f, "positions": {}})
        w["positions"][r["term"]] = int(num(r["position"])) if num(r["position"]) else None
    watchlist = sorted(watch.values(), key=lambda w: (-w["badge_floor"], min([v for v in w["positions"].values() if v] or [99])))
    for w in watchlist:
        w["challenger"] = bool(entry_bar and w["badge_floor"] >= entry_bar)
        if w["challenger"]:
            alerts.append({"level": "info", "type": "New entrant", "asin": w["asin"], "label": w["title"][:60],
                           "text": f"Untracked protein oats with {w['badge']} bought/month, at or above the top-10 entry bar ({entry_bar:,}+)"})

    # ---------- product signals: deterministic, ranked, max 2 per product ----------
    # Each rule = (priority, tone, headline, implication). Tones, from the point of view of a new entrant:
    #   threat = a competitor move that has HELD for SUSTAIN_DAYS or more
    #   opp    = an opening for us (structural, or a weakness that has held for a while)
    #   watch  = a new move with less than SUSTAIN_DAYS of evidence; not judged yet
    #   info   = context
    SUSTAIN_DAYS = rules.get("sustain_days", 7)
    OOS_OPENING_DAYS = 3
    vals = sorted(p["latest"]["rs_per_100g_protein"] for p in top10 if p["latest"].get("rs_per_100g_protein"))
    med_val = vals[len(vals) // 2] if vals else None
    discs = [p["latest"].get("discount_pct") or 0 for p in top10]
    max_disc = max(discs) if discs else 0
    savoury = [p for p in top10 if "savoury" in (p.get("flavour") or "").lower()]

    def held_move(series, key, tol):
        """Latest level of `key`, how long it has held (days) and the level before it.
        A snapshot counts as 'at the current level' if within +/- tol of the latest value."""
        pts = [x for x in series if x.get(key)]
        if len(pts) < 2:
            return None
        cur = pts[-1][key]
        i = len(pts) - 1
        while i > 0 and abs(pts[i - 1][key] - cur) <= cur * tol:
            i -= 1
        if i == 0:
            return None  # no change on record
        start, base = pts[i], pts[i - 1]
        days = (ts(pts[-1]["run_id"]) - ts(start["run_id"])).total_seconds() / 86400
        return {"base": base[key], "cur": cur, "days": days, "since": ts(start["run_id"]).strftime("%d %b %H:%M")}

    def week_ago(series, key):
        last = series[-1]
        ref = None
        for x in series[:-1]:
            if x.get(key) and (ts(last["run_id"]) - ts(x["run_id"])).days >= SUSTAIN_DAYS:
                ref = x
        return ref

    for p in products:
        L, P, s = p["latest"], p["prev"], []
        ser = p["series"]
        last_badge = next((x["badge"] for x in reversed(ser) if x.get("badge")), "")
        if not L:
            p["signals"] = []
            continue
        # Stock: an opening only once it has stayed out of stock for a few days
        if L.get("in_stock") is False:
            run = [x for x in ser if x.get("in_stock") is not None]
            j = len(run) - 1
            while j > 0 and run[j - 1].get("in_stock") is False:
                j -= 1
            oos_days = (ts(run[-1]["run_id"]) - ts(run[j]["run_id"])).total_seconds() / 86400
            if oos_days >= OOS_OPENING_DAYS:
                s.append((100, "opp", f"Out of stock for {oos_days:.0f} days",
                          "Its searchers are going to rivals: a window to win trial with ads or coupons."))
            else:
                s.append((92, "watch", "Out of stock in the latest snapshot",
                          f"Becomes an opening if it stays out for {OOS_OPENING_DAYS}+ days."))
        # Price: a threat only if a cut of 10%+ has held for a week
        mv = held_move(ser, "price", 0.03)
        if mv:
            ch = (mv["cur"] - mv["base"]) / mv["base"] * 100
            arrow = f"(₹{mv['base']:.0f} → ₹{mv['cur']:.0f})"
            if abs(ch) >= 3:
                if mv["days"] >= SUSTAIN_DAYS and abs(ch) >= rules["price_move_pct"]:
                    if ch < 0:
                        s.append((96, "threat", f"Price cut {abs(ch):.0f}% held for {mv['days']:.0f} days {arrow}",
                                  "A lasting new price point, not a flash deal; reprice the benchmark for a launch."))
                    else:
                        s.append((82, "opp", f"Price up {ch:.0f}% held for {mv['days']:.0f} days {arrow}",
                                  "Pricing headroom: the category is tolerating a higher price."))
                else:
                    verb = "cut" if ch < 0 else "up"
                    s.append((88 if abs(ch) >= rules["price_move_pct"] else 70, "watch",
                              f"Price {verb} {abs(ch):.0f}%, first seen {mv['since']} {arrow}",
                              f"Too early to call: could be a short deal. Counts as a {'threat' if ch < 0 else 'opening'} if it holds for {SUSTAIN_DAYS} days."))
        # Rank: a threat only when the gain is measured over a week
        ref = week_ago(ser, "bsr_grocery")
        if ref and L.get("bsr_grocery"):
            imp = (ref["bsr_grocery"] - L["bsr_grocery"]) / ref["bsr_grocery"] * 100
            if imp >= rules["bsr_improvement_pct"]:
                s.append((90, "threat", f"Grocery rank up {imp:.0f}% over {SUSTAIN_DAYS}+ days (#{ref['bsr_grocery']:,} → #{L['bsr_grocery']:,})",
                          "Sustained momentum; check what changed (price, coupon, ads, reviews)."))
            elif imp <= -rules["bsr_improvement_pct"]:
                s.append((76, "opp", f"Grocery rank down {abs(imp):.0f}% over {SUSTAIN_DAYS}+ days",
                          "Losing share; its demand is moving to other listings."))
        elif P and L.get("bsr_grocery") and P.get("bsr_grocery"):
            imp = (P["bsr_grocery"] - L["bsr_grocery"]) / P["bsr_grocery"] * 100
            if abs(imp) >= rules["bsr_improvement_pct"]:
                s.append((78, "watch", f"Grocery rank {'up' if imp > 0 else 'down'} {abs(imp):.0f}% since the last snapshot",
                          f"One-day rank moves are noisy; judged after {SUSTAIN_DAYS} days."))
        if P and L.get("seller") and P.get("seller") and L["seller"] != P["seller"]:
            s.append((84, "watch", f"Buy Box moved to {L['seller']}", "A new seller controls the price; expect price moves."))
        d = L.get("discount_pct")
        if d is not None and d >= 20 and d == max_disc and p["tier"] == "top10":
            s.append((72, "info", f"Deepest discount in the top 10: {d:.0f}% below MRP",
                      "Its real price point is ₹{:.0f}, not the ₹{:.0f} MRP; benchmark a launch against this.".format(L["price"], L["mrp"])))
        rv = L.get("rs_per_100g_protein")
        if rv and vals and rv == vals[0] and p["tier"] == "top10":
            s.append((68, "info", f"Cheapest protein in the top 10 today (₹{rv:.0f} per 100 g protein)", "Sets today's value floor for the category."))
        elif rv and med_val and rv >= med_val * 1.3:
            s.append((58, "opp", f"Premium: ₹{rv:.0f} per 100 g protein, {round((rv / med_val - 1) * 100)}% above median",
                      "Shoppers pay more for a stronger claim; check what it claims."))
        if (L.get("reviews") or 0) < 300 and (L.get("badge_floor") or 0) >= 1000:
            s.append((66, "opp", f"Selling {L['badge']}/month on only {L['reviews']} reviews",
                      "A newer listing winning fast; reviews are not the barrier to entry here."))
        share = L.get("revenue_share_pct")
        if share and share >= 30:
            s.append((64, "info", f"Category leader: about {share:.0f}% of top-10 revenue", "The benchmark for format, price and claims."))
        if p in savoury and len(savoury) == 1:
            s.append((52, "opp", "Only savoury product in the top 10", f"It sold {last_badge}/month before going out of stock: proof of demand for non-sweet formats." if L.get("in_stock") is False else f"Already selling {last_badge}/month: proof of demand for non-sweet formats."))
        if L.get("stars") and L["stars"] < 4.0:
            s.append((50, "opp", f"Weakest rating ({L['stars']}★)", "Read its 1–3★ reviews for complaints a new product can fix."))
        refr = week_ago(ser, "reviews")
        if refr and L.get("reviews"):
            per_day = (L["reviews"] - refr["reviews"]) / max((ts(L["run_id"]) - ts(refr["run_id"])).days, 1)
            p["latest"]["review_velocity_week"] = round(per_day, 1)
        s.sort(key=lambda x: -x[0])
        p["signals"] = [{"priority": a, "tone": b, "text": c, "so_what": e} for a, b, c, e in s[:2]]
    # Fastest review growth: only measured over a full week
    wk = [p for p in top10 if p["latest"].get("review_velocity_week")]
    if wk:
        f = max(wk, key=lambda p: p["latest"]["review_velocity_week"])
        if f["latest"]["review_velocity_week"] >= 5:
            f["signals"] = sorted(f["signals"] + [{"priority": 62, "tone": "threat", "text": f"Fastest review growth over the last week (+{f['latest']['review_velocity_week']:.0f} a day)", "so_what": "Strong, sustained sales momentum."}], key=lambda x: -x["priority"])[:2]

    # ---------- so what ----------
    sowhat = []
    priced = [p for p in top10 if p["latest"].get("rs_per_100g_protein")]
    if priced:
        best = min(priced, key=lambda p: p["latest"]["rs_per_100g_protein"])
        worst = max(priced, key=lambda p: p["latest"]["rs_per_100g_protein"])
        sowhat.append(f"Protein per rupee: {best['label']} gives the cheapest protein at ₹{best['latest']['rs_per_100g_protein']:.0f} per 100 g, "
                      f"vs ₹{worst['latest']['rs_per_100g_protein']:.0f} for {worst['label']}. A new launch priced under "
                      f"₹{best['latest']['rs_per_100g_protein']:.0f}/100 g protein would lead the category on value.")
    bands = [("Under ₹400/kg", 0, 400), ("₹400-549/kg", 400, 550), ("₹550-699/kg", 550, 700), ("₹700+/kg", 700, 10 ** 9)]
    band_out = []
    for name, lo_, hi_ in bands:
        members = [p for p in top10 if p["latest"].get("price_per_kg") and lo_ <= p["latest"]["price_per_kg"] < hi_]
        rev = sum(p["latest"].get("revenue_mid") or 0 for p in members)
        band_out.append({"band": name, "count": len(members), "labels": [p["label"] for p in members],
                         "revenue_share_pct": round(rev / total_rev * 100, 1) if total_rev else None})
    lead = max(band_out, key=lambda b: b["revenue_share_pct"] or 0)
    empty = [b["band"] for b in band_out if b["count"] == 0]
    sowhat.append(f"Price bands: {lead['band']} holds about {lead['revenue_share_pct'] or 0:.0f}% of estimated top-10 revenue"
                  + (f"; no top-10 product sits in {', '.join(empty)}, a possible white space to test." if empty else "."))
    if total_rev:
        ranked = sorted(top10, key=lambda p: -(p["latest"].get("revenue_mid") or 0))
        top2 = sum(p["latest"].get("revenue_share_pct") or 0 for p in ranked[:2])
        sowhat.append(f"Concentration: the top two ({ranked[0]['label']}, {ranked[1]['label']}) take about {top2:.0f}% "
                      f"of estimated top-10 revenue; the rest of the field is fragmented.")
    disc = [p for p in top10 if (p["latest"].get("discount_pct") or 0) >= 20]
    if disc:
        dd = sorted(disc, key=lambda p: -p['latest']['discount_pct'])
        sowhat.append(f"Discounting is the norm: {len(disc)} of {len(top10)} sell 20%+ below MRP, led by "
                      + ", ".join(f"{p['short']} ({p['latest']['discount_pct']:.0f}% off)" for p in dd[:3])
                      + ". Plan a launch price against these selling prices, not the MRPs.")

    meta = {
        "generated_at_ist": now_ist().strftime("%Y-%m-%d %H:%M"),
        "category": cfg["category_name"], "marketplace": cfg["marketplace"], "keywords": cfg["keywords"],
        "runs": [{"run_id": r["run_id"], "label": run_label(r), "type": r["run_type"], "status": r["status"],
                  "message": r["message"]} for r in runs],
        "last_success": run_label(runs[-1]) if runs else None,
        "last_attempt": {"run_id": last_attempt["run_id"], "status": last_attempt["status"],
                         "message": last_attempt["message"], "type": last_attempt["run_type"]} if last_attempt else None,
        "curve": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in curve.items()},
        "entry_bar_badge": entry_bar, "total_revenue_mid": total_rev, "alert_rules": rules,
    }
    out = {"meta": meta, "products": products, "alerts": alerts, "watchlist": watchlist[:15],
           "sowhat": sowhat, "price_bands": band_out}
    os.makedirs(SITE, exist_ok=True)
    with open(os.path.join(SITE, "data.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"[transform] {len(runs)} runs, {len(products)} products, {len(alerts)} alerts, {len(watchlist)} watchlist; "
          f"curve a={curve['a']:.0f} b={curve['b']:.2f} n={curve['n']} r2={curve['r2']}")


if __name__ == "__main__":
    main()
