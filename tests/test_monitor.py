from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from conftest import TRIP, trip_price
from ryanair_price_monitor import monitor, notify
from ryanair_price_monitor.state import InMemoryStore

NTFY = notify.NtfyConfig(topic="prices")
T0 = datetime(2026, 11, 15, 7, 0, tzinfo=UTC)


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(
        notify, "send", lambda cfg, result, previous, event=None: calls.append(("send", result, previous, event))
    )
    return calls


def _check(store, price, at, summary_items=None, trip=TRIP):
    return monitor.check_trip(trip_price(price, 200.0, trip), store, NTFY, at, summary_items)


def test_first_check_records_and_notifies(sent):
    store = InMemoryStore()

    record = _check(store, 327.83, T0)

    assert record["action"] == "notified"
    assert sent[0][2] is None  # no previous notification to compare with
    assert len(store.history[TRIP.trip_id]) == 1
    assert store.get_state(TRIP.trip_id).last_notified_price == D("527.83")


def test_unchanged_price_is_not_recorded_or_notified(sent):
    store = InMemoryStore()
    _check(store, 327.83, T0)

    record = _check(store, 327.83, T0 + timedelta(hours=2))

    assert record == {**record, "changed": False, "action": "silent"}
    assert len(store.history[TRIP.trip_id]) == 1
    assert len(sent) == 1


def test_small_changes_are_recorded_and_accumulate_until_threshold(sent):
    store = InMemoryStore()
    _check(store, 327.83, T0)

    assert _check(store, 333.83, T0 + timedelta(hours=2))["action"] == "silent"  # +6
    assert _check(store, 337.83, T0 + timedelta(hours=4))["action"] == "notified"  # +10 vs last notification

    assert len(store.history[TRIP.trip_id]) == 3
    previous = sent[-1][2]
    assert previous.price == D("527.83")
    assert store.get_state(TRIP.trip_id).last_notified_price == D("537.83")


def test_trip_thresholds_come_from_config(sent):
    store = InMemoryStore()
    strict = replace(TRIP, min_change_abs=D("100"), min_change_pct=D("50"))
    monitor.check_trip(trip_price(327.83, 200.0, strict), store, NTFY, T0)

    record = monitor.check_trip(trip_price(347.83, 200.0, strict), store, NTFY, T0 + timedelta(hours=2))

    assert record["action"] == "silent"


def test_daily_summary_collects_trip_instead_of_sending_and_resets_baseline(sent):
    store = InMemoryStore()
    _check(store, 327.83, T0)
    _check(store, 321.83, T0 + timedelta(hours=2))  # -6, silent
    items = []

    record = _check(store, 327.83, T0 + timedelta(hours=14), summary_items=items)

    assert record["action"] == "summary"
    assert len(sent) == 1  # only the first check; the caller sends the summary
    assert items[0].previous.price == D("527.83")
    assert items[0].stats == notify.DailyStats(min_price=D("521.83"), max_price=D("527.83"))
    assert store.get_state(TRIP.trip_id).last_notified_at == (T0 + timedelta(hours=14)).isoformat()


TARGETED = replace(TRIP, target_price=D("500"))


def test_crossing_below_target_alerts_once(sent):
    store = InMemoryStore()
    _check(store, 327.83, T0, trip=TARGETED)  # 527.83, above

    assert _check(store, 299.00, T0 + timedelta(hours=2), trip=TARGETED)["action"] == "target_hit"  # 499.00
    assert sent[-1][3] == "target_hit"
    assert store.get_state(TRIP.trip_id).below_target is True
    assert store.get_state(TRIP.trip_id).last_notified_price == D("499.00")

    # Staying below: no new alert, normal thresholds apply.
    assert _check(store, 295.00, T0 + timedelta(hours=4), trip=TARGETED)["action"] == "silent"
    assert _check(store, 289.00, T0 + timedelta(hours=6), trip=TARGETED)["action"] == "notified"
    assert sent[-1][3] is None


def test_going_back_above_target_notifies_regardless_of_thresholds(sent):
    store = InMemoryStore()
    _check(store, 299.00, T0, trip=TARGETED)  # first check already below

    assert sent[-1][3] == "target_hit"
    assert _check(store, 301.00, T0 + timedelta(hours=2), trip=TARGETED)["action"] == "target_lost"  # +2
    assert store.get_state(TRIP.trip_id).below_target is False
    assert _check(store, 299.00, T0 + timedelta(hours=4), trip=TARGETED)["action"] == "target_hit"


def test_target_hit_at_summary_time_alerts_and_stays_in_summary(sent):
    store = InMemoryStore()
    _check(store, 327.83, T0, trip=TARGETED)
    items = []

    record = _check(store, 299.00, T0 + timedelta(hours=14), summary_items=items, trip=TARGETED)

    assert record["action"] == "target_hit"
    assert sent[-1][3] == "target_hit"
    assert items[0].result.total_decimal == D("499.00")


def test_summary_run_skips_threshold_notifications(sent):
    store = InMemoryStore()
    _check(store, 327.83, T0)

    record = _check(store, 427.83, T0 + timedelta(hours=14), summary_items=[])  # +100

    assert record["action"] == "summary"
    assert len(sent) == 1


def test_missing_fare_does_not_reset_target_state(sent):
    store = InMemoryStore()
    _check(store, 299.00, T0, trip=TARGETED)
    monitor.check_trip(trip_price(None, 200.0, TARGETED), store, NTFY, T0 + timedelta(hours=2))

    assert store.get_state(TRIP.trip_id).below_target is True
    assert _check(store, 299.00, T0 + timedelta(hours=4), trip=TARGETED)["action"] == "notified"  # fare came back
    assert sent[-1][3] is None


def test_removing_target_clears_state_silently(sent):
    store = InMemoryStore()
    _check(store, 299.00, T0, trip=TARGETED)

    assert _check(store, 299.00, T0 + timedelta(hours=2))["action"] == "silent"
    assert store.get_state(TRIP.trip_id).below_target is False
