"""Tests for domain/ai/challenger.py — shadow agreement evaluation (AI-FR-08/09)."""

from domain.ai.challenger import (
    ShadowAgreement, evaluate_shadow, summarize_decisions,
    ALLOWED_OVERRIDE_FIELDS,
)


class TestEvaluateShadow:

    def test_agree_same_direction_and_worthiness(self):
        v = evaluate_shadow("bullish", True, 80, "bullish", True, 75)
        assert v.agreement == ShadowAgreement.AGREE

    def test_partial_same_direction_different_worthiness(self):
        v = evaluate_shadow("bullish", True, 80, "bullish", False, 60)
        assert v.agreement == ShadowAgreement.PARTIAL

    def test_diverge_opposite_directions(self):
        v = evaluate_shadow("bullish", True, 80, "bearish", True, -70)
        assert v.agreement == ShadowAgreement.DIVERGE
        assert "conflict" in v.notes.lower()

    def test_challenger_only(self):
        v = evaluate_shadow("neutral", False, 10, "bullish", True, 72)
        assert v.agreement == ShadowAgreement.CHALLENGER_ONLY

    def test_champion_only(self):
        v = evaluate_shadow("bearish", True, -75, "neutral", False, -10)
        assert v.agreement == ShadowAgreement.CHAMPION_ONLY

    def test_both_neutral_agree(self):
        v = evaluate_shadow("neutral", False, 5, "neutral", False, 3)
        assert v.agreement == ShadowAgreement.AGREE

    def test_case_insensitive(self):
        v = evaluate_shadow("BULLISH", True, 80, "Bullish", True, 80)
        assert v.agreement == ShadowAgreement.AGREE


class TestSummarize:

    def test_empty(self):
        s = summarize_decisions([])
        assert s["total_decisions"] == 0
        assert s["agreement_rate"] is None

    def test_mixed(self):
        decisions = [
            {"agreement": "AGREE"}, {"agreement": "AGREE"},
            {"agreement": "PARTIAL"}, {"agreement": "DIVERGE"},
            {"agreement": "CHALLENGER_ONLY"},
        ]
        s = summarize_decisions(decisions)
        assert s["total_decisions"] == 5
        assert s["agree_count"] == 2
        assert s["agreement_rate"] == 0.6  # (2 agree + 1 partial) / 5
        assert s["divergence_rate"] == 0.2

    def test_deterministic(self):
        d = [{"agreement": "AGREE"}] * 3
        assert summarize_decisions(d) == summarize_decisions(d)


class TestAllowedFields:

    def test_signal_relevant_fields_allowed(self):
        assert "conviction_threshold" in ALLOWED_OVERRIDE_FIELDS
        assert "adx_threshold" in ALLOWED_OVERRIDE_FIELDS
        assert "aggressiveness_mode" in ALLOWED_OVERRIDE_FIELDS

    def test_risk_fields_not_overridable(self):
        # Challengers must never touch risk sizing
        assert "risk_per_trade_percent" not in ALLOWED_OVERRIDE_FIELDS
        assert "portfolio_value" not in ALLOWED_OVERRIDE_FIELDS
