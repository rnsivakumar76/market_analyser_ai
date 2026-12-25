"""Tests for domain/ai/optimize.py — parameter search logic (AI-FR-10)."""

import random

from domain.ai.optimize import (
    PARAM_SPACE, TrialResult, sample_params, objective_score,
    rank_trials, best_trial, challenger_overrides, MIN_TRADES,
)


class TestSampleParams:

    def test_within_space(self):
        rng = random.Random(1)
        for _ in range(50):
            p = sample_params(rng)
            for name, spec in PARAM_SPACE.items():
                assert spec["min"] <= p[name] <= spec["max"]

    def test_deterministic_seed(self):
        a = [sample_params(random.Random(7)) for _ in range(5)]
        b = [sample_params(random.Random(7)) for _ in range(5)]
        assert a == b

    def test_no_risk_fields(self):
        p = sample_params(random.Random(0))
        assert "risk_per_trade_percent" not in p
        assert "portfolio_value" not in p


class TestObjective:

    def test_infeasible_below_min_trades(self):
        assert objective_score(5.0, MIN_TRADES - 1) == float("-inf")

    def test_feasible_positive_expectancy(self):
        assert objective_score(0.5, 20) == 0.5

    def test_drawdown_penalty(self):
        s_no_dd = objective_score(1.0, 20, None)
        s_dd = objective_score(1.0, 20, -40.0)
        assert s_dd < s_no_dd

    def test_none_expectancy_infeasible(self):
        assert objective_score(None, 50) == float("-inf")


class TestRanking:

    def _t(self, obj, feasible=True):
        t = TrialResult(params={"x": 1})
        t.objective = obj
        t.feasible = feasible
        return t

    def test_rank_orders_by_objective(self):
        trials = [self._t(0.1), self._t(0.9), self._t(0.5)]
        ranked = rank_trials(trials)
        assert [t.objective for t in ranked] == [0.9, 0.5, 0.1]

    def test_best_trial_skips_infeasible(self):
        trials = [self._t(0.9, feasible=False), self._t(0.4, feasible=True)]
        assert best_trial(trials).objective == 0.4

    def test_best_trial_none_when_all_infeasible(self):
        assert best_trial([self._t(0.9, feasible=False)]) is None


class TestChallengerOverrides:

    def test_passes_through_params(self):
        ov = challenger_overrides({"conviction_threshold": 60, "adx_threshold": 20})
        assert ov["conviction_threshold"] == 60
        assert ov["aggressiveness_mode"] == "balanced"
