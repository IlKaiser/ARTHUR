"""Unit tests for the pure pass@k / pass^k math in src.passk.metrics."""

import math

import pytest

from src.passk.metrics import (
    LevelMetrics,
    ProjectMetrics,
    aggregate_level,
    pass_at_k,
    pass_hat_k,
)


# --- pass_at_k closed-form values -------------------------------------------


def test_pass_at_k_matches_combinatorial_definition():
    # pass@k = 1 - C(n-c, k) / C(n, k)
    n, c, k = 5, 2, 3
    expected = 1.0 - math.comb(n - c, k) / math.comb(n, k)
    assert pass_at_k(n, c, k) == pytest.approx(expected)


def test_pass_at_k_is_one_when_not_enough_failures_to_fill_k():
    # n - c < k  =>  every draw of k must include a passing sample
    assert pass_at_k(5, 4, 3) == pytest.approx(1.0)


def test_pass_at_k_is_zero_when_no_sample_passes():
    assert pass_at_k(5, 0, 3) == pytest.approx(0.0)


def test_pass_at_k_is_one_when_all_samples_pass():
    assert pass_at_k(5, 5, 3) == pytest.approx(1.0)


# --- pass_hat_k closed-form values ------------------------------------------


def test_pass_hat_k_matches_combinatorial_definition():
    # pass^k = C(c, k) / C(n, k)
    n, c, k = 5, 3, 2
    expected = math.comb(c, k) / math.comb(n, k)
    assert pass_hat_k(n, c, k) == pytest.approx(expected)


def test_pass_hat_k_is_zero_when_fewer_than_k_passing():
    assert pass_hat_k(5, 2, 3) == pytest.approx(0.0)


def test_pass_hat_k_is_one_when_all_samples_pass():
    assert pass_hat_k(5, 5, 3) == pytest.approx(1.0)


# --- the k = 1 invariant -----------------------------------------------------


@pytest.mark.parametrize("n,c", [(1, 0), (1, 1), (5, 0), (5, 3), (5, 5), (7, 2)])
def test_k1_invariant_pass_at_1_equals_pass_hat_1_equals_c_over_n(n, c):
    assert pass_at_k(n, c, 1) == pytest.approx(c / n)
    assert pass_hat_k(n, c, 1) == pytest.approx(c / n)
    assert pass_at_k(n, c, 1) == pytest.approx(pass_hat_k(n, c, 1))


# --- input validation --------------------------------------------------------


@pytest.mark.parametrize("fn", [pass_at_k, pass_hat_k])
def test_rejects_k_greater_than_n(fn):
    with pytest.raises(ValueError):
        fn(3, 1, 4)


@pytest.mark.parametrize("fn", [pass_at_k, pass_hat_k])
def test_rejects_non_positive_n(fn):
    with pytest.raises(ValueError):
        fn(0, 0, 1)


@pytest.mark.parametrize("fn", [pass_at_k, pass_hat_k])
def test_rejects_c_out_of_range(fn):
    with pytest.raises(ValueError):
        fn(5, 6, 1)
    with pytest.raises(ValueError):
        fn(5, -1, 1)


# --- aggregate_level ---------------------------------------------------------


def test_aggregate_level_application_single_unit():
    # Application level: one unit whose count is c_app.
    m = aggregate_level("application", n=5, unit_counts=[3], ks=(1, 3))
    assert isinstance(m, LevelMetrics)
    assert m.level == "application"
    assert m.num_samples == 5
    assert m.pass_at_k[1] == pytest.approx(3 / 5)
    assert m.pass_at_k[3] == pytest.approx(pass_at_k(5, 3, 3))
    assert m.pass_hat_k[3] == pytest.approx(pass_hat_k(5, 3, 3))
    assert m.num_passing_samples == pytest.approx(3.0)


def test_aggregate_level_test_averages_across_units():
    # Test level: per-test-case metrics are averaged.
    counts = [5, 0]  # one always-green case, one always-red case
    m = aggregate_level("test", n=5, unit_counts=counts, ks=(1, 3))
    assert m.pass_at_k[3] == pytest.approx((pass_at_k(5, 5, 3) + pass_at_k(5, 0, 3)) / 2)
    assert m.pass_hat_k[1] == pytest.approx((1.0 + 0.0) / 2)
    assert m.num_passing_samples == pytest.approx(2.5)


def test_aggregate_level_empty_units_is_all_zero():
    m = aggregate_level("test", n=5, unit_counts=[], ks=(1, 3))
    assert m.pass_at_k[1] == 0.0
    assert m.pass_hat_k[3] == 0.0
    assert m.num_passing_samples == 0.0


def test_level_metrics_is_frozen():
    m = aggregate_level("application", n=5, unit_counts=[3], ks=(1,))
    with pytest.raises(Exception):
        m.num_samples = 99  # type: ignore[misc]


def test_project_metrics_holds_both_levels():
    app = aggregate_level("application", n=5, unit_counts=[3], ks=(1, 3))
    test = aggregate_level("test", n=5, unit_counts=[5, 0], ks=(1, 3))
    pm = ProjectMetrics(
        project="easybank",
        run_id="easybank_20260630-120000",
        num_samples=5,
        ks=(1, 3),
        application=app,
        test=test,
        timestamp="2026-06-30T12:00:00",
    )
    assert pm.application is app
    assert pm.test is test
    with pytest.raises(Exception):
        pm.project = "other"  # type: ignore[misc]
