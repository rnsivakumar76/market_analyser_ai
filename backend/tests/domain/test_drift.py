"""Tests for domain/ai/drift.py — pure drift assessment."""

import pytest

from domain.ai.drift import DriftStatus, assess_drift


def _obs(regime, quality=None, worthy=False):
    return [regime, quality, worthy]


def _baseline(**over):
    # 60-sample history (75% RANGING / 25% TRENDING_BULL, avg quality 50,
    # 50% trade-worthy); the 20-sample recent window compares against it.
    base = dict(
        regime_counts={"RANGING": 45, "TRENDING_BULL": 15},
        sample_count=60,
        quality_score_sum=3000.0,
        quality_scored_count=60,
        trade_worthy_count=30,
        recent_observations=[],
    )
    base.update(over)
    return base


def test_insufficient_data_when_too_few_recent():
    r = assess_drift(**_baseline(recent_observations=[_obs("RANGING")] * 3))
    assert r.status == DriftStatus.INSUFFICIENT_DATA


def test_insufficient_data_when_no_baseline_beyond_window():
    # sample_count == len(recent): no baseline to compare against
    recent = [_obs("RANGING", 60.0, True)] * 10
    r = assess_drift(**_baseline(sample_count=10, recent_observations=recent))
    assert r.status == DriftStatus.INSUFFICIENT_DATA


def test_ok_when_recent_matches_baseline():
    # baseline 75% RANGING / 25% TRENDING_BULL, avg quality 50, 50% worthy;
    # recent window matches on all three dimensions.
    recent = (
        [_obs("RANGING", 50.0, True) for _ in range(8)]
        + [_obs("RANGING", 50.0, False) for _ in range(7)]
        + [_obs("TRENDING_BULL", 50.0, True) for _ in range(2)]
        + [_obs("TRENDING_BULL", 50.0, False) for _ in range(3)]
    )
    r = assess_drift(**_baseline(recent_observations=recent))
    assert r.status == DriftStatus.OK


def test_regime_shift_triggers_warning():
    # recent is 100% TRENDING_BULL vs 25% baseline → +75% delta
    recent = [_obs("TRENDING_BULL", 50.0)] * 20
    r = assess_drift(**_baseline(recent_observations=recent))
    assert r.status in (DriftStatus.WARNING, DriftStatus.DRIFT)
    assert any("TRENDING_BULL" in s for s in r.signals)


def test_quality_deterioration_detected():
    # overall avg 50 → recent avg 30 (drop 20 >= 15)
    recent = [_obs("RANGING", 30.0)] * 20
    r = assess_drift(**_baseline(recent_observations=recent))
    assert any("quality" in s.lower() for s in r.signals)


def test_trade_worthy_deterioration_detected():
    # overall 50% worthy → recent 0%
    recent = [_obs("RANGING", 50.0, False)] * 20
    r = assess_drift(**_baseline(recent_observations=recent))
    assert any("trade-worthy" in s.lower() for s in r.signals)


def test_multiple_signals_escalate_severity():
    # regime shift + quality drop + worthy drop → high severity / DRIFT
    recent = [_obs("TRENDING_BULL", 20.0, False)] * 20
    r = assess_drift(**_baseline(recent_observations=recent))
    assert r.status == DriftStatus.DRIFT
    assert r.severity == "high"
    assert len(r.signals) >= 3


def test_handles_empty_recent():
    r = assess_drift(**_baseline(recent_observations=[]))
    assert r.status == DriftStatus.INSUFFICIENT_DATA


def test_deterministic():
    recent = [_obs("TRENDING_BULL", 40.0, False)] * 20
    args = _baseline(recent_observations=recent)
    assert assess_drift(**args) == assess_drift(**args)
