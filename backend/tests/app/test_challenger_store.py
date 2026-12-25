"""Tests for app/challenger_store.py — registry + shadow decision log."""

import pytest

from app import challenger_store as cs


@pytest.fixture(autouse=True)
def _isolated_fallback(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(cs, "_FALLBACK_PATH", str(cache / "challengers.json"))
    yield


class TestRegistry:

    def test_create_and_list(self):
        c = cs.create_challenger("Test Challenger", {"conviction_threshold": 60})
        assert c["status"] == "SHADOW"
        assert c["challenger_id"].startswith("chl-")
        assert c["overrides"] == {"conviction_threshold": 60}
        assert c["model_version"] == "challenger-rules-v1"

        all_c = cs.list_challengers()
        assert len(all_c) == 1
        assert all_c[0]["name"] == "Test Challenger"

    def test_overrides_filtered_to_allowed_fields(self):
        c = cs.create_challenger("Bad", {
            "conviction_threshold": 55,
            "risk_per_trade_percent": 99,   # must be stripped
            "portfolio_value": 1,
            "unknown_field": "x",
        })
        assert c["overrides"] == {"conviction_threshold": 55}

    def test_set_status(self):
        c = cs.create_challenger("C1", {})
        updated = cs.set_status(c["challenger_id"], "PROMOTED")
        assert updated["status"] == "PROMOTED"
        assert cs.get_challenger(c["challenger_id"])["status"] == "PROMOTED"

    def test_set_status_invalid(self):
        c = cs.create_challenger("C2", {})
        with pytest.raises(ValueError):
            cs.set_status(c["challenger_id"], "LIVE_TRADE")

    def test_active_challengers_excludes_retired(self):
        c1 = cs.create_challenger("Active", {})
        c2 = cs.create_challenger("Done", {})
        cs.set_status(c2["challenger_id"], "RETIRED")
        active = cs.active_challengers()
        assert [c["challenger_id"] for c in active] == [c1["challenger_id"]]


class TestDecisions:

    def test_record_and_query(self):
        c = cs.create_challenger("C", {})
        cid = c["challenger_id"]
        cs.record_decision(cid, "XAUUSD", {"agreement": "AGREE", "notes": "ok"})
        cs.record_decision(cid, "EURUSD", {"agreement": "DIVERGE", "notes": "conflict"})
        decisions = cs.query_decisions(cid)
        assert len(decisions) == 2
        symbols = {d["symbol"] for d in decisions}
        assert symbols == {"XAUUSD", "EURUSD"}

    def test_stats(self):
        c = cs.create_challenger("C", {})
        cid = c["challenger_id"]
        for i in range(4):
            cs.record_decision(cid, "XAU", {"agreement": "AGREE"})
        cs.record_decision(cid, "XAU", {"agreement": "DIVERGE"})
        stats = cs.challenger_stats(cid)
        assert stats["total_decisions"] == 5
        assert stats["agree_count"] == 4

    def test_throttle_same_agreement(self):
        c = cs.create_challenger("C", {})
        cid = c["challenger_id"]
        assert cs.should_log_decision(cid, "XAU", "AGREE") is True
        cs.record_decision(cid, "XAU", {"agreement": "AGREE"})
        # Same agreement within window → skip
        assert cs.should_log_decision(cid, "XAU", "AGREE") is False
        # Different agreement → log
        assert cs.should_log_decision(cid, "XAU", "DIVERGE") is True
