"""Shared by every listing source: request budget, retries and area rotation.

Every call is counted in data/api_usage_<source>.json, and the client refuses to
exceed `monthly_request_limit` from config.json.
"""
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from . import __version__


class ApiError(RuntimeError):
    pass


class AuthError(ApiError):
    """The key, plan or credits were refused, so every other request would fail too."""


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
            raise BudgetExceeded(f"monthly limit of {self.limit} requests reached")
        self._save(self.used + 1)

    def refund(self):
        """Give back a call that the source refused."""
        self._save(max(0, self.used - 1))

    def _save(self, used):
        self.used = used
        self.data[self.start.isoformat()] = self.used
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1, sort_keys=True)
            f.write("\n")


def _http(url, headers):
    req = urllib.request.Request(url, headers=dict(headers, Accept="application/json"))
    with urllib.request.urlopen(req, timeout=60) as r:
        body = json.load(r)
        left = r.headers.get("x-credits-remaining")
        if isinstance(body, dict) and left and left.strip().isdigit():
            body["_credits_left"] = int(left)
        return body


def _reason(e):
    """The source's own explanation from an error reply, as one safe line."""
    try:
        d = json.loads(e.read(4000))
        text = " - ".join(str(d[k]) for k in ("error", "message") if d.get(k))
        return " ".join(text.split())[:300]
    except Exception:
        return ""


class Client:
    """A source subclasses this and implements sale_listings()."""
    NAME = URL = ENV = KEY_HEADER = KEY_PAGE = LABEL = ""
    REFUSED = {}                 # HTTP status -> what the user should do; stops the run
    EMPTY = {}                   # what a 404 ("nothing found") means for this source

    def __init__(self, key, budget, property_types=(), http=None, sleep=time.sleep):
        if not key:
            raise ApiError(f"{self.ENV} is not set. Get a key at {self.KEY_PAGE}")
        self.key, self.budget, self.types = key, budget, list(property_types)
        self.http, self.sleep = http or _http, sleep
        self.credits_left = None         # what the source itself reports, when it does

    def _get(self, params, url=None):
        url = (url or self.URL) + "?" + urllib.parse.urlencode(params)
        self.budget.spend()
        for attempt in range(3):
            try:
                body = self.http(url, {self.KEY_HEADER: self.key, "User-Agent": f"homewatch/{__version__}"})
                if isinstance(body, dict) and "_credits_left" in body:
                    self.credits_left = body.pop("_credits_left")
                return body
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return self.EMPTY
                why = _reason(e).replace(self.key, "***")
                said = f" {self.NAME} says: {why}." if why else ""
                if e.code in self.REFUSED:
                    self.budget.refund()               # refused calls are free at both sources
                    raise AuthError(f"{self.NAME} refused the request (HTTP {e.code}).{said} {self.REFUSED[e.code]}") from None
                if e.code != 429 and e.code < 500:
                    raise ApiError(f"{self.NAME} rejected the request (HTTP {e.code}).{said}") from None
                err = f"HTTP {e.code}"
            except (urllib.error.URLError, ConnectionError) as e:
                err = str(getattr(e, "reason", e))
            except TimeoutError:                       # may have been charged: do not resend
                raise ApiError(f"{self.NAME} timed out") from None
            except (http.client.HTTPException, ValueError):   # cut-off or non-JSON reply
                raise ApiError(f"{self.NAME} sent an unreadable response") from None
            if attempt < 2:
                self.sleep(5 * 3 ** attempt)
        raise ApiError(f"{self.NAME} unavailable after 3 tries ({err})")

    def sale_listings(self, query, first=False):
        """Every active listing for one query, as records for store.normalize().

        Must raise if any page is missing, so a partial result is never mistaken
        for homes leaving the market. `first` is True on an area's first fetch.
        """
        raise NotImplementedError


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
