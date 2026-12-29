"""Price cuts, deal score and area snapshots. Pure functions, no I/O."""
import math
from datetime import date
from statistics import median

FACTORS = ["value", "price_cuts", "time_on_market", "carrying_cost"]
GRADES = [(97, "A+"), (90, "A"), (83, "A-"), (75, "B+"), (65, "B"), (55, "B-"), (45, "C+"),
          (35, "C"), (25, "C-"), (15, "D+"), (8, "D"), (3, "D-"), (0, "F")]
# score is spread evenly over 1-5, so these cuts mean: best 10%, next 15%, middle 40%, next 20%, last 15%
SIGNALS = [(4.6, "Top deal"), (4.0, "Good deal"), (2.4, "Average"), (1.6, "Below average"), (0, "Weak")]


def days(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def grade(pct):
    return next(g for cut, g in GRADES if pct >= cut)


def signal(score):
    return next(s for cut, s in SIGNALS if score >= cut)


def price_stats(px, today):
    """px = [[date, price], ...] oldest first.
    cut  : fraction below the highest price asked (0 if none)
    ld   : date of the most recent decrease; la : its size as a fraction
    """
    now, high = px[-1][1], max(p for _, p in px)
    last_day, last_amt = None, 0.0
    for (_, p0), (d1, p1) in zip(px, px[1:]):
        if p1 < p0:
            last_day, last_amt = d1, 1 - p1 / p0
    n = sum(p1 < p0 for (_, p0), (_, p1) in zip(px, px[1:]))
    return {"cut": 1 - now / high, "high": high, "last": last_day, "last_amt": last_amt, "n": n,
            "ago": days(last_day, today) if last_day else None}


def percentile_ranks(values):
    """Mid-rank percentiles 0-100; None stays None. Ties share a rank."""
    known = sorted(v for v in values if v is not None)
    if not known:
        return [None] * len(values)
    pos = {}
    for i, v in enumerate(known):
        lo, _ = pos.get(v, (i, i))
        pos[v] = (lo, i)
    n = len(known)
    return [None if v is None else 100 * ((pos[v][0] + pos[v][1]) / 2 + 0.5) / n for v in values]


def _fit(xs, ys):
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx > 1e-9 else 0.0
    return my - b * mx, b


def expected_prices(homes, min_n=12):
    """Asking price expected for a home's size, from log(price) ~ log(sqft)
    within its area. Areas with too few homes borrow the pooled fit."""
    ok = [h for h in homes if h.get("sf") and h["sf"] >= 300]
    if len(ok) < 3:
        return {}
    fits = {None: _fit([math.log(h["sf"]) for h in ok], [math.log(h["p"]) for h in ok])}
    for a in {h["a"] for h in ok}:
        g = [h for h in ok if h["a"] == a]
        if len(g) >= min_n:
            fits[a] = _fit([math.log(h["sf"]) for h in g], [math.log(h["p"]) for h in g])
    return {h["id"]: math.exp(sum(c * v for c, v in zip(fits.get(h["a"], fits[None]), (1, math.log(h["sf"])))))
            for h in ok}


def score(homes, weights, today):
    """{id: {score, signal, pct[4], grades[4], exp}} for active homes.
    A factor with no data (e.g. no square footage) is dropped and the other
    weights are scaled up. A home without square footage is not scored."""
    exp, stats = expected_prices(homes), {h["id"]: price_stats(h["px"], today) for h in homes}
    raw = {f: [] for f in FACTORS}
    for h in homes:
        s = stats[h["id"]]
        e = exp.get(h["id"])
        raw["value"].append(None if e is None else 1 - h["p"] / e)
        # a cut counts fully when fresh and half after 60 days
        fresh = 0 if s["ago"] is None else max(0.5, 1 - s["ago"] / 120)
        raw["price_cuts"].append(s["cut"] * fresh if s["last"] else 0.0)
        raw["time_on_market"].append(float(days(h["ld"], today)))
        raw["carrying_cost"].append(None if h.get("hoa") is None else -h["hoa"] / h["p"])
    pct = {f: percentile_ranks(raw[f]) for f in FACTORS}
    out = {}
    for i, h in enumerate(homes):
        ps = [pct[f][i] for f in FACTORS]
        if ps[0] is None:
            out[h["id"]] = {"score": None, "signal": "Not scored", "pct": ps, "exp": None,
                            "grades": [None if p is None else grade(p) for p in ps]}
            continue
        w = [weights[f] if p is not None else 0 for f, p in zip(FACTORS, ps)]
        val = sum(a * b for a, b in zip(w, (p or 0 for p in ps))) / sum(w)
        out[h["id"]] = {"raw": val, "pct": ps, "exp": exp[h["id"]], "grades": [None if p is None else grade(p) for p in ps]}
    ids = [i for i in out if "raw" in out[i]]
    for i, p in zip(ids, percentile_ranks([out[i].pop("raw") for i in ids])):
        out[i]["score"] = round(1 + 4 * p / 100, 2)      # spread the blend evenly over 1-5
        out[i]["signal"] = signal(out[i]["score"])
    return out


def snapshot(homes, area, today):
    """One history.csv row for a list of active homes."""
    if not homes:
        return {"date": today, "area": area, "active": 0, "median_price": "", "median_ppsf": "",
                "median_dom": "", "new_7d": 0, "cut_share_30d": "", "median_cut_pct": ""}
    ppsf = [h["p"] / h["sf"] for h in homes if h.get("sf")]
    st = [price_stats(h["px"], today) for h in homes]
    recent = [s for s in st if s["ago"] is not None and s["ago"] <= 30]
    return {"date": today, "area": area, "active": len(homes),
            "median_price": round(median(h["p"] for h in homes)),
            "median_ppsf": round(median(ppsf)) if ppsf else "",
            "median_dom": round(median(days(h["ld"], today) for h in homes)),
            "new_7d": sum(days(h["ld"], today) <= 7 for h in homes),
            "cut_share_30d": round(len(recent) / len(homes), 4),
            "median_cut_pct": round(median(s["last_amt"] for s in recent), 4) if recent else ""}
