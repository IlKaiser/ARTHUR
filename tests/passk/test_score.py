"""Tests for scoring pass@k / pass^k from on-disk test results (no generation)."""

import json

import pytest

from src.passk.score import build_parser, score_all, score_run


def _write_sample(base, i, criteria):
    """criteria: list of (abbr, [passed_bool, ...])."""
    td = base / f"sample_{i}" / "test"
    td.mkdir(parents=True, exist_ok=True)
    crit = [
        {"name": abbr, "abbr": abbr,
         "test_cases": [{"id": f"{abbr}::{j}", "passed": p} for j, p in enumerate(cases)]}
        for abbr, cases in criteria
    ]
    (td / "report.json").write_text(json.dumps({"criteria": crit}))


def _tc(tmp_path, abbrs):
    p = tmp_path / "tc.html"
    p.write_text("".join(f"<b>{a} ({a})</b>" for a in abbrs))
    return p


def test_score_run_computes_from_disk(tmp_path):
    base = tmp_path / "run" / "easybank" / "easybank_r1"
    # sample 0: AT all green, AS all green -> app pass. sample 1: AT green, AS fails.
    _write_sample(base, 0, [("AT", [True, True]), ("AS", [True])])
    _write_sample(base, 1, [("AT", [True]), ("AS", [False])])
    m = score_run(
        "easybank", run_root=tmp_path / "run",
        testcases_path=_tc(tmp_path, ["AT", "AS"]),
        results_dir=tmp_path / "results", ks=(1,), run_id="easybank_r1",
    )
    assert m is not None
    assert m.num_samples == 2
    # app level: sample0 fully green (2/2 + 1/1), sample1 not -> c_app=1
    assert m.application.num_passing_samples == pytest.approx(1.0)
    assert m.application.pass_at_k[1] == pytest.approx(1 / 2)
    # test level: AT green in 2/2, AS green in 1/2 -> mean(1.0, 0.5) = 0.75
    assert m.test.pass_at_k[1] == pytest.approx((2 / 2 + 1 / 2) / 2)


def test_score_run_filters_k_greater_than_n(tmp_path):
    base = tmp_path / "run" / "p" / "p_r1"
    _write_sample(base, 0, [("AT", [True])])
    _write_sample(base, 1, [("AT", [True])])
    # only 2 samples -> k=3 must be dropped, k=1 kept
    m = score_run("p", run_root=tmp_path / "run", testcases_path=_tc(tmp_path, ["AT"]),
                  results_dir=tmp_path / "results", ks=(1, 3), run_id="p_r1")
    assert tuple(m.ks) == (1,)
    assert 3 not in m.application.pass_at_k


def test_score_run_uses_latest_run_id_when_unspecified(tmp_path):
    for rid in ("p_20260101-000000", "p_20260201-000000"):
        _write_sample(tmp_path / "run" / "p" / rid, 0, [("AT", [True])])
    m = score_run("p", run_root=tmp_path / "run", testcases_path=_tc(tmp_path, ["AT"]),
                  results_dir=tmp_path / "results", ks=(1,))
    assert m.run_id == "p_20260201-000000"


def test_score_run_none_when_no_run(tmp_path):
    assert score_run("nope", run_root=tmp_path / "run",
                     testcases_path=_tc(tmp_path, ["AT"]),
                     results_dir=tmp_path / "results", ks=(1,)) is None


def test_score_run_save_preserves_existing_cost_and_time(tmp_path):
    base = tmp_path / "run" / "easybank" / "easybank_r1"
    _write_sample(base, 0, [("AT", [True])])
    results = tmp_path / "results"
    # a prior generation result with real cost/time we must not clobber
    (results / "easybank").mkdir(parents=True)
    (results / "easybank" / "easybank_r1.json").write_text(json.dumps({
        "cost_total": 3.5, "per_sample_cost": [3.5],
        "generation_seconds_total": 900.0, "per_sample_generation_seconds": [900.0],
    }))
    score_run("easybank", run_root=tmp_path / "run",
              testcases_path=_tc(tmp_path, ["AT"]), results_dir=results,
              ks=(1,), run_id="easybank_r1", save=True)
    data = json.loads((results / "easybank" / "easybank_r1.json").read_text())
    assert data["cost_total"] == 3.5             # preserved
    assert data["generation_seconds_total"] == 900.0
    assert data["application"]["pass_at_k"]["1"] == pytest.approx(1.0)  # rescored


def test_score_all_scores_projects_with_runs(tmp_path):
    for proj in ("easybank", "gasstation"):
        (tmp_path / "projects" / proj).mkdir(parents=True)
        (tmp_path / "projects" / proj / "merode_application").mkdir(parents=True)
        (tmp_path / "projects" / proj / "merode_application" / f"{proj}_testcases.html"
         ).write_text("<b>AT (AT)</b>")
        _write_sample(tmp_path / "run" / proj / f"{proj}_r1", 0, [("AT", [True])])
    out = score_all(projects_dir=tmp_path / "projects", run_root=tmp_path / "run",
                    results_dir=tmp_path / "results", ks=(1,), save=False)
    assert sorted(out) == ["easybank", "gasstation"]


def test_parser_defaults():
    args = build_parser().parse_args(["--all"])
    assert args.all is True
    assert args.k == [1, 3]
    assert args.save is False
