import logging
from datetime import datetime
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional

import pandas as pd
import requests

logger = logging.getLogger(__name__)


class OandaFetcher:
    """OANDA v20 REST market-data fetcher with the app's existing fetch contract."""

    provider_name = "OANDA"
    _lock = threading.Lock()
    _last_call_time = 0.0

    PRIMARY_MAPPINGS = {
        "XAU": "XAU_USD",
        "XAG": "XAG_USD",
        "WTI": "WTICO_USD",
        "BTC": "BTC_USD",
        "SPX": "SPX500_USD",
        # OANDA instrument names use BASE_QUOTE; app symbols often arrive
        # as concatenated pairs (EURUSD) or vendor-style tickers (BTC-USD).
        "EURUSD": "EUR_USD",
        "GBPUSD": "GBP_USD",
        "AUDUSD": "AUD_USD",
        "NZDUSD": "NZD_USD",
        "USDCAD": "USD_CAD",
        "USDCHF": "USD_CHF",
        "USDJPY": "USD_JPY",
        "EURJPY": "EUR_JPY",
        "GBPJPY": "GBP_JPY",
        "AUDJPY": "AUD_JPY",
        "BTC-USD": "BTC_USD",
        "ETH-USD": "ETH_USD",
        "BCO": "BCO_USD",
        "NDX": "NAS100_USD",
        "DJI": "US30_USD",
        "US30": "US30_USD",
        "GER30": "DE30_EUR",
        "UK100": "UK100_GBP",
    }

    FALLBACK_MAPPINGS = {}

    _INTERVAL_ALIASES = {
        "1m": "M1",
        "1min": "M1",
        "5m": "M5",
        "5min": "M5",
        "15m": "M15",
        "15min": "M15",
        "30m": "M30",
        "30min": "M30",
        "1h": "H1",
        "4h": "H4",
        "1d": "D",
        "d": "D",
        "1day": "D",
        "1w": "W",
        "w": "W",
        "1week": "W",
        "1mo": "M",
        "1month": "M",
    }

    def __init__(
        self,
        api_token: Optional[str] = None,
        account_id: Optional[str] = None,
        environment: Optional[str] = None,
    ):
        api_token = api_token or os.getenv("OANDA_API_TOKEN") or os.getenv("OANDA_ACCESS_TOKEN")
        account_id = account_id or os.getenv("OANDA_ACCOUNT_ID")
        environment = (environment or os.getenv("OANDA_ENVIRONMENT", "live")).lower()

        if not api_token:
            raise ValueError("OANDA_API_TOKEN is not configured")
        if not account_id:
            raise ValueError("OANDA_ACCOUNT_ID is not configured")
        if environment not in {"live", "practice"}:
            raise ValueError("OANDA_ENVIRONMENT must be 'live' or 'practice'")

        self.api_key = api_token
        self.account_id = account_id
        self.environment = environment
        self.base_url = (
            "https://api-fxpractice.oanda.com"
            if environment == "practice"
            else "https://api-fxtrade.oanda.com"
        )
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_token}",
            "Accept-Datetime-Format": "RFC3339",
            "Content-Type": "application/json",
        })

    def _rate_limit_wait(self) -> None:
        with self._lock:
            elapsed = time.time() - OandaFetcher._last_call_time
            wait_time = 0.2 - elapsed
            if wait_time > 0:
                time.sleep(wait_time)
            OandaFetcher._last_call_time = time.time()

    def _normalize_interval(self, interval: str) -> str:
        normalized = interval.lower()
        if normalized in self._INTERVAL_ALIASES:
            return self._INTERVAL_ALIASES[normalized]
        if interval.upper() in {"M1", "M5", "M15", "M30", "H1", "H4", "D", "W", "M"}:
            return interval.upper()
        raise ValueError(f"Unsupported OANDA interval: {interval}")

    def get_symbol_mapping(self, symbol: str) -> str:
        normalized = symbol.upper().strip()
        mapped = self.PRIMARY_MAPPINGS.get(normalized)
        if mapped:
            return mapped
        if "/" in normalized:
            return normalized.replace("/", "_")
        # 6-letter forex-style pairs (EURGBP, USDNOK) -> BASE_QUOTE
        if len(normalized) == 6 and normalized.isalpha():
            return f"{normalized[:3]}_{normalized[3:]}"
        return normalized

    def get_fallback_mapping(self, symbol: str) -> Optional[str]:
        return self.FALLBACK_MAPPINGS.get(symbol.upper())

    def _count_for_interval(self, interval: str, days: int) -> int:
        bars_per_day = {
            "M1": 1440,
            "M5": 288,
            "M15": 96,
            "M30": 48,
            "H1": 24,
            "H4": 6,
            "D": 1,
            "W": 1 / 7,
            "M": 1 / 30,
        }
        count = int(max(1, days * bars_per_day[interval]))
        return min(count, 5000)

    def _request_candles(self, instrument: str, interval: str, days: int, end_date: Optional[datetime] = None, start_date: Optional[datetime] = None) -> Dict:
        self._rate_limit_wait()
        url = f"{self.base_url}/v3/accounts/{self.account_id}/instruments/{instrument}/candles"
        params = {
            "price": "M",
            "granularity": interval,
            "count": self._count_for_interval(interval, days),
            "smooth": "false",
        }
        if end_date is not None:
            params['to'] = end_date.isoformat()
        if start_date is not None:
            params['from'] = start_date.isoformat()
            params.pop('count', None)
        response = self.session.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.json()

    def fetch_historical_data(self, symbol: str, days: int = 90, interval: str = "D", end_date: Optional[datetime] = None, start_date: Optional[datetime] = None) -> pd.DataFrame:
        oanda_interval = self._normalize_interval(interval)
        instrument = self.get_symbol_mapping(symbol)
        date_args = {'end_date': end_date} if end_date is not None else {}
        if start_date is not None:
            date_args['start_date'] = start_date
        response = self._request_candles(instrument, oanda_interval, days, **date_args)
        df = self._normalize_df(response)
        if df.empty:
            raise ValueError(f"OANDA returned no candles for {instrument}")
        return df

    def fetch_batch_data(self, symbols: List[str], interval: str, days: int = 90) -> Dict[str, pd.DataFrame]:
        if not symbols:
            return {}

        oanda_interval = self._normalize_interval(interval)
        results = {}
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {
                executor.submit(self.fetch_historical_data, symbol, days, oanda_interval): symbol
                for symbol in symbols
            }
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    df = future.result()
                    if not df.empty:
                        results[symbol] = df
                except Exception as exc:
                    logger.warning("OANDA fetch failed for %s: %s", symbol, exc)
        return results

    def _normalize_df(self, response: Dict) -> pd.DataFrame:
        candles = response.get("candles", []) if isinstance(response, dict) else []
        rows = []
        for candle in candles:
            if not candle.get("complete", True):
                continue
            mid = candle.get("mid", {})
            if not mid:
                continue
            rows.append({
                "Date": candle.get("time"),
                "Open": mid.get("o"),
                "High": mid.get("h"),
                "Low": mid.get("l"),
                "Close": mid.get("c"),
                "Volume": candle.get("volume", 0),
            })

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows)
        df["Date"] = pd.to_datetime(df["Date"], utc=True)
        df = df.set_index("Date")
        for column in ["Open", "High", "Low", "Close", "Volume"]:
            df[column] = pd.to_numeric(df[column], errors="coerce")
        df = df.sort_index(ascending=True)
        df = df[~df.index.duplicated(keep="last")]
        return df

    def fetch_batch_prices(self, symbols: List[str]) -> Dict[str, float]:
        if not symbols:
            return {}

        instrument_to_symbol = {
            self.get_symbol_mapping(symbol): symbol
            for symbol in symbols
        }
        instruments = list(instrument_to_symbol.keys())
        self._rate_limit_wait()
        url = f"{self.base_url}/v3/accounts/{self.account_id}/pricing"
        try:
            response = self.session.get(
                url,
                params={"instruments": ",".join(instruments)},
                timeout=30,
            )
            response.raise_for_status()
            prices_payload = response.json().get("prices", [])
        except requests.HTTPError:
            # One invalid instrument fails the whole batch request on OANDA;
            # fall back to per-instrument lookups so bad symbols are skipped.
            logger.warning("OANDA batch pricing failed; retrying per instrument")
            prices_payload = []
            for instrument in instruments:
                try:
                    self._rate_limit_wait()
                    single = self.session.get(
                        url,
                        params={"instruments": instrument},
                        timeout=30,
                    )
                    single.raise_for_status()
                    prices_payload.extend(single.json().get("prices", []))
                except Exception as exc:
                    logger.warning("OANDA pricing failed for %s: %s", instrument, exc)

        result = {}
        for price in prices_payload:
            instrument = price.get("instrument")
            symbol = instrument_to_symbol.get(instrument)
            if not symbol:
                continue
            bid = price.get("bids", [{}])[0].get("price")
            ask = price.get("asks", [{}])[0].get("price")
            if bid is None or ask is None:
                continue
            result[symbol] = (float(bid) + float(ask)) / 2.0
        return result

    def get_current_price(self, symbol: str) -> float:
        return self._fetch_price_call(self.get_symbol_mapping(symbol))

    def _fetch_price_call(self, instrument: str) -> float:
        result = self.fetch_batch_prices([instrument])
        price = result.get(instrument)
        if price is None:
            raise ValueError(f"Price missing for {instrument}")
        return price
