"""Command-line front end for pass@k / pass^k evaluation.

Examples::

    # One project, default n=5, k in {1, 3}
    python -m src.passk.cli --project easybank --num-samples 5 --k 1 3

    # All non-skipped projects
    python -m src.passk.cli --all --num-samples 5

    # Resume a run that hit the cost cap, after recharging
    python -m src.passk.cli --project easybank --resume easybank_20260630-120000
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from .evaluation import DEFAULT_MAX_TOTAL_COST, evaluate_project, latest_run_id

logger = logging.getLogger(__name__)

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.passk.cli",
        description="Compute pass@k / pass^k for ARTHUR-generated projects.",
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--project", help="Evaluate a single project by name.")
    target.add_argument(
        "--all", action="store_true", help="Evaluate every non-skipped project."
    )
    parser.add_argument(
        "--num-samples", type=int, default=5, help="Independent samples per project."
    )
    parser.add_argument(
        "--num-samples-new", type=int, default=None,
        help="With --resume-all: samples for projects with no prior run (the "
        "'missing' applications). Defaults to --num-samples.",
    )
    parser.add_argument(
        "--k", type=int, nargs="+", default=[1, 3], help="k values (default: 1 3)."
    )
    parser.add_argument(
        "--resume",
        default=None,
        help="Resume a prior run_id (only valid with --project), reusing completed "
        "samples after a recharge.",
    )
    parser.add_argument(
        "--resume-all",
        action="store_true",
        help="With --all: resume each project's most recent run_id, filling only "
        "the missing stages (backend/test) of incomplete samples.",
    )
    parser.add_argument(
        "--skip", nargs="*", default=[], help="Project names to skip with --all."
    )
    parser.add_argument("--projects-dir", default="projects")
    parser.add_argument("--run-root", default="run")
    parser.add_argument("--results-dir", default="results")
    parser.add_argument(
        "--max-total-cost", type=float, default=DEFAULT_MAX_TOTAL_COST,
        help="Per-session USD cost cap; exceeding it stops early (resume later).",
    )
    parser.add_argument(
        "--single-agent", action="store_true",
        help="Disable multi-agent delegation in generation.",
    )
    parser.add_argument(
        "--workers", type=int, default=1,
        help="Evaluate up to N projects in parallel (default 1). Samples within "
        "a project stay sequential (test depends on backend).",
    )
    parser.add_argument(
        "--with-frontend", action="store_true",
        help="Also generate the frontend (off by default; it is never scored).",
    )
    parser.add_argument(
        "--with-telemetry", action="store_true",
        help="Keep Laminar/OTEL telemetry on (off by default for eval runs).",
    )
    return parser


def _resolve_titles(args: argparse.Namespace, projects_dir: Path) -> List[str]:
    if args.project:
        return [args.project]
    titles = []
    for child in sorted(projects_dir.iterdir()):
        if not child.is_dir() or child.name in args.skip:
            continue
        if (child / "desc.txt").exists():
            titles.append(child.name)
        else:
            print(f"Skipping {child.name}: no desc.txt")
    return titles


def main(
    argv: Optional[Sequence[str]] = None,
    evaluate: Callable[..., object] = evaluate_project,
) -> int:
    args = build_parser().parse_args(argv)
    if args.resume and args.all:
        build_parser().error("--resume cannot be combined with --all")
    if args.resume_all and not args.all:
        build_parser().error("--resume-all requires --all")

    projects_dir = Path(args.projects_dir)
    if not projects_dir.exists():
        print(f"Projects directory not found: {projects_dir}")
        return 1

    titles = _resolve_titles(args, projects_dir)
    if not titles:
        print("No projects to evaluate.")
        return 0

    use_multi_agent = not args.single_agent

    def _run_one(title: str) -> None:
        desc_file = projects_dir / title / "desc.txt"
        if not desc_file.exists():
            print(f"Skipping {title}: desc.txt not found at {desc_file}")
            return
        desc = desc_file.read_text(encoding="utf-8")
        if args.project:
            resume_run_id = args.resume
        elif args.resume_all:
            resume_run_id = latest_run_id(args.run_root, title)
        else:
            resume_run_id = None
        # A "missing" application (no prior run under --resume-all) may use a
        # smaller sample budget than projects we are resuming.
        num_samples = args.num_samples
        if args.resume_all and resume_run_id is None and args.num_samples_new is not None:
            num_samples = args.num_samples_new
        try:
            evaluate(
                title=title,
                desc=desc,
                num_samples=num_samples,
                ks=tuple(args.k),
                resume_run_id=resume_run_id,
                projects_dir=str(projects_dir),
                run_root=args.run_root,
                results_dir=args.results_dir,
                max_total_cost=args.max_total_cost,
                create_frontend=args.with_frontend,
                enable_telemetry=args.with_telemetry,
                use_multi_agent=use_multi_agent,
            )
        except Exception:  # one project failing must not kill the others
            logger.exception("Project %s failed", title)

    workers = max(1, args.workers)
    if workers == 1 or len(titles) == 1:
        for title in titles:
            _run_one(title)
    else:
        # Projects are independent (isolated run_dir / results files); the only
        # shared writable artifact is passk_summary.csv, guarded by a lock in
        # save_metrics. run() is I/O-bound on the LLM API, so threads suffice.
        from concurrent.futures import ThreadPoolExecutor

        print(f"Running {len(titles)} projects with up to {workers} parallel workers")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_run_one, titles))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(main())
