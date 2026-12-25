"""
Parameter Optimisation — pure domain logic (SRS V0.2 AI-FR-10).

Deterministic seeded search over the StrategySettings signal space.
Produces CANDIDATE parameter sets only — the output feeds the
champion–challenger registry; it never modifies live settings.

No pandas, no I/O. Deterministic for a given seed.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional


OPTIMIZE_MODEL_VERSION = "optimize-rules-v1"

# Search space — only signal-relevant StrategySettings fields.
# Risk fields (portfolio_value, risk_per_trade_percent) are NEVER optimised.
PARAM_SPACE = {
    "conviction_threshold": {"type": "int", "min": 50, "max": 90},
    "adx_threshold": {"type": "int", "min": 15, "max": 40},
    "atr_multiplier_tp": {"type": "float", "min": 1.5, "max": 5.0},
    "atr_multiplier_sl": {"type": "float", "min": 0.8, "max": 3.0},
}

MIN_TRADES = 10          # below this, a backtest result is not credible
MIN_EXPECTANCY = 0.0     # candidates must be net-positive on validation


@dataclass
class TrialResult:
    params: dict
    train_expectancy: Optional[float] = None
    train_trades: int = 0
    train_sharpe: Optional[float] = None
    val_expectancy: Optional[float] = None
    val_trades: int = 0
    val_sharpe: Optional[float] = None
    val_max_drawdown: Optional[float] = None
    objective: float = float("-inf")
    feasible: bool = False


def sample_params(rng: random.Random) -> dict:
    """Sample one parameter set uniformly from PARAM_SPACE."""
    out = {}
    for name, spec in PARAM_SPACE.items():
        if spec["type"] == "int":
            out[name] = rng.randint(int(spec["min"]), int(spec["max"]))
        else:
            out[name] = round(rng.uniform(spec["min"], spec["max"]), 3)
    return out


def objective_score(expectancy: Optional[float], trades: int,
                    max_drawdown: Optional[float] = None) -> float:
    """
    Scalar objective for ranking: expectancy penalised by drawdown.
    Returns -inf for infeasible trials (too few trades).
    """
    if expectancy is None or trades < MIN_TRADES:
        return float("-inf")
    score = float(expectancy)
    if max_drawdown is not None and max_drawdown < 0:
        score += max_drawdown / 100.0 * 0.5  # soft penalty, e.g. -20% DD → -0.1
    return score


def rank_trials(trials: list) -> list:
    """Return trials sorted by objective desc (feasible first)."""
    return sorted(trials, key=lambda t: t.objective, reverse=True)


def best_trial(trials: list) -> Optional[TrialResult]:
    ranked = rank_trials(trials)
    for t in ranked:
        if t.feasible:
            return t
    return None


def challenger_overrides(params: dict, base_aggressiveness: str = "balanced") -> dict:
    """
    Convert optimised params into challenger-store overrides.
    Only ALLOWED_OVERRIDE_FIELDS survive _clean_overrides downstream.
    """
    out = dict(params)
    out["aggressiveness_mode"] = base_aggressiveness
    return out
