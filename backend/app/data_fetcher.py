import pandas as pd
from datetime import datetime
from typing import Optional
import os
import logging
from .twelvedata_fetcher import TwelveDataFetcher
from .oanda_fetcher import OandaFetcher

# Setup logger
logger = logging.getLogger(__name__)

_td_fetcher = None
_oanda_fetcher = None

def get_td_fetcher():
    global _td_fetcher
    if _td_fetcher is None:
        _td_fetcher = TwelveDataFetcher()
    return _td_fetcher


def get_market_data_fetcher(api_key: Optional[str] = None):
    """Return the configured market-data provider."""
    global _oanda_fetcher
    provider = os.getenv("DATA_PROVIDER", "oanda").lower()

    if provider == "oanda":
        if api_key is not None:
            return OandaFetcher(api_token=api_key)
        if _oanda_fetcher is None:
            _oanda_fetcher = OandaFetcher()
        return _oanda_fetcher

    if provider == "twelvedata":
        if api_key is not None:
            return TwelveDataFetcher(api_key=api_key)
        return get_td_fetcher()

    raise ValueError(f"Unsupported DATA_PROVIDER: {provider}")

def generate_mock_data(symbol: str, days: int = 90) -> pd.DataFrame:
    """Mock fallback removed to ensure usage of pure professional data."""
    return pd.DataFrame()

def fetch_historical_data(
    symbol: str,
    days: int = 90,
    interval: str = "1day",
    end_date: Optional[datetime] = None,
    start_date: Optional[datetime] = None
) -> pd.DataFrame:
    """Fetch historical OHLCV data via the configured market-data provider."""
    fetcher = get_market_data_fetcher()
    provider_name = getattr(fetcher, "provider_name", "TwelveData")

    if not fetcher.api_key or fetcher.api_key == 'YOUR_API_KEY_HERE':
        raise ValueError(f"{provider_name} API credentials not configured. Cannot fetch data.")

    try:
        normalized_interval = fetcher._normalize_interval(interval)
        logger.info(f"[FETCH] {symbol} interval={interval}->{normalized_interval} days={days}")

        date_args = {'end_date': end_date} if end_date is not None else {}
        if start_date is not None:
            date_args['start_date'] = start_date
        df = fetcher.fetch_historical_data(symbol, days=days, interval=normalized_interval, **date_args)
        if not df.empty:
            logger.info(f"[FETCH] {symbol} OK: {len(df)} bars, latest={df.index[-1].date() if hasattr(df.index[-1], 'date') else df.index[-1]}")
            return df

        raise ValueError(f"{provider_name} returned empty result for {symbol}")

    except Exception as e:
        logger.error(f"[FETCH] {symbol} FAILED (interval={interval}): {e}")
        raise ValueError(f"{provider_name} failed: {e}")

def get_current_price(symbol: str) -> float:
    """Get current price via the configured market-data provider."""
    fetcher = get_market_data_fetcher()
    provider_name = getattr(fetcher, "provider_name", "TwelveData")

    if not fetcher.api_key or fetcher.api_key == 'YOUR_API_KEY_HERE':
        raise ValueError(f"{provider_name} API credentials not configured. Cannot fetch price.")

    try:
        logger.info(f"STRICT MODE: Fetching current price for {symbol} via {provider_name}...")
        price = fetcher.get_current_price(symbol)
        if price and price > 0:
            logger.info(f"[OK] {provider_name} price for {symbol}: {price}")
            return price

        raise ValueError(f"{provider_name} returned invalid price for {symbol}")

    except Exception as e:
        logger.error(f"[STRICT ERROR] {provider_name} current price failed for {symbol}: {e}")
        raise ValueError(f"{provider_name} failed: {e}")

def fetch_weekly_data(symbol: str, weeks: int = 12) -> pd.DataFrame:
    """Fetch weekly OHLCV data using the configured provider."""
    return fetch_historical_data(symbol, days=weeks*7, interval="1week")
