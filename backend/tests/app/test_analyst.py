"""Tests for app/analyst.py — weekly AI analyst report (AI-FR-13)."""

import json
import os

import pytest

from app import analyst
from app.profile_store import record_snapshot


@pytest.fixture(autouse=True)
def _isolated_fallback(tmp_path, monkeypatch):
    """Point profile + report fallback stores at a temp dir."""
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(analyst, "_FALLBACK_PATH", str(cache / "weekly_reports.json"))
    import app.profile_store as ps
    monkeypatch.setattr(ps, "_FALLBACK_PATH", str(cache / "instrument_profiles.json"))
    monkeypatch.setattr(ps, "RECORD_MIN_INTERVAL_MINUTES", 0)
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    yield


def _seed_profiles(n=3):
    for sym in ["XAUUSD", "XAGUSD", "EURUSD"][:n]:
        for i in range(25):
            record_snapshot(sym, "TRENDING_BULL" if i % 2 else "RANGING",
                            True, 60 + i, i % 3 == 0)


class TestTemplateReport:

    def test_template_report_structure(self):
        _seed_profiles()
        ctx = analyst.collect_context()
        md = analyst._template_report(ctx)
        assert "Weekly Market Intelligence Report" in md
        assert "XAUUSD" in md
        assert "Drift Alerts" in md
        assert "advisory" in md.lower() or "read-only" in md.lower()

    def test_generate_uses_template_when_no_bedrock(self, monkeypatch):
        _seed_profiles(1)
        monkeypatch.setattr(analyst, "_call_bedrock", lambda p: None)
        report = analyst.generate_weekly_report(use_bedrock=True)
        assert report["source"] == "template"
        assert report["markdown"].startswith("# Weekly")
        assert report["week_key"].startswith("20")

    def test_generate_uses_bedrock_when_available(self, monkeypatch):
        _seed_profiles(1)
        monkeypatch.setattr(analyst, "_call_bedrock", lambda p: "# LLM Report\nAll good.")
        monkeypatch.setenv("BEDROCK_MODEL_ID", "test-model")
        report = analyst.generate_weekly_report(use_bedrock=True)
        assert report["source"] == "bedrock"
        assert report["model_id"] == "test-model"
        assert "LLM Report" in report["markdown"]

    def test_generate_skips_bedrock_when_disabled(self, monkeypatch):
        _seed_profiles(1)
        called = []
        monkeypatch.setattr(analyst, "_call_bedrock", lambda p: called.append(1) or "x")
        report = analyst.generate_weekly_report(use_bedrock=False)
        assert report["source"] == "template"
        assert not called


class TestReportStore:

    def test_store_and_get_latest(self):
        _seed_profiles(1)
        r1 = analyst.generate_weekly_report(use_bedrock=False)
        latest = analyst.get_latest_report()
        assert latest["report_id"] == r1["report_id"]
        assert latest["markdown"] == r1["markdown"]

    def test_list_reports_excludes_markdown(self):
        _seed_profiles(1)
        analyst.generate_weekly_report(use_bedrock=False)
        reports = analyst.list_reports()
        assert len(reports) == 1
        assert "markdown" not in reports[0]
        assert "week_key" in reports[0]

    def test_empty_context_still_generates(self):
        report = analyst.generate_weekly_report(use_bedrock=False)
        assert report["instrument_count"] == 0
        assert "Instruments tracked: 0" in report["markdown"]
