"""Invented data in the common record format, so the whole pipeline and site
can be tried without an API key. Addresses are obviously fake on purpose."""
import math
import random
from datetime import date, timedelta

LEVEL = {"mountain-house": (105, 1.02), "river-islands": (70, .84), "lathrop": (70, .74),
         "tracy": (170, .80), "manteca": (190, .70), "livermore": (130, 1.28)}
CENTER = {"mountain-house": (37.775, -121.545), "river-islands": (37.785, -121.335), "lathrop": (37.817, -121.289),
          "tracy": (37.738, -121.434), "manteca": (37.797, -121.216), "livermore": (37.682, -121.768)}
CITY = {"mountain-house": ("Mountain House", "95391"), "river-islands": ("Lathrop", "95330"),
        "lathrop": ("Lathrop", "95330"), "tracy": ("Tracy", "95376"), "manteca": ("Manteca", "95336"),
        "livermore": ("Livermore", "94550")}


class DemoMarket:
    """A small simulated market that is advanced one night at a time."""

    def __init__(self, start: date, seed=7):
        self.rng, self.n, self.day, self.homes = random.Random(seed), 0, start, []
        for a, (count, _) in LEVEL.items():
            for _ in range(count):
                self.homes.append(self._new(a, start - timedelta(days=int(self.rng.expovariate(1 / 35)))))

    def _new(self, a, listed):
        r, self.n = self.rng, self.n + 1
        ty = r.choices(["Single Family", "Townhouse", "Condo"], [84, 9, 7])[0]
        sf = int(max(700, r.gauss(2250 if ty == "Single Family" else 1450, 560)))
        price = LEVEL[a][1] * 395 * sf ** .87 * 2.72 * math.exp(r.gauss(0, .11))
        lat, lon = CENTER[a]
        city, z = CITY[a]
        nc = r.random() < (.35 if a in ("river-islands", "lathrop", "mountain-house") else .08)
        return {"id": f"demo-{self.n:05d}", "addressLine1": f"{self.n} Example St (demo)", "city": city, "state": "CA",
                "zipCode": z, "latitude": round(lat + r.uniform(-.008, .008), 5), "longitude": round(lon + r.uniform(-.008, .008), 5),
                "propertyType": ty, "bedrooms": max(1, min(6, round(sf / 620))), "bathrooms": max(1, round(sf / 800 * 2) / 2),
                "squareFootage": sf, "lotSize": int(sf * r.uniform(1.4, 3.6)),
                "yearBuilt": 2026 if nc else r.randint(1965, 2024),
                "hoa": {"fee": r.choice([95, 140, 260, 380])} if ty != "Single Family" or r.random() < .1 else None,
                "listingType": "New Construction" if nc else "Standard", "status": "Active",
                "price": int(round(price, -3)) - 100, "listedDate": listed.isoformat() + "T00:00:00.000Z",
                "mlsNumber": f"DEMO{self.n:05d}", "listingOffice": {"name": "Demo Realty"}, "_a": a}

    def step(self):
        r = self.rng
        self.day += timedelta(days=1)
        keep = []
        for h in self.homes:
            age = (self.day - date.fromisoformat(h["listedDate"][:10])).days
            if r.random() < .022:
                continue                                                    # sold or withdrawn
            if age > 12 and r.random() < .011:
                h["price"] = int(round(h["price"] * (1 - r.uniform(.008, .06)), -3)) - 100
            elif r.random() < .001:
                h["price"] = int(round(h["price"] * 1.015, -3)) - 100
            keep.append(h)
        for a, (count, _) in LEVEL.items():
            for _ in range(sum(r.random() < .022 for _ in range(count))):
                keep.append(self._new(a, self.day))
        self.homes = keep

    def query(self, areas, name):
        keys = {a["key"] for a in areas if a["query"] == name}
        return [{k: v for k, v in h.items() if k != "_a"} for h in self.homes if h["_a"] in keys]


def demo_zhvi(areas, start, end: date, seed=7):
    rng, series = random.Random(seed), {}
    for a in areas:
        if not a.get("zhvi_city"):
            continue
        y, m = map(int, start.split("-"))
        v, pts, i = LEVEL[a["key"]][1] * 480000, [], 0
        while (y, m) < (end.year, end.month):
            drift = .0045 if y < 2020 else .013 if (y, m) < (2022, 6) else -.008 if (y, m) < (2023, 2) else .001
            v *= 1 + drift + rng.gauss(0, .0012)
            pts.append([f"{y}-{m:02d}", round(v)])
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        series[a["key"]] = pts
    return {"series": series, "source": {k: "demo" for k in series}}


def demo_property(h, end: date):
    """An invented property reply: earlier sales and nearby schools."""
    rng = random.Random(h["id"])
    ev = [{"date": d, "event_name": "Listed" if i == 0 else "Price changed", "price": p} for i, (d, p) in enumerate(h["px"])]
    if h["lt"] != "New Construction":
        day, price = date.fromisoformat(h["ld"]), h["px"][0][1]
        for _ in range(rng.choice([0, 1, 1, 2])):
            day -= timedelta(days=rng.randint(900, 1900))
            price = int(round(price * rng.uniform(.68, .88), -3))
            ev += [{"date": day.isoformat(), "event_name": "Sold", "price": price},
                   {"date": (day - timedelta(days=40)).isoformat(), "event_name": "Listed", "price": int(price * 1.01)}]
    area = h["a"].replace("-", " ").title()
    schools = [{"name": f"{area} Example {kind} {n} (demo)", "rating": 3 + (len(area) * n + len(kind)) % 7, "education_levels": [lv],
                "distance_in_miles": round(rng.uniform(.2, 3.5), 1), "funding_type": "public", "assigned": n == 1}
               for kind, lv in (("Elementary", "elementary"), ("Middle", "middle"), ("High", "high")) for n in (1, 2)]
    return {"property_history": ev, "schools": schools}
