import pandas as pd
from twelvedata import TDClient
from datetime import datetime
from typing import Optional, Dict, List, Union
import logging
import time
import os
import threading
from .config_loader import load_config
from domain.constants import REPLAY_PROVIDER_MAX_BARS

logger = logging.getLogger(__name__)

class TwelveDataFetcher:
    """
    Twelve Data fetcher optimized for speed via Batching and smart Fallbacks.
    Solves the 30s Gateway Timeout by fetching all instruments in 1-3 network calls.
    """
    _lock = threading.Lock()
    _last_call_time = 0
    
    def __init__(self, api_key: str = None):
        if api_key is None:
            # PRIORITIZE Environmental Variables (from Secrets)
            api_key = os.getenv('TWELVEDATA_API_KEY')
            
            # If not in ENV, fallback to config file
            if not api_key:
                try:
                    config = load_config()
                    api_key = config.get('twelvedata', {}).get('api_key')
                except:
                    pass
            
            # Final fallback/check
            if not api_key or api_key == 'YOUR_API_KEY_HERE':
                logger.warning("TwelveData API Key is missing or default. Fetching will likely fail.")
                api_key = 'demo' # Minimal fallback to prevent crash, though restricted
        
        self.api_key = api_key
        # Use direct TDClient for batch support
        self.client = TDClient(apikey=api_key)
        
    def _rate_limit_wait(self):
        """Ensures safe interval between calls. 1.0s gap is safe for a single Lambda since
        sequential calls stay well under 55 credits/min; concurrent Lambda collisions are
        handled by the DynamoDB cache layer, not by slowing down individual scans."""
        with self._lock:
            now = time.time()
            elapsed = now - TwelveDataFetcher._last_call_time
            wait_time = 1.0 - elapsed
            if wait_time > 0:
                time.sleep(wait_time)
            TwelveDataFetcher._last_call_time = time.time()
            
    # Interval aliases — normalize Yahoo/pandas style to TwelveData format
    _INTERVAL_ALIASES = {
        '1d':  '1day',
        '1w':  '1week',
        '1wk': '1week',
        '1mo': '1month',
        '1m':  '1min',
        '5m':  '5min',
        '15m': '15min',
        '30m': '30min',
        '45m': '45min',
        'd':   '1day',
        'w':   '1week',
    }

    # Primary tickers (Spot Rates / Indices)
    PRIMARY_MAPPINGS = {
        'XAU': 'XAU/USD', 
        'XAG': 'XAG/USD', 
        'WTI': 'WTI/USD',
        'SPX': 'SPX', 
        'BTC': 'BTC/USD',
        'DXY': 'DXY',
        'TNX': 'TNX',
    }

    # Fallback tickers (ETFs) for restricted API keys
    FALLBACK_MAPPINGS = {
        'XAU': 'GLD',
        'XAG': 'SLV',
        'WTI': 'USO',
        'BTC': 'BITO',
        'SPX': 'SPY',
        'DXY': 'UUP',
    }

    def _normalize_interval(self, interval: str) -> str:
        """Converts Yahoo/pandas-style interval strings to TwelveData format."""
        return self._INTERVAL_ALIASES.get(interval.lower(), interval)

    def get_symbol_mapping(self, symbol: str) -> str:
        """Maps internal symbols to primary Twelve Data tickers."""
        return self.PRIMARY_MAPPINGS.get(symbol.upper(), symbol.upper())
    
    def get_fallback_mapping(self, symbol: str) -> Optional[str]:
        """Maps internal symbols to fallback tickers (ETFs)."""
        return self.FALLBACK_MAPPINGS.get(symbol.upper())

    def fetch_batch_data(self, symbols: List[str], interval: str, days: int = 90) -> Dict[str, pd.DataFrame]:
        """
        Fetch OHLCV data for multiple symbols.
        Optimized to ONLY fetch Fallback ETFs if the Primary Spot rate fails, saving API credits.
        """
        if not symbols: return {}
        
        interval = self._normalize_interval(interval)
        results = {}
        t_start = time.time()
        logger.info(f"[BATCH_FETCH] START: {len(symbols)} symbols={symbols} interval={interval} days={days}")
        if "min" in interval:
            mins = int(''.join(c for c in interval if c.isdigit()) or '15')
            outputsize = min(days * 24 * 60 // mins, 5000)
        elif "h" in interval:
            outputsize = min(days * 24, 5000)
        else:
            outputsize = min(days, 5000)

        def _fetch_chunked(symbols_to_fetch: List[str], get_td_ticker_fn) -> None:
            """Helper to fetch a list of internal symbols and populate results."""
            requested_td_symbols = []
            map_back = {}
            for s in symbols_to_fetch:
                td_sym = get_td_ticker_fn(s)
                if not td_sym: continue
                requested_td_symbols.append(td_sym)
                map_back[td_sym] = s
                
            if not requested_td_symbols: return

            CHUNK_SIZE = 20 # Increased from 8 to reduce total calls (Standard batch limit is 30)
            for i in range(0, len(requested_td_symbols), CHUNK_SIZE):
                chunk = requested_td_symbols[i:i + CHUNK_SIZE]
                prev_keys = set(results.keys())
                try:
                    self._rate_limit_wait()
                    ts = self.client.time_series(
                        symbol=",".join(chunk),
                        interval=interval,
                        outputsize=outputsize,
                        timezone="UTC"
                    )
                    batch_data = ts.as_pandas()
                    if batch_data is None: continue

                    if isinstance(batch_data, pd.DataFrame):
                        if not batch_data.empty:
                            if isinstance(batch_data.index, pd.MultiIndex):
                                symbols_in_df = batch_data.index.get_level_values(0).unique()
                                for td_sym in symbols_in_df:
                                    orig_sym = map_back.get(td_sym)
                                    if orig_sym and orig_sym not in results:
                                        # Use xs to cleanly rip the level without breaking the DataFrame rows
                                        df_sym = batch_data.xs(td_sym, level=0).copy()
                                        df_sym.reset_index(inplace=True)
                                        results[orig_sym] = self._normalize_df(df_sym)
                            else:
                                td_sym = chunk[0]
                                orig_sym = map_back.get(td_sym)
                                if orig_sym and orig_sym not in results:
                                    df_sym = batch_data.copy()
                                    df_sym.reset_index(inplace=True)
                                    results[orig_sym] = self._normalize_df(df_sym)
                    elif isinstance(batch_data, dict):
                        for td_sym, df in batch_data.items():
                            if isinstance(df, pd.DataFrame) and not df.empty:
                                orig_sym = map_back.get(td_sym)
                                if orig_sym and orig_sym not in results:
                                    df_sym = df.copy()
                                    df_sym.reset_index(inplace=True)
                                    results[orig_sym] = self._normalize_df(df_sym)
                except Exception as chunk_e:
                    err_msg = str(chunk_e)
                    logger.warning(f"Batch chunk failed: {chunk_e}")
                    # If the chunk failed due to an unknown symbol, retry each symbol individually
                    # so that one bad symbol doesn't block the rest of the chunk.
                    if len(chunk) > 1 and 'symbol' in err_msg.lower() and 'not found' in err_msg.lower():
                        logger.warning(f"[BATCH_FETCH] Retrying chunk individually to isolate bad symbol: {chunk}")
                        for single_sym in chunk:
                            orig_sym = map_back.get(single_sym)
                            if not orig_sym or orig_sym in results:
                                continue
                            try:
                                self._rate_limit_wait()
                                ts_single = self.client.time_series(
                                    symbol=single_sym,
                                    interval=interval,
                                    outputsize=outputsize,
                                    timezone="UTC"
                                )
                                df_single = ts_single.as_pandas()
                                if df_single is not None and not df_single.empty:
                                    df_single = df_single.copy()
                                    df_single.reset_index(inplace=True)
                                    results[orig_sym] = self._normalize_df(df_single)
                                    logger.info(f"[BATCH_FETCH] Individual retry OK: {orig_sym}")
                            except Exception as single_e:
                                logger.warning(f"[BATCH_FETCH] Individual fetch failed for {single_sym}: {single_e}")
                else:
                    new_keys = [k for k in results if k not in prev_keys]
                    if new_keys:
                        logger.info(f"[BATCH_FETCH] Chunk OK: got {new_keys}")

        try:
            # 1. First Pass: Fetch Primary Symbols (Spot Rates)
            _fetch_chunked(symbols, self.get_symbol_mapping)

            # 2. Second Pass: Fetch Fallbacks (ETFs) ONLY for failed symbols
            missing_symbols = [s for s in symbols if s not in results]
            if missing_symbols:
                logger.info(f"[BATCH_FETCH] Primary missing {missing_symbols}. Trying ETF fallbacks...")
                _fetch_chunked(missing_symbols, self.get_fallback_mapping)

            elapsed = round(time.time() - t_start, 2)
            still_missing = [s for s in symbols if s not in results]
            logger.info(f"[BATCH_FETCH] DONE in {elapsed}s: fetched={list(results.keys())} missing={still_missing}")
            return results

        except Exception as e:
            elapsed = round(time.time() - t_start, 2)
            logger.error(f"[BATCH_FETCH] Global failure after {elapsed}s: {e}. Falling back to serial.")
            return self._fallback_serial(symbols, interval, days)

    def _fallback_serial(self, symbols: List[str], interval: str, days: int) -> Dict[str, pd.DataFrame]:
        results = {}
        for s in symbols:
            try:
                df = self.fetch_historical_data(s, days=days, interval=interval)
                if not df.empty:
                    results[s] = df
            except: continue
        return results

    def fetch_historical_data(self, symbol: str, days: int = 90, interval: str = "1day", end_date: Optional[datetime] = None, start_date: Optional[datetime] = None) -> pd.DataFrame:
        """Fetch single symbol historical data with ETF fallback."""
        if end_date is not None:
            self._rate_limit_wait()
            date_args = {'end_date': end_date.isoformat()}
            if start_date is not None:
                date_args['start_date'] = start_date.isoformat()
            data = self.client.time_series(symbol=self.get_symbol_mapping(symbol), interval=self._normalize_interval(interval),
                                           outputsize=REPLAY_PROVIDER_MAX_BARS, timezone='UTC', **date_args).as_pandas()
            if data is None or data.empty:
                raise ValueError('No primary-instrument historical data for requested end date; research never substitutes an ETF')
            return self._normalize_df(data)
        try:
            return self._fetch_single(self.get_symbol_mapping(symbol), interval, days)
        except Exception as e:
            fallback = self.get_fallback_mapping(symbol)
            if fallback:
                logger.info(f"Primary fetch failed for {symbol}, trying fallback {fallback}...")
                try:
                    return self._fetch_single(fallback, interval, days)
                except:
                    pass
            logger.error(f"Total fetch failure for {symbol}: {e}")
            raise e

    def _fetch_single(self, td_symbol: str, interval: str, days: int) -> pd.DataFrame:
        """Low-level single fetch call."""
        interval = self._normalize_interval(interval)
        self._rate_limit_wait()
        ts = self.client.time_series(
            symbol=td_symbol, 
            interval=interval, 
            outputsize=min(days*24 if "h" in interval else days, 5000), 
            timezone="UTC"
        )
        df = ts.as_pandas()
        if df is None or df.empty:
            raise ValueError(f"No data for {td_symbol}")
        return self._normalize_df(df)

    def _normalize_df(self, df: pd.DataFrame) -> pd.DataFrame:
        """Normalizes TwelveData column names and index."""
        if df is None or df.empty: return pd.DataFrame()
        
        # If reset_index created an 'index' column instead of 'datetime'
        if 'index' in df.columns and 'datetime' not in df.columns:
            df = df.rename(columns={'index': 'datetime'})
            
        column_mapping = {'datetime': 'Date', 'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'}
        for old_col, new_col in column_mapping.items():
            if old_col in df.columns:
                df = df.rename(columns={old_col: new_col})
                
        if 'Date' in df.columns:
            df['Date'] = pd.to_datetime(df['Date'])
            df = df.set_index('Date')
        elif df.index.name != 'Date':
            # Fallback if it's already an index but not named correctly
            df.index.name = 'Date'
            df.index = pd.to_datetime(df.index)
            
        # Fix missing Volume for Indices/Forex
        if 'Volume' not in df.columns:
            df['Volume'] = 0.0
            
        # Ensure numeric types
        for col in ['Open', 'High', 'Low', 'Close', 'Volume']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            
        df = df.sort_index(ascending=True)
        # Remove duplicate timestamps (can arise from DST changes or API quirks)
        if df.index.duplicated().any():
            df = df[~df.index.duplicated(keep='last')]
        return df

    def fetch_batch_prices(self, symbols: List[str]) -> Dict[str, float]:
        """
        Fetch live prices for multiple symbols in ONE API call (1 credit total).
        Replaces N individual get_current_price() calls to stay within rate limits.
        Returns dict of {internal_symbol: price}. Missing symbols are silently skipped.
        """
        if not symbols:
            return {}
        td_symbols = [self.get_symbol_mapping(s) for s in symbols]
        td_to_orig = {self.get_symbol_mapping(s): s for s in symbols}
        try:
            self._rate_limit_wait()
            data = self.client.price(symbol=",".join(td_symbols)).as_json()
            result = {}
            if isinstance(data, dict):
                if 'price' in data:
                    orig = td_to_orig.get(td_symbols[0])
                    if orig:
                        result[orig] = float(data['price'])
                else:
                    for td_sym, price_data in data.items():
                        orig = td_to_orig.get(td_sym)
                        if orig and isinstance(price_data, dict) and 'price' in price_data:
                            result[orig] = float(price_data['price'])
            logger.info(f"[BATCH_PRICES] Fetched {len(result)}/{len(symbols)}: {result}")
            return result
        except Exception as e:
            logger.warning(f"[BATCH_PRICES] Failed: {e}. Prices will fall back to candle close.")
            return {}

    def get_current_price(self, symbol: str) -> float:
        """Get latest price with ETF fallback."""
        try:
            return self._fetch_price_call(self.get_symbol_mapping(symbol))
        except Exception as e:
            fallback = self.get_fallback_mapping(symbol)
            if fallback:
                logger.info(f"Price primary fail for {symbol}, trying fallback {fallback}...")
                try:
                    return self._fetch_price_call(fallback)
                except:
                    pass
            logger.error(f"Total price failure for {symbol}: {e}")
            raise e

    def _fetch_price_call(self, td_symbol: str) -> float:
        """Low-level price call."""
        self._rate_limit_wait()
        data = self.client.price(symbol=td_symbol).as_json()
        if data and 'price' in data:
            return float(data['price'])
        raise ValueError(f"Price missing for {td_symbol}")
