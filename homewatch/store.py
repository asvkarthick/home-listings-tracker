"""Persistent state: current listings, price history and daily area snapshots.

data/listings.json     one listing per line, so nightly git diffs stay small
data/history.csv       one row per area per refresh (drives the trend charts)
data/meta.json         when each query last succeeded
"""
import csv
import json
import os
import re
from datetime import date, timedelta

from . import config as C

HIST_COLS = ["date", "area", "active", "median_price", "median_ppsf", "median_dom",
             "new_7d", "cut_share_30d", "median_cut_pct"]
RELIST_WINDOW = 180          # days: an earlier asking price this recent counts as history


def _day(s):
    return s[:10] if isinstance(s, str) and len(s) >= 10 else None


def _num(v, kind=float):
    try:
        return kind(v)
    except (TypeError, ValueError):
        return None


def normalize(r, today):
    """Source record (RentCast field names) -> compact listing. Agent names, phones and emails are
    deliberately not kept: the site never needs them."""
    price = _num(r.get("price"))
    if not r.get("id") or not price or price <= 0:
        return None
    listed = _day(r.get("listedDate")) or today
    history = []
    floor = (date.fromisoformat(listed) - timedelta(days=RELIST_WINDOW)).isoformat()
    for d, h in sorted((r.get("history") or {}).items()):
        p = _num((h or {}).get("price"))
        if (h or {}).get("event") == "Sale Listing" and p and p > 0 and floor <= d[:10] <= today:
            history.append([d[:10], int(p)])
    # A cut the source reports but does not date. `ax` marks the date as approximate.
    ax, cut = None, _num(r.get("reduced"))
    if cut and cut > 0 and not history:
        ax = max(listed, (date.fromisoformat(today) - timedelta(days=r.get("reducedDaysAgo", 60))).isoformat())
        first = min(listed, (date.fromisoformat(ax) - timedelta(days=1)).isoformat())
        history = [[first, int(price + cut)], [ax, int(price)]]
    url = r.get("url") or ""
    return {
        "ax": ax, "u": url if url.startswith("https://www.realtor.com/") else "",
        "id": r["id"], "ad": r.get("addressLine1") or r.get("formattedAddress") or r["id"],
        "un": r.get("addressLine2") or "", "c": r.get("city") or "", "z": r.get("zipCode") or "",
        "la": _num(r.get("latitude")), "lo": _num(r.get("longitude")),
        "ty": r.get("propertyType") or "", "lt": r.get("listingType") or "",
        "bd": _num(r.get("bedrooms")), "ba": _num(r.get("bathrooms")),
        "sf": _num(r.get("squareFootage"), int), "lot": _num(r.get("lotSize"), int),
        "yr": _num(r.get("yearBuilt"), int), "hoa": _num((r.get("hoa") or {}).get("fee")),
        "p": int(price), "ld": listed, "mls": r.get("mlsNumber") or "",
        "of": (r.get("listingOffice") or {}).get("name") or (r.get("builder") or {}).get("name") or "",
        "_hist": history,
    }


def _add_price(px, day, price):
    """Append only when the price changed; same-day changes overwrite."""
    if px and px[-1][1] == price:
        return
    if px and px[-1][0] == day:
        px[-1][1] = price
        if len(px) > 1 and px[-2][1] == price:
            px.pop()
        return
    px.append([day, price])


SUFFIX = {"street": "st", "drive": "dr", "avenue": "ave", "court": "ct", "lane": "ln", "road": "rd", "way": "wy",
          "place": "pl", "circle": "cir", "boulevard": "blvd", "parkway": "pkwy", "terrace": "ter"}


def address_key(h):
    """Same home, whichever source it came from."""
    words = re.sub(r"[^a-z0-9 ]", " ", f"{h['ad']} {h['un']}".lower()).split()
    return " ".join(SUFFIX.get(w, w) for w in words if w not in ("unit", "apt")) + "|" + h["z"]


def merge(state, records, query, cfg, today):
    """Apply one COMPLETE query result to `state` ({id: listing}).

    Returns counts. Homes in this query's areas that are missing from the
    result are marked as off the market.
    """
    seen, stats = set(), {"seen": 0, "new": 0, "cuts": 0, "raises": 0, "removed": 0, "ignored": 0}
    areas = {a["key"]: a for a in cfg["areas"]}
    mine = {i for i, h in state.items() if not h.get("off") and areas.get(h["a"], {}).get("query") == query}
    incoming = []
    for r in records:
        h = normalize(r, today)
        area = C.classify(h, cfg["areas"]) if h else None
        if not area or not cfg["price_min"] <= h["p"] <= cfg["price_max"]:
            stats["ignored"] += 1
            continue
        h["a"] = area
        incoming.append(h)
    if len(mine) >= 20 and len(incoming) < 0.3 * len(mine):
        raise ValueError(f"{query}: only {len(incoming)} homes returned but {len(mine)} were active; "
                         "looks like a source problem, keeping the previous data")
    ids, by_address = {h["id"] for h in incoming}, {}
    for i in mine - ids:
        by_address[address_key(state[i])] = i
    for h in incoming:
        if h["id"] not in state and address_key(h) in by_address:
            # listed under a new id (for example after a change of source): keep its history
            i = by_address.pop(address_key(h))
            state[h["id"]] = state.pop(i)
            mine.discard(i)
        hist, old = h.pop("_hist"), state.get(h["id"])
        seen.add(h["id"])
        stats["seen"] += 1
        if old is None:
            px = []
            for d, p in hist:
                _add_price(px, d, p)
            _add_price(px, px and today or h["ld"], h["p"])
            h.update(px=px, fs=today)
            stats["new"] += 1
        else:
            px, before = old["px"], old["p"]
            _add_price(px, today, h["p"])
            stats["cuts"] += h["p"] < before
            stats["raises"] += h["p"] > before
            h.update(px=px, fs=old["fs"], ax=old.get("ax"))
        h["ls"] = today
        state[h["id"]] = h
    for i in mine - seen:
        state[i]["off"] = today
        stats["removed"] += 1
    return stats


def purge(state, today, days):
    floor = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    for i in [i for i, h in state.items() if h.get("off") and h["off"] < floor]:
        del state[i]


# ---------------------------------------------------------------- files

def load_listings(folder):
    p = os.path.join(folder, "listings.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return {h["id"]: h for h in json.load(f)}


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def save_listings(folder, state):
    os.makedirs(folder, exist_ok=True)
    rows = [json.dumps(state[i], separators=(",", ":"), sort_keys=True) for i in sorted(state)]
    _write(os.path.join(folder, "listings.json"), "[\n" + ",\n".join(rows) + "\n]\n")


def load_json(folder, name, default):
    p = os.path.join(folder, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_json(folder, name, obj):
    os.makedirs(folder, exist_ok=True)
    _write(os.path.join(folder, name), json.dumps(obj, indent=1, sort_keys=True) + "\n")


def load_history(folder):
    p = os.path.join(folder, "history.csv")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_history(folder, old, new):
    """Rows are unique by (date, area); re-running a day replaces that day."""
    rows = {(r["date"], r["area"]): r for r in old}
    rows.update({(r["date"], r["area"]): r for r in new})
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, "history.csv")
    with open(p + ".tmp", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, HIST_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows[k] for k in sorted(rows))
    os.replace(p + ".tmp", p)
