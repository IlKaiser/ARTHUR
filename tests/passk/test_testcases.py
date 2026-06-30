"""Tests for parsing the canonical criterion universe from testcases.html."""

from pathlib import Path

import pytest

from src.passk.testcases import Criterion, normalize, parse_criteria

REAL_HTML = Path("projects/easybank/merode_application/easybank_testcases.html")

MINI_HTML = """<html><head></head><body><h1>Tescav Test Cases for demo</h1>
<h2>Create Objects</h2>
<html>The <b>Create Objects (CO)</b> criterion checks ...</html>
<hr>
<h2>All-transitions</h2>
<html><p>The <b>All-Transitions (AT)</b> criterion checks ...</p></html>
<hr>
<h2>All-states</h2>
<html><p>The <b>All-States (AS)</b> criterion checks ...</p></html>
<hr>
</body></html>"""


def _write(tmp_path, text):
    p = tmp_path / "demo_testcases.html"
    p.write_text(text, encoding="utf-8")
    return p


def test_normalize_strips_case_and_punctuation():
    assert normalize("All-Transitions") == "alltransitions"
    assert normalize("AT") == "at"
    assert normalize("Association-End-Multiplicity") == "associationendmultiplicity"


def test_parse_returns_criteria_with_name_and_abbr(tmp_path):
    crits = parse_criteria(_write(tmp_path, MINI_HTML))
    assert all(isinstance(c, Criterion) for c in crits)
    abbrs = [c.abbr for c in crits]
    assert abbrs == ["CO", "AT", "AS"]
    # h1 title must not be picked up as a criterion
    assert all("Tescav" not in c.name for c in crits)


def test_criterion_key_prefers_abbr(tmp_path):
    crits = parse_criteria(_write(tmp_path, MINI_HTML))
    by_abbr = {c.abbr: c for c in crits}
    assert by_abbr["AT"].key == "at"


def test_criterion_match_keys_include_name_and_abbr(tmp_path):
    crits = parse_criteria(_write(tmp_path, MINI_HTML))
    at = next(c for c in crits if c.abbr == "AT")
    # a sample may report the criterion by either its full name or its abbr
    assert "at" in at.match_keys
    assert "alltransitions" in at.match_keys


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        parse_criteria(tmp_path / "nope.html")


def test_no_duplicate_criteria(tmp_path):
    crits = parse_criteria(_write(tmp_path, MINI_HTML))
    keys = [c.key for c in crits]
    assert len(keys) == len(set(keys))


@pytest.mark.skipif(not REAL_HTML.exists(), reason="easybank fixture absent")
def test_real_easybank_has_expected_criteria():
    crits = parse_criteria(REAL_HTML)
    abbrs = {c.abbr for c in crits}
    # the standard MERODE / Tescav coverage criteria
    expected = {"CO", "EO", "AT", "ALFP", "AOLP", "AS", "AEM", "GEN", "TP", "AL", "AM"}
    assert expected.issubset(abbrs)
