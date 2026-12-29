"""Per-home extras: up to 10 years of recorded prices, and schools with ratings.

One home costs one credit, so homes are done once, in order of interest, within
a nightly quota. Stored in data/details.json, keyed by address so the data
survives a change of listing source.

API.SH documents that its property reply holds "price and sale history" and
"nearby schools with ratings" but not the field names. The parser therefore
accepts the usual names, and enrich() stops after a few homes, logging the names
it did see, if nothing is recognised.
"""
import json
import os
import re
import time
from datetime import date, timedelta

from . import analytics as A
from . import api, store

FILE = "details.json"
YEARS = 10
TRIAL = 5                      # homes to try before deciding the reply format is unknown
SKIP = re.compile(r"rent|remov|withdr|expir|cancel|delist|pending|conting", re.I)


def _first(d, *names):
    for n in names:
        v = d.get(n)
        if v not in (None, "", [], {}):
            return v
    return None


def _number(v):
    if isinstance(v, dict):
        v = _first(v, "value", "rating", "score", "amount", "miles")
    if isinstance(v, bool) or v is None:
        return None
    m = re.search(r"\d[\d,]*\.?\d*", str(v))
    return float(m[0].replace(",", "")) if m else None


def _rows(obj, want, avoid=None, path=""):
    """Yield (path, dict) for every row of a list found under a key matching `want`."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not (avoid and re.search(avoid, k, re.I)):
                yield from _rows(v, want, avoid, f"{path}.{k}")
    elif isinstance(obj, list) and re.search(want, path, re.I):
        for x in obj:
            if isinstance(x, dict):
                yield path, x


def parse_events(r):
    """[[date, label, price], ...] oldest first: listings, price changes and sales."""
    out = set()
    for _, x in _rows(r, r"history|price_events", r"tax|estimate|permit|rent|school|broker|open_house"):
        d = _first(x, "date", "event_date", "time", "timestamp")
        label = _first(x, "event_name", "event", "event_type", "type", "status", "description")
        p = _number(_first(x, "price", "extracted_price", "list_price", "sold_price", "amount"))
        if isinstance(d, str) and re.match(r"\d{4}-\d\d-\d\d", d) and p and p >= 10000:
            label = str(label or "Price recorded").replace("_", " ").strip().capitalize()
            if not SKIP.search(label):
                out.add((d[:10], label, int(p)))
    sold, when = _number(r.get("last_sold_price")), r.get("last_sold_date")
    if sold and sold >= 10000 and isinstance(when, str) and not any(e[0] == when[:10] and "old" in e[1] for e in out):
        out.add((when[:10], "Sold", int(sold)))
    # a sale and a listing can share a day: put the sale first
    return [list(e) for e in sorted(out, key=lambda e: (e[0], not e[1].startswith("Sold"), e[1], -e[2]))]


def _levels(x):
    """'E', 'M', 'H' or a combination, from level names or grades."""
    v = _first(x, "education_levels", "levels", "level", "school_level", "type")
    text = " ".join(map(str, v)) if isinstance(v, list) else str(v or "")
    got = "".join(c for c, p in (("E", "elem|primary"), ("M", "middle|junior|intermediate"), ("H", "high|secondary"))
                  if re.search(p, re.sub(r"junior high", "junior", text, flags=re.I), re.I))
    if got:
        return got
    g = _first(x, "grades", "grade_range")
    if isinstance(g, dict):
        g = [g.get("low") or g.get("min"), g.get("high") or g.get("max")]
    toks = re.findall(r"PK|TK|KG|K|\d+", " ".join(map(str, g)) if isinstance(g, list) else str(g or ""), re.I)
    n = [int(t) if t.isdigit() else 0 for t in toks]
    if not n:
        return ""
    lo, hi = min(n), max(n)
    return ("E" if lo <= 4 else "") + ("M" if lo <= 7 and hi >= 7 else "") + ("H" if hi >= 10 else "")


def parse_schools(r, limit=9):
    """[{n: name, r: rating 1-10 or None, l: levels, m: miles, a: assigned, t: type}, ...]"""
    out = {}
    for path, x in _rows(r, "school", "broker|agent|district"):
        name = _first(x, "name", "school_name")
        if not isinstance(name, str):
            continue
        rating = _number(_first(x, "rating", "great_schools_rating", "greatschools_rating", "school_rating", "score"))
        miles = _number(_first(x, "distance_in_miles", "distance_miles", "distance_mi", "distance"))
        flag = _first(x, "assigned", "is_assigned")
        kind = str(_first(x, "funding_type", "funding", "school_type") or "").lower()
        s = {"n": name.strip(), "r": rating if rating and 1 <= rating <= 10 else None, "l": _levels(x),
             "m": None if miles is None else round(miles, 1),
             "a": bool(flag) if isinstance(flag, bool) else "assigned" in path.lower(),
             "t": kind if kind in ("public", "private", "charter") else ""}
        old = out.get(s["n"])
        if old:                                         # listed as both assigned and nearby
            s = {k: old[k] or s[k] for k in s}
        out[s["n"]] = s
    return sorted(out.values(), key=lambda s: (not s["a"], s["m"] is None, s["m"] or 0, s["n"]))[:limit]


def school_score(schools):
    """Average rating of one elementary, middle and high school: assigned first, else nearest."""
    picks = []
    for lv in "EMH":
        s = next((s for s in schools if lv in s["l"] and s["r"] and s["t"] != "private"), None)
        if s and s not in picks:
            picks.append(s)
    return round(sum(s["r"] for s in picks) / len(picks), 1) if picks else None


def field_names(r, depth=2):
    """The shape of a reply (names only, no values), for the log."""
    if isinstance(r, dict):
        if depth == 0:
            return "{}"
        return "{" + ", ".join(k + (":" + field_names(v, depth - 1) if isinstance(v, (dict, list)) and v else "")
                               for k, v in sorted(r.items())) + "}"
    if isinstance(r, list):
        return "[" + (field_names(r[0], depth) if r and isinstance(r[0], (dict, list)) else "") + "]"
    return ""


def recent(events, today, years=YEARS):
    """Events of the last `years`, plus the latest sale before that."""
    d = date.fromisoformat(today)
    cut = (d - timedelta(days=round(365.25 * years))).isoformat()
    older = [e for e in events if e[0] < cut and e[1].startswith("Sold")]
    return older[-1:] + [e for e in events if cut <= e[0] <= today]


def peak(events, px, today, years=YEARS):
    """[price, date, label] of the highest price recorded in the last `years`:
    listings, sales and the changes this site saw. Prices over three times
    today's are treated as typing errors in the records and ignored."""
    cut = (date.fromisoformat(today) - timedelta(days=round(365.25 * years))).isoformat()
    rows = [e for e in events if cut <= e[0] <= today] + [[d, "Asking price", p] for d, p in px if d >= cut]
    rows = [e for e in rows if e[2] <= 3 * px[-1][1]]
    if not rows:
        return None
    top = max(rows, key=lambda e: e[2])                 # the first of equal prices
    return [top[2], top[0], top[1]]


def exact_cuts(home, events, today):
    """Replace estimated price-cut dates with the recorded ones for this listing."""
    if not home.get("ax"):
        return False
    px = []
    for d, label, p in events:
        if home["ld"] <= d <= today and not label.startswith("Sold"):
            store._add_price(px, d, p)
    for d, p in home["px"]:
        if d > home["fs"] and px and d > px[-1][0]:     # changes this site saw itself
            store._add_price(px, d, p)
    if len(px) < 2 or px[-1][1] != home["p"]:
        return False                                    # does not lead to today's price: keep the estimate
    home["px"], home["ax"] = px, None
    return True


def order(homes, have, today, scores=None):
    """New listings, then the best deals, then recent price cuts, then the rest;
    newest first in each group. `scores` is {id: deal score}."""
    def rank(h):
        s = A.price_stats(h["px"], today)
        good = ((scores or {}).get(h["id"]) or 0) >= 4
        group = 0 if A.days(h["ld"], today) <= 7 else 1 if good else 2 if s["ago"] is not None and s["ago"] <= 30 else 3
        return group, -date.fromisoformat(h["ld"]).toordinal(), h["id"]
    todo = [h for h in homes if not h.get("off") and h["id"].startswith("r") and store.address_key(h) not in have]
    return sorted(todo, key=rank)


def load(folder):
    return store.load_json(folder, FILE, {})


def save(folder, det):
    os.makedirs(folder, exist_ok=True)
    rows = [json.dumps(k) + ":" + json.dumps(det[k], separators=(",", ":"), sort_keys=True) for k in sorted(det)]
    store._write(os.path.join(folder, FILE), "{\n" + ",\n".join(rows) + "\n}\n")


def enrich(client, state, folder, quota, today, log=print, warn=print, minutes=15, clock=time.monotonic, scores=None):
    """Fetch details for up to `quota` homes. Never raises: listings matter more."""
    det, start = load(folder), clock()
    live = {store.address_key(h) for h in state.values()}
    det = {k: v for k, v in det.items() if k in live}
    known = {"ev": any(v["ev"] for v in det.values()), "sc": any(v["sc"] for v in det.values())}
    todo, done, fixed, errors, shape = order(state.values(), det, today, scores), 0, 0, 0, ""
    for h in todo[:max(0, quota)]:
        if clock() - start > 60 * minutes:
            log("  details: time limit reached, the rest continues tomorrow")
            break
        try:
            r = client.property(h["id"][1:])
        except (api.AuthError, api.BudgetExceeded) as e:
            log(f"  details: stopped, {e}")
            break
        except api.ApiError as e:
            errors += 1
            if errors >= 3:
                log(f"  details: stopped after 3 errors, {e}")
                break
            continue
        shape = shape or field_names(r)
        d = {"d": today, "ev": parse_events(r), "sc": parse_schools(r)}
        det[store.address_key(h)] = d
        known = {k: known[k] or bool(d[k]) for k in known}
        fixed += exact_cuts(h, d["ev"], today)
        done += 1
        if done == TRIAL and not all(known.values()):
            missing = " or ".join(n for k, n in (("ev", "price history"), ("sc", "schools")) if not known[k])
            warn(f"No {missing} recognised in the first {TRIAL} homes, so no more credits were spent. "
                 f"Fields in the reply: {shape[:1500]}")
            for x in todo[:TRIAL]:                      # try them again once the parser is fixed
                det.pop(store.address_key(x), None)
            break
        if done % 25 == 0:
            save(folder, det)
    save(folder, det)
    left = len(order(state.values(), det, today))
    log(f"  details: {done} homes added, {left} still to do, {fixed} price-cut dates made exact")
    return done
