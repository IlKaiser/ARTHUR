"""Tests for best-effort cost estimation of runs with no recorded cost."""

import json

from src.passk.estimate import (
    BACKEND_TIME_FRACTION,
    DEFAULT_RATE_USD_PER_HOUR,
    RATE_BACKEND_USD_PER_HOUR,
    RATE_TEST_USD_PER_HOUR,
    backfill_run_json,
    estimate_cost,
)


def test_default_rate_blends_kimi_backend_and_sonnet_test():
    expected = (BACKEND_TIME_FRACTION * RATE_BACKEND_USD_PER_HOUR
                + (1 - BACKEND_TIME_FRACTION) * RATE_TEST_USD_PER_HOUR)
    assert DEFAULT_RATE_USD_PER_HOUR == round(expected, 2)
    # Sonnet test stage must push the blend well above the kimi-only rate
    assert DEFAULT_RATE_USD_PER_HOUR > RATE_BACKEND_USD_PER_HOUR


def test_estimate_cost_scales_with_time_and_rate():
    assert estimate_cost(3600, rate_per_hour=2.5) == 2.5
    assert estimate_cost(1800, rate_per_hour=2.5) == 1.25
    assert estimate_cost(0, rate_per_hour=2.5) == 0.0


def test_estimate_uses_default_rate():
    assert estimate_cost(3600) == DEFAULT_RATE_USD_PER_HOUR


def test_backfill_adds_estimate_to_run_without_cost(tmp_path):
    p = tmp_path / "easybank_r1.json"
    p.write_text(json.dumps({
        "project": "easybank", "run_id": "easybank_r1",
        "generation_seconds_total": 3600.0,
    }))
    est = backfill_run_json(p, rate_per_hour=2.5)
    assert est == 2.5
    data = json.loads(p.read_text())
    assert data["estimated_cost_usd"] == 2.5
    assert data["cost_estimate_rate_per_hour"] == 2.5
    assert "basis" in data["cost_estimate_note"].lower() or data["cost_estimate_note"]
    # original fields untouched
    assert data["generation_seconds_total"] == 3600.0


def test_backfill_uses_seconds_override(tmp_path):
    # JSON's own gen time was overwritten by a resume; cumulative is larger.
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"generation_seconds_total": 777.0}))
    est = backfill_run_json(p, rate_per_hour=2.5, seconds_override=7200.0)
    assert est == 5.0  # 2h * $2.5, not the 777s in the file
    assert json.loads(p.read_text())["estimated_cost_usd"] == 5.0


def test_backfill_skips_runs_with_real_cost(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps({
        "generation_seconds_total": 3600.0, "cost_total": 7.5,
    }))
    est = backfill_run_json(p, rate_per_hour=2.5)
    assert est is None  # real cost present -> do not overwrite with an estimate
    data = json.loads(p.read_text())
    assert "estimated_cost_usd" not in data
    assert data["cost_total"] == 7.5


def test_backfill_is_idempotent(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"generation_seconds_total": 7200.0}))
    first = backfill_run_json(p, rate_per_hour=3.0)
    second = backfill_run_json(p, rate_per_hour=3.0)
    assert first == 6.0
    assert second == 6.0  # recomputed, not duplicated
    assert json.loads(p.read_text())["estimated_cost_usd"] == 6.0
