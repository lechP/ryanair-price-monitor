from unittest.mock import MagicMock

from ryanair_price_monitor.fx import NbpRates


def _session(mid):
    session = MagicMock()
    session.get.return_value.json.return_value = {"rates": [{"mid": mid}]}
    return session


def test_same_currency_makes_no_request():
    session = _session(1)
    assert NbpRates(session).convert(539.0, "PLN", "PLN") == 539.0
    session.get.assert_not_called()


def test_converts_to_pln_and_caches_rate():
    session = _session(0.3612)
    rates = NbpRates(session)

    assert rates.convert(1200.0, "NOK", "PLN") == 433.44
    assert rates.convert(100.0, "NOK", "PLN") == 36.12
    session.get.assert_called_once()
    assert session.get.call_args.args[0] == "https://api.nbp.pl/api/exchangerates/rates/a/nok/?format=json"
