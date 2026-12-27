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


def test_requested_historical_end_is_forwarded_to_provider(fetcher):
    from datetime import datetime, timezone
    fetcher.session=MagicMock()
    fetcher.session.get.return_value=_response({'candles':[]})
    end=datetime(2024,1,5,tzinfo=timezone.utc)
    fetcher._request_candles('BTC_USD','H1',60,end_date=end)
    assert fetcher.session.get.call_args.kwargs['params']['to']==end.isoformat()
    assert fetcher.session.get.call_args.kwargs['params']['count']==1440
    start=datetime(2023,12,1,tzinfo=timezone.utc)
    fetcher._request_candles('BTC_USD','H1',60,end_date=end,start_date=start)
    params=fetcher.session.get.call_args.kwargs['params']
    assert params['from']==start.isoformat() and params['to']==end.isoformat()
    assert 'count' not in params


def test_provider_neutral_fetch_forwards_end_date_without_using_latest(monkeypatch):
    from datetime import datetime, timezone
    from app import data_fetcher
    provider=MagicMock(api_key='fixture',provider_name='fixture')
    provider._normalize_interval.return_value='H1'
    provider.fetch_historical_data.return_value=pd.DataFrame({'Close':[100]},index=pd.date_range('2024-01-01',periods=1))
    monkeypatch.setattr(data_fetcher,'get_market_data_fetcher',lambda:provider)
    end=datetime(2024,1,5,tzinfo=timezone.utc)
    data_fetcher.fetch_historical_data('BTC',days=60,interval='1h',end_date=end)
    provider.fetch_historical_data.assert_called_once_with('BTC',days=60,interval='H1',end_date=end)


def test_twelve_data_dated_research_uses_primary_symbol_and_no_etf_fallback(monkeypatch):
    from datetime import datetime, timezone
    from app.twelvedata_fetcher import TwelveDataFetcher
    provider=TwelveDataFetcher.__new__(TwelveDataFetcher)
    provider.client=MagicMock()
    monkeypatch.setattr(provider,'_rate_limit_wait',lambda:None)
    provider.client.time_series.return_value.as_pandas.return_value=pd.DataFrame()
    end=datetime(2024,1,5,tzinfo=timezone.utc)
    with pytest.raises(ValueError,match='never substitutes an ETF'):
        provider.fetch_historical_data('BTC',end_date=end)
    provider.client.time_series.assert_called_once()
    assert provider.client.time_series.call_args.kwargs['symbol']=='BTC/USD'
    assert provider.client.time_series.call_args.kwargs['end_date']==end.isoformat()
