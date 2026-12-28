"""Currency conversion with National Bank of Poland mid rates (table A).

Wizz Air quotes each fare in the departure station's currency, so a leg can come back
in a currency other than the configured one. Rates are fetched lazily, once per currency
per run, so trips that need no conversion make no request.
"""

from __future__ import annotations

from decimal import Decimal

import requests

NBP_URL = "https://api.nbp.pl/api/exchangerates/rates/a/{code}/?format=json"
TIMEOUT_SECONDS = 10


class NbpRates:
    def __init__(self, session: requests.Session | None = None) -> None:
        self._http = session or requests
        self._mid: dict[str, Decimal] = {"PLN": Decimal(1)}

    def mid(self, code: str) -> Decimal:
        """PLN for one unit of `code`."""
        code = code.upper()
        if code not in self._mid:
            response = self._http.get(NBP_URL.format(code=code.lower()), timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            self._mid[code] = Decimal(str(response.json()["rates"][0]["mid"]))
        return self._mid[code]

    def convert(self, amount: float, source: str, target: str) -> float:
        if source.upper() == target.upper():
            return amount
        converted = Decimal(str(amount)) * self.mid(source) / self.mid(target)
        return float(round(converted, 2))
