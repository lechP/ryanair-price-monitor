"""Local entry point: print current prices for all configured trips, optionally sending them to ntfy."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ryanair_price_monitor import notify
from ryanair_price_monitor.prices import format_price, load_config
from ryanair_price_monitor.sources import PriceSources

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "trips.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--notify",
        action="store_true",
        help="send each result to ntfy (reads NTFY_TOPIC, NTFY_SERVER, NTFY_TOKEN)",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="with --notify, send one daily summary of all trips instead (no history, so no changes or ranges)",
    )
    args = parser.parse_args()

    ntfy_config = notify.NtfyConfig.from_env() if args.notify else None
    currency, trips = load_config(args.config)
    sources = PriceSources(currency)
    summary_items = []
    for trip in trips:
        result = sources.fetch(trip)
        print(format_price(result))
        if ntfy_config and args.summary:
            price = result.total_decimal
            summary_items.append(notify.SummaryItem(result, None, notify.DailyStats(price, price)))
        elif ntfy_config:
            notify.send(ntfy_config, result)
            print("Sent to ntfy.")
        print()
    if summary_items:
        notify.send_summary(ntfy_config, summary_items)
        print("Summary sent to ntfy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
