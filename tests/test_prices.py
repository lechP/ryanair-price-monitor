from datetime import date, datetime

from ryanair.types import Flight

from ryanair_price_monitor.prices import TripConfig, TripPrice, format_price

TRIP = TripConfig("Test", "WRO", "AGP", date(2027, 1, 14), date(2027, 1, 21))


def _flight(origin: str, destination: str, price: float) -> Flight:
    return Flight(
        departureTime=datetime(2027, 1, 14, 16, 45),
        flightNumber="FR 1234",
        price=price,
        currency="PLN",
        origin=origin,
        originFull=origin,
        destination=destination,
        destinationFull=destination,
    )


def test_total_sums_both_legs():
    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))
    assert result.total == 527.83
    assert "Total: 527.83 PLN" in format_price(result)


def test_missing_leg_has_no_total():
    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), None)
    assert result.total is None
    assert "Back: no fare found" in format_price(result)


def test_target_price_is_optional_per_trip():
    from decimal import Decimal

    base = {"name": "T", "origin": "WRO", "destination": "AGP", "outbound_date": "2027-01-14", "inbound_date": "2027-01-21"}

    assert TripConfig.from_dict(base).target_price is None
    assert TripConfig.from_dict({**base, "target_price": 450}).target_price == Decimal("450")


ONE_WAY = TripConfig("Back only", "BLQ", "WRO", date(2027, 6, 14))


def test_one_way_trip_from_config():
    trip = TripConfig.from_dict({"name": "T", "origin": "BLQ", "destination": "WRO", "outbound_date": "2027-06-14"})

    assert trip.one_way
    assert trip.trip_id == "BLQ-WRO-2027-06-14"
    assert TRIP.trip_id == "WRO-AGP-2027-01-14-2027-01-21"  # return trips keep their existing key


def test_one_way_total_is_the_single_leg():
    result = TripPrice(ONE_WAY, _flight("BLQ", "WRO", 149.99), None)

    assert result.total == 149.99
    assert format_price(result) == (
        "Back only\nFlight: BLQ->WRO 2027-01-14 16:45 FR 1234 149.99 PLN\nTotal: 149.99 PLN"
    )


def test_one_way_without_fare_has_no_total():
    assert TripPrice(ONE_WAY, None, None).total is None


def test_one_way_fetch_makes_a_single_call():
    from unittest.mock import MagicMock

    from ryanair_price_monitor.prices import fetch_trip_price

    client = MagicMock()
    client.get_cheapest_flights.return_value = [_flight("BLQ", "WRO", 149.99)]

    result = fetch_trip_price(client, ONE_WAY)

    assert client.get_cheapest_flights.call_count == 1
    assert result.inbound is None
    assert result.total == 149.99


def test_airline_defaults_to_ryanair_and_prefixes_other_trip_ids():
    import pytest

    base = {"name": "T", "origin": "GDN", "destination": "TOS", "outbound_date": "2027-07-21", "inbound_date": "2027-07-28"}

    assert TripConfig.from_dict(base).trip_id == "GDN-TOS-2027-07-21-2027-07-28"
    assert TripConfig.from_dict({**base, "airline": "wizzair"}).trip_id == "wizzair-GDN-TOS-2027-07-21-2027-07-28"
    with pytest.raises(ValueError):
        TripConfig.from_dict({**base, "airline": "lot"})
