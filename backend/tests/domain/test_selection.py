"""Tests for domain/ai/selection.py — strategy selection engine (AI-FR-07)."""

from domain.ai.selection import SelectionAction, select_strategy


class TestRegimeMapping:

    def test_trending_maps_to_long_term(self):
        s = select_strategy("TRENDING_BULL", 0.8)
        assert s.recommended_mode == "long_term"
        assert s.action == SelectionAction.TRADE

    def test_trending_bear_maps_to_long_term(self):
        s = select_strategy("TRENDING_BEAR", 0.8)
        assert s.recommended_mode == "long_term"

    def test_ranging_maps_to_short_term(self):
        s = select_strategy("RANGING", 0.8)
        assert s.recommended_mode == "short_term"

    def test_elevated_vol_maps_to_intraday_caution(self):
        s = select_strategy("ELEVATED_VOL", 0.7)
        assert s.recommended_mode == "intraday"
        assert s.action == SelectionAction.CAUTION

    def test_unknown_is_caution(self):
        s = select_strategy("UNKNOWN", 0.4)
        assert s.action == SelectionAction.CAUTION


class TestGates:

    def test_abnormal_stands_aside(self):
        s = select_strategy("ABNORMAL", 0.95)
        assert s.recommended_mode == "stand_aside"
        assert s.action == SelectionAction.STAND_ASIDE

    def test_drift_stands_aside(self):
        s = select_strategy("TRENDING_BULL", 0.9, drift_status="DRIFT")
        assert s.recommended_mode == "stand_aside"
        assert s.action == SelectionAction.STAND_ASIDE

    def test_drift_warning_caution(self):
        s = select_strategy("TRENDING_BULL", 0.9, drift_status="WARNING")
        assert s.action == SelectionAction.CAUTION
        assert s.recommended_mode == "long_term"


class TestProfileInfluence:

    def test_profile_agreement_boosts_confidence(self):
        s = select_strategy(
            "TRENDING_BULL", 0.6,
            profile_preferred_regime="TRENDING_BULL",
            profile_sample_count=30,
        )
        s_no = select_strategy("TRENDING_BULL", 0.6)
        assert s.confidence > s_no.confidence
        assert any("Profile agrees" in r for r in s.reasons)

    def test_profile_disagreement_lowers_confidence(self):
        s = select_strategy(
            "TRENDING_BULL", 0.9,
            profile_preferred_regime="RANGING",
            profile_sample_count=30,
        )
        assert any("Profile prefers" in r for r in s.reasons)
        assert s.confidence < 0.9

    def test_thin_profile_no_bonus(self):
        s = select_strategy(
            "TRENDING_BULL", 0.6,
            profile_preferred_regime="TRENDING_BULL",
            profile_sample_count=3,
        )
        assert not any("Profile agrees" in r for r in s.reasons)


class TestDeterminism:

    def test_deterministic(self):
        args = dict(regime="RANGING", regime_confidence=0.7,
                    profile_preferred_regime="RANGING", profile_sample_count=20,
                    drift_status="OK")
        assert select_strategy(**args) == select_strategy(**args)
