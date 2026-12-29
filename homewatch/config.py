"""Loads config.json and answers "which area does this home belong to?"."""
import json
import os
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site_assets")


def load(path=None):
    with open(path or os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    keys = [a["key"] for a in cfg["areas"]]
    if len(keys) != len(set(keys)):
        raise ValueError("config.json: area keys must be unique")
    for a in cfg["areas"]:
        if a["query"] not in cfg["queries"]:
            raise ValueError(f"config.json: area {a['key']} uses unknown query {a['query']}")
    if "source" not in cfg or "sources" not in cfg:
        raise ValueError("config.json is from an older version and has no \"source\" setting. "
                         "Copy config.json from the new download over it.")
    if cfg["source"] not in cfg["sources"]:
        raise ValueError(f"config.json: unknown source {cfg['source']}")
    if not 1 <= int(cfg["sources"][cfg["source"]]["billing_day"]) <= 28:
        raise ValueError("config.json: billing_day must be 1-28")
    return cfg


def today(cfg) -> date:
    """The current date where the homes are, not the UTC date of the build server."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(cfg["timezone"])).date()
    except Exception:                                   # Windows without tzdata
        return (datetime.now(timezone.utc) - timedelta(hours=8)).date()


def in_polygon(lat, lon, poly):
    """Ray casting. poly is a list of [lat, lon]."""
    inside, j = False, len(poly) - 1
    for i in range(len(poly)):
        (yi, xi), (yj, xj) = poly[i], poly[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def classify(home, areas):
    """Return the key of the first matching area, or None.

    Order matters: Mountain House (by ZIP) and River Islands (by geofence or
    street) come before the cities whose results they show up in.
    """
    street = (home.get("ad") or "").lower()
    for a in areas:
        if a.get("polygon"):
            if home.get("z") != "95330" and home.get("c") != "Lathrop":
                continue
            lat, lon = home.get("la"), home.get("lo")
            if lat is not None and lon is not None and in_polygon(lat, lon, a["polygon"]):
                return a["key"]
            if any(s.lower() in street for s in a.get("streets", [])):
                return a["key"]
            continue
        if home.get("z") in a.get("zips", []) or home.get("c") in a.get("cities", []):
            return a["key"]
    return None
