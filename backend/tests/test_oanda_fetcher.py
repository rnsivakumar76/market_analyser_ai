from unittest.mock import MagicMock

import pandas as pd
import pytest

from app.oanda_fetcher import OandaFetcher


@pytest.fixture
def fetcher():
    return OandaFetcher(
        api_token="TEST_TOKEN",
        account_id="001-003-7539722-001",
        environment="live",
    )


def _response(payload):
    response = MagicMock()
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("1d", "D"),
        ("1day", "D"),
        ("1h", "H1"),
        ("4h", "H4"),
        ("15min", "M15"),
        ("1week", "W"),
        ("M15", "M15"),
    ],
)
def test_interval_normalization(fetcher, raw, expected):
    assert fetcher._normalize_interval(raw) == expected


def test_symbol_mapping(fetcher):
    assert fetcher.get_symbol_mapping("XAU") == "XAU_USD"
    assert fetcher.get_symbol_mapping("WTI") == "WTICO_USD"
    assert fetcher.get_symbol_mapping("EUR/USD") == "EUR_USD"
    assert fetcher.get_symbol_mapping("UNKNOWN") == "UNKNOWN"


def test_normalize_oanda_candles(fetcher):
    payload = {
        "candles": [
            {
                "complete": True,
                "time": "2026-01-01T00:00:00.000000000Z",
                "volume": 12,
                "mid": {"o": "1.1", "h": "1.3", "l": "1.0", "c": "1.2"},
            },
            {
                "complete": False,
                "time": "2026-01-01T01:00:00.000000000Z",
                "volume": 99,
                "mid": {"o": "9", "h": "9", "l": "9", "c": "9"},
            },
        ]
    }

    df = fetcher._normalize_df(payload)

    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert len(df) == 1
    assert df.iloc[0]["Close"] == 1.2
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.tz is not None


def test_fetch_historical_data_calls_live_candle_endpoint(fetcher):
    fetcher.session = MagicMock()
    fetcher.session.get.return_value = _response(
        {
            "candles": [
                {
                    "complete": True,
                    "time": "2026-01-01T00:00:00.000000000Z",
                    "volume": 4,
                    "mid": {"o": "1", "h": "2", "l": "0.5", "c": "1.5"},
                }
            ]
        }
    )

    df = fetcher.fetch_historical_data("XAU", days=10, interval="1h")

    assert len(df) == 1
    url = fetcher.session.get.call_args.args[0]
    params = fetcher.session.get.call_args.kwargs["params"]
    assert url.startswith("https://api-fxtrade.oanda.com/v3/accounts/001-003-7539722-001/")
    assert params["granularity"] == "H1"
    assert params["count"] == 240
    assert "includeFirst" not in params


def test_fetch_batch_prices_returns_midpoints(fetcher):
    fetcher.session = MagicMock()
    fetcher.session.get.return_value = _response(
        {
            "prices": [
                {
                    "instrument": "XAU_USD",
                    "bids": [{"price": "100.0"}],
                    "asks": [{"price": "102.0"}],
                }
            ]
        }
    )

    result = fetcher.fetch_batch_prices(["XAU"])

    assert result == {"XAU": 101.0}


def test_provider_selection_returns_oanda(monkeypatch):
    monkeypatch.setenv("DATA_PROVIDER", "oanda")
    monkeypatch.setenv("OANDA_API_TOKEN", "TEST_TOKEN")
    monkeypatch.setenv("OANDA_ACCOUNT_ID", "001-003-7539722-001")
    monkeypatch.setenv("OANDA_ENVIRONMENT", "live")

    import app.data_fetcher as data_fetcher

    monkeypatch.setattr(data_fetcher, "_oanda_fetcher", None)
    selected = data_fetcher.get_market_data_fetcher()

    assert isinstance(selected, OandaFetcher)
    assert selected.environment == "live"
