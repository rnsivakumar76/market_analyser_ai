import pandas as pd
import numpy as np
from typing import Dict, Any
from ..models import TrendAnalysis, Signal


def strategy_trend(macro_data, hourly_data, params, mode, tactical_label='Hourly', context_label='4h'):
    from domain.constants import INTRADAY_MOMENTUM_VERSION, REPLAY_MIN_CONTEXT_BARS
    context = analyze_monthly_trend(macro_data, params)
    if mode != INTRADAY_MOMENTUM_VERSION:
        return context
    if len(hourly_data) < max(REPLAY_MIN_CONTEXT_BARS, params.get('fast_ma_period', REPLAY_MIN_CONTEXT_BARS), params.get('slow_ma_period', REPLAY_MIN_CONTEXT_BARS)):
        raise ValueError('Insufficient completed hourly candles for Momentum v1')
    trend = analyze_monthly_trend(hourly_data, params)
    trend.description = f'{tactical_label} tactical direction: {trend.description}; {context_label} context only: {context.description}'
    return trend


def completed_momentum_frames(frames, now=None):
    from domain.constants import EXEC_MAX_ANALYSIS_AGE_SECONDS, MANAGEMENT_EXECUTION_CANDLES, INTRADAY_MOMENTUM_VERSION
    now = pd.Timestamp.now(tz='UTC') if now is None else pd.Timestamp(now)
    result = {}
    for key, frame in frames.items():
        frame = frame.copy()
        frame.index = pd.to_datetime(frame.index, utc=True)
        if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
            raise ValueError('Timestamped ordered unique Momentum candles are required')
        frame = frame.loc[frame.index <= now]
        if len(frame) < 2:
            raise ValueError('No completed Momentum candles')
        if key == 'execution':
            if (now - frame.index[-1]).total_seconds() > EXEC_MAX_ANALYSIS_AGE_SECONDS:
                raise ValueError('Momentum execution candle completion evidence is stale')
            if (frame.index[-1] - frame.index[-2]).total_seconds() > MANAGEMENT_EXECUTION_CANDLES[INTRADAY_MOMENTUM_VERSION][1]:
                raise ValueError('Momentum execution candle has an unverified completion gap')
        result[key] = frame.iloc[:-1]
    return result


def calculate_moving_average(data: pd.Series, period: int) -> pd.Series:
    """Calculate simple moving average."""
    return data.rolling(window=period).mean()


def analyze_monthly_trend(
    daily_data: pd.DataFrame,
    params: Dict[str, Any]
) -> TrendAnalysis:
    """
    Analyze monthly trend using moving averages.
    
    Bullish: Price > Fast MA > Slow MA (uptrend)
    Bearish: Price < Fast MA < Slow MA (downtrend)
    Neutral: Mixed signals
    """
    fast_period = params.get('fast_ma_period', 20)
    slow_period = params.get('slow_ma_period', 50)
    
    close_prices = daily_data['Close']
    current_price = float(close_prices.iloc[-1])
    
    # Calculate MAs
    fast_ma = calculate_moving_average(close_prices, fast_period)
    slow_ma = calculate_moving_average(close_prices, slow_period)
    
    current_fast_ma = float(fast_ma.iloc[-1]) if not pd.isna(fast_ma.iloc[-1]) else current_price
    current_slow_ma = float(slow_ma.iloc[-1]) if not pd.isna(slow_ma.iloc[-1]) else current_price
    
    price_above_fast = current_price > current_fast_ma
    price_above_slow = current_price > current_slow_ma
    fast_above_slow = current_fast_ma > current_slow_ma
    
    # Determine trend direction
    if price_above_fast and price_above_slow and fast_above_slow:
        direction = Signal.BULLISH
        description = f"Strong uptrend: Price ({current_price:.2f}) > {fast_period}MA ({current_fast_ma:.2f}) > {slow_period}MA ({current_slow_ma:.2f})"
    elif not price_above_fast and not price_above_slow and not fast_above_slow:
        direction = Signal.BEARISH
        description = f"Strong downtrend: Price ({current_price:.2f}) < {fast_period}MA ({current_fast_ma:.2f}) < {slow_period}MA ({current_slow_ma:.2f})"
    else:
        direction = Signal.NEUTRAL
        description = f"Mixed trend signals: Price={current_price:.2f}, {fast_period}MA={current_fast_ma:.2f}, {slow_period}MA={current_slow_ma:.2f}"
    
    return TrendAnalysis(
        direction=direction,
        fast_ma=float(round(current_fast_ma, 2)),
        slow_ma=float(round(current_slow_ma, 2)),
        price_above_fast_ma=bool(price_above_fast),
        price_above_slow_ma=bool(price_above_slow),
        description=description
    )
