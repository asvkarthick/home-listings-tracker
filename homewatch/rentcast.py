"""RentCast API source (free: 50 requests a month, then paid).

RentCast has no hard cap: calls past the plan's allowance are billed, so keep
`monthly_request_limit` under your allowance.
"""
from . import api

PAGE = 500


class RentCast(api.Client):
    NAME, LABEL = "RentCast", "RentCast API"
    URL = "https://api.rentcast.io/v1/listings/sale"
    ENV, KEY_HEADER, KEY_PAGE = "RENTCAST_API_KEY", "X-Api-Key", "https://app.rentcast.io/app/api"
    EMPTY = []
    REFUSED = {401: "Check that the RENTCAST_API_KEY secret holds the exact key.",
               403: "Usually no API plan is active, there is a billing problem, or the key has "
                    "restrictions. See https://app.rentcast.io/app/api"}

    def sale_listings(self, query, first=False):
        out, offset = [], 0
        while True:
            params = dict(query, status="Active", limit=PAGE, offset=offset)
            if self.types:
                params["propertyType"] = "|".join(self.types)
            page = self._get(params)
            if not isinstance(page, list):
                raise api.ApiError("RentCast returned an unexpected response")
            out += page
            if len(page) < PAGE:
                return out
            offset += PAGE
