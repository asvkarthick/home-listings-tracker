"""API.SH source: Realtor.com homes for sale (free: 1,000 credits a month, no card).

One search page of up to 200 homes costs 1 credit. When the free credits run
out the API answers 402 instead of billing. Docs: https://api.sh/docs/realtor-search

Photos and descriptions belong to their owners and are not licensed by API.SH,
so they are never stored. Only facts such as price, size and address are.
"""
from . import api

PAGE, MAX_PAGES = 200, 50
TYPES = {"single_family": "Single Family", "condo": "Condo", "condos": "Condo", "coop": "Condo", "apartment": "Condo",
         "condo_townhome": "Condo", "condo_townhome_rowhome_coop": "Condo", "townhome": "Townhouse", "townhomes": "Townhouse",
         "townhouse": "Townhouse", "multi_family": "Multi-Family", "duplex_triplex": "Multi-Family", "mobile": "Manufactured"}


def to_record(h):
    """API.SH home -> the common record shape read by store.normalize()."""
    f = h.get("flags") or {}
    if any(f.get(k) for k in ("is_pending", "is_contingent", "is_plan", "is_subdivision", "is_coming_soon")):
        return None                                    # under contract, or a floor plan and not a home
    baths = h.get("baths")
    if baths is None and h.get("baths_full") is not None:
        baths = h["baths_full"] + 0.5 * (h.get("baths_half") or 0)
    ty = str(h.get("property_type") or "")
    return {"id": f"r{h['property_id']}" if h.get("property_id") else None,
            "addressLine1": h.get("address"), "addressLine2": h.get("unit"), "city": h.get("city"), "zipCode": h.get("zip"),
            "latitude": h.get("latitude"), "longitude": h.get("longitude"),
            "propertyType": TYPES.get(ty.lower(), ty.replace("_", " ").title()),
            "listingType": "New Construction" if f.get("is_new_construction") else "Foreclosure" if f.get("is_foreclosure") else "Standard",
            "bedrooms": h.get("beds"), "bathrooms": baths, "squareFootage": h.get("sqft"), "lotSize": h.get("lot_sqft"),
            "yearBuilt": h.get("year_built"), "hoa": {"fee": h.get("hoa_fee")}, "price": h.get("list_price"),
            "listedDate": h.get("list_date"), "url": h.get("url"), "reduced": h.get("price_reduced_amount")}


class ApiSh(api.Client):
    NAME, LABEL = "API.SH", "Realtor.com data through API.SH"
    URL = "https://api.api.sh/realtor/v1/search"
    PROPERTY_URL = "https://api.api.sh/realtor/v1/property"
    ENV, KEY_HEADER, KEY_PAGE = "APISH_KEY", "x-api-key", "https://api.sh"
    EMPTY = {"homes": [], "total": 0, "next_page": None}
    REFUSED = {401: "Check that the APISH_KEY secret holds the exact key.",
               402: "The free credits are used up. They come back at the next monthly reset; nothing was charged.",
               403: "Check your account at https://api.sh"}

    def property(self, property_id):
        """One home in full, including price history and schools. 1 credit."""
        r = self._get({"property_id": property_id}, self.PROPERTY_URL)
        if not isinstance(r, dict):
            raise api.ApiError("API.SH returned an unexpected response")
        return r

    def _search(self, query, **extra):
        params = {"location": query.get("zipCode") or f"{query['city']}, {query['state']}", "status": "for_sale",
                  "sort": "newest", "limit": PAGE, **extra}
        if self.types:
            params["property_type"] = ",".join(self.types)
        homes, page = [], 1
        for _ in range(MAX_PAGES):
            r = self._get(dict(params, page=page))
            if not isinstance(r, dict) or not isinstance(r.get("homes"), list):
                raise api.ApiError("API.SH returned an unexpected response")
            homes += r["homes"]
            page = r.get("next_page")
            if not page:
                break
        if len(homes) < 0.9 * (r.get("total") or 0):
            raise api.ApiError(f"API.SH returned {len(homes)} of {r['total']} homes, so the result is incomplete")
        return homes

    def sale_listings(self, query, first=False):
        out = [x for x in map(to_record, self._search(query)) if x]
        if first and any(x["reduced"] for x in out):
            # The API gives the size of an earlier cut but not its date. Two extra
            # searches on the first fetch narrow it to "last 7" or "last 30" days.
            for days, guess in ((30, 19), (7, 4)):
                try:
                    ids = {f"r{h.get('property_id')}" for h in self._search(query, price_reduced_within_days=days)}
                except (api.AuthError, api.ApiError, api.BudgetExceeded):
                    break                              # optional detail: keep the listings
                for x in out:
                    if x["id"] in ids:
                        x["reducedDaysAgo"] = guess
        return out
