"""
Unit tests for domain/ai/profile.py — instrument intelligence profile (AI-FR-01).
"""

from domain.ai.profile import (
    ProfileSnapshot, empty_profile, merge_snapshot, PROFILE_MODEL_VERSION,
)


class TestProfileMerge:

    def test_empty_profile(self):
        p = empty_profile()
        assert p.sample_count == 0
        assert p.preferred_regime is None
        assert p.avg_quality_score is None
        assert p.trade_worthy_rate is None

    def test_merge_increments(self):
        p = merge_snapshot(empty_profile(), "TRENDING_BULL", True, 80, True, "2026-01-01T00:00:00Z")
        assert p.sample_count == 1
        assert p.regime_counts["TRENDING_BULL"] == 1
        assert p.trade_worthy_count == 1
        assert p.first_seen == "2026-01-01T00:00:00Z"
        assert p.last_seen == "2026-01-01T00:00:00Z"

    def test_merge_accumulates(self):
        p = empty_profile()
        p = merge_snapshot(p, "TRENDING_BULL", True, 80, True, "2026-01-01T00:00:00Z")
        p = merge_snapshot(p, "RANGING", False, 40, False, "2026-01-01T01:00:00Z")
        p = merge_snapshot(p, "TRENDING_BULL", True, 60, True, "2026-01-01T02:00:00Z")
        assert p.sample_count == 3
        assert p.regime_counts["TRENDING_BULL"] == 2
        assert p.regime_counts["RANGING"] == 1
        assert p.trade_worthy_count == 2
        assert p.avg_quality_score == 60.0
        assert p.trade_worthy_rate == round(2 / 3, 3)
        assert p.preferred_regime == "TRENDING_BULL"
        assert p.first_seen == "2026-01-01T00:00:00Z"
        assert p.last_seen == "2026-01-01T02:00:00Z"

    def test_unknown_regime_folds(self):
        p = merge_snapshot(empty_profile(), "SOME_NEW_REGIME", False, None, False, "2026-01-01T00:00:00Z")
        assert p.regime_counts["UNKNOWN"] == 1
        assert p.quality_scored_count == 0
        assert p.avg_quality_score is None

    def test_none_quality_not_counted(self):
        p = merge_snapshot(empty_profile(), "RANGING", False, None, False, "2026-01-01T00:00:00Z")
        assert p.quality_scored_count == 0
        assert p.quality_score_sum == 0.0

    def test_deterministic(self):
        a = merge_snapshot(empty_profile(), "TRENDING_BEAR", True, 70, True, "2026-01-01T00:00:00Z")
        b = merge_snapshot(empty_profile(), "TRENDING_BEAR", True, 70, True, "2026-01-01T00:00:00Z")
        assert a == b

    def test_model_version(self):
        assert empty_profile().model_version == PROFILE_MODEL_VERSION

    def test_recent_observations_window(self):
        from domain.constants import PROFILE_WINDOW_SIZE
        p = empty_profile()
        for i in range(PROFILE_WINDOW_SIZE + 5):
            p = merge_snapshot(p, "RANGING", False, 50, False, f"2026-01-01T{i:02d}:00:00Z")
        assert p.sample_count == PROFILE_WINDOW_SIZE + 5
        assert len(p.recent_observations) == PROFILE_WINDOW_SIZE
        assert p.recent_observations[-1][0] == "RANGING"
        assert p.recent_observations[-1][1] == 50
        assert p.recent_observations[-1][2] is False
