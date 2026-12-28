from datetime import date, datetime
from unittest.mock import MagicMock

from flywizz import Departure, Price, TimetableEntry

from ryanair_price_monitor import wizzair
from ryanair_price_monitor.prices import WIZZAIR, TripConfig, format_price

TRIP = TripConfig("GDN-TOS", "GDN", "TOS", date(2027, 7, 21), date(2027, 7, 28), airline=WIZZAIR)
ONE_WAY = TripConfig("TOS-GDN", "TOS", "GDN", date(2027, 7, 28), airline=WIZZAIR)


def entry(origin, destination, day, amount, currency="PLN", at=None):
    at = at or datetime.combine(day, datetime.min.time()).replace(hour=18, minute=50)
    return TimetableEntry(
        departure_station=origin,
        arrival_station=destination,
        departure_date=at,
        price=Price(amount=amount, currency=currency) if amount is not None else None,
        departures=[Departure(departure=at, is_cheapest_of_the_day=True)],
    )


class FakeRates:
    def __init__(self, mid):
        self.mid = mid
        self.calls = []

    def convert(self, amount, source, target):
        self.calls.append(source)
        return amount if source == target else round(amount * self.mid[source], 2)


def test_return_trip_uses_one_call_and_sums_legs():
    client = MagicMock()
    client.get_return_timetable.return_value = (
        [entry("GDN", "TOS", date(2027, 7, 21), 539.0)],
        [entry("TOS", "GDN", date(2027, 7, 28), 449.0)],
    )

    result = wizzair.fetch_trip_price(client, TRIP, "PLN", FakeRates({}))

    assert client.get_return_timetable.call_count == 1
    search = client.get_return_timetable.call_args.args[0]
    assert (search.date_from.date(), search.return_date_to.date()) == (date(2027, 7, 21), date(2027, 7, 28))
    assert search.price_type == "wdc"
    assert result.total == 988.0
    assert result.outbound.flightNumber == "W6"
    assert result.outbound.quoted_price is None


def test_leg_in_other_currency_is_converted_and_keeps_quote():
    client = MagicMock()
    client.get_timetable.return_value = [entry("TOS", "GDN", date(2027, 7, 28), 1200.0, currency="NOK")]
    rates = FakeRates({"NOK": 0.3612})

    result = wizzair.fetch_trip_price(client, ONE_WAY, "PLN", rates)

    assert client.get_timetable.call_count == 1
    assert result.total == 433.44
    assert result.currency == "PLN"
    assert "Flight: TOS->GDN 2027-07-28 18:50 W6 433.44 PLN (1200.00 NOK)" in format_price(result)


def test_unpriced_or_other_days_mean_no_fare():
    client = MagicMock()
    client.get_return_timetable.return_value = (
        [entry("GDN", "TOS", date(2027, 7, 21), None)],
        [entry("TOS", "GDN", date(2027, 7, 29), 449.0)],
    )

    result = wizzair.fetch_trip_price(client, TRIP, "PLN", FakeRates({}))

    assert result.outbound is None and result.inbound is None
    assert result.total is None


def test_new_client_uses_short_timeout():
    client = wizzair.new_client()
    assert client.transport.client.timeout.read == wizzair.TIMEOUT_SECONDS


def test_sources_dispatch_by_airline(monkeypatch):
    from ryanair_price_monitor import sources

    client = MagicMock()
    client.get_return_timetable.return_value = ([entry("GDN", "TOS", date(2027, 7, 21), 539.0)], [])
    monkeypatch.setattr(wizzair, "new_client", lambda: client)
    monkeypatch.setattr(sources, "Ryanair", lambda currency: (_ for _ in ()).throw(AssertionError("not used")))

    result = sources.PriceSources("PLN").fetch(TRIP)

    assert result.outbound.price == 539.0
