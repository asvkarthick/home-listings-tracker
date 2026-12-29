"""RentCast API client with a request budget.

RentCast has no hard cap: calls past the plan's allowance are billed. So every
call is counted in data/api_usage.json and the client refuses to exceed
`monthly_request_limit` from config.json.
"""
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

URL = "https://api.rentcast.io/v1/listings/sale"
PAGE = 500


class ApiError(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


def billing_period(day: date, billing_day: int):
    """(start, end) of the billing period containing `day`; end is exclusive."""
    y, m = day.year, day.month
    if day.day < billing_day:
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    start = date(y, m, billing_day)
    y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
    return start, date(y2, m2, billing_day)


class Budget:
    def __init__(self, path, limit, billing_day, day):
        self.path, self.limit, self.day = path, int(limit), day
        self.start, self.end = billing_period(day, int(billing_day))
        self.data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        self.used = int(self.data.get(self.start.isoformat(), 0))

    @property
    def left(self):
        return max(0, self.limit - self.used)

    def allowance(self):
        """Calls that may be spent tonight if usage is spread evenly over the period."""
        length = (self.end - self.start).days
        elapsed = (self.day - self.start).days + 1
        return max(0, min(self.left, self.limit * elapsed // length - self.used))

    def spend(self):
        """Count a call BEFORE it is sent, so a crash can only over-count."""
        if self.left <= 0:
            raise BudgetExceeded(f"monthly limit of {self.limit} RentCast requests reached")
        self.used += 1
        self.data[self.start.isoformat()] = self.used
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1, sort_keys=True)
            f.write("\n")


def _http(url, key):
    req = urllib.request.Request(url, headers={"X-Api-Key": key, "Accept": "application/json",
                                               "User-Agent": "homewatch/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


class Client:
    def __init__(self, key, budget, http=None, sleep=time.sleep):
        if not key:
            raise ApiError("RENTCAST_API_KEY is not set. Get a key at https://app.rentcast.io/app/api")
        self.key, self.budget, self.http, self.sleep = key, budget, http or _http, sleep

    def _get(self, params):
        url = URL + "?" + urllib.parse.urlencode(params)
        self.budget.spend()
        for attempt in range(3):
            try:
                return self.http(url, self.key)
            except urllib.error.HTTPError as e:        # errors are not billed by RentCast
                if e.code == 404:                      # "no results" for this search
                    return []
                if e.code in (401, 403):
                    raise ApiError(f"RentCast refused the key (HTTP {e.code}). Check the "
                                   "RENTCAST_API_KEY secret and that an API plan is active.") from None
                if e.code != 429 and e.code < 500:
                    raise ApiError(f"RentCast rejected the request (HTTP {e.code})") from None
                err = f"HTTP {e.code}"
            except (urllib.error.URLError, ConnectionError) as e:
                err = str(getattr(e, "reason", e))
            except TimeoutError:                       # may have been billed: do not resend
                raise ApiError("RentCast timed out") from None
            except (http.client.HTTPException, ValueError):   # cut-off or non-JSON reply
                raise ApiError("RentCast sent an unreadable response") from None
            if attempt < 2:
                self.sleep(5 * 3 ** attempt)
        raise ApiError(f"RentCast unavailable after 3 tries ({err})")

    def sale_listings(self, query, property_types):
        """Every active listing for one query. Raises if any page fails, so the
        caller never mistakes a partial result for homes leaving the market."""
        out, offset = [], 0
        while True:
            params = dict(query, status="Active", limit=PAGE, offset=offset)
            if property_types:
                params["propertyType"] = "|".join(property_types)
            page = self._get(params)
            if not isinstance(page, list):
                raise ApiError("RentCast returned an unexpected response")
            out += page
            if len(page) < PAGE:
                return out
            offset += PAGE


def plan_queries(queries, last_fetch, budget, force=False):
    """Pick tonight's queries: never-fetched first, then the stalest.

    New queries bypass the even pacing (so the first run fills the whole site)
    but never the monthly limit. `force` refreshes everything the limit allows.
    """
    new = [q for q in queries if q not in last_fetch]
    old = sorted((q for q in queries if q in last_fetch), key=lambda q: last_fetch[q])
    if force:
        return (new + old)[: budget.left]
    return new[: budget.left] + old[: max(0, budget.allowance() - len(new))]
