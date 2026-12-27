"""Tests for app/optimizer.py run persistence + orchestration (AI-FR-10)."""

import pandas as pd
import numpy as np
import pytest

from app import optimizer


@pytest.fixture(autouse=True)
def _isolated_fallback(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(optimizer, "_FALLBACK_PATH", str(cache / "optimization_runs.json"))
    yield


def _fake_df(n=400):
    idx = pd.date_range("2024-01-01", periods=n, freq="B")
    price = 100 + np.cumsum(np.random.RandomState(0).randn(n) * 0.5)
    return pd.DataFrame({
        "Open": price, "High": price * 1.01, "Low": price * 0.99,
        "Close": price, "Volume": 1000,
    }, index=idx)


class TestRunStore:

    def test_store_and_list(self):
        run = {"symbol": "XAUUSD", "started_at": "2026-01-01T00:00:00+00:00",
               "n_trials": 4, "trials": [{"params": {}}]}
        optimizer.store_run("XAUUSD", run)
        runs = optimizer.list_runs(symbol="XAUUSD")
        assert len(runs) == 1
        assert "trials" not in runs[0]  # stripped in list view

    def test_list_all_symbols(self):
        for sym in ("AAA", "BBB"):
            optimizer.store_run(sym, {"symbol": sym, "started_at": "2026-01-01T00:00:00+00:00"})
        runs = optimizer.list_runs()
        assert len(runs) == 2


class TestRunOptimization:

    def test_insufficient_data_returns_error(self, monkeypatch):
        import app.optimizer as opt
        monkeypatch.setattr(
            "app.data_fetcher.fetch_historical_data",
            lambda *a, **k: _fake_df(100))
        result = opt.run_optimization("XAU", n_trials=4)
        assert "error" in result

    def test_happy_path_with_mocked_backtest(self, monkeypatch):
        import app.optimizer as opt
        from app.models import StrategySettings, BacktestAnalysis

        monkeypatch.setattr(
            "app.data_fetcher.fetch_historical_data",
            lambda *a, **k: _fake_df(400))
        monkeypatch.setattr(opt, "_fallback_load", lambda: {})

        base = StrategySettings(
            conviction_threshold=70, adx_threshold=25,
            atr_multiplier_tp=3.0, atr_multiplier_sl=1.5,
            portfolio_value=10000.0, risk_per_trade_percent=1.0,
            aggressiveness_mode="balanced")

        calls = {"n": 0}
        def fake_bt(symbol, df, params, settings=None, **kwargs):
            calls["n"] += 1
            # Alternate expectancy so some trials are feasible
            exp = 0.4 if calls["n"] % 2 else -0.2
            return BacktestAnalysis(
                win_rate=55.0, total_trades=15, profit_factor=1.5,
                avg_win=2.0, avg_loss=1.0, description="mock",
                sharpe_ratio=1.1, max_drawdown_pct=-10.0,
                expectancy=exp, sample_size=15)

        monkeypatch.setattr(
            "app.analyzers.backtest_engine.get_backtest_results", fake_bt)
        # _backtest_objective imports it lazily from the module — patch there too
        import app.analyzers.backtest_engine as be
        monkeypatch.setattr(be, "get_backtest_results", fake_bt)

        result = opt.run_optimization("XAU", n_trials=4, seed=1, base_settings=base)
        assert "error" not in result
        assert result["n_trials"] == 4
        assert result["train_bars"] > 0
        assert result["val_bars"] > 0
        assert isinstance(result["trials"], list)

    def test_research_boundaries_and_every_trial_are_auditable(self, monkeypatch):
        import json
        from app.models import StrategySettings, BacktestAnalysis
        data = _fake_df(400)
        calls = []
        monkeypatch.setattr('app.data_fetcher.fetch_historical_data', lambda *args, **kwargs: data)
        monkeypatch.setattr(optimizer, 'store_run', lambda *args: None)
        def fake_bt(symbol, df, params, settings=None, **kwargs):
            calls.append((symbol, df, kwargs))
            return BacktestAnalysis(win_rate=55., total_trades=15, profit_factor=1.5, avg_win=2.,
                                    avg_loss=1., description='mock', expectancy=.4, max_drawdown_pct=-10.)
        monkeypatch.setattr('app.analyzers.backtest_engine.get_backtest_results', fake_bt)
        base = StrategySettings(conviction_threshold=70, adx_threshold=25, atr_multiplier_tp=3.,
                                atr_multiplier_sl=1.5, portfolio_value=10000., risk_per_trade_percent=1.)
        run = optimizer.run_optimization('XAU', n_trials=12, base_settings=base, params={'daily': {}})
        assert len(run['trials']) == 12
        assert len(calls) == 24
        for train, validation in zip(calls[::2], calls[1::2]):
            assert train[0] == validation[0] == 'XAU'
            assert train[1].index[-1] < data.index[280]
            assert validation[1].index[0] == data.index[180]
            assert validation[2]['evaluation_start'] == data.index[280]
        assert run['evidence']['validation_used_for_selection'] is True
        assert run['evidence']['holdout_evaluated'] is False
        assert run['evidence']['costs_modeled'] is False
        assert run['evidence']['validation_start'] == data.index[280].isoformat()
        assert len(run['evidence']['dataset_id']) == 64
        assert run['evidence']['base_settings'] == base.model_dump()
        assert run['challenger_id'] is None
        json.dumps(run, allow_nan=False)

    def test_failed_trials_are_retained_as_strict_json(self, monkeypatch):
        import json
        from app.models import StrategySettings
        monkeypatch.setattr('app.data_fetcher.fetch_historical_data', lambda *args, **kwargs: _fake_df())
        monkeypatch.setattr(optimizer, 'store_run', lambda *args: None)
        def fail(*args, **kwargs):
            raise ValueError('fixture failure')
        monkeypatch.setattr(optimizer, '_backtest_objective', fail)
        base = StrategySettings(conviction_threshold=70, adx_threshold=25, atr_multiplier_tp=3.,
                                atr_multiplier_sl=1.5, portfolio_value=10000., risk_per_trade_percent=1.)
        run = optimizer.run_optimization('XAU', n_trials=12, base_settings=base, params={'daily': {}})
        assert len(run['trials']) == 12
        assert all(trial['objective'] is None and not trial['feasible'] for trial in run['trials'])
        assert run['winner_params'] is None
        json.dumps(run, allow_nan=False)
