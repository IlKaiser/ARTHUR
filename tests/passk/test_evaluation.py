"""Tests for aggregation, persistence, and isolated orchestration."""

import csv
import json

import pytest

from src.passk.evaluation import (
    StagePlan,
    aggregate_metrics,
    build_run_id,
    evaluate_project,
    latest_run_id,
    plan_sample_stages,
    save_metrics,
)
from src.passk.metrics import ProjectMetrics, pass_at_k
from src.passk.report import SampleResult
from src.passk.testcases import Criterion

AT = Criterion(name="All-transitions", abbr="AT")
AS = Criterion(name="All-states", abbr="AS")


def _sample(app_passed, criteria):
    return SampleResult(
        test_cases={},
        criteria=criteria,
        total=1,
        passed=1 if app_passed else 0,
        app_passed=app_passed,
        valid=True,
    )


# --- run_id ------------------------------------------------------------------


def test_build_run_id_format_and_uniqueness():
    import datetime as dt

    rid = build_run_id("easybank", now=dt.datetime(2026, 6, 30, 12, 34, 56))
    assert rid == "easybank_20260630-123456"


# --- application-level aggregation ------------------------------------------


def _write_report(run_dir, passed=True):
    td = run_dir / "test"
    td.mkdir(parents=True, exist_ok=True)
    (td / "report.json").write_text(json.dumps(
        {"criteria": [{"name": "All-transitions", "abbr": "AT",
                       "test_cases": [{"id": "AT::a", "passed": passed}]}]}
    ))


def _make_backend(run_dir):
    bd = run_dir / "backend"
    bd.mkdir(parents=True, exist_ok=True)
    (bd / "App.java").write_text("// generated backend")


# --- per-stage fill planning -------------------------------------------------


def test_plan_fresh_sample_runs_backend_and_test(tmp_path):
    plan = plan_sample_stages(tmp_path / "sample_0")
    assert isinstance(plan, StagePlan)
    assert plan.reuse is False
    assert plan.create_backend is True
    assert plan.create_test is True
    assert plan.create_frontend is False
    assert plan.backend_present is False


def test_plan_backend_present_test_missing_runs_only_test(tmp_path):
    rd = tmp_path / "sample_0"
    _make_backend(rd)  # backend exists, no test report
    plan = plan_sample_stages(rd)
    assert plan.reuse is False
    assert plan.create_backend is False  # reuse existing backend
    assert plan.create_test is True      # fill the missing test
    assert plan.backend_present is True


def test_plan_valid_report_reuses_whole_sample(tmp_path):
    rd = tmp_path / "sample_0"
    _make_backend(rd)
    _write_report(rd, passed=True)
    plan = plan_sample_stages(rd)
    assert plan.reuse is True
    assert plan.create_backend is False
    assert plan.create_test is False


def test_plan_skips_frontend_when_already_present(tmp_path):
    rd = tmp_path / "sample_0"
    (rd / "frontend").mkdir(parents=True)
    (rd / "frontend" / "index.html").write_text("x")
    plan = plan_sample_stages(rd, create_frontend=True)
    assert plan.create_frontend is False  # already there
    plan2 = plan_sample_stages(tmp_path / "sample_1", create_frontend=True)
    assert plan2.create_frontend is True  # missing -> build it


# --- latest run_id discovery (for restart) -----------------------------------


def test_latest_run_id_picks_most_recent(tmp_path):
    root = tmp_path / "run"
    for rid in ("easybank_20260101-000000", "easybank_20260201-120000",
                "easybank_20260115-080000"):
        (root / "easybank" / rid / "sample_0").mkdir(parents=True)
    assert latest_run_id(root, "easybank") == "easybank_20260201-120000"


def test_latest_run_id_none_when_absent(tmp_path):
    assert latest_run_id(tmp_path / "run", "easybank") is None


def test_app_level_counts_fully_passing_samples():
    samples = [
        _sample(True, {"at": True, "as": True}),
        _sample(True, {"at": True, "as": False}),
        _sample(False, {"at": False, "as": False}),
        _sample(False, {}),
    ]
    m = aggregate_metrics("p", "p_x", samples, [AT, AS], ks=(1, 3))
    assert m.num_samples == 4
    assert m.application.num_passing_samples == pytest.approx(2.0)  # c_app = 2
    assert m.application.pass_at_k[1] == pytest.approx(2 / 4)
    assert m.application.pass_at_k[3] == pytest.approx(pass_at_k(4, 2, 3))


# --- test-level aggregation against the canonical universe -------------------


def test_test_level_uses_canonical_criteria_universe():
    # AT green in 3/4 samples; AS green in 1/4 samples.
    samples = [
        _sample(True, {"at": True, "as": True}),
        _sample(False, {"at": True, "as": False}),
        _sample(False, {"alltransitions": True}),  # named by full name; AS absent => fail
        _sample(False, {}),  # crashed: every criterion fails
    ]
    m = aggregate_metrics("p", "p_x", samples, [AT, AS], ks=(1, 3))
    # c_t(AT) = 3, c_t(AS) = 1  -> test-level pass@1 = mean(3/4, 1/4) = 0.5
    assert m.test.pass_at_k[1] == pytest.approx((3 / 4 + 1 / 4) / 2)
    assert m.test.pass_at_k[3] == pytest.approx(
        (pass_at_k(4, 3, 3) + pass_at_k(4, 1, 3)) / 2
    )
    assert m.test.num_passing_samples == pytest.approx((3 + 1) / 2)


def test_test_level_empty_universe_is_zero():
    samples = [_sample(True, {"at": True})]
    m = aggregate_metrics("p", "p_x", samples, [], ks=(1,))
    assert m.test.pass_at_k[1] == 0.0


# --- persistence -------------------------------------------------------------


def test_save_metrics_writes_json_and_appends_csv(tmp_path):
    samples = [_sample(True, {"at": True, "as": True}), _sample(False, {"at": True})]
    m = aggregate_metrics("easybank", "easybank_r1", samples, [AT, AS], ks=(1, 2))
    paths = save_metrics(m, samples, [AT, AS], results_dir=tmp_path)

    js = json.loads(paths["json"].read_text())
    assert js["project"] == "easybank"
    assert js["run_id"] == "easybank_r1"
    assert js["application"]["pass_at_k"]["1"] == pytest.approx(0.5)
    assert js["per_criterion_counts"]["at"] == 2
    assert js["per_criterion_counts"]["as"] == 1
    assert js["per_sample_app_passed"] == [True, False]

    with paths["csv"].open() as f:
        rows = list(csv.DictReader(f))
    # 2 levels * 2 ks = 4 rows
    assert len(rows) == 4
    assert {r["level"] for r in rows} == {"application", "test"}
    assert {r["k"] for r in rows} == {"1", "2"}


def test_save_metrics_records_per_project_generation_time(tmp_path):
    samples = [_sample(True, {"at": True})]
    m = aggregate_metrics("easybank", "easybank_r1", samples, [AT], ks=(1,))
    paths = save_metrics(
        m, samples, [AT], results_dir=tmp_path,
        generation_seconds_total=42.0, per_sample_seconds=[20.0, 22.0],
    )
    js = json.loads(paths["json"].read_text())
    assert js["generation_seconds_total"] == pytest.approx(42.0)
    assert js["generation_seconds_mean"] == pytest.approx(21.0)
    assert js["per_sample_generation_seconds"] == [20.0, 22.0]
    # the per-project time is also surfaced on every summary CSV row
    with paths["csv"].open() as f:
        rows = list(csv.DictReader(f))
    assert all(float(r["generation_seconds"]) == pytest.approx(42.0) for r in rows)


def test_save_metrics_records_cost(tmp_path):
    samples = [_sample(True, {"at": True})]
    m = aggregate_metrics("easybank", "easybank_r1", samples, [AT], ks=(1,))
    paths = save_metrics(
        m, samples, [AT], results_dir=tmp_path,
        cost_total=3.5, per_sample_cost=[2.0, 1.5],
    )
    js = json.loads(paths["json"].read_text())
    assert js["cost_total"] == pytest.approx(3.5)
    assert js["cost_mean"] == pytest.approx(1.75)
    assert js["per_sample_cost"] == [2.0, 1.5]
    with paths["csv"].open() as f:
        rows = list(csv.DictReader(f))
    assert all(float(r["cost"]) == pytest.approx(3.5) for r in rows)


def test_save_metrics_is_append_only_and_isolated(tmp_path):
    s1 = [_sample(True, {"at": True})]
    m1 = aggregate_metrics("p", "p_r1", s1, [AT], ks=(1,))
    p1 = save_metrics(m1, s1, [AT], results_dir=tmp_path)
    first_json = p1["json"].read_text()

    s2 = [_sample(False, {"at": False})]
    m2 = aggregate_metrics("p", "p_r2", s2, [AT], ks=(1,))
    p2 = save_metrics(m2, s2, [AT], results_dir=tmp_path)

    # distinct run files; first run's JSON untouched
    assert p1["json"] != p2["json"]
    assert p1["json"].read_text() == first_json
    # CSV accumulated both runs
    with p2["csv"].open() as f:
        rows = list(csv.DictReader(f))
    assert {r["run_id"] for r in rows} == {"p_r1", "p_r2"}


# --- orchestration (no real LLM; run_fn injected) ---------------------------


def test_evaluate_project_runs_isolated_samples(tmp_path, monkeypatch):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b><b>All-States (AS)</b>")

    calls = []

    def fake_run(prompt, run_dir, **kwargs):
        # each sample writes its own report into its own isolated dir
        calls.append(run_dir)
        test_dir = tmp_path / run_dir / "test"
        test_dir.mkdir(parents=True, exist_ok=True)
        # No explicit summary -> parser derives total/passed from the cases,
        # so sample 0 (AS green) fully passes and samples 1,2 do not.
        report = {
            "criteria": [
                {"name": "All-transitions", "abbr": "AT",
                 "test_cases": [{"id": "AT::a", "passed": True}]},
                {"name": "All-states", "abbr": "AS",
                 "test_cases": [{"id": "AS::a", "passed": len(calls) == 1}]},
            ],
        }
        (test_dir / "report.json").write_text(json.dumps(report))
        return 1.0  # cost per sample

    m = evaluate_project(
        title="easybank",
        desc="d",
        num_samples=3,
        ks=(1, 3),
        run_fn=fake_run,
        testcases_path=testcases,
        run_root=tmp_path,
        results_dir=tmp_path / "results",
    )
    assert isinstance(m, ProjectMetrics)
    assert m.num_samples == 3
    # 3 distinct isolated run dirs, all under the same run_id
    assert len(set(calls)) == 3
    assert all(m.run_id in str(c) for c in calls)
    # AT green in all 3, AS green only in sample 0
    assert m.application.num_passing_samples == pytest.approx(1.0)
    assert m.test.num_passing_samples == pytest.approx((3 + 1) / 2)
    # results persisted
    assert (tmp_path / "results" / "easybank" / f"{m.run_id}.json").exists()


def _make_run_fn(tmp_path, calls, fail_after=None, all_pass=True):
    def fake_run(prompt, run_dir, **kwargs):
        idx = len(calls)
        calls.append(run_dir)
        if fail_after is not None and idx >= fail_after:
            raise RuntimeError("out of money")
        test_dir = tmp_path / run_dir / "test"
        test_dir.mkdir(parents=True, exist_ok=True)
        report = {
            "criteria": [
                {"name": "All-transitions", "abbr": "AT",
                 "test_cases": [{"id": "AT::a", "passed": all_pass}]},
            ],
        }
        (test_dir / "report.json").write_text(json.dumps(report))
        return 1.0

    return fake_run


def test_evaluate_project_is_resumable_after_recharge(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")

    # First run: budget only covers 2 of 4 samples (cap hit), rest skipped.
    calls1 = []
    m1 = evaluate_project(
        title="p", desc="d", num_samples=4, ks=(1,),
        run_fn=_make_run_fn(tmp_path, calls1),
        testcases_path=testcases, run_root=tmp_path,
        results_dir=tmp_path / "results", max_total_cost=2.0,
    )
    assert len(calls1) == 2  # only 2 samples could run under the cap

    # Recharge and resume the SAME run_id with a larger budget.
    calls2 = []
    m2 = evaluate_project(
        title="p", desc="d", num_samples=4, ks=(1,),
        run_fn=_make_run_fn(tmp_path, calls2),
        testcases_path=testcases, run_root=tmp_path,
        results_dir=tmp_path / "results", max_total_cost=100.0,
        resume_run_id=m1.run_id,
    )
    # same run_id reused; only the 2 missing samples are (re)generated
    assert m2.run_id == m1.run_id
    assert len(calls2) == 2
    # all 4 samples now count, none re-run from the first batch
    assert m2.num_samples == 4
    assert m2.application.num_passing_samples == pytest.approx(4.0)


def test_resume_does_not_rerun_completed_samples(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")

    calls1 = []
    m1 = evaluate_project(
        title="p", desc="d", num_samples=3, ks=(1,),
        run_fn=_make_run_fn(tmp_path, calls1),
        testcases_path=testcases, run_root=tmp_path,
        results_dir=tmp_path / "results",
    )
    assert len(calls1) == 3  # full first run

    # Resuming a fully-completed run should re-run nothing.
    calls2 = []
    evaluate_project(
        title="p", desc="d", num_samples=3, ks=(1,),
        run_fn=_make_run_fn(tmp_path, calls2),
        testcases_path=testcases, run_root=tmp_path,
        results_dir=tmp_path / "results",
        resume_run_id=m1.run_id,
    )
    assert calls2 == []  # everything already on disk


def test_evaluate_project_skips_frontend_by_default(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")
    seen_kwargs = []

    def fake_run(prompt, run_dir, **kwargs):
        seen_kwargs.append(kwargs)
        return 0.0

    evaluate_project(
        title="p", desc="d", num_samples=1, ks=(1,),
        run_fn=fake_run, testcases_path=testcases,
        run_root=tmp_path, results_dir=tmp_path / "results",
    )
    # frontend generation is wasted cost for pass@k (never scored) -> off
    assert seen_kwargs[0].get("create_frontend") is False


def test_evaluate_project_can_enable_frontend(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")
    seen_kwargs = []

    def fake_run(prompt, run_dir, **kwargs):
        seen_kwargs.append(kwargs)
        return 0.0

    evaluate_project(
        title="p", desc="d", num_samples=1, ks=(1,),
        run_fn=fake_run, testcases_path=testcases,
        run_root=tmp_path, results_dir=tmp_path / "results",
        create_frontend=True,
    )
    assert seen_kwargs[0].get("create_frontend") is True


def test_evaluate_project_tracks_per_project_generation_time(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")

    # deterministic clock: start/end pair per generated sample
    ticks = iter([0.0, 5.0, 5.0, 12.0])

    def fake_clock():
        return next(ticks)

    def fake_run(prompt, run_dir, **kwargs):
        test_dir = tmp_path / run_dir / "test"
        test_dir.mkdir(parents=True, exist_ok=True)
        report = {"criteria": [{"name": "All-transitions", "abbr": "AT",
                                "test_cases": [{"id": "AT::a", "passed": True}]}]}
        (test_dir / "report.json").write_text(json.dumps(report))
        return 1.0

    m = evaluate_project(
        title="p", desc="d", num_samples=2, ks=(1,),
        run_fn=fake_run, testcases_path=testcases,
        run_root=tmp_path, results_dir=tmp_path / "results",
        clock=fake_clock,
    )
    js = json.loads((tmp_path / "results" / "p" / f"{m.run_id}.json").read_text())
    assert js["per_sample_generation_seconds"] == [5.0, 7.0]
    assert js["generation_seconds_total"] == pytest.approx(12.0)
    assert js["generation_seconds_mean"] == pytest.approx(6.0)


def test_evaluate_project_fills_only_missing_test(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")

    run_id = "p_fixed"
    # pre-existing backend (from a prior crashed run), but no test report
    sample0 = tmp_path / "p" / run_id / "sample_0"
    (sample0 / "backend").mkdir(parents=True)
    (sample0 / "backend" / "App.java").write_text("// backend")

    seen = []

    def fake_run(prompt, run_dir, **kwargs):
        seen.append(kwargs)
        td = tmp_path / run_dir / "test"
        td.mkdir(parents=True, exist_ok=True)
        (td / "report.json").write_text(json.dumps(
            {"criteria": [{"name": "All-transitions", "abbr": "AT",
                           "test_cases": [{"id": "AT::a", "passed": True}]}]}
        ))
        return 1.0

    evaluate_project(
        title="p", desc="d", num_samples=1, ks=(1,),
        run_fn=fake_run, testcases_path=testcases,
        run_root=tmp_path, results_dir=tmp_path / "results",
        resume_run_id=run_id,
    )
    assert len(seen) == 1
    assert seen[0]["create_backend"] is False  # reused existing backend
    assert seen[0]["create_test"] is True       # filled the missing test


def test_evaluate_project_records_per_sample_cost(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")

    def fake_run(prompt, run_dir, **kwargs):
        td = tmp_path / run_dir / "test"
        td.mkdir(parents=True, exist_ok=True)
        (td / "report.json").write_text(json.dumps(
            {"criteria": [{"name": "All-transitions", "abbr": "AT",
                           "test_cases": [{"id": "AT::a", "passed": True}]}]}
        ))
        return 2.5  # dollars for this sample

    m = evaluate_project(
        title="p", desc="d", num_samples=2, ks=(1,),
        run_fn=fake_run, testcases_path=testcases,
        run_root=tmp_path, results_dir=tmp_path / "results",
    )
    js = json.loads((tmp_path / "results" / "p" / f"{m.run_id}.json").read_text())
    assert js["per_sample_cost"] == [2.5, 2.5]
    assert js["cost_total"] == pytest.approx(5.0)


def test_evaluate_project_respects_max_total_cost(tmp_path):
    testcases = tmp_path / "tc.html"
    testcases.write_text("<b>All-Transitions (AT)</b>")

    n_calls = 0

    def fake_run(prompt, run_dir, **kwargs):
        nonlocal n_calls
        n_calls += 1
        return 10.0  # each sample is expensive

    m = evaluate_project(
        title="p",
        desc="d",
        num_samples=5,
        ks=(1,),
        run_fn=fake_run,
        testcases_path=testcases,
        run_root=tmp_path,
        results_dir=tmp_path / "results",
        max_total_cost=25.0,
    )
    # stops after the cap is reached rather than running all 5
    assert n_calls < 5
    assert m.num_samples == 5  # still reports the requested n for the math
