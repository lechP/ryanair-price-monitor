"""Wizz Air fares through the unofficial Flywizz wrapper (search/timetableV2).

A return trip is priced with one timetable call for both legs; a one-way trip with one
call for its single leg. Each leg is the cheapest WIZZ Discount Club fare on its date,
converted to the configured currency when Wizz Air quotes it in another one.
"""

from __future__ import annotations

from datetime import date, datetime, time

import httpx
from flywizz import TimetableEntry, TimetableSearch, WizzAir, WizzairTransport

from ryanair_price_monitor.fx import NbpRates
from ryanair_price_monitor.prices import Leg, TripConfig, TripPrice

AIRLINE_CODE = "W6"
# WIZZ Discount Club fares; the membership is assumed.
PRICE_TYPE = "wdc"
# Flywizz retries network errors and 5xx up to 4 times; a shorter timeout keeps the
# worst case inside the Lambda timeout.
TIMEOUT_SECONDS = 10


def new_client() -> WizzAir:
    transport = WizzairTransport()
    transport.client.timeout = httpx.Timeout(TIMEOUT_SECONDS)
    return WizzAir(transport)


def _day(d: date) -> datetime:
    return datetime.combine(d, time())


def _cheapest_leg(
    entries: list[TimetableEntry], day: date, currency: str, rates: NbpRates
) -> Leg | None:
    priced = [e for e in entries if e.departure_date.date() == day and e.price is not None]
    if not priced:
        return None
    entry = min(priced, key=lambda e: e.price.amount)
    departure = next((d.departure for d in entry.departures if d.is_cheapest_of_the_day), entry.departure_date)
    quoted = entry.price
    converted = quoted.currency.upper() != currency.upper()
    return Leg(
        departureTime=departure,
        flightNumber=AIRLINE_CODE,
        price=rates.convert(quoted.amount, quoted.currency, currency),
        currency=currency,
        origin=entry.departure_station,
        destination=entry.arrival_station,
        quoted_price=quoted.amount if converted else None,
        quoted_currency=quoted.currency if converted else None,
    )


def fetch_trip_price(client: WizzAir, trip: TripConfig, currency: str, rates: NbpRates) -> TripPrice:
    search = TimetableSearch(
        origin=trip.origin,
        destination=trip.destination,
        price_type=PRICE_TYPE,
        date_from=_day(trip.outbound_date),
        date_to=_day(trip.outbound_date),
        return_date_from=None if trip.one_way else _day(trip.inbound_date),
        return_date_to=None if trip.one_way else _day(trip.inbound_date),
    )
    if trip.one_way:
        outbound_entries, inbound_entries = client.get_timetable(search), []
    else:
        outbound_entries, inbound_entries = client.get_return_timetable(search)
    outbound = _cheapest_leg(outbound_entries, trip.outbound_date, currency, rates)
    inbound = None if trip.one_way else _cheapest_leg(inbound_entries, trip.inbound_date, currency, rates)
    return TripPrice(trip=trip, outbound=outbound, inbound=inbound)
