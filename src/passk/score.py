"""Compute pass@k / pass^k from existing on-disk test results (no generation).

The evaluator computes these metrics while generating; this module re-scores a
run purely from the ``report.json`` files already written under
``{run_root}/{title}/{run_id}/sample_*/test/report.json``, using the canonical
criterion universe from ``testcases.html``. Useful to (re)compute metrics after
a run without re-spending on the LLM.
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .evaluation import aggregate_metrics, latest_run_id, save_metrics
from .metrics import ProjectMetrics
from .report import parse_report
from .testcases import parse_criteria

logger = logging.getLogger(__name__)

__all__ = ["score_run", "score_all", "build_parser", "main"]


def _testcases_path(projects_dir: Path, title: str) -> Path:
    return projects_dir / title / "merode_application" / f"{title}_testcases.html"


def _load_samples(base: Path, num_samples: Optional[int]):
    if num_samples is not None:
        dirs = [base / f"sample_{i}" for i in range(num_samples)]
    else:
        dirs = sorted(
            base.glob("sample_*"),
            key=lambda p: int(p.name.split("_")[1]) if p.name.split("_")[1].isdigit() else 0,
        )
    return [parse_report(d / "test" / "report.json") for d in dirs]


def _preserved_run_kwargs(results_dir: Path, title: str, run_id: str) -> dict:
    """Pull cost/timing from an existing result JSON so re-scoring keeps them."""
    path = results_dir / title / f"{run_id}.json"
    if not path.exists():
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return {
        "cost_total": float(d.get("cost_total") or 0.0),
        "per_sample_cost": d.get("per_sample_cost") or [],
        "generation_seconds_total": float(d.get("generation_seconds_total") or 0.0),
        "per_sample_seconds": d.get("per_sample_generation_seconds") or [],
    }


def score_run(
    title: str,
    run_root: str | Path = "run",
    projects_dir: str | Path = "projects",
    results_dir: str | Path = "results",
    testcases_path: Optional[str | Path] = None,
    ks: Sequence[int] = (1, 3),
    run_id: Optional[str] = None,
    num_samples: Optional[int] = None,
    save: bool = False,
) -> Optional[ProjectMetrics]:
    """Score one project's run from disk. Returns None if there's nothing to score.

    ``ks`` values greater than the number of available samples are dropped (you
    can't estimate pass@3 from 2 samples). When ``save`` is set, the result JSON
    and summary CSV are (re)written, preserving any measured cost/time already
    recorded for that run.
    """
    run_root = Path(run_root)
    run_id = run_id or latest_run_id(run_root, title)
    if run_id is None:
        logger.warning("No run found for %s under %s", title, run_root)
        return None

    samples = _load_samples(run_root / title / run_id, num_samples)
    if not samples:
        logger.warning("No sample reports for %s/%s", title, run_id)
        return None

    n = len(samples)
    eff_ks = tuple(k for k in ks if 1 <= k <= n)
    if not eff_ks:
        logger.warning("No valid k in %s for n=%d samples (%s)", tuple(ks), n, title)
        return None

    tc = Path(testcases_path) if testcases_path else _testcases_path(Path(projects_dir), title)
    criteria = parse_criteria(tc) if tc.exists() else ()
    if not criteria:
        logger.warning("No criteria (testcases.html missing?) for %s; test level empty", title)

    metrics = aggregate_metrics(title, run_id, samples, criteria, eff_ks)
    if save:
        save_metrics(
            metrics, samples, criteria, results_dir=Path(results_dir),
            **_preserved_run_kwargs(Path(results_dir), title, run_id),
        )
    return metrics


def score_all(
    projects_dir: str | Path = "projects",
    run_root: str | Path = "run",
    results_dir: str | Path = "results",
    ks: Sequence[int] = (1, 3),
    save: bool = False,
) -> Dict[str, ProjectMetrics]:
    """Score every project that has a run under ``run_root``."""
    projects_dir = Path(projects_dir)
    out: Dict[str, ProjectMetrics] = {}
    for child in sorted(projects_dir.iterdir()):
        if not child.is_dir() or not (child / "desc.txt").exists():
            # still try if there's a run dir even without desc.txt
            if not (Path(run_root) / child.name).is_dir():
                continue
        m = score_run(child.name, run_root=run_root, projects_dir=projects_dir,
                      results_dir=results_dir, ks=ks, save=save)
        if m is not None:
            out[child.name] = m
    return out


def _print_metrics(m: ProjectMetrics) -> None:
    print(f"\n{m.project}  (run {m.run_id}, n={m.num_samples})")
    for name, level in (("application", m.application), ("test", m.test)):
        cells = " | ".join(
            f"pass@{k}={level.pass_at_k[k]:.3f} pass^{k}={level.pass_hat_k[k]:.3f}"
            for k in m.ks
        )
        print(f"    {name:<12}: {cells}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m src.passk.score",
        description="Compute pass@k / pass^k from existing test results (no generation).",
    )
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--project", help="Score a single project.")
    g.add_argument("--all", action="store_true", help="Score every project with a run.")
    p.add_argument("--k", type=int, nargs="+", default=[1, 3])
    p.add_argument("--run-id", default=None, help="Score a specific run_id (with --project).")
    p.add_argument("--projects-dir", default="projects")
    p.add_argument("--run-root", default="run")
    p.add_argument("--results-dir", default="results")
    p.add_argument("--save", action="store_true",
                   help="Persist re-scored metrics (preserves measured cost/time).")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.all:
        metrics = score_all(args.projects_dir, args.run_root, args.results_dir,
                            tuple(args.k), args.save)
        for m in metrics.values():
            _print_metrics(m)
        if not metrics:
            print("No runs found to score.")
    else:
        m = score_run(args.project, run_root=args.run_root, projects_dir=args.projects_dir,
                      results_dir=args.results_dir, ks=tuple(args.k),
                      run_id=args.run_id, save=args.save)
        if m is None:
            print(f"Nothing to score for {args.project}.")
            return 1
        _print_metrics(m)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(main())
