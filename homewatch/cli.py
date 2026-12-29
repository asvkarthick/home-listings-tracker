"""python -m homewatch fetch | site | demo | status"""
import argparse
import os
import sys
from datetime import date, timedelta

from . import analytics as A
from . import config as C
from . import demo as D
from . import rentcast as R
from . import site, store, zhvi


def log(msg):
    print(msg, flush=True)


def gh_error(msg):
    log(("::error::" if os.environ.get("GITHUB_ACTIONS") else "ERROR: ") + msg)


def record(cfg, folder, state, meta, done, today):
    """Save state plus one trend row per refreshed area, and one for all areas."""
    store.purge(state, today, cfg["keep_removed_days"])
    active = [h for h in state.values() if not h.get("off")]
    rows = [A.snapshot([h for h in active if h["a"] == a["key"]], a["key"], today)
            for a in cfg["areas"] if a["query"] in done]
    if rows and all(q in meta["queries"] for q in cfg["queries"]):
        rows.append(A.snapshot(active, "all", today))
    store.save_listings(folder, state)
    store.save_history(folder, store.load_history(folder), rows)
    store.save_json(folder, "meta.json", meta)


def cmd_fetch(args, cfg):
    today = C.today(cfg)
    iso, folder, failed = today.isoformat(), args.data, []
    meta = store.load_json(folder, "meta.json", {})
    if meta.get("demo"):
        gh_error(f"{folder}/ holds demo data. Delete it before fetching real listings.")
        return 2
    meta.setdefault("queries", {})
    rc = cfg["rentcast"]
    budget = R.Budget(os.path.join(folder, "api_usage.json"), rc["monthly_request_limit"], rc["billing_day"], today)
    try:
        client = R.Client(os.environ.get("RENTCAST_API_KEY", "").strip(), budget)
        plan = R.plan_queries(list(cfg["queries"]), meta["queries"], budget, force=args.all)
        log(f"{iso}: {budget.used}/{budget.limit} requests used this period; tonight: {', '.join(plan) or 'nothing due'}")
        state, done = store.load_listings(folder), []
        for q in plan:
            try:
                recs = client.sale_listings(cfg["queries"][q], cfg["property_types"])
                s = store.merge(state, recs, q, cfg, iso)
            except R.BudgetExceeded as e:
                log(f"  {q}: skipped, {e}")
                break
            except (R.ApiError, ValueError) as e:
                gh_error(f"{q}: {e}")
                failed.append(q)
                continue
            meta["queries"][q] = iso
            done.append(q)
            log(f"  {q}: " + ", ".join(f"{k} {v}" for k, v in s.items()))
        if done:
            record(cfg, folder, state, meta, done, iso)
    except R.ApiError as e:
        gh_error(str(e))
        failed.append("rentcast")
    # ZHVI changes monthly, so check it weekly
    z = store.load_json(folder, "zhvi.json", {})
    if not z or (today - date.fromisoformat(z["fetched"])).days >= 7:
        try:
            z = dict(zhvi.fetch(cfg["areas"], cfg["zhvi_start"]), fetched=iso)
            store.save_json(folder, "zhvi.json", z)
            log(f"  zhvi: {len(z['series'])} areas, latest {max(s[-1][0] for s in z['series'].values())}")
        except Exception as e:                          # trend line is optional: keep the old one
            log(f"  zhvi: not updated ({e})")
    log(f"Requests used this period: {budget.used}/{budget.limit}")
    return 1 if failed else 0


def cmd_demo(args, cfg):
    if os.path.exists(os.path.join(args.data, "listings.json")) and \
            not store.load_json(args.data, "meta.json", {}).get("demo"):
        gh_error(f"{args.data}/ holds real listings; use another --data folder for the demo.")
        return 2
    end = date.fromisoformat(args.date) if args.date else C.today(cfg)
    for n in ("listings.json", "history.csv", "meta.json"):
        p = os.path.join(args.data, n)
        if os.path.exists(p):
            os.remove(p)
    market = D.DemoMarket(end - timedelta(days=args.days))
    state, meta, rows, qs = {}, {"demo": True, "queries": {}}, [], list(cfg["queries"])
    for _ in range(args.days):
        market.step()
        iso = market.day.isoformat()
        for q in qs:
            store.merge(state, market.query(cfg["areas"], q), q, cfg, iso)
            meta["queries"][q] = iso
        active = [h for h in state.values() if not h.get("off")]
        rows += [A.snapshot([h for h in active if h["a"] == a["key"]], a["key"], iso) for a in cfg["areas"]]
        rows.append(A.snapshot(active, "all", iso))
    store.purge(state, iso, cfg["keep_removed_days"])
    store.save_listings(args.data, state)
    store.save_history(args.data, [], rows)
    store.save_json(args.data, "meta.json", meta)
    store.save_json(args.data, "zhvi.json", dict(D.demo_zhvi(cfg["areas"], cfg["zhvi_start"], end), fetched=iso))
    log(f"Demo data for {args.days} nights written to {args.data}/ (invented homes)")
    return 0


def cmd_site(args, cfg):
    log(f"Built {args.out}/ with {site.build(cfg, args.data, args.out)} active listings")
    return 0


def cmd_status(args, cfg):
    """Fails when the data is stale, so GitHub emails you about a broken job."""
    today, q = C.today(cfg), store.load_json(args.data, "meta.json", {}).get("queries", {})
    bad = False
    for name in cfg["queries"]:
        age = (today - date.fromisoformat(q[name])).days if name in q else None
        log(f"{name:16} " + ("never fetched" if age is None else f"{q[name]} ({age} days old)"))
        bad |= age is None or age > args.max_age
    if bad:
        gh_error(f"Some areas are older than {args.max_age} days. See the log of the fetch step.")
    return int(bad)


def main(argv=None):
    p = argparse.ArgumentParser(prog="homewatch")
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, hlp in (("fetch", cmd_fetch, "pull listings and update data/"),
                          ("demo", cmd_demo, "write invented data (no API key needed)"),
                          ("site", cmd_site, "build the static website"),
                          ("status", cmd_status, "show data age; fail if stale")):
        s = sub.add_parser(name, help=hlp)
        s.set_defaults(fn=fn)
        s.add_argument("--data", default="demo-data" if name == "demo" else "data")
        if name == "fetch":
            s.add_argument("--all", action="store_true", help="refresh every area now (ignores pacing, not the monthly limit)")
        if name == "demo":
            s.add_argument("--days", type=int, default=75)
            s.add_argument("--date", help="last simulated day, YYYY-MM-DD")
        if name == "site":
            s.add_argument("--out", default="site")
        if name == "status":
            s.add_argument("--max-age", type=int, default=6)
    args = p.parse_args(argv)
    return args.fn(args, C.load(args.config))


if __name__ == "__main__":
    sys.exit(main())
