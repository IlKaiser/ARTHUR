# pass@k / pass^k Evaluation for ARTHUR — Design

**Date:** 2026-06-30
**Status:** Implemented (TDD, 70 tests). Branch: `feat/passk-metrics`

> **Implementation notes (deltas from the original design):**
> 1. **Test-level universe is criterion-level, parsed from `testcases.html`.**
>    Per a clarification, the canonical test units are the MERODE/Tescav
>    coverage *criteria* declared in each project's
>    `{title}_testcases.html` (`<b>Name (ABBR)</b>` headers: CO, EO, AT, AS,
>    …) — **not** the union of ids across samples. A criterion passes in a
>    sample iff all of that criterion's test cases are green. New module
>    `src/passk/testcases.py` extracts the universe; missing/crashed samples
>    fail every criterion. (Supersedes §2 "union" wording.)
> 2. **Runs are resumable after a recharge.** When the per-session cost cap is
>    hit, completed samples stay on disk; re-invoking with
>    `--resume <run_id>` reuses samples that already have a valid
>    `report.json` (no re-spend) and only generates the missing ones.
> 3. **Progress reporting.** `evaluate_project` prints per-sample/per-stage
>    progress (start, isolated dir, time, cost, app verdict, accumulated vs
>    cap) and a final per-level metrics table.
> 4. The standardized `report.json` schema gained an `abbr` field per
>    criterion so samples align to the canonical universe robustly.

## 1. Goal

Add proper `pass@k` and `pass^k` metrics for `k ∈ {1, 3}` to ARTHUR. The system
generates the full architecture (backend + frontend + test suite) for a project
multiple times, then scores those samples at two granularities:

- **Application level** — the whole generated app, treated as one unit.
- **Test level** — each individual test case, aggregated across the suite.

Results of each evaluation run must be saved so that they never influence the
outcome of a later run (full sample isolation + append-only result storage).

## 2. Metric definitions

Given `n` independent samples of a project and `c` of them "passing":

- **pass@k** — probability that ≥1 of `k` randomly drawn samples passes.
  Unbiased estimator (Chen et al., 2021, "Evaluating Large Language Models
  Trained on Code"):

  ```
  pass@k = 1 - C(n - c, k) / C(n, k)        (=> 1.0 when n - c < k)
  ```

- **pass^k** — probability that *all* `k` randomly drawn samples pass
  (reliability / consistency):

  ```
  pass^k = C(c, k) / C(n, k)                 (=> 0.0 when c < k)
  ```

Both are computed with numerically stable product forms, not raw factorials.

Sanity invariant: for `k = 1`, `pass@1 == pass^1 == c / n`. A unit test asserts this.

### Two granularities (both from each sample's `report.json`)

- **Application level.** A sample passes iff **all of its test cases pass**
  (`summary.passed == summary.total` and `total > 0`). `c_app` = number of
  samples that fully pass. Compute `pass@k` / `pass^k` over `(n, c_app)`.
- **Test level.** The unit of success is an individual test case. The test-case
  universe is the union of test-case ids across all `n` samples. For each test
  case `t`, `c_t` = number of samples in which `t` was green. Compute
  `pass@k` / `pass^k` per test case over `(n, c_t)`, then **average across all
  test cases** to obtain the test-level metric.

### Failure handling

A sample whose generation crashes, or that emits a missing / unparseable
`report.json`, contributes:
- application level: **fail** (not all test cases pass), and
- test level: **fail for every test case** in the universe.

## 3. Isolation — the "do not influence following runs" requirement

### Root cause

`src/prompt.py` hardcodes the output dir as `run/{title}`, so every run
overwrites the previous one. Additionally `TEST_PROMPT` points the test agent at
`projects/{title}/backend`, while the backend is actually generated into
`run/{title}/backend`; each sample's tests must run against *that sample's own*
backend.

### Approach (chosen): parameterize the output dir

- Add an optional `run_dir` argument to `Prompt` (default `run/{title}`,
  preserving current behavior) and thread `{run_dir}` through all templates that
  reference the output location.
- Fix `TEST_PROMPT` to reference `{run_dir}/backend`.
- Add an optional `run_dir` argument to `src.agent.run()`, defaulting to
  `run/{title}`, threaded into the `Prompt`.
- The evaluator calls `run(prompt, run_dir=...)` `n` times with
  `run/{title}/{run_id}/sample_{i}/`.
- Inputs under `projects/` stay **read-only**; each sample writes only to its own
  dir and never reads another sample's output → true independence.

`app.py` and `src/main.py` keep calling `run()` without `run_dir` and are
unaffected.

### Rejected alternatives

- **Per-sample `chdir` / temp working tree** — fragile; `Conversation` uses
  `cwd` and templates read relative `projects/` paths.
- **Post-hoc snapshotting** — generation still overwrites `run/{title}`
  mid-flight, so a sample could read stale prior output.

## 4. Standardized `report.json` schema

To align test cases across samples reliably, pin the schema the test agent must
emit (update `TEST_PROMPT`):

```json
{
  "project": "easybank",
  "summary": { "total": 42, "passed": 37 },
  "criteria": [
    {
      "name": "allTransitions",
      "test_cases": [
        { "id": "allTransitions::open_account", "passed": true }
      ]
    }
  ]
}
```

- Test cases are aligned across samples by stable `id` (`"<criterion>::<case>"`).
- The parser remains tolerant of older/looser reports (derives `summary` from
  counting `test_cases` when absent; falls back to a flat list of results).

## 5. Code layout

```
src/passk/
├── __init__.py        # __all__ public API
├── metrics.py         # pure math: pass_at_k(n,c,k), pass_hat_k(n,c,k) + frozen dataclasses
├── report.py          # parse report.json -> normalized SampleResult
├── evaluation.py      # orchestrate n isolated samples, aggregate, save
└── cli.py             # argparse entry point
```

- `metrics.py` — pure functions + `@dataclass(frozen=True)` result types
  (`LevelMetrics`, `ProjectMetrics`). No I/O.
- `report.py` — `SampleResult` dataclass + `parse_report(path) -> SampleResult`,
  tolerant of schema variation; missing/invalid → empty failing result.
- `evaluation.py` — `evaluate_project(title, desc, num_samples, ks, ...)`:
  builds `run_id`, runs `n` isolated samples, parses reports, aggregates app- and
  test-level metrics, persists results. Honors a `MAX_TOTAL_COST` cap like
  `main.py`.
- `cli.py` — argparse front end.

`src/prompt.py` and `src/agent.py` gain the backward-compatible `run_dir` param.

All files target the 200–400 line guidance; split further if any grows past it.

## 6. Result storage (append-only, never overwrites)

Each invocation gets a unique `run_id = {project}_{YYYYMMDD-HHMMSS}`:

- Generation artifacts → `run/{project}/{run_id}/sample_{i}/`
- Full metrics JSON → `results/{project}/{run_id}.json` (per-sample booleans,
  per-test-case counts, and all aggregated metrics)
- One appended row per `(run_id, project, level, k)` → `results/passk_summary.csv`
  (columns: `run_id, project, num_samples, level, k, pass_at_k, pass_hat_k,
  num_passing_samples, timestamp`)

A new `run_id` per invocation guarantees a later eval cannot clobber an earlier
one's numbers. `results/` is added to `.gitignore` if generated artifacts should
not be tracked (decision deferred to plan; default: ignore the per-run artifacts,
keep the CSV summary trackable).

## 7. How to run

```bash
# Single project, default n=5, k in {1,3}
python -m src.passk.cli --project easybank --num-samples 5 --k 1 3

# All non-skipped projects
python -m src.passk.cli --all --num-samples 5
```

Prints a per-project table (application-level and test-level
`pass@1 / pass@3 / pass^1 / pass^3`) and writes the JSON + CSV described above.

## 8. Testing

- `metrics.py` unit tests: known closed-form values; `pass@1 == pass^1 == c/n`;
  boundary cases (`c = 0`, `c = n`, `n - c < k`, `c < k`).
- `report.py` unit tests: canonical schema, loose/legacy schema, missing file,
  malformed JSON → failing `SampleResult`.
- `evaluation.py` aggregation test with synthetic per-sample reports (no real LLM
  calls): verify app-level and test-level aggregation and CSV/JSON output.
- Isolation test: two synthetic eval runs produce distinct `run_id` dirs and the
  second does not mutate the first's `results/...json`.

## 9. Cost note

`n = 5` full generations per project is ≈ 5× the current per-project cost/time.
The runner respects a configurable `MAX_TOTAL_COST` cap and logs per-sample cost.

## 10. Out of scope

- Streamlit (`app.py`) integration — the chosen granularity answer was "two eval
  granularities", not "two integration points". `run()` stays backward compatible
  so the app is unaffected, but no pass@k UI is added.
- Changing the agent models or generation prompts beyond the `run_dir`
  parameterization and the `report.json` schema standardization.
