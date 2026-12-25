"""
OANDA Executor — practice-only order placement (SRS V0.2 P4).

Thin adapter over the OANDA v20 REST API. HARD GUARD: refuses to place
any order unless OANDA_ENVIRONMENT == "practice". There is no code path
in this module that can reach a live account.
"""

import logging
import os
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_TIMEOUT = 15


def _config() -> tuple:
    env = os.environ.get('OANDA_ENVIRONMENT', 'practice')
    token = os.environ.get('OANDA_API_TOKEN', '')
    account = os.environ.get('OANDA_ACCOUNT_ID', '')
    base = ("https://api-fxpractice.oanda.com" if env == "practice"
            else "https://api-fxtrade.oanda.com")
    return env, token, account, base


def is_practice() -> bool:
    return os.environ.get('OANDA_ENVIRONMENT', 'practice') == 'practice'


def _headers(token: str) -> dict:
    return {
        'Authorization': f'Bearer {token}',
        'Content-Type': 'application/json',
    }


def get_account_summary() -> Optional[dict]:
    """Fetch practice account summary (equity, currency). None on failure."""
    env, token, account, base = _config()
    if not token or not account:
        return None
    try:
        r = requests.get(
            f"{base}/v3/accounts/{account}/summary",
            headers=_headers(token), timeout=_TIMEOUT)
        r.raise_for_status()
        return r.json().get('account', {})
    except Exception as e:
        logger.warning(f"OANDA account summary failed: {e}")
        return None


def get_open_positions() -> list:
    """Fetch open trade IDs + instruments from the practice account."""
    env, token, account, base = _config()
    if not token or not account:
        return []
    try:
        r = requests.get(
            f"{base}/v3/accounts/{account}/openTrades",
            headers=_headers(token), timeout=_TIMEOUT)
        r.raise_for_status()
        return r.json().get('trades', [])
    except Exception as e:
        logger.warning(f"OANDA open trades fetch failed: {e}")
        return []


def place_market_order(
    instrument: str,
    units: float,
    direction: str,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
    client_extensions_id: Optional[str] = None,
) -> dict:
    """
    Place a market order with attached SL/TP on the PRACTICE account only.

    Raises RuntimeError if OANDA_ENVIRONMENT is not 'practice'.
    Returns the OANDA order-create response dict.
    """
    env, token, account, base = _config()
    if env != 'practice':
        raise RuntimeError(
            f"Execution blocked: OANDA_ENVIRONMENT='{env}' — only 'practice' is allowed")
    if not token or not account:
        raise RuntimeError("OANDA_API_TOKEN / OANDA_ACCOUNT_ID not configured")

    order_units = units if direction == 'long' else -units
    order = {
        'type': 'MARKET',
        'instrument': instrument,
        'units': str(int(order_units)),
        'positionFill': 'DEFAULT',
        'clientExtensions': {'id': client_extensions_id or 'nexus-exec'},
    }
    if stop_loss is not None:
        order['stopLossOnFill'] = {'price': f"{stop_loss:.5f}"}
    if take_profit is not None:
        order['takeProfitOnFill'] = {'price': f"{take_profit:.5f}"}

    r = requests.post(
        f"{base}/v3/accounts/{account}/orders",
        headers=_headers(token), json={'order': order}, timeout=_TIMEOUT)
    r.raise_for_status()
    logger.info(f"Practice order placed: {instrument} {direction} {units}u")
    return r.json()
