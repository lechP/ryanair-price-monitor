from ryanair_price_monitor import flags


def test_flags_for_trip_airports():
    assert flags.flag("WRO") == "\U0001F1F5\U0001F1F1"  # PL
    assert flags.flag("edi") == "\U0001F1EC\U0001F1E7"  # GB
    assert flags.flag("TOS") == "\U0001F1F3\U0001F1F4"  # NO


def test_unknown_airport_has_no_flag():
    assert flags.flag("ZZZ") == ""
    assert flags.route("ZZZ", "WRO") == "ZZZ-WRO \U0001F1F5\U0001F1F1"
