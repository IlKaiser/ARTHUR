"""Pure math for pass@k / pass^k plus immutable result containers.

No I/O lives here. The two estimators follow Chen et al. (2021),
"Evaluating Large Language Models Trained on Code", and are computed with
numerically stable product forms rather than raw factorials.
"""

from dataclasses import dataclass
from typing import Mapping, Sequence

__all__ = [
    "LevelMetrics",
    "ProjectMetrics",
    "aggregate_level",
    "pass_at_k",
    "pass_hat_k",
]


def _validate(n: int, c: int, k: int) -> None:
    """Validate the common (n, c, k) domain shared by both estimators."""
    if n <= 0:
        raise ValueError(f"n must be positive, got {n}")
    if not 0 <= c <= n:
        raise ValueError(f"c must satisfy 0 <= c <= n, got c={c}, n={n}")
    if not 1 <= k <= n:
        raise ValueError(f"k must satisfy 1 <= k <= n, got k={k}, n={n}")


def pass_at_k(n: int, c: int, k: int) -> float:
    """Probability that at least one of ``k`` drawn samples passes.

    ``pass@k = 1 - C(n - c, k) / C(n, k)``, evaluated as the stable product
    ``1 - prod_{i=0}^{k-1} (n - c - i) / (n - i)`` so that ``n - c < k`` yields
    exactly ``1.0`` (a zero factor appears in the product).
    """
    _validate(n, c, k)
    prob_all_fail = 1.0
    for i in range(k):
        prob_all_fail *= (n - c - i) / (n - i)
    return 1.0 - prob_all_fail


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Probability that all ``k`` drawn samples pass (reliability).

    ``pass^k = C(c, k) / C(n, k)``, evaluated as the stable product
    ``prod_{i=0}^{k-1} (c - i) / (n - i)`` so that ``c < k`` yields exactly
    ``0.0`` (a zero factor appears in the product).
    """
    _validate(n, c, k)
    prob_all_pass = 1.0
    for i in range(k):
        prob_all_pass *= (c - i) / (n - i)
    return prob_all_pass


@dataclass(frozen=True)
class LevelMetrics:
    """Aggregated metrics for one granularity (application or test level)."""

    level: str
    num_samples: int
    pass_at_k: Mapping[int, float]
    pass_hat_k: Mapping[int, float]
    num_passing_samples: float


@dataclass(frozen=True)
class ProjectMetrics:
    """Full pass@k / pass^k result for a single evaluation run of a project."""

    project: str
    run_id: str
    num_samples: int
    ks: Sequence[int]
    application: LevelMetrics
    test: LevelMetrics
    timestamp: str


def aggregate_level(
    level: str,
    n: int,
    unit_counts: Sequence[int],
    ks: Sequence[int],
) -> LevelMetrics:
    """Aggregate per-unit passing counts into a :class:`LevelMetrics`.

    Each "unit" is something that can pass in ``c`` of the ``n`` samples:
    a single unit (``[c_app]``) for the application level, or one unit per
    test case (``[c_t, ...]``) for the test level. The metric for each ``k``
    is the mean of the per-unit estimator across all units.
    """
    if not unit_counts:
        zero = {k: 0.0 for k in ks}
        return LevelMetrics(
            level=level,
            num_samples=n,
            pass_at_k=dict(zero),
            pass_hat_k=dict(zero),
            num_passing_samples=0.0,
        )

    num_units = len(unit_counts)
    at_k = {
        k: sum(pass_at_k(n, c, k) for c in unit_counts) / num_units for k in ks
    }
    hat_k = {
        k: sum(pass_hat_k(n, c, k) for c in unit_counts) / num_units for k in ks
    }
    mean_passing = sum(unit_counts) / num_units
    return LevelMetrics(
        level=level,
        num_samples=n,
        pass_at_k=at_k,
        pass_hat_k=hat_k,
        num_passing_samples=mean_passing,
    )
