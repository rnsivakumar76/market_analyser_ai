import pandas as pd
from typing import Optional
import logging

from ..models import SessionVWAP
from domain.indicators.vwap import (calculate_vwap as _domain_vwap, calculate_vwap_distance_pct,
                                     classify_vwap_position, session_vwap_bands)

logger = logging.getLogger(__name__)


def calculate_session_vwap(
    intraday_df: Optional[pd.DataFrame],
    current_price: float
) -> Optional[SessionVWAP]:
    """
    Calculate session VWAP using intraday (1h or 15min) data.
    Uses bars from the latest UTC trading day only.
    Returns unavailable when same-day bars or usable volume are insufficient.
    """
    try:
        if intraday_df is None or len(intraday_df) < 2:
            return None

        df = intraday_df.copy()

        # Normalise column names
        df.columns = [c.strip().capitalize() for c in df.columns]
        if not {'Close', 'High', 'Low', 'Volume'}.issubset(df.columns):
            return None
        index = pd.DatetimeIndex(df.index)
        df.index = index.tz_localize('UTC') if index.tz is None else index.tz_convert('UTC')
        df = df.sort_index()

        # Attempt to filter to today's session
        today = df.index[-1].date()
        session_bars = df[df.index.date == today]
        if len(session_bars) < 2:
            return None

        # Use domain layer for VWAP calculation (SSOT)
        volume = session_bars['Volume']
        if not volume.notna().all() or (volume < 0).any() or not (volume > 0).any():
            return None

        vwap = _domain_vwap(
            session_bars['High'].tolist(),
            session_bars['Low'].tolist(),
            session_bars['Close'].tolist(),
            volume.tolist(),
            period=len(session_bars),
        )
        if not vwap > 0:
            return None

        # Upper/Lower bands (±1 std dev of typical price)
        upper_band, lower_band = session_vwap_bands(session_bars['High'].tolist(),
            session_bars['Low'].tolist(), session_bars['Close'].tolist(), vwap)
        dist_pct = calculate_vwap_distance_pct(current_price, vwap)
        position = classify_vwap_position(dist_pct).replace('_', ' ').upper()
        interpretation = (f'Price is {dist_pct:+.2f}% from UTC-session VWAP ${vwap:.2f}. '
                          'This is a price-location observation, not a separate trade recommendation.')

        return SessionVWAP(
            vwap=vwap,
            upper_band=upper_band,
            lower_band=lower_band,
            distance_pct=dist_pct,
            position=position,
            bar_count=len(session_bars),
            interpretation=interpretation
        )

    except Exception as e:
        logger.error(f"Session VWAP calculation failed: {e}")
        return None
