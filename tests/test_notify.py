from datetime import date, datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from ryanair.types import Flight

from ryanair_price_monitor import notify
from ryanair_price_monitor.prices import TripConfig, TripPrice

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


def test_send_posts_price_to_topic():
    session = MagicMock()
    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))

    notify.send(notify.NtfyConfig(topic="secret-topic", token="tk"), result, session=session)

    url = session.post.call_args.args[0]
    kwargs = session.post.call_args.kwargs
    assert url == "https://ntfy.sh/secret-topic"
    assert kwargs["headers"]["Title"] == "WRO-AGP: 527.83 PLN"
    assert kwargs["headers"]["Authorization"] == "Bearer tk"
    assert "Click" not in kwargs["headers"]
    assert "Actions" not in kwargs["headers"]
    assert b"Total" not in kwargs["data"]
    session.post.return_value.raise_for_status.assert_called_once()


def test_missing_fare_is_high_priority():
    title, _, headers = notify.build_message(TripPrice(TRIP, None, None))
    assert title == "WRO-AGP: no fare"
    assert headers["Priority"] == "high"


def test_config_requires_topic(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    with pytest.raises(RuntimeError):
        notify.NtfyConfig.from_env()


def test_send_error_is_high_priority():
    session = MagicMock()

    notify.send_error(notify.NtfyConfig(topic="errors"), "boom", session=session)

    kwargs = session.post.call_args.kwargs
    assert session.post.call_args.args[0] == "https://ntfy.sh/errors"
    assert kwargs["headers"]["Priority"] == "high"
    assert kwargs["data"] == b"boom"


def test_change_title_shows_signed_difference():
    from decimal import Decimal

    result = TripPrice(TRIP, _flight("WRO", "AGP", 304.28), _flight("AGP", "WRO", 211.12))
    previous = notify.Previous(price=Decimal("527.83"), at="2026-11-15T07:00:00+00:00")

    title, body, headers = notify.build_message(result, previous)

    assert title == "WRO-AGP: 515.40 PLN (-12.43, -2.4%)"
    assert headers["Tags"] == "chart_with_downwards_trend"
    assert "Previously notified: 527.83 PLN at 2026-11-15 08:00" in body  # UTC shown in Europe/Warsaw
    title.encode("latin-1")  # HTTP header must stay latin-1


def test_summary_is_low_priority():
    from decimal import Decimal

    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))
    stats = notify.DailyStats(Decimal("515.40"), Decimal("527.83"))

    title, body, headers = notify.build_summary(result, None, stats)

    assert title == "Daily WRO-AGP: 527.83 PLN"
    assert headers["Priority"] == "low"
    assert "Last 24h: 515.40\u2013527.83 PLN" in body


def _priced(total_out: float, trip: TripConfig) -> TripPrice:
    return TripPrice(trip, _flight("WRO", "AGP", total_out), _flight("AGP", "WRO", 200.0))


TARGETED = TripConfig("Test", "WRO", "AGP", date(2027, 1, 14), date(2027, 1, 21), target_price=Decimal("500"))


def test_target_hit_is_urgent():
    previous = notify.Previous(price=Decimal("527.83"), at="2026-11-15T07:00:00+00:00")

    title, body, headers = notify.build_message(_priced(289.0, TARGETED), previous, notify.TARGET_HIT)

    assert title == "Target hit: WRO-AGP 489.00 PLN (target 500.00)"
    assert headers["Priority"] == "urgent"
    assert headers["Tags"] == "dart"
    assert "Target: 500.00 PLN (-11.00)" in body
    assert "Previously notified: 527.83 PLN at 2026-11-15 08:00 (-38.83, -7.4%)" in body
    title.encode("latin-1")


def test_back_above_target_is_default_priority():
    title, _, headers = notify.build_message(_priced(302.0, TARGETED), None, notify.TARGET_LOST)

    assert title == "Back above target: WRO-AGP 502.00 PLN (target 500.00)"
    assert headers["Priority"] == "default"


def test_regular_message_below_target_is_marked_high():
    previous = notify.Previous(price=Decimal("499.00"), at="2026-11-15T07:00:00+00:00")

    title, _, headers = notify.build_message(_priced(279.0, TARGETED), previous)

    assert title == "WRO-AGP: 479.00 PLN (-20.00, -4.0%) [below target]"
    assert headers["Priority"] == "high"
    assert headers["Tags"] == "chart_with_downwards_trend,dart"


def test_summary_shows_target():
    stats = notify.DailyStats(Decimal("489.00"), Decimal("510.00"))

    _, body, headers = notify.build_summary(_priced(310.0, TARGETED), None, stats)

    assert "Target: 500.00 PLN (+10.00)" in body
    assert headers["Priority"] == "low"


def test_body_has_legs_without_name_route_or_total():
    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))

    _, body, _ = notify.build_message(result)

    assert body == "Out: 2027-01-14 16:45 FR 1234 316.71 PLN\nBack: 2027-01-14 16:45 FR 1234 211.12 PLN"


def test_summary_range_collapses_when_price_did_not_move():
    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))

    _, body, _ = notify.build_summary(result, None, notify.DailyStats(Decimal("527.83"), Decimal("527.83")))

    assert body.endswith("Last 24h: 527.83 PLN")
