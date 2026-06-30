"""Tolerant parser for a sample's ``report.json``.

The canonical schema (see the design doc) is::

    {
      "project": "easybank",
      "summary": {"total": 42, "passed": 37},
      "criteria": [
        {"name": "allTransitions",
         "test_cases": [{"id": "allTransitions::open_account", "passed": true}]}
      ]
    }

The parser also tolerates looser/legacy shapes (a flat ``test_cases`` or
``results`` list, or a top-level array). A missing or unparseable report
yields an empty, failing :class:`SampleResult`.
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Tuple

from .testcases import normalize

logger = logging.getLogger(__name__)

__all__ = ["SampleResult", "parse_report"]


@dataclass(frozen=True)
class SampleResult:
    """Normalized result of a single generated sample.

    ``test_cases`` maps a stable test-case id to whether it passed in this
    sample. ``app_passed`` is the application-level verdict: every test case
    green and at least one test case present.
    """

    test_cases: Mapping[str, bool] = field(default_factory=dict)
    criteria: Mapping[str, bool] = field(default_factory=dict)
    total: int = 0
    passed: int = 0
    app_passed: bool = False
    valid: bool = False


def _failing() -> SampleResult:
    return SampleResult(
        test_cases={}, criteria={}, total=0, passed=0, app_passed=False, valid=False
    )


def _case_id(case: Mapping[str, Any]) -> str | None:
    raw = case.get("id", case.get("name"))
    if raw is None:
        return None
    return str(raw)


def _iter_cases(data: Any) -> Iterable[Mapping[str, Any]]:
    """Yield raw test-case dicts from any of the supported shapes."""
    if isinstance(data, list):
        yield from (c for c in data if isinstance(c, Mapping))
        return
    if not isinstance(data, Mapping):
        return
    if isinstance(data.get("criteria"), list):
        for crit in data["criteria"]:
            if isinstance(crit, Mapping):
                for case in crit.get("test_cases", []) or []:
                    if isinstance(case, Mapping):
                        yield case
        return
    for key in ("test_cases", "results"):
        if isinstance(data.get(key), list):
            yield from (c for c in data[key] if isinstance(c, Mapping))
            return


def _collect_cases(data: Any) -> dict[str, bool]:
    cases: dict[str, bool] = {}
    for case in _iter_cases(data):
        cid = _case_id(case)
        if cid is None:
            continue
        cases[cid] = bool(case.get("passed", False))
    return cases


def _collect_criteria(data: Any) -> dict[str, bool]:
    """Map normalized criterion tokens (abbr and full name) to pass status.

    A criterion passes iff it declares at least one case and all are green.
    Only the canonical grouped schema carries criteria; looser shapes yield {}.
    """
    if not isinstance(data, Mapping) or not isinstance(data.get("criteria"), list):
        return {}
    status: dict[str, bool] = {}
    for crit in data["criteria"]:
        if not isinstance(crit, Mapping):
            continue
        cases = [c for c in (crit.get("test_cases") or []) if isinstance(c, Mapping)]
        passed = bool(cases) and all(bool(c.get("passed", False)) for c in cases)
        for token in (crit.get("abbr"), crit.get("name")):
            if token:
                status[normalize(str(token))] = passed
    return status


def _summary(data: Any, cases: Mapping[str, bool]) -> Tuple[int, int]:
    """Return (total, passed), preferring an explicit ``summary`` block."""
    if isinstance(data, Mapping) and isinstance(data.get("summary"), Mapping):
        summary = data["summary"]
        try:
            return int(summary["total"]), int(summary["passed"])
        except (KeyError, TypeError, ValueError):
            logger.warning("Malformed summary block; deriving from test cases")
    total = len(cases)
    passed = sum(1 for ok in cases.values() if ok)
    return total, passed


def parse_report(path: str | Path) -> SampleResult:
    """Parse ``report.json`` at ``path`` into a normalized :class:`SampleResult`.

    Never raises: a missing file or malformed JSON returns a failing result.
    """
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError) as exc:
        logger.warning("report.json not found at %s (%s)", p, exc)
        return _failing()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("report.json at %s is not valid JSON: %s", p, exc)
        return _failing()

    cases = _collect_cases(data)
    criteria = _collect_criteria(data)
    total, passed = _summary(data, cases)
    app_passed = total > 0 and passed == total
    return SampleResult(
        test_cases=cases,
        criteria=criteria,
        total=total,
        passed=passed,
        app_passed=app_passed,
        valid=True,
    )
