"""Parse the canonical criterion universe from a project's ``testcases.html``.

The test-level pass@k / pass^k universe is fixed per project by the Tescav
``{title}_testcases.html`` report, **not** by what any sample happens to emit.
Each MERODE coverage criterion is rendered as ``<b>Full Name (ABBR)</b>`` inside
the document (e.g. ``<b>All-Transitions (AT)</b>``); those pairs are the units.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import FrozenSet, Tuple

__all__ = ["Criterion", "normalize", "parse_criteria"]

# Matches "<b>All-Transitions (AT)</b>" -> ("All-Transitions", "AT").
_CRITERION_RE = re.compile(r"<b>\s*([^<(]+?)\s*\(([A-Z]{2,6})\)\s*</b>")


def normalize(text: str) -> str:
    """Lowercase and drop every non-alphanumeric character."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


@dataclass(frozen=True)
class Criterion:
    """One canonical coverage criterion: a full ``name`` and short ``abbr``."""

    name: str
    abbr: str

    @property
    def key(self) -> str:
        """Stable identity for the criterion (normalized abbr, else name)."""
        return normalize(self.abbr) if self.abbr else normalize(self.name)

    @property
    def match_keys(self) -> FrozenSet[str]:
        """Normalized tokens a sample report might use to name this criterion."""
        return frozenset(k for k in (normalize(self.abbr), normalize(self.name)) if k)


def parse_criteria(path: str | Path) -> Tuple[Criterion, ...]:
    """Return the ordered, de-duplicated criteria declared in ``testcases.html``.

    Raises ``FileNotFoundError`` if the report is absent.
    """
    text = Path(path).read_text(encoding="utf-8")
    seen: set[str] = set()
    criteria: list[Criterion] = []
    for name, abbr in _CRITERION_RE.findall(text):
        crit = Criterion(name=name.strip(), abbr=abbr.strip())
        if crit.key in seen:
            continue
        seen.add(crit.key)
        criteria.append(crit)
    return tuple(criteria)
