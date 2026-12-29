"""Zillow Home Value Index (ZHVI): monthly typical home value by city or ZIP.

Free research CSVs from https://www.zillow.com/research/data/. Rows are
streamed, so the large files never sit in memory.
"""
import csv
import io
import urllib.request

BASE = "https://files.zillowstatic.com/research/public_csvs/zhvi/"
FILES = {"city": BASE + "City_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv",
         "zip": BASE + "Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"}


def _open(url):
    req = urllib.request.Request(url, headers={"User-Agent": "homewatch/1.0"})
    return io.TextIOWrapper(urllib.request.urlopen(req, timeout=120), encoding="utf-8", newline="")


def parse(stream, wanted, state, start):
    """wanted: {RegionName: area key}. Returns {area key: [[YYYY-MM, value], ...]}."""
    rd = csv.reader(stream)
    head = next(rd)
    name, st = head.index("RegionName"), head.index("State")
    months = [(i, c[:7]) for i, c in enumerate(head) if len(c) == 10 and c[4] == "-" and c[:7] >= start]
    if not months:
        raise ValueError("ZHVI file has no month columns")
    out = {}
    for row in rd:
        if row[st] == state and row[name] in wanted:
            pts = [[m, round(float(row[i]))] for i, m in months if i < len(row) and row[i]]
            key = wanted[row[name]]
            if len(pts) > len(out.get(key, [])):       # duplicate names: keep the longer series
                out[key] = pts
    return out


def fetch(areas, start, opener=_open):
    """City series first; ZIP series fills any area Zillow has no city row for."""
    series, src = {}, {}
    for kind, field in (("city", "zhvi_city"), ("zip", "zhvi_zip")):
        want = {a[field]: a["key"] for a in areas if a.get(field) and a["key"] not in series}
        if not want:
            continue
        with opener(FILES[kind]) as f:
            got = parse(f, want, areas[0]["state"], start)
        for k, v in got.items():
            if v:
                series[k] = v
                src[k] = kind if kind == "city" else "zip " + next(n for n, x in want.items() if x == k)
    if not series:
        raise ValueError("ZHVI: none of the configured areas were found")
    return {"series": series, "source": src}
