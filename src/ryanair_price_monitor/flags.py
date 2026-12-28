"""Country flag emoji for an airport, from the airport list bundled with ryanair-py (OurAirports)."""

from __future__ import annotations

from functools import cache

from ryanair.airport_utils import load_airports

_REGIONAL_INDICATOR_A = 0x1F1E6


@cache
def country_code(iata: str) -> str | None:
    airport = load_airports().get(iata.upper())
    if airport is None:
        return None
    # location is "<iso_region>,<iso_country>", e.g. "PL-DS,PL".
    code = airport.location.rsplit(",", 1)[-1].strip().upper()
    return code if len(code) == 2 and code.isalpha() else None


def flag(iata: str) -> str:
    """Flag emoji such as "🇵🇱", or "" for an unknown airport."""
    code = country_code(iata)
    if code is None:
        return ""
    return "".join(chr(_REGIONAL_INDICATOR_A + ord(c) - ord("A")) for c in code)


def route(origin: str, destination: str) -> str:
    """"🇵🇱 WRO-AGP 🇪🇸", leaving out a flag that is unknown."""
    return " ".join(p for p in (flag(origin), f"{origin}-{destination}", flag(destination)) if p)
