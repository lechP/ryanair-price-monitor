"""Send trip prices to a phone through ntfy (https://ntfy.sh)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests

from ryanair_price_monitor.decision import TARGET_HIT, TARGET_LOST
from ryanair_price_monitor.flags import route as flagged_route
from ryanair_price_monitor.prices import TripPrice, leg_lines

DEFAULT_SERVER = "https://ntfy.sh"
TIMEOUT_SECONDS = 10
# JSON publishing takes the priority as a number.
PRIORITIES = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}


@dataclass(frozen=True)
class NtfyConfig:
    topic: str
    server: str = DEFAULT_SERVER
    token: str | None = None

    @classmethod
    def from_env(cls) -> NtfyConfig:
        topic = os.environ.get("NTFY_TOPIC")
        if not topic:
            raise RuntimeError("NTFY_TOPIC is not set")
        return cls(
            topic=topic,
            server=os.environ.get("NTFY_SERVER", DEFAULT_SERVER).rstrip("/"),
            token=os.environ.get("NTFY_TOKEN") or None,
        )


@dataclass(frozen=True)
class Previous:
    """The price the user last saw in a notification."""

    price: Decimal | None
    at: str


@dataclass(frozen=True)
class DailyStats:
    min_price: Decimal | None
    max_price: Decimal | None


def _local_time(iso: str) -> str:
    """Stored UTC timestamp as "yyyy-mm-dd hh:mm" in the schedule's time zone."""
    zone = ZoneInfo(os.environ.get("SCHEDULE_TIMEZONE", "Europe/Warsaw"))
    return f"{datetime.fromisoformat(iso).astimezone(zone):%Y-%m-%d %H:%M}"


def _money(value: Decimal | float | None, currency: str | None) -> str:
    return f"{value:.2f} {currency}" if value is not None else "no fare"


def _change(current: Decimal | None, previous: Previous | None) -> str | None:
    """Signed change such as "-12.43, -2.4%" or None when there is nothing to compare."""
    if previous is None or previous.price is None or current is None:
        return None
    diff = current - previous.price
    pct = diff / previous.price * 100 if previous.price else Decimal(0)
    return f"{diff:+.2f}, {pct:+.1f}%"


def _trend_tag(current: Decimal | None, previous: Previous | None) -> str:
    if current is None:
        return "warning"
    if previous is None or previous.price is None or current == previous.price:
        return "airplane"
    return "chart_with_downwards_trend" if current < previous.price else "chart_with_upwards_trend"


def _target_line(result: TripPrice) -> str | None:
    target = result.trip.target_price
    if target is None:
        return None
    current = result.total_decimal
    if current is None:
        return f"Target: {_money(target, result.currency)}"
    return f"Target: {_money(target, result.currency)} ({current - target:+.2f})"


def build_message(
    result: TripPrice, previous: Previous | None = None, event: str | None = None
) -> tuple[str, str, dict[str, str]]:
    """Return (title, body, extra headers) for a price notification.

    `event` is TARGET_HIT or TARGET_LOST when the price crossed the trip's target price.
    """
    trip = result.trip
    current = result.total_decimal
    route = flagged_route(trip.origin, trip.destination)
    price = _money(current, result.currency)
    change = _change(current, previous)
    tags = _trend_tag(current, previous)
    priority = "default" if current is not None else "high"

    if event == TARGET_HIT:
        title = f"Target hit: {route} {price} (target {trip.target_price:.2f})"
        tags, priority = "dart", "urgent"
    elif event == TARGET_LOST:
        title = f"Back above target: {route} {price} (target {trip.target_price:.2f})"
    else:
        title = f"{route}: {price}"
        if change:
            title += f" ({change})"
        if _below_target(result):
            title += " [below target]"
            tags, priority = f"{tags},dart", "high"

    lines = leg_lines(result, route=False)
    target_line = _target_line(result)
    if target_line:
        lines.append(target_line)
    if previous is not None:
        line = f"Previously notified: {_money(previous.price, result.currency)} at {_local_time(previous.at)}"
        if change and event is not None:
            line += f" ({change})"
        lines.append(line)
    headers = {"Tags": tags, "Priority": priority}
    return title, "\n".join(lines), headers


def _range(stats: DailyStats, currency: str | None) -> str:
    if stats.min_price is None or stats.min_price == stats.max_price:
        return _money(stats.min_price, currency)
    return f"{stats.min_price:.2f}\u2013{stats.max_price:.2f} {currency}"


@dataclass(frozen=True)
class SummaryItem:
    """One trip's line in the daily summary."""

    result: TripPrice
    previous: Previous | None
    stats: DailyStats


def _summary_lines(item: SummaryItem) -> list[str]:
    result = item.result
    trip = result.trip
    current = result.total_decimal
    currency = result.currency
    first = f"{flagged_route(trip.origin, trip.destination)}: {_money(current, currency)}"
    change = _change(current, item.previous)
    if current is None:
        first += " \u26a0\ufe0f"
    elif change and current != item.previous.price:
        first += f" ({change})"
    elif change:
        first += " (no change)"
    if _below_target(result):
        first += " \U0001F3AF"
    second = [f"Last 24h: {_range(item.stats, currency)}"]
    if trip.target_price is not None:
        target = f"target: {trip.target_price:.2f}"
        if current is not None:
            target += f" ({current - trip.target_price:+.2f})"
        second.append(target)
    return [first, " \u00b7 ".join(second)]


def _below_target(result: TripPrice) -> bool:
    target, current = result.trip.target_price, result.total_decimal
    return target is not None and current is not None and current <= target


def build_summary(items: list[SummaryItem]) -> tuple[str, str, dict[str, str]]:
    """Return (title, body, extra headers) for the low-priority daily summary of all trips."""
    count = len(items)
    title = f"Daily summary: {count} trip{'' if count == 1 else 's'}"
    below = sum(_below_target(item.result) for item in items)
    if below:
        title += f", {below} below target"
    body = "\n\n".join("\n".join(_summary_lines(item)) for item in items)
    headers = {"Tags": "calendar", "Priority": "low"}
    return title, body, headers


def send(
    config: NtfyConfig,
    result: TripPrice,
    previous: Previous | None = None,
    session: requests.Session | None = None,
    event: str | None = None,
) -> None:
    title, body, headers = build_message(result, previous, event)
    _post(config, title, body, headers, session)


def send_summary(
    config: NtfyConfig, items: list[SummaryItem], session: requests.Session | None = None
) -> None:
    title, body, headers = build_summary(items)
    _post(config, title, body, headers, session)


def send_error(config: NtfyConfig, message: str, session: requests.Session | None = None) -> None:
    headers = {"Tags": "rotating_light", "Priority": "high"}
    _post(config, "ryanair-price-monitor failed", message, headers, session)


def _post(
    config: NtfyConfig,
    title: str,
    body: str,
    headers: dict[str, str],
    session: requests.Session | None,
) -> None:
    """Publish as JSON (https://docs.ntfy.sh/publish/#publish-as-json): unlike HTTP headers,
    it carries UTF-8 titles such as flag emoji."""
    payload = {
        "topic": config.topic,
        "title": title,
        "message": body,
        "tags": headers["Tags"].split(","),
        "priority": PRIORITIES[headers["Priority"]],
    }
    auth = {"Authorization": f"Bearer {config.token}"} if config.token else {}
    http = session or requests
    response = http.post(config.server, json=payload, headers=auth, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
