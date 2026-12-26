"""
Risk Gateway — pure domain logic for execution intents (SRS V0.2 P4).

The invariant: AI proposes, the risk gateway disposes. Every execution
intent — regardless of source (champion signal, AI selection, manual) —
must pass these deterministic checks before any order can be placed.
AI outputs can NEVER widen these limits.

No pandas, no I/O. Deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..constants import (
    EXEC_MAX_RISK_PCT_TRADE,
    EXEC_MAX_RISK_PCT_AGGREGATE,
    EXEC_MAX_DAILY_LOSS_PCT,
    EXEC_MAX_OPEN_POSITIONS,
)


GATEWAY_MODEL_VERSION = "risk-gateway-v1"

VALID_DIRECTIONS = {"long", "short"}


@dataclass
class ExecutionIntent:
    symbol: str
    direction: str                    # "long" | "short"
    entry_price: float
    stop_loss: float
    take_profit: Optional[float]
    units: float                      # position size in units
    risk_amount: float                # quote-currency amount at risk
    strategy_version: str = "champion"
    source: str = "signal"            # signal | manual | ai_advisory
    signal_score: Optional[int] = None
    price_bound: Optional[float] = None
    model_version: str = GATEWAY_MODEL_VERSION


@dataclass
class AccountState:
    equity: float
    daily_pnl_pct: float = 0.0        # negative = losing day
    open_position_symbols: tuple = () # symbols with open positions
    aggregate_risk_pct: float = 0.0   # % of equity already at risk
    state_source: str = "live"        # live | assumed
    authorized_addition_symbol: Optional[str] = None


@dataclass
class GatewayDecision:
    approved: bool
    reasons: list = field(default_factory=list)
    intent: Optional[ExecutionIntent] = None
    model_version: str = GATEWAY_MODEL_VERSION


def _price_checks(intent: ExecutionIntent, reasons: list) -> None:
    e, sl = intent.entry_price, intent.stop_loss
    if e <= 0 or sl <= 0:
        reasons.append("Invalid prices: entry and stop must be positive")
        return
    if intent.direction == "long" and not sl < e:
        reasons.append("Long stop-loss must be below entry")
    if intent.direction == "short" and not sl > e:
        reasons.append("Short stop-loss must be above entry")
    if intent.take_profit is not None:
        if intent.direction == "long" and not intent.take_profit > e:
            reasons.append("Long take-profit must be above entry")
        if intent.direction == "short" and not intent.take_profit < e:
            reasons.append("Short take-profit must be below entry")


def evaluate_intent(
    intent: ExecutionIntent,
    account: AccountState,
    max_risk_pct_trade: float = EXEC_MAX_RISK_PCT_TRADE,
    max_risk_pct_aggregate: float = EXEC_MAX_RISK_PCT_AGGREGATE,
    max_daily_loss_pct: float = EXEC_MAX_DAILY_LOSS_PCT,
    max_open_positions: int = EXEC_MAX_OPEN_POSITIONS,
) -> GatewayDecision:
    """
    Evaluate an execution intent against hard risk limits.
    Returns GatewayDecision — approved only if ALL checks pass.
    """
    reasons: list[str] = []

    # ── Structural checks ─────────────────────────────────────────────
    if intent.direction not in VALID_DIRECTIONS:
        reasons.append(f"Invalid direction '{intent.direction}'")
    if intent.units <= 0:
        reasons.append("Position units must be positive")
    if intent.risk_amount <= 0:
        reasons.append("Risk amount must be positive")
    _price_checks(intent, reasons)

    if reasons:
        return GatewayDecision(approved=False, reasons=reasons, intent=intent)

    # ── Risk-limit checks (percentages of equity) ─────────────────────
    equity = max(account.equity, 1e-9)
    trade_risk_pct = intent.risk_amount / equity * 100.0
    if trade_risk_pct > max_risk_pct_trade:
        reasons.append(
            f"Trade risk {trade_risk_pct:.2f}% exceeds per-trade limit {max_risk_pct_trade}%")

    new_aggregate = account.aggregate_risk_pct + trade_risk_pct
    if new_aggregate > max_risk_pct_aggregate:
        reasons.append(
            f"Aggregate risk {new_aggregate:.2f}% would exceed limit {max_risk_pct_aggregate}%")

    if account.daily_pnl_pct <= -abs(max_daily_loss_pct):
        reasons.append(
            f"Daily loss limit reached ({account.daily_pnl_pct:.2f}% <= -{max_daily_loss_pct}%)")

    if len(account.open_position_symbols) >= max_open_positions:
        reasons.append(
            f"Max open positions reached ({len(account.open_position_symbols)}/{max_open_positions})")

    if intent.symbol in account.open_position_symbols and account.authorized_addition_symbol != intent.symbol:
        reasons.append(f"Position already open on {intent.symbol}")

    return GatewayDecision(
        approved=not reasons,
        reasons=reasons or ["All risk checks passed"],
        intent=intent,
    )
