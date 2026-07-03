"""Tests for the tolerant report.json parser in src.passk.report."""

import json

from src.passk.report import SampleResult, parse_report


def _write(tmp_path, payload):
    p = tmp_path / "report.json"
    if isinstance(payload, str):
        p.write_text(payload, encoding="utf-8")
    else:
        p.write_text(json.dumps(payload), encoding="utf-8")
    return p


# --- canonical schema --------------------------------------------------------


def test_parses_canonical_schema(tmp_path):
    payload = {
        "project": "easybank",
        "summary": {"total": 3, "passed": 2},
        "criteria": [
            {
                "name": "allTransitions",
                "test_cases": [
                    {"id": "allTransitions::open_account", "passed": True},
                    {"id": "allTransitions::close_account", "passed": True},
                ],
            },
            {
                "name": "invariants",
                "test_cases": [
                    {"id": "invariants::balance", "passed": False},
                ],
            },
        ],
    }
    res = parse_report(_write(tmp_path, payload))
    assert isinstance(res, SampleResult)
    assert res.valid is True
    assert res.total == 3
    assert res.passed == 2
    assert res.test_cases == {
        "allTransitions::open_account": True,
        "allTransitions::close_account": True,
        "invariants::balance": False,
    }
    assert res.app_passed is False  # 2 != 3


def test_app_passed_true_when_all_green(tmp_path):
    payload = {
        "summary": {"total": 2, "passed": 2},
        "criteria": [
            {
                "name": "c",
                "test_cases": [
                    {"id": "c::a", "passed": True},
                    {"id": "c::b", "passed": True},
                ],
            }
        ],
    }
    res = parse_report(_write(tmp_path, payload))
    assert res.app_passed is True


# --- summary derivation ------------------------------------------------------


def test_derives_summary_when_absent(tmp_path):
    payload = {
        "criteria": [
            {
                "name": "c",
                "test_cases": [
                    {"id": "c::a", "passed": True},
                    {"id": "c::b", "passed": False},
                ],
            }
        ]
    }
    res = parse_report(_write(tmp_path, payload))
    assert res.total == 2
    assert res.passed == 1
    assert res.app_passed is False


# --- legacy / loose shapes ---------------------------------------------------


def test_parses_flat_results_list_key(tmp_path):
    payload = {
        "results": [
            {"id": "x", "passed": True},
            {"id": "y", "passed": True},
        ]
    }
    res = parse_report(_write(tmp_path, payload))
    assert res.test_cases == {"x": True, "y": True}
    assert res.total == 2
    assert res.passed == 2
    assert res.app_passed is True


def test_parses_top_level_array(tmp_path):
    payload = [
        {"id": "x", "passed": False},
        {"id": "y", "passed": True},
    ]
    res = parse_report(_write(tmp_path, payload))
    assert res.test_cases == {"x": False, "y": True}
    assert res.app_passed is False


def test_falls_back_to_name_when_id_absent(tmp_path):
    payload = {"test_cases": [{"name": "only_name", "passed": True}]}
    res = parse_report(_write(tmp_path, payload))
    assert res.test_cases == {"only_name": True}


# --- failure handling --------------------------------------------------------


def test_missing_file_is_failing_result(tmp_path):
    res = parse_report(tmp_path / "does_not_exist.json")
    assert res.valid is False
    assert res.total == 0
    assert res.passed == 0
    assert res.test_cases == {}
    assert res.app_passed is False


def test_malformed_json_is_failing_result(tmp_path):
    res = parse_report(_write(tmp_path, "{not valid json"))
    assert res.valid is False
    assert res.app_passed is False
    assert res.test_cases == {}


def test_empty_suite_is_not_app_passed(tmp_path):
    # total == 0 must never count as an application pass.
    payload = {"summary": {"total": 0, "passed": 0}, "criteria": []}
    res = parse_report(_write(tmp_path, payload))
    assert res.valid is True
    assert res.app_passed is False


def test_exposes_per_criterion_pass_status(tmp_path):
    payload = {
        "summary": {"total": 3, "passed": 2},
        "criteria": [
            {
                "name": "All-transitions",
                "abbr": "AT",
                "test_cases": [
                    {"id": "AT::a", "passed": True},
                    {"id": "AT::b", "passed": True},
                ],
            },
            {
                "name": "All-states",
                "abbr": "AS",
                "test_cases": [{"id": "AS::a", "passed": False}],
            },
        ],
    }
    res = parse_report(_write(tmp_path, payload))
    # a criterion passes iff all its cases are green; keyed by both abbr & name
    assert res.criteria["at"] is True
    assert res.criteria["alltransitions"] is True
    assert res.criteria["as"] is False
    assert res.criteria["allstates"] is False


def test_criterion_with_no_cases_is_not_passed(tmp_path):
    payload = {"criteria": [{"name": "Generalization", "abbr": "GEN", "test_cases": []}]}
    res = parse_report(_write(tmp_path, payload))
    assert res.criteria["gen"] is False


def test_legacy_shapes_have_empty_criteria_map(tmp_path):
    payload = {"results": [{"id": "x", "passed": True}]}
    res = parse_report(_write(tmp_path, payload))
    assert res.criteria == {}


def test_missing_file_has_empty_criteria_map(tmp_path):
    res = parse_report(tmp_path / "missing.json")
    assert res.criteria == {}


def test_sample_result_is_frozen(tmp_path):
    res = parse_report(tmp_path / "missing.json")
    try:
        res.total = 5  # type: ignore[misc]
    except Exception:
        return
    raise AssertionError("SampleResult should be immutable")
