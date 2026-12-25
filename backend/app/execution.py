"""
Execution orchestrator (SRS V0.2 P4 — controlled adaptive trading).

Pipeline: latest analysis → advisory gates → ExecutionIntent →
risk gateway → (optional) practice-only OANDA order.

Hard rules:
- Champions only. Challenger/shadow outputs can NEVER reach this path.
- Orders are placed ONLY when ALL of: gateway approved, caller passed
  confirm=true, env AUTO_PRACTICE_ENABLED is truthy, and
  OANDA_ENVIRONMENT == "practice".
- Every decision (approved or rejected) is logged for audit.
"""

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Optional

from domain.trading.risk_gateway import (
    ExecutionIntent, AccountState, evaluate_intent, GATEWAY_MODEL_VERSION,
)
from domain.constants import EXEC_MAX_RISK_PCT_TRADE

logger = logging.getLogger(__name__)

MAX_DECISIONS_KEPT = 200
if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
    _CACHE_DIR = '/tmp/market_analyser_cache'
else:
    _CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
_FALLBACK_PATH = os.path.join(_CACHE_DIR, 'execution_decisions.json')
_lock = threading.Lock()


def auto_practice_enabled() -> bool:
    return os.environ.get('AUTO_PRACTICE_ENABLED', '').lower() in ('1', 'true', 'yes')


# ── Intent construction ──────────────────────────────────────────────────────

def _direction_from_signal(rec) -> Optional[str]:
    r = getattr(rec, 'value', rec)
    r = str(r).lower()
    if r == 'bullish':
        return 'long'
    if r == 'bearish':
        return 'short'
    return None


def build_intent(analysis, equity: float, risk_pct_cap: float = EXEC_MAX_RISK_PCT_TRADE) -> tuple:
    """
    Build an ExecutionIntent from an InstrumentAnalysis-like object.
    Returns (intent, None) or (None, reason).
    """
    sig = getattr(analysis, 'trade_signal', None)
    vol = getattr(analysis, 'volatility_risk', None)
    if sig is None or vol is None:
        return None, "Missing trade signal or volatility data"

    direction = _direction_from_signal(getattr(sig, 'recommendation', None))
    if direction is None:
        return None, "Signal is neutral — no direction"

    entry = getattr(vol, 'entry_price', None) or getattr(analysis, 'current_price', None)
    stop = getattr(vol, 'stop_loss', None)
    tp = getattr(vol, 'take_profit', None)
    if not entry or not stop or entry <= 0 or stop <= 0:
        return None, "Missing or invalid entry/stop levels"

    # Per-unit risk distance; guard against degenerate levels
    unit_risk = abs(entry - stop)
    if unit_risk <= 0:
        return None, "Entry equals stop — zero risk distance"

    # Use the stricter of configured risk and the gateway hard cap
    settings_risk = getattr(getattr(analysis, '_settings', None), 'risk_per_trade_percent', None)
    risk_pct = min(float(settings_risk or risk_pct_cap), risk_pct_cap)
    risk_amount = equity * risk_pct / 100.0
    units = risk_amount / unit_risk

    return ExecutionIntent(
        symbol=analysis.symbol,
        direction=direction,
        entry_price=float(entry),
        stop_loss=float(stop),
        take_profit=float(tp) if tp else None,
        units=round(units, 4),
        risk_amount=round(risk_amount, 2),
        strategy_version="champion",
        source="signal",
        signal_score=getattr(sig, 'score', None),
    ), None


# ── Advisory gates (before the risk gateway) ────────────────────────────────

def _advisory_gate_reasons(analysis) -> list:
    """Reasons this analysis must NOT produce an intent. Empty = pass."""
    reasons = []
    sig = getattr(analysis, 'trade_signal', None)
    sel = getattr(analysis, 'strategy_selection', None)
    prof = getattr(analysis, 'instrument_profile', None)
    regime = getattr(analysis, 'market_regime', None)

    if sig is not None and not getattr(sig, 'trade_worthy', False):
        reasons.append("Signal not trade-worthy")

    tq = getattr(sig, 'trade_quality', None) if sig else None
    if tq is not None:
        conf = getattr(tq, 'confidence', '')
        if str(conf).upper() in ('LOW', 'INSUFFICIENT'):
            reasons.append(f"Trade quality confidence too low ({conf})")

    if sel is not None:
        action = getattr(sel, 'action', '')
        if action == 'STAND_ASIDE':
            reasons.append("Strategy selection: STAND_ASIDE")
        elif action == 'CAUTION':
            reasons.append("Strategy selection: CAUTION (advisory)")

    if prof is not None and getattr(prof, 'drift_status', '') == 'DRIFT':
        reasons.append("Instrument drift: DRIFT")

    if regime is not None and getattr(regime, 'regime', '') == 'ABNORMAL':
        reasons.append("Market regime: ABNORMAL")

    return reasons


# ── Account state ────────────────────────────────────────────────────────────

def _account_state(equity_fallback: float = 10000.0) -> AccountState:
    """Live account state from OANDA practice; assumed fallback otherwise."""
    try:
        from . import oanda_executor
        summary = oanda_executor.get_account_summary()
        if summary:
            equity = float(summary.get('NAV') or summary.get('marginAvailable') or 0)
            trades = oanda_executor.get_open_positions()
            syms = tuple({t.get('instrument', '') for t in trades})
            return AccountState(
                equity=equity or equity_fallback,
                open_position_symbols=syms,
                state_source="live",
            )
    except Exception as e:
        logger.warning(f"Account state fetch failed, using assumed: {e}")
    return AccountState(equity=equity_fallback, state_source="assumed")


# ── Public API ───────────────────────────────────────────────────────────────

def evaluate_execution(analysis, equity_fallback: float = 10000.0) -> dict:
    """
    Full dry-run evaluation: advisory gates → intent → risk gateway.
    NEVER places an order. Returns a decision dict for the API/audit log.
    """
    gate_reasons = _advisory_gate_reasons(analysis)
    account = _account_state(equity_fallback)

    decision = {
        "symbol": getattr(analysis, 'symbol', '?'),
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "account_state_source": account.state_source,
        "equity": round(account.equity, 2),
        "advisory_gate_reasons": gate_reasons,
        "approved": False,
        "gateway_reasons": [],
        "intent": None,
        "order_placed": False,
        "model_version": GATEWAY_MODEL_VERSION,
    }

    # Advisory CAUTION is logged but does not block; STAND_ASIDE/others block.
    blocking = [r for r in gate_reasons if 'CAUTION' not in r]
    if blocking:
        decision["gateway_reasons"] = blocking
        _record_decision(decision)
        return decision

    intent, err = build_intent(analysis, account.equity)
    if err:
        decision["gateway_reasons"] = [err]
        _record_decision(decision)
        return decision

    gd = evaluate_intent(intent, account)
    decision["approved"] = gd.approved
    decision["gateway_reasons"] = gd.reasons
    decision["intent"] = {
        "direction": intent.direction,
        "entry_price": intent.entry_price,
        "stop_loss": intent.stop_loss,
        "take_profit": intent.take_profit,
        "units": intent.units,
        "risk_amount": intent.risk_amount,
        "risk_pct": round(intent.risk_amount / max(account.equity, 1e-9) * 100, 3),
    }
    _record_decision(decision)
    return decision


def execute_practice_order(analysis, confirm: bool = False,
                           equity_fallback: float = 10000.0) -> dict:
    """
    Evaluate then — only if approved — place a PRACTICE order.

    Requires ALL of: confirm=true, AUTO_PRACTICE_ENABLED env, practice env.
    """
    decision = evaluate_execution(analysis, equity_fallback)

    if not decision["approved"]:
        decision["order_placed"] = False
        decision["execution_blocked"] = "Risk gateway or advisory gates rejected intent"
        return decision

    if not confirm:
        decision["execution_blocked"] = "confirm=false — dry run only"
        return decision

    if not auto_practice_enabled():
        decision["execution_blocked"] = "AUTO_PRACTICE_ENABLED is not set"
        return decision

    try:
        from . import oanda_executor
        if not oanda_executor.is_practice():
            decision["execution_blocked"] = "OANDA_ENVIRONMENT is not 'practice'"
            return decision

        it = decision["intent"]
        instrument = analysis.symbol
        try:
            from .oanda_fetcher import OandaFetcher
            instrument = OandaFetcher().get_symbol_mapping(analysis.symbol) or analysis.symbol
        except Exception:
            pass
        resp = oanda_executor.place_market_order(
            instrument=instrument,
            units=it["units"],
            direction=it["direction"],
            stop_loss=it["stop_loss"],
            take_profit=it["take_profit"],
            client_extensions_id=f"nexus-{analysis.symbol}-{int(datetime.now().timestamp())}",
        )
        decision["order_placed"] = True
        decision["order_response"] = resp
    except Exception as e:
        logger.warning(f"Practice order failed for {getattr(analysis, 'symbol', '?')}: {e}")
        decision["order_placed"] = False
        decision["execution_blocked"] = f"Order placement failed: {e}"

    return decision


# ── Decision audit log ───────────────────────────────────────────────────────

def _fallback_load() -> list:
    try:
        if os.path.exists(_FALLBACK_PATH):
            with open(_FALLBACK_PATH, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return []


def _record_decision(decision: dict) -> None:
    from . import db as nexus_db
    symbol = decision.get('symbol', 'UNKNOWN')
    ts = decision.get('evaluated_at', datetime.now(timezone.utc).isoformat())
    if nexus_db.is_dynamo_enabled():
        try:
            nexus_db._get_table().put_item(Item=nexus_db._convert_value({
                'PK': f"EXECUTION#{symbol}",
                'SK': f"DECISION#{ts}",
                'entity_type': 'execution_decision',
                **{k: v for k, v in decision.items() if v is not None},
            }))
            return
        except Exception as e:
            logger.warning(f"Execution decision write (Dynamo) failed: {e}")
    with _lock:
        rows = _fallback_load()
        rows.append(decision)
        if len(rows) > MAX_DECISIONS_KEPT:
            del rows[:-MAX_DECISIONS_KEPT]
        try:
            os.makedirs(_CACHE_DIR, exist_ok=True)
            with open(_FALLBACK_PATH, 'w') as f:
                json.dump(rows, f, indent=1)
        except Exception as e:
            logger.warning(f"Execution decision fallback write failed: {e}")


def list_decisions(symbol: Optional[str] = None, limit: int = 20) -> list:
    """Recent execution decisions (audit view)."""
    if symbol:
        # DynamoDB path for a single symbol
        try:
            from . import db as nexus_db
            if nexus_db.is_dynamo_enabled():
                resp = nexus_db._get_table().query(
                    KeyConditionExpression='PK = :pk',
                    ExpressionAttributeValues={':pk': f"EXECUTION#{symbol.upper()}"},
                    ScanIndexForward=False, Limit=limit)
                return [nexus_db.dynamo_to_native({k: v for k, v in i.items() if k not in ('PK', 'SK')})
                        for i in resp.get('Items', [])]
        except Exception as e:
            logger.warning(f"Execution decisions query failed: {e}")
        rows = [r for r in _fallback_load() if r.get('symbol') == symbol.upper()]
        return rows[-limit:][::-1]
    return _fallback_load()[-limit:][::-1]
