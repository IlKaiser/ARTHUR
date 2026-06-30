"""Orchestrate isolated samples, aggregate pass@k / pass^k, persist results.

Each invocation gets a unique ``run_id`` so a later evaluation can never clobber
an earlier one's numbers. Generation artifacts go to
``{run_root}/{title}/{run_id}/sample_{i}/``; aggregated metrics are written to
``{results_dir}/{project}/{run_id}.json`` plus an appended row per
``(run_id, project, level, k)`` in ``{results_dir}/passk_summary.csv``.
"""

import csv
import datetime as dt
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from .metrics import LevelMetrics, ProjectMetrics, aggregate_level
from .report import SampleResult, parse_report
from .testcases import Criterion, parse_criteria

logger = logging.getLogger(__name__)

__all__ = [
    "build_run_id",
    "aggregate_metrics",
    "save_metrics",
    "evaluate_project",
    "StagePlan",
    "plan_sample_stages",
    "latest_run_id",
]

DEFAULT_MAX_TOTAL_COST = 50.0


@dataclass(frozen=True)
class StagePlan:
    """Which generation stages a sample still needs (per-stage resume)."""

    reuse: bool            # test report already valid -> skip the sample entirely
    create_backend: bool
    create_frontend: bool
    create_test: bool
    backend_present: bool
    test_present: bool


def _dir_has_files(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def plan_sample_stages(run_dir: str | Path, create_frontend: bool = False) -> StagePlan:
    """Decide what to (re)generate for ``run_dir`` based on what's on disk.

    A valid ``test/report.json`` means the sample is complete -> reuse. Otherwise
    only the missing stages run: an existing non-empty ``backend/`` is kept and
    just the test (and optionally frontend) is filled in.
    """
    run_dir = Path(run_dir)
    test_present = parse_report(run_dir / "test" / "report.json").valid
    backend_present = _dir_has_files(run_dir / "backend")
    frontend_present = _dir_has_files(run_dir / "frontend")

    if test_present:
        return StagePlan(
            reuse=True, create_backend=False, create_frontend=False,
            create_test=False, backend_present=backend_present, test_present=True,
        )
    return StagePlan(
        reuse=False,
        create_backend=not backend_present,
        create_frontend=create_frontend and not frontend_present,
        create_test=True,
        backend_present=backend_present,
        test_present=False,
    )


def latest_run_id(run_root: str | Path, title: str) -> Optional[str]:
    """Return the most recent ``run_id`` directory for ``title`` (or None).

    run_ids are ``{title}_{YYYYMMDD-HHMMSS}`` so lexical max == most recent.
    Used to resume/fill an interrupted run on restart.
    """
    project_dir = Path(run_root) / title
    if not project_dir.is_dir():
        return None
    candidates = [
        d.name for d in project_dir.iterdir()
        if d.is_dir() and d.name.startswith(f"{title}_")
    ]
    return max(candidates) if candidates else None


def build_run_id(project: str, now: Optional[dt.datetime] = None) -> str:
    """Return ``{project}_{YYYYMMDD-HHMMSS}`` — unique per invocation."""
    now = now or dt.datetime.now()
    return f"{project}_{now:%Y%m%d-%H%M%S}"


def _criterion_passed(sample: SampleResult, crit: Criterion) -> bool:
    """True iff the sample reports this canonical criterion as fully green."""
    return any(sample.criteria.get(key, False) for key in crit.match_keys)


def _criterion_counts(
    samples: Sequence[SampleResult], criteria: Sequence[Criterion]
) -> "dict[str, int]":
    """Map each canonical criterion key -> number of samples passing it."""
    return {
        crit.key: sum(1 for s in samples if _criterion_passed(s, crit))
        for crit in criteria
    }


def aggregate_metrics(
    project: str,
    run_id: str,
    samples: Sequence[SampleResult],
    criteria: Sequence[Criterion],
    ks: Sequence[int],
    timestamp: Optional[str] = None,
) -> ProjectMetrics:
    """Aggregate per-sample results into application- and test-level metrics.

    Application level: a sample passes iff all its test cases pass. Test level:
    the universe is ``criteria`` (from ``testcases.html``); each criterion's
    passing-sample count drives a per-criterion pass@k / pass^k, averaged.
    """
    n = len(samples)
    timestamp = timestamp or dt.datetime.now().isoformat(timespec="seconds")

    c_app = sum(1 for s in samples if s.app_passed)
    application = aggregate_level("application", n, [c_app], ks)

    counts = _criterion_counts(samples, criteria)
    test = aggregate_level("test", n, list(counts.values()), ks)

    return ProjectMetrics(
        project=project,
        run_id=run_id,
        num_samples=n,
        ks=tuple(ks),
        application=application,
        test=test,
        timestamp=timestamp,
    )


# --- persistence -------------------------------------------------------------

_CSV_FIELDS = [
    "run_id",
    "project",
    "num_samples",
    "level",
    "k",
    "pass_at_k",
    "pass_hat_k",
    "num_passing_samples",
    "generation_seconds",
    "cost",
    "timestamp",
]

# Serializes appends to the shared passk_summary.csv across parallel workers.
_CSV_LOCK = threading.Lock()


def _level_to_dict(level: LevelMetrics, ks: Sequence[int]) -> dict:
    return {
        "pass_at_k": {str(k): level.pass_at_k[k] for k in ks},
        "pass_hat_k": {str(k): level.pass_hat_k[k] for k in ks},
        "num_passing_samples": level.num_passing_samples,
    }


def save_metrics(
    metrics: ProjectMetrics,
    samples: Sequence[SampleResult],
    criteria: Sequence[Criterion],
    results_dir: str | Path = "results",
    generation_seconds_total: float = 0.0,
    per_sample_seconds: Optional[Sequence[float]] = None,
    cost_total: float = 0.0,
    per_sample_cost: Optional[Sequence[float]] = None,
) -> Mapping[str, Path]:
    """Write the per-run JSON and append summary rows to the shared CSV.

    ``generation_seconds_total`` is this project's wall-clock generation time for
    the run; ``per_sample_seconds`` is the per-sample breakdown (0.0 for reused
    or skipped samples). ``cost_total`` / ``per_sample_cost`` are the analogous
    USD spend for the run.
    """
    results_dir = Path(results_dir)
    ks = metrics.ks
    per_sample_seconds = list(per_sample_seconds or [])
    generated = [t for t in per_sample_seconds if t > 0.0]
    generation_seconds_mean = (sum(generated) / len(generated)) if generated else 0.0
    per_sample_cost = list(per_sample_cost or [])
    spent = [c for c in per_sample_cost if c > 0.0]
    cost_mean = (sum(spent) / len(spent)) if spent else 0.0

    project_dir = results_dir / metrics.project
    project_dir.mkdir(parents=True, exist_ok=True)
    json_path = project_dir / f"{metrics.run_id}.json"

    import json

    payload = {
        "project": metrics.project,
        "run_id": metrics.run_id,
        "num_samples": metrics.num_samples,
        "ks": list(ks),
        "timestamp": metrics.timestamp,
        "generation_seconds_total": round(generation_seconds_total, 3),
        "generation_seconds_mean": round(generation_seconds_mean, 3),
        "per_sample_generation_seconds": [round(t, 3) for t in per_sample_seconds],
        "cost_total": round(cost_total, 6),
        "cost_mean": round(cost_mean, 6),
        "per_sample_cost": [round(c, 6) for c in per_sample_cost],
        "application": _level_to_dict(metrics.application, ks),
        "test": _level_to_dict(metrics.test, ks),
        "per_sample_app_passed": [s.app_passed for s in samples],
        "per_criterion_counts": _criterion_counts(samples, criteria),
        "criteria_universe": [c.abbr or c.name for c in criteria],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    csv_path = results_dir / "passk_summary.csv"
    # The summary CSV is shared across projects; serialize appends so parallel
    # workers (cli --workers N) cannot interleave/corrupt rows.
    with _CSV_LOCK, csv_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
        if f.tell() == 0:
            writer.writeheader()
        for level_name, level in (
            ("application", metrics.application),
            ("test", metrics.test),
        ):
            for k in ks:
                writer.writerow(
                    {
                        "run_id": metrics.run_id,
                        "project": metrics.project,
                        "num_samples": metrics.num_samples,
                        "level": level_name,
                        "k": k,
                        "pass_at_k": round(level.pass_at_k[k], 6),
                        "pass_hat_k": round(level.pass_hat_k[k], 6),
                        "num_passing_samples": round(level.num_passing_samples, 4),
                        "generation_seconds": round(generation_seconds_total, 3),
                        "cost": round(cost_total, 6),
                        "timestamp": metrics.timestamp,
                    }
                )
    return {"json": json_path, "csv": csv_path}


# --- orchestration -----------------------------------------------------------


def _default_testcases_path(projects_dir: Path, title: str) -> Path:
    return projects_dir / title / "merode_application" / f"{title}_testcases.html"


def _print_metrics_summary(metrics: ProjectMetrics) -> None:
    print(f"\n=== pass@k / pass^k for {metrics.project} ({metrics.run_id}) ===")
    print(f"    samples: {metrics.num_samples}")
    for name, level in (("application", metrics.application), ("test", metrics.test)):
        cells = " | ".join(
            f"pass@{k}={level.pass_at_k[k]:.3f} pass^{k}={level.pass_hat_k[k]:.3f}"
            for k in metrics.ks
        )
        print(f"    {name:<12}: {cells}")


def evaluate_project(
    title: str,
    desc: str,
    num_samples: int = 5,
    ks: Sequence[int] = (1, 3),
    run_fn: Callable[..., float] = None,  # type: ignore[assignment]
    testcases_path: Optional[str | Path] = None,
    projects_dir: str | Path = "projects",
    run_root: str | Path = "run",
    results_dir: str | Path = "results",
    max_total_cost: float = DEFAULT_MAX_TOTAL_COST,
    resume_run_id: Optional[str] = None,
    create_frontend: bool = False,
    clock: Callable[[], float] = time.time,
    enable_telemetry: bool = False,
    **run_kwargs,
) -> ProjectMetrics:
    """Run ``num_samples`` fully isolated generations and aggregate the metrics.

    ``run_fn`` defaults to :func:`src.agent.run` and is injected in tests. Each
    sample writes only to its own ``run_dir``; failed/over-budget samples
    contribute a failing result so the ``(n, c)`` math stays honest.

    If a run exhausts ``max_total_cost`` it stops early but leaves completed
    samples on disk. Re-invoke with ``resume_run_id=<run_id>`` after a recharge
    to reuse that run's directory: samples that already have a valid
    ``report.json`` are reused for free and only the missing ones are generated.
    """
    # Must run before openhands is imported (it inits Laminar at import time).
    if not enable_telemetry:
        from src.telemetry import disable_telemetry

        disable_telemetry()

    if run_fn is None:
        from src.agent import run as run_fn  # lazy import: avoids LLM deps in tests
    from src.prompt import Prompt

    projects_dir = Path(projects_dir)
    tc_path = Path(testcases_path) if testcases_path else _default_testcases_path(
        projects_dir, title
    )
    try:
        criteria = parse_criteria(tc_path)
    except FileNotFoundError:
        logger.warning("testcases.html not found at %s; test-level universe empty", tc_path)
        criteria = ()

    resuming = resume_run_id is not None
    run_id = resume_run_id or build_run_id(title)
    prompt = Prompt(title=title, desc=desc)

    print(f"\n########## pass@k evaluation: {title} ##########")
    print(f"run_id           : {run_id}{'  (RESUMING)' if resuming else ''}")
    print(f"requested samples: {num_samples}   k in {tuple(ks)}")
    print(f"test universe    : {len(criteria)} criteria from {tc_path.name}")
    print(f"frontend         : {'generated' if create_frontend else 'SKIPPED (not scored)'}")
    print(f"telemetry        : {'enabled' if enable_telemetry else 'DISABLED'}")
    print(f"cost cap         : ${max_total_cost:.2f} (this session)")

    samples: list[SampleResult] = []
    per_sample_seconds: list[float] = []
    per_sample_cost: list[float] = []
    accumulated_cost = 0.0
    for i in range(num_samples):
        run_dir = Path(run_root) / title / run_id / f"sample_{i}"
        report_path = run_dir / "test" / "report.json"

        # Resume / idempotency: inspect what already exists on disk and only
        # fill the missing stages (a valid report -> reuse the whole sample;
        # an existing backend -> regenerate just the test; etc.).
        plan = plan_sample_stages(run_dir, create_frontend=create_frontend)
        if plan.reuse:
            existing = parse_report(report_path)
            verdict = "PASS" if existing.app_passed else "FAIL"
            print(
                f"[{title}] Sample {i + 1}/{num_samples} REUSED (already on disk) "
                f"| app={verdict} ({existing.passed}/{existing.total} cases)"
            )
            samples.append(existing)
            per_sample_seconds.append(0.0)  # not generated this run
            per_sample_cost.append(0.0)
            continue

        if accumulated_cost >= max_total_cost:
            print(
                f"[{title}] Sample {i + 1}/{num_samples} SKIPPED — cost cap "
                f"${max_total_cost:.2f} reached. Recharge and resume with "
                f"resume_run_id={run_id} (counts as a failing sample for now)"
            )
            samples.append(parse_report(report_path))  # missing/failing result
            per_sample_seconds.append(0.0)
            per_sample_cost.append(0.0)
            continue

        stages = [s for s, on in (("backend", plan.create_backend),
                                  ("frontend", plan.create_frontend),
                                  ("test", plan.create_test)) if on]
        reused_note = " (backend reused)" if plan.backend_present and not plan.create_backend else ""
        print(
            f"\n[{title}] Sample {i + 1}/{num_samples} starting — "
            f"filling: {'+'.join(stages)}{reused_note} — isolated dir: {run_dir}"
        )
        start = clock()
        try:
            cost = run_fn(
                prompt, run_dir=run_dir,
                create_backend=plan.create_backend,
                create_frontend=plan.create_frontend,
                create_test=plan.create_test,
                **run_kwargs,
            )
        except Exception as exc:  # a crashed generation is a failing sample
            logger.exception("Sample %d/%d crashed: %s", i + 1, num_samples, exc)
            print(f"[{title}] Sample {i + 1}/{num_samples} CRASHED: {exc}")
            samples.append(parse_report(report_path))
            per_sample_seconds.append(clock() - start)
            per_sample_cost.append(0.0)
            continue

        elapsed = clock() - start
        sample_cost = float(cost or 0.0)
        accumulated_cost += sample_cost
        result = parse_report(report_path)
        samples.append(result)
        per_sample_seconds.append(elapsed)
        per_sample_cost.append(sample_cost)
        verdict = "PASS" if result.app_passed else "FAIL"
        print(
            f"[{title}] Sample {i + 1}/{num_samples} done in {elapsed:.1f}s | "
            f"cost ${float(cost or 0.0):.4f} | app={verdict} "
            f"({result.passed}/{result.total} cases) | "
            f"accumulated ${accumulated_cost:.4f}/${max_total_cost:.2f}"
        )

    generation_seconds_total = sum(per_sample_seconds)
    print(f"\n[{title}] Aggregating metrics over {len(samples)} samples...")
    metrics = aggregate_metrics(title, run_id, samples, criteria, ks)
    paths = save_metrics(
        metrics, samples, criteria, results_dir=results_dir,
        generation_seconds_total=generation_seconds_total,
        per_sample_seconds=per_sample_seconds,
        cost_total=accumulated_cost,
        per_sample_cost=per_sample_cost,
    )
    _print_metrics_summary(metrics)
    print(
        f"[{title}] Generation time: {generation_seconds_total:.1f}s total over "
        f"{num_samples} samples"
    )
    print(f"[{title}] Cost: ${accumulated_cost:.4f} total this run")
    print(f"[{title}] Wrote {paths['json']}")
    print(f"[{title}] Appended summary rows to {paths['csv']}")
    return metrics
