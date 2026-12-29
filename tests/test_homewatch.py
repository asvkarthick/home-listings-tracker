"""Offline tests: no network and no API key needed."""
import csv
import io
import json
import os
import urllib.error
from datetime import date

import pytest

from homewatch import analytics as A
from homewatch import cli
from homewatch import config as C
from homewatch import api as R
from homewatch import site, store, zhvi
from homewatch.apish import ApiSh, to_record
from homewatch.rentcast import RentCast

CFG = C.load()
RC = dict(CFG, source="rentcast")
T0, T1, T2 = "2026-12-01", "2026-12-02", "2026-12-03"


def rec(i, price, city="Tracy", z="95376", **kw):
    r = {"id": f"h{i}", "addressLine1": f"{i} Test St", "city": city, "state": "CA", "zipCode": z, "latitude": 37.73,
         "longitude": -121.43, "propertyType": "Single Family", "bedrooms": 4, "bathrooms": 2.5, "squareFootage": 1500 + 40 * i,
         "listingType": "Standard", "price": price, "listedDate": "2026-11-20T00:00:00.000Z",
         "listingAgent": {"name": "Jane Agent", "phone": "555", "email": "jane@x.com"}, "listingOffice": {"name": "Acme Realty"}}
    r.update(kw)
    return r


def budget(tmp_path, limit=48, day=date(2026, 12, 28), bday=1):
    return R.Budget(str(tmp_path / "u.json"), limit, bday, day)


# ---- areas
@pytest.mark.parametrize("home,area", [
    ({"c": "Tracy", "z": "95391"}, "mountain-house"),                              # USPS may still say Tracy
    ({"c": "Tracy", "z": "95377"}, "tracy"),
    ({"c": "Lathrop", "z": "95330", "la": 37.785, "lo": -121.335}, "river-islands"),
    ({"c": "Lathrop", "z": "95330", "la": 37.817, "lo": -121.289}, "lathrop"),
    ({"c": "Lathrop", "z": "95330", "ad": "825 River Bend Dr"}, "river-islands"),   # no coordinates
    ({"c": "Stockton", "z": "95206", "la": 37.785, "lo": -121.335}, None),
])
def test_classify(home, area):
    assert C.classify(home, CFG["areas"]) == area


# ---- price history
def test_cut_is_detected_and_dated():
    s = {}
    store.merge(s, [rec(1, 800000)], "tracy", CFG, T0)
    st = store.merge(s, [rec(1, 760000)], "tracy", CFG, T2)
    assert st["cuts"] == 1 and s["h1"]["px"] == [["2026-11-20", 800000], [T2, 760000]]
    p = A.price_stats(s["h1"]["px"], T2)
    assert p["cut"] == pytest.approx(.05) and p["last"] == T2 and p["ago"] == 0


def test_unchanged_price_adds_nothing_and_same_day_rerun_is_idempotent():
    s = {}
    for d in (T0, T1, T1):
        store.merge(s, [rec(1, 800000)], "tracy", CFG, d)
    assert len(s["h1"]["px"]) == 1
    store.merge(s, [rec(1, 700000)], "tracy", CFG, T1)
    store.merge(s, [rec(1, 700000)], "tracy", CFG, T1)
    assert len(s["h1"]["px"]) == 2


def test_relisting_at_lower_price_counts_but_old_sales_do_not():
    h = {"2019-05-01": {"event": "Sale Listing", "price": 990000}, "2026-09-01": {"event": "Sale Listing", "price": 850000},
         "2026-10-01": {"event": "Rental Listing", "price": 3500}, "2026-11-20": {"event": "Sale Listing", "price": 800000}}
    s = {}
    store.merge(s, [rec(1, 800000, history=h)], "tracy", CFG, T0)
    assert s["h1"]["px"] == [["2026-09-01", 850000], ["2026-11-20", 800000]]


def test_raise_after_cut():
    p = A.price_stats([[T0, 100], [T1, 90], [T2, 95]], T2)
    assert p["cut"] == pytest.approx(.05) and p["last"] == T1 and p["n"] == 1


# ---- leaving the market
def test_missing_home_goes_off_market_only_for_its_own_query():
    s = {}
    store.merge(s, [rec(1, 700000), rec(2, 700000)], "tracy", CFG, T0)
    store.merge(s, [rec(3, 600000, "Manteca", "95336")], "manteca", CFG, T1)
    assert not s["h1"].get("off")
    store.merge(s, [rec(1, 700000)], "tracy", CFG, T1)
    assert s["h2"]["off"] == T1 and not s["h1"].get("off")
    store.merge(s, [rec(1, 700000), rec(2, 690000)], "tracy", CFG, T2)
    assert not s["h2"].get("off") and len(s["h2"]["px"]) == 2


def test_suspicious_shrink_is_rejected():
    s = {}
    store.merge(s, [rec(i, 700000) for i in range(40)], "tracy", CFG, T0)
    with pytest.raises(ValueError):
        store.merge(s, [], "tracy", CFG, T1)
    assert not any(h.get("off") for h in s.values())


def test_agent_contacts_are_not_stored():
    s = {}
    store.merge(s, [rec(1, 700000)], "tracy", CFG, T0)
    assert "jane" not in json.dumps(s).lower() and s["h1"]["of"] == "Acme Realty"


# ---- API client and budget
def test_paging(tmp_path):
    calls = []

    def http(url, key):
        calls.append(url)
        return [{}] * (500 if "offset=0" in url else 3)
    b = budget(tmp_path)
    assert len(RentCast("k", b, ["Condo", "Townhouse"], http).sale_listings({"city": "Tracy", "state": "CA"})) == 503
    assert len(calls) == 2 and b.used == 2 and "Condo%7CTownhouse" in calls[0]
    assert budget(tmp_path).used == 2                                  # survives a restart


def test_limit_is_never_exceeded(tmp_path):
    c = RentCast("k", budget(tmp_path, limit=1), [], lambda u, k: [{}] * 500)
    with pytest.raises(R.BudgetExceeded):
        c.sale_listings({})


def test_errors(tmp_path):
    def fail(code):
        def http(url, key):
            raise urllib.error.HTTPError(url, code, "x", {}, None)
        return http
    waits = []
    with pytest.raises(R.ApiError, match="3 tries"):
        RentCast("SECRET", budget(tmp_path), [], fail(503), waits.append).sale_listings({})
    assert len(waits) == 2
    with pytest.raises(R.ApiError) as e:
        RentCast("SECRET", budget(tmp_path), [], fail(401)).sale_listings({})
    assert "SECRET" not in str(e.value)
    assert RentCast("k", budget(tmp_path), [], fail(404)).sale_listings({}) == []


def test_refused_key_explains_itself_costs_nothing_and_stops(tmp_path, monkeypatch, capsys):
    calls = []

    def http(url, key):
        calls.append(url)
        body = json.dumps({"status": 403, "error": "billing/subscription-inactive", "message": "No plan\n::x for SECRET"})
        raise urllib.error.HTTPError(url, 403, "x", {}, io.BytesIO(body.encode()))
    monkeypatch.setattr(C, "load", lambda p=None: RC)
    monkeypatch.setenv("RENTCAST_API_KEY", "SECRET")
    monkeypatch.setattr(R, "_http", http)
    monkeypatch.setattr(zhvi, "fetch", lambda *a: 1 / 0)
    assert cli.main(["fetch", "--data", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert len(calls) == 1 and "billing/subscription-inactive" in out and "SECRET" not in out and "\n::x" not in out
    assert set(json.load(open(tmp_path / "api_usage_rentcast.json")).values()) == {0}


def test_billing_period():
    assert R.billing_period(date(2027, 1, 3), 15) == (date(2026, 12, 15), date(2027, 1, 15))
    assert R.billing_period(date(2026, 12, 15), 15) == (date(2026, 12, 15), date(2027, 1, 15))


def test_free_plan_pacing_over_a_month(tmp_path):
    """48 requests must last the month and no area may go more than 6 days stale."""
    qs, last, worst = list(CFG["queries"]), {}, 0
    for d in range(1, 32):
        b = budget(tmp_path, day=date(2026, 12, d))
        for q in R.plan_queries(qs, last, b):
            b.spend()
            last[q] = f"2026-12-{d:02d}"
        worst = max([worst] + [d - int(last[q][-2:]) for q in qs])
    assert b.used <= 48 and worst <= 6


# ---- scoring
def test_percentiles_and_score():
    assert A.percentile_ranks([1, 1, None, 3]) == pytest.approx([100 / 3, 100 / 3, None, 250 / 3])
    s = {}
    store.merge(s, [rec(i, 600000 + 9000 * i) for i in range(30)] + [rec(50, 500000), rec(51, 700000, squareFootage=None)], "tracy", CFG, T0)
    r = A.score(list(s.values()), CFG["score_weights"], T0)
    assert r["h50"]["score"] == max(x["score"] for x in r.values() if x["score"])
    assert r["h51"]["signal"] == "Not scored"
    assert all(1 <= x["score"] <= 5 for x in r.values() if x["score"])


# ---- Zillow
def zcsv(rows):
    f = io.StringIO()
    csv.writer(f).writerows([["RegionID", "SizeRank", "RegionName", "RegionType", "StateName", "State", "2014-12-31", "2026-10-31", "2026-11-30"]] + rows)
    f.seek(0)
    return f


def test_zhvi_city_then_zip_fallback():
    files = {"City": [[1, 1, "Tracy", "city", "CA", "CA", 1, 700000.4, 701000], [2, 2, "Tracy", "city", "MN", "MN", 1, 2, 3]],
             "Zip_": [[3, 3, "95391", "zip", "CA", "CA", 1, "", 900000]]}
    z = zhvi.fetch(CFG["areas"], "2015-01", lambda u: zcsv(files[u.split("/")[-1][:4]]))
    assert z["series"]["tracy"] == [["2026-10", 700000], ["2026-11", 701000]]
    assert z["series"]["mountain-house"] == [["2026-11", 900000]] and z["source"]["mountain-house"] == "zip 95391"


# ---- whole pipeline
def test_fetch_and_site_end_to_end(tmp_path, monkeypatch):
    data, out = str(tmp_path / "data"), str(tmp_path / "site")
    monkeypatch.setattr(C, "load", lambda p=None: RC)
    monkeypatch.setenv("RENTCAST_API_KEY", "k")
    monkeypatch.setattr(C, "today", lambda cfg: date(2026, 12, 28))
    monkeypatch.setattr(zhvi, "fetch", lambda *a: 1 / 0)                  # Zillow down: must not matter

    def http(url, key):
        if "Livermore" in url:
            raise urllib.error.HTTPError(url, 400, "x", {}, None)
        return [rec(1, 800000, addressLine1="</script><b>x")] if "Tracy" in url else []
    monkeypatch.setattr(R, "_http", http)
    assert cli.main(["fetch", "--data", data]) == 1                       # reports the failure...
    meta = json.load(open(os.path.join(data, "meta.json")))
    assert "tracy" in meta["queries"] and "livermore" not in meta["queries"]    # ...but keeps the rest
    assert cli.main(["site", "--data", data, "--out", out]) == 0
    js = open(os.path.join(out, "data", "site.js"), encoding="utf-8").read()
    assert "</script" not in js and json.loads(js[len("window.HW="):-2])["homes"][0]["p"] == 800000
    assert cli.main(["status", "--data", data]) == 1


def test_demo_never_mixes_with_real_data(tmp_path, monkeypatch):
    d = str(tmp_path / "d")
    assert cli.main(["demo", "--data", d, "--days", "20", "--date", "2026-12-28"]) == 0
    monkeypatch.setenv("RENTCAST_API_KEY", "k")
    assert cli.main(["fetch", "--data", d]) == 2
    os.remove(os.path.join(d, "meta.json"))
    assert cli.main(["demo", "--data", d]) == 2
    assert site.build(CFG, d, str(tmp_path / "s")) > 300


# ---- API.SH, the free default source
def ash(i, price, **kw):
    """Shaped like the example in https://api.sh/docs/realtor-search"""
    h = {"property_id": str(i), "url": f"https://www.realtor.com/realestateandhomes-detail/{i}", "status": "for_sale",
         "address": f"{i} Test St", "unit": None, "city": "Tracy", "state": "CA", "zip": "95376", "latitude": 37.7, "longitude": -121.4,
         "list_price": price, "price_reduced_amount": None, "list_date": "2026-10-01T23:33:53.000000Z", "hoa_fee": None,
         "property_type": "single_family", "beds": 4, "baths": None, "baths_full": 2, "baths_half": 1, "sqft": 2000, "lot_sqft": 5000,
         "year_built": 1999, "flags": {"is_pending": None, "is_new_construction": False}, "description": "Lovely", "photo": "https://x/y.jpg"}
    h.update(kw)
    return h


def reply(homes, total=None, nxt=None):
    return {"homes": homes, "total": len(homes) if total is None else total, "next_page": nxt}


def test_apish_record_keeps_facts_only():
    s = {}
    store.merge(s, [to_record(ash(1, 800000))], "tracy", CFG, T0)
    h = s["r1"]
    assert (h["ba"], h["ty"], h["ld"], h["a"]) == (2.5, "Single Family", "2026-10-01", "tracy")
    assert "Lovely" not in json.dumps(h) and "y.jpg" not in json.dumps(h)
    assert to_record(ash(2, 1, flags={"is_pending": True})) is None and to_record(ash(2, 1, flags={"is_plan": True})) is None


def test_apish_paging_and_incomplete_results(tmp_path):
    urls = []

    def http(url, headers):
        urls.append(url)
        assert headers["x-api-key"] == "k"
        return reply([ash(1, 5e5)] * 200, 201, 2) if "page=1" in url else reply([ash(2, 5e5)], 201)
    b = budget(tmp_path)
    assert len(ApiSh("k", b, ["condos", "mobile"], http).sale_listings({"city": "Tracy", "state": "CA"})) == 201
    assert b.used == 2 and "location=Tracy%2C+CA" in urls[0] and "property_type=condos%2Cmobile" in urls[0]
    with pytest.raises(R.ApiError, match="incomplete"):
        ApiSh("k", b, [], lambda u, h: reply([ash(1, 5e5)], 50)).sale_listings({"zipCode": "95391"})


def test_apish_earlier_cuts_get_approximate_dates(tmp_path):
    homes = [ash(1, 760000, price_reduced_amount=40000), ash(2, 500000, price_reduced_amount=10000), ash(3, 600000)]

    def http(url, headers):
        return reply(homes[:1] if "within_days=7" in url else [] if "within_days=30" in url else homes)
    b = budget(tmp_path)
    recs = ApiSh("k", b, [], http).sale_listings({"zipCode": "95376"}, first=True)
    assert b.used == 3
    s = {}
    store.merge(s, recs, "tracy", CFG, "2026-12-29")
    assert s["r1"]["px"] == [["2026-10-01", 800000], ["2026-12-25", 760000]] and s["r1"]["ax"] == "2026-12-25"
    assert A.price_stats(s["r2"]["px"], "2026-12-29")["ago"] == 60 and len(s["r3"]["px"]) == 1
    store.merge(s, recs, "tracy", CFG, "2026-12-30")                       # next night adds nothing
    assert len(s["r1"]["px"]) == 2 and s["r1"]["ax"] == "2026-12-25"


def test_apish_out_of_credits(tmp_path):
    def http(url, headers):
        raise urllib.error.HTTPError(url, 402, "x", {}, io.BytesIO(b'{"success":false,"error":"Not enough credits"}'))
    b = budget(tmp_path)
    with pytest.raises(R.AuthError, match="Not enough credits.*nothing was charged"):
        ApiSh("k", b, [], http).sale_listings({"zipCode": "95391"})
    assert b.used == 0


def test_changing_source_keeps_price_history():
    s = {}
    store.merge(s, [to_record(ash(1, 800000))], "tracy", CFG, T0)
    st = store.merge(s, [rec(1, 780000, addressLine1="1 Test Street")], "tracy", RC, T1)
    assert list(s) == ["h1"] and s["h1"]["px"][-2:] == [["2026-10-01", 800000], [T1, 780000]]
    assert st["new"] == 0 and st["cuts"] == 1 and st["removed"] == 0


def test_default_source_runs_every_area_every_night(tmp_path, monkeypatch):
    d = str(tmp_path)
    monkeypatch.setenv("APISH_KEY", "k")
    monkeypatch.setattr(zhvi, "fetch", lambda *a: 1 / 0)
    monkeypatch.setattr(R, "_http", lambda u, h: reply([ash(1, 700000)] * 150, 450, 2) if "page=1&" in u + "&" else
                        reply([ash(1, 700000)] * 150, 450, 3 if "page=2" in u else None))
    for day in range(1, 32):
        monkeypatch.setattr(C, "today", lambda cfg, day=day: date(2026, 12, day))
        assert cli.main(["fetch", "--data", d]) == 0
        assert set(json.load(open(tmp_path / "meta.json"))["queries"].values()) == {f"2026-12-{day:02d}"}
    assert json.load(open(tmp_path / "api_usage_apish.json"))["2026-12-01"] == 31 * 15      # 3 pages an area: half the allowance


def test_old_config_gets_a_clear_message(tmp_path, capsys):
    old = {k: v for k, v in CFG.items() if k not in ("source", "sources")}
    p = tmp_path / "c.json"
    p.write_text(json.dumps(old))
    assert cli.main(["--config", str(p), "fetch", "--data", str(tmp_path)]) == 2
    assert "older version" in capsys.readouterr().out


def test_version_is_in_the_changelog_and_on_the_site(tmp_path):
    from homewatch import __version__
    text = open(os.path.join(C.ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    assert text.split("\n## ")[1].split(" ")[0] == __version__              # newest entry first
    d, out = str(tmp_path / "d"), str(tmp_path / "s")
    cli.main(["demo", "--data", d, "--days", "3", "--date", "2026-12-28"])
    site.build(CFG, d, out)
    assert f'"version":"{__version__}"' in open(os.path.join(out, "data", "site.js"), encoding="utf-8").read()
