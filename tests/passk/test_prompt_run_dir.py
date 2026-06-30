"""Tests for run_dir parameterization and the standardized test schema."""

from src.prompt import Prompt


def test_default_run_dir_preserves_legacy_path():
    p = Prompt(title="demo", desc="d")
    assert p.run_dir == "run/demo"
    assert "run/demo" in p.get_backend_from_description_prompt()
    assert "run/demo" in p.get_frontend_prompt()


def test_custom_run_dir_threads_into_output_locations():
    rd = "run/demo/demo_20260630-120000/sample_0"
    p = Prompt(title="demo", desc="d", run_dir=rd)
    for text in (
        p.get_backend_prompt(),
        p.get_backend_prompt_python(),
        p.get_backend_prompt_only_uml(),
        p.get_backend_from_description_prompt(),
        p.get_frontend_prompt(),
        p.get_test_prompt(),
    ):
        assert rd in text
    # the legacy default location must not leak in when a custom dir is set
    assert "run/demo/demo_2" in p.get_backend_prompt()
    assert p.get_backend_prompt().count("run/demo\n") == 0


def test_inputs_under_projects_stay_read_only():
    rd = "run/demo/r1/sample_0"
    p = Prompt(title="demo", desc="d", run_dir=rd)
    backend = p.get_backend_prompt()
    test = p.get_test_prompt()
    # DAO / testcases inputs still read from projects/<title>/...
    assert "projects/demo/merode_application/src/dao" in backend
    assert "projects/demo/merode_application/demo_testcases.html" in test


def test_test_prompt_targets_this_samples_backend_not_projects():
    rd = "run/demo/r1/sample_0"
    p = Prompt(title="demo", desc="d", run_dir=rd)
    test = p.get_test_prompt()
    # the original bug: tests pointed at projects/<title>/backend
    assert "projects/demo/backend" not in test
    assert f"{rd}/backend" in test


def test_test_prompt_pins_report_json_schema():
    p = Prompt(title="demo", desc="d")
    test = p.get_test_prompt()
    # standardized schema must be described so samples align across runs
    for token in ('"summary"', '"criteria"', '"abbr"', '"test_cases"', '"passed"'):
        assert token in test


def test_frontend_reads_backend_openapi_from_run_dir():
    rd = "run/demo/r1/sample_0"
    p = Prompt(title="demo", desc="d", run_dir=rd)
    assert f"{rd}/backend" in p.get_frontend_prompt()
