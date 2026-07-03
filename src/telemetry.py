"""Disable Laminar / OpenTelemetry telemetry for a run.

OpenHands enables observability whenever any of a handful of env vars is set
(``LMNR_PROJECT_API_KEY``, ``OTEL_*``) — and it calls ``maybe_init_laminar()``
at *import time* of ``openhands.sdk.agent``. To skip telemetry we must clear
those vars **before** openhands is imported, and set them to empty strings (not
delete) so a later ``load_dotenv(override=False)`` cannot repopulate them from
``.env``.
"""

import logging
import os
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

__all__ = ["TELEMETRY_ENV_VARS", "disable_telemetry"]

# Superset of the keys should_enable_observability() inspects, plus the common
# OTEL exporter knobs, so no exporter path stays active.
TELEMETRY_ENV_VARS = (
    "LMNR_PROJECT_API_KEY",
    "OTEL_ENDPOINT",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER",
)


def disable_telemetry(env: Optional[Dict[str, str]] = None) -> List[str]:
    """Blank out telemetry env vars in ``env`` (defaults to ``os.environ``).

    Returns the list of vars that were actually set (truthy) and got cleared.
    Empty/absent vars are left untouched.
    """
    target = os.environ if env is None else env
    cleared: List[str] = []
    for key in TELEMETRY_ENV_VARS:
        if target.get(key):
            target[key] = ""
            cleared.append(key)
    if cleared:
        logger.info("Telemetry disabled; cleared: %s", ", ".join(cleared))
    return cleared
