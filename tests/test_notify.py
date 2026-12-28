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
    app_action, web_action = kwargs["headers"]["Actions"].split("; ")
    assert app_action == f"view, Ryanair app, {notify.APP_URL}"
    assert web_action.startswith("view, Website, https://www.ryanair.com/")
    assert "dateOut=2027-01-14" in web_action
    assert b"Total: 527.83 PLN" in kwargs["data"]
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
    assert "Previously notified: 527.83 PLN at 2026-11-15T07:00:00+00:00" in body
    title.encode("latin-1")  # HTTP header must stay latin-1


def test_summary_is_low_priority():
    from decimal import Decimal

    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))
    stats = notify.DailyStats(Decimal("515.40"), Decimal("527.83"), 2)

    title, body, headers = notify.build_summary(result, None, stats)

    assert title == "Daily WRO-AGP: 527.83 PLN"
    assert headers["Priority"] == "low"
    assert "Last 24h: min 515.40 PLN, max 527.83 PLN, 2 price change(s)" in body


def _priced(total_out: float, trip: TripConfig) -> TripPrice:
    return TripPrice(trip, _flight("WRO", "AGP", total_out), _flight("AGP", "WRO", 200.0))


TARGETED = TripConfig("Test", "WRO", "AGP", date(2027, 1, 14), date(2027, 1, 21), target_price=Decimal("500"))


def test_target_hit_is_urgent():
    previous = notify.Previous(price=Decimal("527.83"), at="2026-11-15T07:00:00+00:00")

    title, body, headers = notify.build_message(_priced(289.0, TARGETED), previous, notify.TARGET_HIT)

    assert title == "Target hit: WRO-AGP 489.00 PLN (target 500.00)"
    assert headers["Priority"] == "urgent"
    assert headers["Tags"] == "dart"
    assert "Target: 500.00 PLN (below, -11.00)" in body
    assert "Previously notified: 527.83 PLN at 2026-11-15T07:00:00+00:00 (-38.83, -7.4%)" in body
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
    stats = notify.DailyStats(Decimal("489.00"), Decimal("510.00"), 2)

    _, body, headers = notify.build_summary(_priced(310.0, TARGETED), None, stats)

    assert "Target: 500.00 PLN (above, +10.00)" in body
    assert headers["Priority"] == "low"


def test_one_way_booking_link():
    trip = TripConfig("Back only", "BLQ", "WRO", date(2027, 6, 14))

    url = notify.booking_url(TripPrice(trip, _flight("BLQ", "WRO", 149.99), None))

    assert "isReturn=false" in url
    assert "dateOut=2027-06-14" in url
    assert "originIata=BLQ" in url


def test_wizzair_link_and_no_ryanair_app_button():
    trip = TripConfig("GDN-TOS", "GDN", "TOS", date(2027, 7, 21), date(2027, 7, 28), airline="wizzair")

    _, _, headers = notify.build_message(TripPrice(trip, _flight("GDN", "TOS", 539.0), _flight("TOS", "GDN", 449.0)))

    assert headers["Actions"] == (
        "view, Website, https://wizzair.com/pl-pl/booking/select-flight/GDN/TOS/2027-07-21/2027-07-28/1/0/0/null"
    )
