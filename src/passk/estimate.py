"""Best-effort cost estimation for runs that have no recorded cost.

Earlier runs predate cost persistence (and the litellm pricing registration),
so their actual spend was never captured. The only signal on disk is generation
time, so we estimate cost as ``generation_seconds * rate``.

The pipeline uses two models, so the rate is a stage-aware blend:
  * backend/frontend -> kimi-k2.7-code ($0.95 in / $0.19 cache / $4 out per MTok)
  * test suite       -> Claude Sonnet 4.6 ($3 in / $0.30 cache / $15 out per MTok)

Per-hour rates are anchored to a rough token model against observed stage times
(backend ~1000s, test ~1300s per easybank):
  * backend: ~$1.46 / ~1000s  => ~$5/hour   (kimi)
  * test:    ~$3.30 / ~1300s  => ~$9/hour   (Sonnet 4.6, output-heavy at $15/MTok)
The default blended rate weights those by the observed backend/test time split.
This is a rough proxy, clearly labelled, and never written where a measured
``cost_total`` exists.
"""

import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

__all__ = [
    "RATE_BACKEND_USD_PER_HOUR",
    "RATE_TEST_USD_PER_HOUR",
    "BACKEND_TIME_FRACTION",
    "DEFAULT_RATE_USD_PER_HOUR",
    "estimate_cost",
    "backfill_run_json",
]

# Per-stage $/generation-hour anchors (see module docstring for derivation).
RATE_BACKEND_USD_PER_HOUR = 5.0   # kimi-k2.7-code (backend/frontend)
RATE_TEST_USD_PER_HOUR = 9.0      # Claude Sonnet 4.6 (test stage)
# Observed share of generation time spent in backend vs test (easybank).
BACKEND_TIME_FRACTION = 0.43

# Blended rate applied to total generation time when stage split is unknown.
DEFAULT_RATE_USD_PER_HOUR = round(
    BACKEND_TIME_FRACTION * RATE_BACKEND_USD_PER_HOUR
    + (1.0 - BACKEND_TIME_FRACTION) * RATE_TEST_USD_PER_HOUR,
    2,
)

_NOTE = (
    "Best-effort estimate: generation_seconds * blended rate. Backend/frontend "
    "priced as kimi-k2.7-code, test stage as Claude Sonnet 4.6; NOT measured spend."
)


def estimate_cost(seconds: float, rate_per_hour: float = DEFAULT_RATE_USD_PER_HOUR) -> float:
    """Estimate USD cost from generation seconds at ``rate_per_hour``."""
    return (seconds / 3600.0) * rate_per_hour


def backfill_run_json(
    path: str | Path,
    rate_per_hour: float = DEFAULT_RATE_USD_PER_HOUR,
    seconds_override: Optional[float] = None,
) -> Optional[float]:
    """Add an ``estimated_cost_usd`` to a run JSON lacking measured cost.

    Returns the estimate, or ``None`` if the run already has a real
    ``cost_total`` (> 0) — in that case nothing is written. Idempotent: a prior
    estimate is recomputed in place rather than duplicated.

    ``seconds_override`` supplies a more complete generation time than the JSON
    holds (e.g. cumulative across resume sessions reconstructed from the CSV).
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if float(data.get("cost_total") or 0.0) > 0.0:
        return None

    seconds = (
        float(seconds_override)
        if seconds_override is not None
        else float(data.get("generation_seconds_total") or 0.0)
    )
    est = round(estimate_cost(seconds, rate_per_hour), 6)
    data["estimated_cost_usd"] = est
    data["cost_estimate_rate_per_hour"] = rate_per_hour
    data["cost_estimate_note"] = _NOTE
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return est
