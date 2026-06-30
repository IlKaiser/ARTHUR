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


def test_parser_workers_default_and_custom():
    assert build_parser().parse_args(["--all"]).workers == 1
    assert build_parser().parse_args(["--all", "--workers", "8"]).workers == 8


def test_main_workers_evaluates_all_titles_concurrently(tmp_path):
    import threading

    names = [f"p{i}" for i in range(8)]
    pdir = _make_projects(tmp_path, names)
    seen = []
    lock = threading.Lock()

    def fake_eval(**k):
        with lock:
            seen.append(k["title"])

    rc = main(["--all", "--workers", "8", "--projects-dir", str(pdir)], evaluate=fake_eval)
    assert rc == 0
    assert sorted(seen) == sorted(names)


def test_main_workers_one_is_sequential(tmp_path):
    names = ["a", "b"]
    pdir = _make_projects(tmp_path, names)
    seen = []
    main(["--all", "--workers", "1", "--projects-dir", str(pdir)],
         evaluate=lambda **k: seen.append(k["title"]))
    assert seen == ["a", "b"]  # sorted order, sequential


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


def test_main_resume_all_resumes_latest_run_id_per_project(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    run_root = tmp_path / "run"
    for rid in ("easybank_20260101-000000", "easybank_20260201-120000"):
        (run_root / "easybank" / rid / "sample_0").mkdir(parents=True)
    calls = []
    main(
        ["--all", "--resume-all", "--projects-dir", str(pdir),
         "--run-root", str(run_root)],
        evaluate=lambda **k: calls.append(k),
    )
    assert calls[0]["resume_run_id"] == "easybank_20260201-120000"


def test_resume_all_uses_num_samples_new_for_fresh_projects(tmp_path):
    pdir = _make_projects(tmp_path, ["existing", "fresh"])
    run_root = tmp_path / "run"
    (run_root / "existing" / "existing_20260101-000000" / "sample_0").mkdir(parents=True)
    ns = {}
    main(
        ["--all", "--resume-all", "--num-samples", "4", "--num-samples-new", "3",
         "--projects-dir", str(pdir), "--run-root", str(run_root)],
        evaluate=lambda **k: ns.__setitem__(k["title"], k["num_samples"]),
    )
    assert ns["existing"] == 4  # has a prior run_id -> resume at 4
    assert ns["fresh"] == 3     # never generated -> 3 targets


def test_num_samples_new_defaults_to_num_samples(tmp_path):
    pdir = _make_projects(tmp_path, ["fresh"])
    ns = {}
    main(
        ["--all", "--resume-all", "--num-samples", "5",
         "--projects-dir", str(pdir), "--run-root", str(tmp_path / "run")],
        evaluate=lambda **k: ns.__setitem__(k["title"], k["num_samples"]),
    )
    assert ns["fresh"] == 5  # no --num-samples-new -> falls back to --num-samples


def test_main_resume_all_fresh_when_no_prior_run(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    calls = []
    main(["--all", "--resume-all", "--projects-dir", str(pdir),
          "--run-root", str(tmp_path / "run")],
         evaluate=lambda **k: calls.append(k))
    assert calls[0]["resume_run_id"] is None  # nothing to resume -> fresh run_id


def test_main_resume_all_rejected_without_all(tmp_path):
    pdir = _make_projects(tmp_path, ["easybank"])
    with pytest.raises(SystemExit):
        main(["--project", "easybank", "--resume-all", "--projects-dir", str(pdir)],
             evaluate=lambda **k: None)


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
