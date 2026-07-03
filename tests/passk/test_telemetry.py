"""Tests for disabling Laminar/OTEL telemetry during the eval run."""

from src.telemetry import TELEMETRY_ENV_VARS, disable_telemetry


def test_clears_set_telemetry_vars_to_empty():
    env = {
        "LMNR_PROJECT_API_KEY": "secret",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://collector:4317",
        "UNRELATED": "keep-me",
    }
    cleared = disable_telemetry(env=env)
    assert "LMNR_PROJECT_API_KEY" in cleared
    assert "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT" in cleared
    # set to empty (not deleted) so dotenv(override=False) cannot repopulate them
    assert env["LMNR_PROJECT_API_KEY"] == ""
    assert env["OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"] == ""
    assert env["UNRELATED"] == "keep-me"


def test_only_reports_vars_that_were_actually_set():
    env = {"LMNR_PROJECT_API_KEY": "secret"}  # others absent
    cleared = disable_telemetry(env=env)
    assert cleared == ["LMNR_PROJECT_API_KEY"]


def test_noop_when_nothing_set():
    env = {}
    assert disable_telemetry(env=env) == []
    assert env == {}


def test_empty_value_is_left_untouched():
    env = {"LMNR_PROJECT_API_KEY": ""}
    assert disable_telemetry(env=env) == []  # already falsy -> nothing to clear


def test_covers_observability_gate_keys():
    # the keys should_enable_observability() checks must all be clearable
    for key in (
        "LMNR_PROJECT_API_KEY",
        "OTEL_ENDPOINT",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        "OTEL_EXPORTER_OTLP_ENDPOINT",
    ):
        assert key in TELEMETRY_ENV_VARS
