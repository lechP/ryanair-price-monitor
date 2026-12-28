"""Trip configuration, priced legs, and the Ryanair fare source."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from ryanair import Ryanair
from ryanair.types import Flight


DEFAULT_MIN_CHANGE_ABS = Decimal("10")
DEFAULT_MIN_CHANGE_PCT = Decimal("2")
RYANAIR = "ryanair"
WIZZAIR = "wizzair"
AIRLINES = (RYANAIR, WIZZAIR)


@dataclass(frozen=True)
class Leg:
    """A priced flight from a source other than ryanair-py; field names follow its Flight.

    `price` is in the configured currency. When the airline quoted another currency,
    `quoted_price` and `quoted_currency` keep the original fare.
    """

    departureTime: datetime
    flightNumber: str
    price: float
    currency: str
    origin: str
    destination: str
    quoted_price: float | None = None
    quoted_currency: str | None = None


@dataclass(frozen=True)
class TripConfig:
    name: str
    origin: str
    destination: str
    outbound_date: date
    # None for a one-way trip.
    inbound_date: date | None = None
    # A notification is sent when the total moved by at least one of these since the last notification.
    min_change_abs: Decimal = DEFAULT_MIN_CHANGE_ABS
    min_change_pct: Decimal = DEFAULT_MIN_CHANGE_PCT
    # Optional price at or below which a high-priority alert is sent.
    target_price: Decimal | None = None
    airline: str = RYANAIR

    @property
    def one_way(self) -> bool:
        return self.inbound_date is None

    @property
    def trip_id(self) -> str:
        """Stable key built from route and dates, so renaming a trip keeps its history."""
        key = f"{self.origin}-{self.destination}-{self.outbound_date}"
        if not self.one_way:
            key += f"-{self.inbound_date}"
        # Ryanair trips keep their original keys; other airlines are prefixed.
        return key if self.airline == RYANAIR else f"{self.airline}-{key}"

    @classmethod
    def from_dict(cls, data: dict, defaults: dict | None = None) -> TripConfig:
        merged = {**(defaults or {}), **data}
        airline = data.get("airline", RYANAIR)
        if airline not in AIRLINES:
            raise ValueError(f"Unsupported airline {airline!r}; expected one of {', '.join(AIRLINES)}")
        return cls(
            name=merged["name"],
            origin=merged["origin"],
            destination=merged["destination"],
            outbound_date=date.fromisoformat(merged["outbound_date"]),
            inbound_date=date.fromisoformat(merged["inbound_date"]) if merged.get("inbound_date") else None,
            min_change_abs=Decimal(str(merged.get("notify_min_change_abs", DEFAULT_MIN_CHANGE_ABS))),
            min_change_pct=Decimal(str(merged.get("notify_min_change_pct", DEFAULT_MIN_CHANGE_PCT))),
            target_price=Decimal(str(data["target_price"])) if data.get("target_price") is not None else None,
            airline=airline,
        )


@dataclass(frozen=True)
class TripPrice:
    trip: TripConfig
    outbound: Flight | Leg | None
    inbound: Flight | Leg | None

    @property
    def total(self) -> float | None:
        """None when a leg has no fare."""
        if self.outbound is None:
            return None
        if self.trip.one_way:
            return round(self.outbound.price, 2)
        if self.inbound is None:
            return None
        return round(self.outbound.price + self.inbound.price, 2)

    @property
    def total_decimal(self) -> Decimal | None:
        total = self.total
        return Decimal(str(total)) if total is not None else None

    @property
    def currency(self) -> str | None:
        flight = self.outbound or self.inbound
        return flight.currency if flight else None


def load_config(path: Path) -> tuple[str, list[TripConfig]]:
    data = json.loads(path.read_text())
    defaults = {k: v for k, v in data.items() if k.startswith("notify_")}
    return data["currency"], [TripConfig.from_dict(t, defaults) for t in data["trips"]]


def _cheapest_one_way(client: Ryanair, origin: str, destination: str, day: date) -> Flight | None:
    flights = client.get_cheapest_flights(origin, day, day, destination_airport=destination)
    return min(flights, key=lambda f: f.price) if flights else None


def fetch_trip_price(client: Ryanair, trip: TripConfig) -> TripPrice:
    """Price each leg as a one-way fare; Ryanair prices a return as two one-ways."""
    outbound = _cheapest_one_way(client, trip.origin, trip.destination, trip.outbound_date)
    inbound = None if trip.one_way else _cheapest_one_way(client, trip.destination, trip.origin, trip.inbound_date)
    return TripPrice(trip=trip, outbound=outbound, inbound=inbound)


def leg_lines(result: TripPrice, route: bool = True) -> list[str]:
    """One line per leg; `route=False` leaves out the airports, which notification titles already show."""
    legs = [("Flight", result.outbound)] if result.trip.one_way else [("Out", result.outbound), ("Back", result.inbound)]
    lines = []
    for label, flight in legs:
        if flight is None:
            lines.append(f"{label}: no fare found")
            continue
        line = f"{label}: "
        if route:
            line += f"{flight.origin}->{flight.destination} "
        line += f"{flight.departureTime:%Y-%m-%d %H:%M} {flight.flightNumber} {flight.price:.2f} {flight.currency}"
        quoted = getattr(flight, "quoted_price", None)
        if quoted is not None:
            line += f" ({quoted:.2f} {flight.quoted_currency})"
        lines.append(line)
    return lines


def format_price(result: TripPrice) -> str:
    """Trip name, one line per leg and the total, for the local CLI."""
    total = result.total
    total_line = f"Total: {total:.2f} {result.currency}" if total is not None else "Total: n/a"
    return "\n".join([result.trip.name, *leg_lines(result), total_line])
