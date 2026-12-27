"""
Parameter Optimisation runner (SRS V0.2 AI-FR-10).

Walk-forward seeded search over the StrategySettings signal space using
the existing backtest engine as the objective. Produces CANDIDATE
parameter sets; optionally registers the winner as a SHADOW challenger.
It never modifies live settings — promotion stays manual.

Storage: DynamoDB PK=OPTIMIZATION#{symbol} SK=RUN#{isots}
Local fallback: backend/cache/optimization_runs.json
"""

import json
import logging
import os
import random
import math
import threading
from datetime import datetime, timezone
from typing import Optional

from domain.ai.optimize import (
    TrialResult, sample_params, objective_score, rank_trials, best_trial,
    challenger_overrides, OPTIMIZE_MODEL_VERSION,
)

logger = logging.getLogger(__name__)

MAX_RUNS_KEPT = 20
if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
    _CACHE_DIR = '/tmp/market_analyser_cache'
else:
    _CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
_FALLBACK_PATH = os.path.join(_CACHE_DIR, 'optimization_runs.json')
_lock = threading.Lock()

TRAIN_FRACTION = 0.7
WARMUP_BARS = 100          # indicator warmup carried into the validation slice
MIN_EXPECTANCY_VAL = 0.0   # validation expectancy must be net-positive


# ── Persistence ──────────────────────────────────────────────────────────────

def _fallback_load() -> dict:
    try:
        if os.path.exists(_FALLBACK_PATH):
            with open(_FALLBACK_PATH, 'r') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Optimizer fallback read failed: {e}")
    return {}


def _fallback_save(data: dict) -> None:
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        with open(_FALLBACK_PATH, 'w') as f:
            json.dump(data, f, indent=1)
    except Exception as e:
        logger.warning(f"Optimizer fallback write failed: {e}")


def store_run(symbol: str, run: dict) -> None:
    from . import db as nexus_db
    if nexus_db.is_dynamo_enabled():
        try:
            nexus_db._get_table().put_item(Item=nexus_db._convert_value({
                'PK': f"OPTIMIZATION#{symbol}",
                'SK': f"RUN#{run['started_at']}",
                'entity_type': 'optimization_run',
                **{k: v for k, v in run.items() if v is not None},
            }))
            return
        except Exception as e:
            logger.warning(f"Optimizer run write (Dynamo) failed: {e}")
    with _lock:
        data = _fallback_load()
        key = f"{symbol}#{run['started_at']}"
        data[key] = run
        if len(data) > MAX_RUNS_KEPT * 4:
            for k in sorted(data.keys())[:-MAX_RUNS_KEPT * 4]:
                del data[k]
        _fallback_save(data)


def list_runs(symbol: Optional[str] = None, limit: int = 10) -> list:
    from . import db as nexus_db
    runs = []
    if nexus_db.is_dynamo_enabled():
        try:
            table = nexus_db._get_table()
            if symbol:
                resp = table.query(
                    KeyConditionExpression='PK = :pk',
                    ExpressionAttributeValues={':pk': f"OPTIMIZATION#{symbol}"},
                    ScanIndexForward=False, Limit=limit)
                items = resp.get('Items', [])
            else:
                resp = table.scan(
                    FilterExpression='entity_type = :et',
                    ExpressionAttributeValues={':et': 'optimization_run'},
                    Limit=limit * 4)
                items = resp.get('Items', [])
            runs = [nexus_db.dynamo_to_native({k: v for k, v in i.items() if k not in ('PK', 'SK')})
                    for i in items]
        except Exception as e:
            logger.warning(f"Optimizer runs query (Dynamo) failed: {e}")
    else:
        data = _fallback_load()
        keys = sorted(data.keys(), reverse=True)
        if symbol:
            keys = [k for k in keys if k.startswith(f"{symbol}#")]
        runs = [data[k] for k in keys[:limit]]
    # strip heavy trial lists from list view
    return [{k: v for k, v in r.items() if k != 'trials'} for r in runs]


# ── Runner ───────────────────────────────────────────────────────────────────

def _backtest_objective(daily_data, params_obj: dict, base_settings, analysis_params: dict,
                        symbol: str = '__opt__', evaluation_start=None):
    """Run one backtest slice for a parameter set; return (expectancy, trades, sharpe, max_dd)."""
    from .analyzers.backtest_engine import get_backtest_results
    from .models import StrategySettings

    settings = base_settings.model_copy(update=params_obj) if base_settings else None
    if settings is None:
        settings = StrategySettings(**{
            "conviction_threshold": int(params_obj["conviction_threshold"]),
            "adx_threshold": int(params_obj["adx_threshold"]),
            "atr_multiplier_tp": float(params_obj["atr_multiplier_tp"]),
            "atr_multiplier_sl": float(params_obj["atr_multiplier_sl"]),
            "portfolio_value": 10000.0,
            "risk_per_trade_percent": 1.0,
            "aggressiveness_mode": params_obj.get("aggressiveness_mode", "balanced"),
        })
    bt = get_backtest_results(symbol, daily_data, analysis_params, settings=settings,
                              evaluation_start=evaluation_start)
    return bt.expectancy, bt.total_trades, bt.sharpe_ratio, bt.max_drawdown_pct


def run_optimization(symbol: str, n_trials: int = 12, seed: int = 42,
                    base_settings=None, create_challenger: bool = False,
                    params: Optional[dict] = None) -> dict:
    """
    Walk-forward optimisation for one symbol.

    Splits daily data into train (first TRAIN_FRACTION) and validation
    (remainder + warmup). Trials are ranked on TRAIN objective; the winner
    must also be net-positive on VALIDATION to be feasible.
    """
    from .analyzers.backtest_engine import dataset_identity
    from domain.constants import BACKTEST_MODEL_VERSION
    from .data_fetcher import fetch_historical_data
    from .config_loader import load_config, get_analysis_params, get_strategy_config
    from .models import StrategySettings

    started = datetime.now(timezone.utc).isoformat()
    symbol = symbol.upper()

    daily_data = fetch_historical_data(symbol, days=500, interval="1day")
    if daily_data is None or daily_data.empty or len(daily_data) < 300:
        return {"error": f"Insufficient daily data for {symbol} ({len(daily_data) if daily_data is not None else 0} bars, need >=300)"}

    if base_settings is None:
        try:
            cfg = load_config()
            base_settings = StrategySettings(**get_strategy_config(cfg))
        except Exception:
            base_settings = StrategySettings(**{
                "conviction_threshold": 70, "adx_threshold": 25,
                "atr_multiplier_tp": 3.0, "atr_multiplier_sl": 1.5,
                "portfolio_value": 10000.0, "risk_per_trade_percent": 1.0,
                "aggressiveness_mode": "balanced",
            })

    analysis_params = params if params is not None else get_analysis_params(load_config())
    dataset_id = dataset_identity(daily_data)

    n = max(4, min(int(n_trials), 40))
    split_idx = int(len(daily_data) * TRAIN_FRACTION)
    train_df = daily_data.iloc[:split_idx]
    val_df = daily_data.iloc[max(0, split_idx - WARMUP_BARS):]

    rng = random.Random(seed)
    trials: list[TrialResult] = []

    for i in range(n):
        p = sample_params(rng)
        t = TrialResult(params=p)
        try:
            exp_tr, tr_tr, sh_tr, _dd_tr = _backtest_objective(train_df, p, base_settings, analysis_params, symbol=symbol)
            t.train_expectancy, t.train_trades, t.train_sharpe = exp_tr, tr_tr, sh_tr

            # Only validate promising train trials to save compute
            if objective_score(exp_tr, tr_tr) > float("-inf"):
                exp_va, tr_va, sh_va, dd_va = _backtest_objective(val_df, p, base_settings, analysis_params,
                                                                                  symbol=symbol, evaluation_start=daily_data.index[split_idx])
                t.val_expectancy, t.val_trades, t.val_sharpe, t.val_max_drawdown = \
                    exp_va, tr_va, sh_va, dd_va
                t.objective = objective_score(exp_va, tr_va, dd_va)
                t.feasible = t.objective > MIN_EXPECTANCY_VAL and tr_va >= 5
        except Exception as e:
            logger.warning(f"Optimizer trial {i} failed for {symbol}: {e}")
        trials.append(t)

    ranked = rank_trials(trials)
    winner = best_trial(trials)

    challenger_id = None
    if winner and create_challenger:
        try:
            from . import challenger_store
            overrides = challenger_overrides(
                winner.params,
                base_aggressiveness=getattr(base_settings, 'aggressiveness_mode', 'balanced'))
            c = challenger_store.create_challenger(
                name=f"Opt-{symbol}-{started[:10]}",
                overrides=overrides,
                description=(f"Auto-generated by walk-forward optimisation "
                             f"({n} trials, seed {seed}). Val expectancy "
                             f"{winner.val_expectancy}, {winner.val_trades} trades."),
            )
            challenger_id = c['challenger_id']
        except Exception as e:
            logger.warning(f"Challenger creation failed: {e}")

    run = {
        "run_id": f"opt-{symbol}-{started}",
        "symbol": symbol,
        "started_at": started,
        "n_trials": n,
        "seed": seed,
        "train_bars": len(train_df),
        "val_bars": len(val_df),
        "model_version": OPTIMIZE_MODEL_VERSION,
        "evidence": {
            "methodology": "single_train_validation_split",
            "backtest_model_version": BACKTEST_MODEL_VERSION,
            "dataset_id": dataset_id,
            "data_start": daily_data.index[0].isoformat(),
            "data_end": daily_data.index[-1].isoformat(),
            "validation_start": daily_data.index[split_idx].isoformat(),
            "validation_warmup_bars": min(split_idx, WARMUP_BARS),
            "validation_evaluation_bars": len(daily_data) - split_idx,
            "validation_used_for_selection": True,
            "holdout_evaluated": False,
            "costs_modeled": False,
            "execution_parity": False,
            "base_settings": base_settings.model_dump(mode='json'),
            "analysis_params": analysis_params,
        },
        "winner_params": winner.params if winner else None,
        "winner_val_expectancy": winner.val_expectancy if winner else None,
        "winner_val_trades": winner.val_trades if winner else None,
        "winner_val_sharpe": winner.val_sharpe if winner else None,
        "winner_val_max_drawdown": winner.val_max_drawdown if winner else None,
        "challenger_id": challenger_id,
        "trials": [
            {"params": t.params, "train_expectancy": t.train_expectancy,
             "train_trades": t.train_trades, "val_expectancy": t.val_expectancy,
             "val_trades": t.val_trades, "val_sharpe": t.val_sharpe,
             "train_sharpe": t.train_sharpe, "val_max_drawdown": t.val_max_drawdown,
             "objective": t.objective if math.isfinite(t.objective) else None, "feasible": t.feasible}
            for t in ranked
        ],
    }
    store_run(symbol, run)
    return run
