"""Pick the fare source for each trip by its airline. Clients are created on first use."""

from __future__ import annotations

from ryanair import Ryanair

from ryanair_price_monitor import prices, wizzair
from ryanair_price_monitor.fx import NbpRates
from ryanair_price_monitor.prices import RYANAIR, WIZZAIR, TripConfig, TripPrice


class PriceSources:
    def __init__(self, currency: str) -> None:
        self.currency = currency
        self._ryanair: Ryanair | None = None
        self._wizzair = None
        self._rates = NbpRates()

    def fetch(self, trip: TripConfig) -> TripPrice:
        if trip.airline == RYANAIR:
            if self._ryanair is None:
                self._ryanair = Ryanair(currency=self.currency)
            return prices.fetch_trip_price(self._ryanair, trip)
        if trip.airline == WIZZAIR:
            if self._wizzair is None:
                self._wizzair = wizzair.new_client()
            return wizzair.fetch_trip_price(self._wizzair, trip, self.currency, self._rates)
        raise ValueError(f"Unsupported airline: {trip.airline}")
