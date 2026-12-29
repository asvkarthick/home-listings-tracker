"""Builds the static website from data/."""
import json
import os
import shutil
from datetime import datetime, timezone

from . import __version__
from . import analytics as A
from . import config as C
from . import details as X
from . import store
from .sources import SOURCES


def build(cfg, folder, out):
    state = store.load_listings(folder)
    meta = store.load_json(folder, "meta.json", {})
    if not state:
        raise SystemExit(f"No listings in {folder}/. Run `python -m homewatch fetch` or `python -m homewatch demo` first.")
    today = max(meta.get("queries", {}).values(), default=max(h["ls"] for h in state.values()))
    active = [h for h in state.values() if not h.get("off")]
    det, schools = X.load(folder), {}
    scores = A.score(active, cfg["score_weights"], today)
    rows = []
    for h in sorted(active, key=lambda x: x["id"]):
        s, ps = scores[h["id"]], A.price_stats(h["px"], today)
        row = {k: h.get(k) for k in ("id", "ad", "un", "c", "z", "a", "la", "lo", "ty", "lt", "bd", "ba", "sf",
                                     "lot", "yr", "hoa", "p", "ld", "mls", "of", "ls", "px", "ax", "u")}
        row.update(sc=s["score"], sg=s["signal"], g=s["grades"], fp=[None if p is None else round(p) for p in s["pct"]],
                   ex=None if s["exp"] is None else round(s["exp"], -3),
                   cut=round(ps["cut"], 4), hi=ps["high"], cd=ps["last"], ca=round(ps["last_amt"], 4), cn=ps["n"])
        x = det.get(store.address_key(h))
        if x:
            row["ev"], row["dd"] = X.recent(x["ev"], today), x["d"]
            pk = X.peak(x["ev"], h["px"], today)
            if pk and x["ev"]:
                row["pk"], row["pd"] = pk, round(1 - h["p"] / pk[0], 4)
            row["sr"] = X.school_score(x["sc"])
            row["s"] = [[schools.setdefault((c["n"], c["r"], c["l"], c["t"]), len(schools)), c["m"], int(c["a"])] for c in x["sc"]]
        rows.append(row)
    areas = [{"key": a["key"], "name": a["name"], "note": a.get("note", ""),
              "asof": meta.get("queries", {}).get(a["query"])} for a in cfg["areas"]]
    hist = {}
    for r in store.load_history(folder):
        hist.setdefault(r["area"], []).append(
            [r["date"]] + [float(r[c]) if r[c] != "" else None for c in store.HIST_COLS[2:]])
    data = {"today": today, "built": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "source": SOURCES[cfg["source"]].LABEL,
            "version": __version__, "demo": bool(meta.get("demo")), "areas": areas, "schools": [list(k) for k in schools], "homes": rows, "hist": hist,
            "histCols": store.HIST_COLS[2:], "zhvi": store.load_json(folder, "zhvi.json", {"series": {}, "source": {}}),
            "weights": cfg["score_weights"], "factors": A.FACTORS}
    if os.path.isdir(out):
        shutil.rmtree(out)
    shutil.copytree(C.ASSETS, out)
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    # "</" is escaped so a listing field can never close the script element
    text = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    with open(os.path.join(out, "data", "site.js"), "w", encoding="utf-8") as f:
        f.write("window.HW=" + text + ";\n")
    open(os.path.join(out, ".nojekyll"), "w").close()
    return len(rows)
