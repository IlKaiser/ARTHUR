"""Tests for the pass@k argparse front end."""

import pytest

from src.passk.cli import build_parser, main


def _make_projects(tmp_path, names):
    pdir = tmp_path / "projects"
    for n in names:
        (pdir / n).mkdir(parents=True)
        (pdir / n / "desc.txt").write_text(f"desc of {n}", encoding="utf-8")
    return pdir


def test_parser_defaults():
    args = build_parser().parse_args(["--project", "easybank"])
    assert args.project == "easybank"
    assert args.num_samples == 5
    assert args.k == [1, 3]
    assert args.resume is None


def test_parser_custom_k_and_samples():
    args = build_parser().parse_args(
        ["--project", "p", "--num-samples", "8", "--k", "1", "2", "5"]
    )
    assert args.num_samples == 8
    assert args.k == [1, 2, 5]


def test_main_single_project_invokes_evaluate(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []

    def fake_eval(**kwargs):
        calls.append(kwargs)

    rc = main(
        ["--project", "easybank", "--num-samples", "2", "--k", "1", "3",
         "--projects-dir", str(pdir)],
        evaluate=fake_eval,
    )
    assert rc == 0
    assert len(calls) == 1
    c = calls[0]
    assert c["title"] == "easybank"
    assert c["desc"] == "desc of easybank"
    assert c["num_samples"] == 2
    assert tuple(c["ks"]) == (1, 3)
    assert c["resume_run_id"] is None


def test_main_all_iterates_projects_with_desc(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank", "gasstation"])
    # a stray non-project file must be ignored
    (pdir / "extract.py").write_text("x", encoding="utf-8")
    titles = []

    def fake_eval(**kwargs):
        titles.append(kwargs["title"])

    rc = main(["--all", "--projects-dir", str(pdir)], evaluate=fake_eval)
    assert rc == 0
    assert sorted(titles) == ["easybank", "gasstation"]


def test_main_all_honors_skip(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank", "gasstation"])
    titles = []

    def fake_eval(**kwargs):
        titles.append(kwargs["title"])

    main(["--all", "--skip", "gasstation", "--projects-dir", str(pdir)], evaluate=fake_eval)
    assert titles == ["easybank"]


def test_main_skips_frontend_by_default(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []
    main(["--project", "easybank", "--projects-dir", str(pdir)],
         evaluate=lambda **k: calls.append(k))
    assert calls[0]["create_frontend"] is False


def test_main_with_frontend_flag_enables_it(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []
    main(["--project", "easybank", "--with-frontend", "--projects-dir", str(pdir)],
         evaluate=lambda **k: calls.append(k))
    assert calls[0]["create_frontend"] is True


def test_main_disables_telemetry_by_default(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []
    main(["--project", "easybank", "--projects-dir", str(pdir)],
         evaluate=lambda **k: calls.append(k))
    assert calls[0]["enable_telemetry"] is False


def test_main_with_telemetry_flag_enables_it(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []
    main(["--project", "easybank", "--with-telemetry", "--projects-dir", str(pdir)],
         evaluate=lambda **k: calls.append(k))
    assert calls[0]["enable_telemetry"] is True


def test_main_resume_passes_run_id(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []

    def fake_eval(**kwargs):
        calls.append(kwargs)

    main(
        ["--project", "easybank", "--resume", "easybank_20260630-120000",
         "--projects-dir", str(pdir)],
        evaluate=fake_eval,
    )
    assert calls[0]["resume_run_id"] == "easybank_20260630-120000"


def test_main_requires_project_or_all(tmp_path):
    with pytest.raises(SystemExit):
        main(["--num-samples", "2"], evaluate=lambda **k: None)


def test_main_resume_with_all_is_rejected(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    with pytest.raises(SystemExit):
        main(["--all", "--resume", "x", "--projects-dir", str(pdir)], evaluate=lambda **k: None)


def test_main_missing_desc_is_skipped(tmp_path):
    pdir = tmp_path / "projects"
    (pdir / "noskel").mkdir(parents=True)  # no desc.txt
    calls = []
    rc = main(["--all", "--projects-dir", str(pdir)], evaluate=lambda **k: calls.append(k))
    assert rc == 0
    assert calls == []
