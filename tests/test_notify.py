from datetime import date, datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from ryanair.types import Flight

from ryanair_price_monitor import notify
from ryanair_price_monitor.prices import TripConfig, TripPrice

PL, ES = "\U0001F1F5\U0001F1F1", "\U0001F1EA\U0001F1F8"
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

    kwargs = session.post.call_args.kwargs
    assert session.post.call_args.args[0] == "https://ntfy.sh"
    assert kwargs["headers"] == {"Authorization": "Bearer tk"}
    payload = kwargs["json"]
    assert payload["topic"] == "secret-topic"
    assert payload["title"] == "\U0001F1F5\U0001F1F1 WRO-AGP \U0001F1EA\U0001F1F8: 527.83 PLN"
    assert payload["tags"] == ["airplane"]
    assert payload["priority"] == 3
    assert set(payload) == {"topic", "title", "message", "tags", "priority"}  # no actions or click link
    assert "Total" not in payload["message"]
    session.post.return_value.raise_for_status.assert_called_once()


def test_missing_fare_is_high_priority():
    title, _, headers = notify.build_message(TripPrice(TRIP, None, None))
    assert title == f"{PL} WRO-AGP {ES}: no fare"
    assert headers["Priority"] == "high"


def test_config_requires_topic(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    with pytest.raises(RuntimeError):
        notify.NtfyConfig.from_env()


def test_send_error_is_high_priority():
    session = MagicMock()

    notify.send_error(notify.NtfyConfig(topic="errors"), "boom", session=session)

    payload = session.post.call_args.kwargs["json"]
    assert payload["topic"] == "errors"
    assert payload["priority"] == 4
    assert payload["tags"] == ["rotating_light"]
    assert payload["message"] == "boom"


def test_change_title_shows_signed_difference():
    from decimal import Decimal

    result = TripPrice(TRIP, _flight("WRO", "AGP", 304.28), _flight("AGP", "WRO", 211.12))
    previous = notify.Previous(price=Decimal("527.83"), at="2026-11-15T07:00:00+00:00")

    title, body, headers = notify.build_message(result, previous)

    assert title == f"{PL} WRO-AGP {ES}: 515.40 PLN (-12.43, -2.4%)"
    assert headers["Tags"] == "chart_with_downwards_trend"
    assert "Previously notified: 527.83 PLN at 2026-11-15 08:00" in body  # UTC shown in Europe/Warsaw


def _priced(total_out: float, trip: TripConfig) -> TripPrice:
    return TripPrice(trip, _flight("WRO", "AGP", total_out), _flight("AGP", "WRO", 200.0))


TARGETED = TripConfig("Test", "WRO", "AGP", date(2027, 1, 14), date(2027, 1, 21), target_price=Decimal("500"))


def test_target_hit_is_urgent():
    previous = notify.Previous(price=Decimal("527.83"), at="2026-11-15T07:00:00+00:00")

    title, body, headers = notify.build_message(_priced(289.0, TARGETED), previous, notify.TARGET_HIT)

    assert title == f"Target hit: {PL} WRO-AGP {ES} 489.00 PLN (target 500.00)"
    assert headers["Priority"] == "urgent"
    assert headers["Tags"] == "dart"
    assert "Target: 500.00 PLN (-11.00)" in body
    assert "Previously notified: 527.83 PLN at 2026-11-15 08:00 (-38.83, -7.4%)" in body


def test_back_above_target_is_default_priority():
    title, _, headers = notify.build_message(_priced(302.0, TARGETED), None, notify.TARGET_LOST)

    assert title == f"Back above target: {PL} WRO-AGP {ES} 502.00 PLN (target 500.00)"
    assert headers["Priority"] == "default"


def test_regular_message_below_target_is_marked_high():
    previous = notify.Previous(price=Decimal("499.00"), at="2026-11-15T07:00:00+00:00")

    title, _, headers = notify.build_message(_priced(279.0, TARGETED), previous)

    assert title == f"{PL} WRO-AGP {ES}: 479.00 PLN (-20.00, -4.0%) [below target]"
    assert headers["Priority"] == "high"
    assert headers["Tags"] == "chart_with_downwards_trend,dart"


def test_body_has_legs_without_name_route_or_total():
    result = TripPrice(TRIP, _flight("WRO", "AGP", 316.71), _flight("AGP", "WRO", 211.12))

    _, body, _ = notify.build_message(result)

    assert body == "Out: 2027-01-14 16:45 FR 1234 316.71 PLN\nBack: 2027-01-14 16:45 FR 1234 211.12 PLN"


IT = "\U0001F1EE\U0001F1F9"
PREVIOUS = notify.Previous(price=Decimal("527.83"), at="2026-11-15T07:00:00+00:00")
ONE_WAY = TripConfig("Back", "BLQ", "WRO", date(2027, 6, 14), None, target_price=Decimal("160"))


def test_summary_combines_all_trips_in_one_low_priority_message():
    items = [
        notify.SummaryItem(_priced(310.0, TARGETED), PREVIOUS, notify.DailyStats(Decimal("489.00"), Decimal("527.83"))),
        notify.SummaryItem(
            TripPrice(ONE_WAY, _flight("BLQ", "WRO", 156.2), None),
            notify.Previous(price=Decimal("216.36"), at="2026-11-15T07:00:00+00:00"),
            notify.DailyStats(Decimal("156.20"), Decimal("216.36")),
        ),
        notify.SummaryItem(_priced(327.83, TRIP), PREVIOUS, notify.DailyStats(Decimal("527.83"), Decimal("527.83"))),
        notify.SummaryItem(TripPrice(TRIP, None, None), None, notify.DailyStats(None, None)),
    ]

    title, body, headers = notify.build_summary(items)

    assert title == "Daily summary: 4 trips, 1 below target"
    assert headers == {"Tags": "calendar", "Priority": "low"}
    assert body == (
        f"{PL} WRO-AGP {ES}: 510.00 PLN (-17.83, -3.4%)\n"
        "Last 24h: 489.00\u2013527.83 PLN \u00b7 target: 500.00 (+10.00)\n"
        "\n"
        f"{IT} BLQ-WRO {PL}: 156.20 PLN (-60.16, -27.8%) \U0001F3AF\n"
        "Last 24h: 156.20\u2013216.36 PLN \u00b7 target: 160.00 (-3.80)\n"
        "\n"
        f"{PL} WRO-AGP {ES}: 527.83 PLN (no change)\n"
        "Last 24h: 527.83 PLN\n"
        "\n"
        f"{PL} WRO-AGP {ES}: no fare \u26a0\ufe0f\n"
        "Last 24h: no fare"
    )


def test_summary_title_without_trips_below_target():
    item = notify.SummaryItem(_priced(327.83, TRIP), None, notify.DailyStats(Decimal("527.83"), Decimal("527.83")))

    title, body, _ = notify.build_summary([item])

    assert title == "Daily summary: 1 trip"
    assert body.splitlines()[0] == f"{PL} WRO-AGP {ES}: 527.83 PLN"  # nothing to compare with yet


def test_send_summary_posts_one_message():
    session = MagicMock()
    item = notify.SummaryItem(_priced(327.83, TRIP), None, notify.DailyStats(Decimal("527.83"), Decimal("527.83")))

    notify.send_summary(notify.NtfyConfig(topic="prices"), [item, item], session=session)

    session.post.assert_called_once()
    assert session.post.call_args.kwargs["json"]["priority"] == 2
