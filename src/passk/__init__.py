"""pass@k / pass^k evaluation for ARTHUR generated projects."""

from .evaluation import (
    aggregate_metrics,
    build_run_id,
    evaluate_project,
    save_metrics,
)
from .metrics import (
    LevelMetrics,
    ProjectMetrics,
    aggregate_level,
    pass_at_k,
    pass_hat_k,
)
from .report import SampleResult, parse_report
from .testcases import Criterion, normalize, parse_criteria

__all__ = [
    # metrics
    "LevelMetrics",
    "ProjectMetrics",
    "aggregate_level",
    "pass_at_k",
    "pass_hat_k",
    # report
    "SampleResult",
    "parse_report",
    # testcases
    "Criterion",
    "normalize",
    "parse_criteria",
    # evaluation
    "aggregate_metrics",
    "build_run_id",
    "evaluate_project",
    "save_metrics",
]
