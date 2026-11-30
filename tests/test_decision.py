from decimal import Decimal as D

import pytest

from ryanair_price_monitor.decision import TARGET_HIT, TARGET_LOST, is_below_target, should_notify, target_event


def _decide(last, current, notified_before=True):
    return should_notify(
        notified_before=notified_before,
        last_notified_price=None if last is None else D(last),
        current_price=None if current is None else D(current),
        min_change_abs=D("10"),
        min_change_pct=D("2"),
    )


@pytest.mark.parametrize(
    ("last", "current", "expected"),
    [
        ("527.83", "527.83", False),
        ("527.83", "537.82", False),  # +9.99
        ("527.83", "537.83", True),  # +10.00, abs threshold reached
        ("527.83", "517.83", True),  # -10.00, either direction
        ("400.00", "408.00", True),  # +8.00 = 2%, pct threshold reached below 500
        ("400.00", "407.99", False),
        ("527.83", None, True),  # fare disappeared
        (None, "527.83", True),  # fare came back
        (None, None, False),
    ],
)
def test_thresholds(last, current, expected):
    assert _decide(last, current) is expected


def test_first_check_always_notifies():
    assert _decide(None, "527.83", notified_before=False) is True


@pytest.mark.parametrize(
    ("target", "current", "was_below", "expected"),
    [
        (None, "100", False, False),
        ("500", "500.00", False, True),  # at target counts as below
        ("500", "500.01", True, False),
        ("500", None, True, True),  # missing fare keeps previous state
        ("500", None, False, False),
    ],
)
def test_is_below_target(target, current, was_below, expected):
    to_d = lambda v: None if v is None else D(v)
    assert is_below_target(to_d(target), to_d(current), was_below) is expected


def test_target_event():
    assert target_event(False, True, D("500")) == TARGET_HIT
    assert target_event(True, False, D("500")) == TARGET_LOST
    assert target_event(True, True, D("500")) is None
    assert target_event(True, False, None) is None  # target removed from config
