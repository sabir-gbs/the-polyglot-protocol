# Protocol Uplift Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run a pilot of a blinded, rerunnable benchmark that
measures how much The Polyglot Protocol helps a low-end model, ending in a
Markdown report.

**Architecture:** Extend the existing eval harness. New tasks use the current
task package format. Three new stdlib-only scripts add measurement, blinding
plus multi-model review, and the report. Harness changes add builder cost
accounting, edge-case counts, the full treatment bundle, and kept workspaces.

**Tech Stack:** Python 3.14 stdlib scripts (ruff, `mypy --strict`, pytest),
the `claude`, `codex` CLIs, and task toolchains: Python, Rust, gcc/g++ 16,
Node 26 + TypeScript.

**Spec:** `docs/workflow/archive/protocol-uplift-benchmark-design.md` (read it first).

## Global Constraints

- Scripts are stdlib-only Python, kebab-case file names under `scripts/`, with
  the repo's docstring style (Args, Returns, Raises, Time complexity, Space
  complexity) and plain-language comments.
- Must pass: `python -m ruff format --check scripts tests`,
  `python -m ruff check scripts tests`, `python -m mypy --strict scripts tests`,
  `python -m pytest tests/ -v`, `python scripts/validate-workspace.py`,
  `python scripts/grade-eval.py --verify-self`.
- Tests are snake_case pytest files under `tests/`, loading scripts with
  `conftest.load_script("<name>.py")`.
- Model names appear only in `profiles/` (validator-enforced for core docs).
- No paid model call in Tasks 1 to 10. Tasks 11 and 12 spend money and stop at
  the **$50** pilot cap.
- Never change the protocol files (`SKILL.md`, `docs/workflow/*.md`,
  `docs/languages/*.md`) after the Task 11 freeze.
- Commits: `git -c user.name=sabir-gbs -c user.email=252385947+sabir-gbs@users.noreply.github.com commit`,
  message ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A pair where one arm is `BLOCKED` or did not build: it must stay in the
   report as unpaired or failed, never silently dropped (Task 5 test
   `test_blocked_and_unbuilt_pairs_are_reported`).
2. An auditor that returns prose or a half contract: retried once, then
   recorded `INVALID` and counted in the report (Task 4 test
   `test_invalid_review_is_retried_once_then_recorded`).
3. Protocol text left in a submission after blinding: detected and reported
   per pair (Task 3 test `test_leak_scan_flags_protocol_markers`).
4. Spend reaching the cap mid-run: the next model call is refused and the run
   exits with code `3`, keeping all finished results (Task 4 test
   `test_budget_cap_stops_before_next_call`).
5. A measurement command that crashes or times out on one repeat: recorded as
   `FAILED` with the error, never as a fast run (Task 2 test
   `test_failed_repeat_is_recorded_not_timed`).

## Shared Interfaces (all tasks)

**Trial record additions** (`evals/run-config.schema.json`, both optional,
`null` allowed):

- `usage`: `{"cost_usd": number|null, "input_tokens": int, "output_tokens": int, "duration_ms": int, "calls": int}`.
  Sum over the builder calls of one trial.
- `edge_cases`: `{"passed": int, "total": int}`. Parsed from the last line of
  G4 output matching `^EDGE_CASES (\d+)/(\d+)$`; `null` when absent.

**Task manifest addition** (`task.json`, optional):

```json
"measure": {
  "build": "cargo build --release --quiet",
  "commands": [{"name": "diff-20k", "command": "./target/release/textdiff bench/a.txt bench/b.txt", "timeout_seconds": 60}],
  "repeats": 5,
  "uses_gpu": false
}
```

Bench inputs live in `evals/tasks/<id>/bench/` (grader-owned) and are copied
into the measurement workdir as `bench/`. A command may print lines
`KPI <name> <value> <unit>`.

**Measurement record** (`measurements.jsonl`, one per task, pair, arm, and
command):

```text
{"task_id", "pair_id", "arm", "seed", "model_id", "name",
 "status": "OK"|"FAILED"|"SKIPPED", "repeats": int,
 "wall_s": {"median","min","max"}|null, "cpu_s": {...}|null,
 "max_rss_kib": {...}|null, "gpu_mem_mib": {...}|null,
 "kpis": {"<name>": {"median": float, "unit": str}}, "error": str|null}
```

**Blinding output** (`<run-dir>/blind/<pair_id>/`): folders `A/`, `B/`, and
`sealed-mapping.json` =
`{"pair_id", "seed", "A": "baseline"|"treatment", "B": ..., "leaks": {"A": [str], "B": [str]}}`.

**Review record** (`reviews.jsonl`):

```text
{"pair_id", "task_id", "seed", "model_id", "role": "auditor_a"|"auditor_b"|"judge",
 "status": "OK"|"INVALID"|"ERROR", "attempts": int,
 "scores": {"A": {criterion: int}, "B": {...}}|null,
 "findings": [{"severity","side","location","evidence","description"}],
 "guess": {"side": "A"|"B", "confidence": int}|null,
 "judged": [{"severity","side","location","agreement","description"}],
 "insights": [{"rank": int, "text": str}],
 "cost_usd": float|null, "tokens": {"input": int, "output": int}|null,
 "raw_path": str}
```

Criterion keys, in order: `correctness`, `edge_cases`, `errors`,
`performance`, `memory`, `safety`, `clarity`, `tests`, `scope`,
`maintainability`.

**Spend ledger** (`<run-dir>/spend.jsonl`):
`{"stage": "build"|"review"|"judge", "role", "model_id", "cost_usd": float, "estimated": bool}`.

**Run directory layout** (`evals/results/<run-name>/`): `records.jsonl`,
`workspaces/<task_id>/<pair_id>/<arm>/`, `measurements.jsonl`, `blind/`,
`reviews/` (raw outputs), `reviews.jsonl`, `spend.jsonl`, `report.md`.

---

## Wave 1: Build (Tasks 1 to 10 run in parallel, one git worktree each)

### Task 1: Harness records, builder accounting, treatment bundle

**Files:**
- Modify: `scripts/run-eval.py` (`BASE_TREATMENT_FILES`, `_render_agents_md`)
- Modify: `scripts/claude-trial-agent.py`, `scripts/run-trial.py`,
  `scripts/run-ab-suite.py`, `scripts/grade-eval.py`
- Modify: `evals/run-config.schema.json`
- Test: `tests/test_benchmark_harness.py`

**Interfaces:**
- Produces: record fields `usage` and `edge_cases`; `run-ab-suite.py`
  options `--agent-timeout-seconds INT` (default `300`),
  `--keep-workspaces DIR`; `claude-trial-agent.py` option `--effort`
  (default `medium`) and env `POLYGLOT_USAGE_FILE` (path where it appends one
  JSON usage line per call).

- [ ] **Step 1: Write failing tests**
  - `test_treatment_bundle_includes_edge_case_protocol_and_checklist`:
    provisioned treatment workspace contains
    `.polyglot-context/docs/workflow/edge-case-protocol.md` and
    `.polyglot-context/docs/languages/pre-codegen-checklist.md`; its
    `AGENTS.md` names both; the baseline workspace contains neither.
  - `test_edge_cases_line_is_parsed_from_g4_output`: G4 output ending
    `EDGE_CASES 17/20` gives `{"passed": 17, "total": 20}`; no line gives
    `None`; `EDGE_CASES 3/2` (passed > total) gives `None`.
  - `test_record_accepts_usage_and_edge_cases_fields`:
    `validate_record_invariants` accepts both fields and `null`, and rejects
    negative token counts.
  - `test_trial_agent_writes_usage_line_and_prints_result`: with a stub
    `claude` on `PATH` printing
    `{"result": "done", "total_cost_usd": 0.12, "usage": {"input_tokens": 10, "output_tokens": 5}, "duration_ms": 900}`,
    the agent prints `done` and appends
    `{"cost_usd": 0.12, "input_tokens": 10, "output_tokens": 5, "duration_ms": 900}`
    to `POLYGLOT_USAGE_FILE`; the stub received `--effort medium` and
    `--output-format json`.
  - `test_trial_record_sums_usage_over_repairs`: two usage lines give one
    record `usage` with summed tokens, cost `0.24`, `calls` `2`.
  - `test_keep_workspaces_copies_each_arm`: with a stub agent,
    `run-ab-suite.py --keep-workspaces D` leaves
    `D/<task>/<pair_id>/baseline/` and `.../treatment/`.
- [ ] **Step 2: Run** `python -m pytest tests/test_benchmark_harness.py -v`;
  expect all FAIL.
- [ ] **Step 3: Implement.** Keep the builder's `bypassPermissions` inside its
  workspace as today. A missing or unparsable CLI JSON gives a usage line with
  `cost_usd: null` and zero tokens, never a crash. Pass `--effort` and
  `--agent-timeout-seconds` through `run-ab-suite.py` to `run-trial.py`.
- [ ] **Step 4: Run** the new tests plus `tests/test_harness_correctness.py`
  and `tests/test_eval_harness.py`; expect PASS. Run the full Global
  Constraints checks.
- [ ] **Step 5: Commit** `feat(evals): record builder usage and edge-case counts`.

### Task 2: Measurement step

**Files:**
- Create: `scripts/measure-submission.py`
- Modify: `scripts/validate-language-guidance.py` (accept and check `measure`)
- Test: `tests/test_measure_submission.py`

**Interfaces:**
- Produces: CLI
  `python3 scripts/measure-submission.py --task ID --submission DIR --arm ARM --pair-id P --seed N --model-id M --out FILE`
  and function
  `measure_submission(task_dir: Path, submission: Path, *, arm: str, pair_id: str, seed: int, model_id: str) -> list[dict[str, object]]`
  returning Measurement records.

- [ ] **Step 1: Write failing tests** using a temp task whose `measure` runs
  small Python commands:
  - `test_records_median_min_max_for_each_metric`: 5 repeats of a command
    that allocates about 50 MiB and prints `KPI ops 1000 ops/s` gives
    `status` `OK`, `repeats` `5`, `max_rss_kib.median >= 40000`, and
    `kpis["ops"] == {"median": 1000.0, "unit": "ops/s"}`.
  - `test_peak_rss_is_isolated_per_repeat`: repeat 1 allocates 200 MiB,
    repeats 2 to 5 allocate 1 MiB; `max_rss_kib.median < 100000`.
  - `test_failed_repeat_is_recorded_not_timed`: a command that exits `1` on
    its third run gives `status` `FAILED`, `error` naming the exit code, and
    no timing fields.
  - `test_timeout_is_failed`: a command over `timeout_seconds` is `FAILED`
    with `error` containing `timeout`.
  - `test_build_failure_skips_commands`: a failing `build` gives `SKIPPED`
    records with the build error.
  - `test_task_without_measure_returns_no_records`.
  - `test_manifest_measure_block_is_validated`: `validate-language-guidance`
    rejects `repeats` `0`, an empty `commands` list, a duplicate command
    `name`, and a non-boolean `uses_gpu`.
- [ ] **Step 2: Run** the tests; expect FAIL.
- [ ] **Step 3: Implement.** Run each repeat in a fresh helper process that
  reads `resource.getrusage(RUSAGE_CHILDREN)` after its child exits, so peak
  RSS does not carry over. Copy the submission, the task's locked files from
  `scaffold/`, and `bench/` into a temp workdir. When `uses_gpu` is true,
  sample `nvidia-smi --query-compute-apps=pid,used_gpu_memory --format=csv,noheader,nounits`
  every 200 ms for the child's process tree and keep the maximum; when
  `nvidia-smi` is missing, record `gpu_mem_mib: null` and an `error` note.
- [ ] **Step 4: Run** tests and Global Constraints checks; expect PASS.
- [ ] **Step 5: Commit** `feat(evals): add measurement step`.

### Task 3: Blinding

**Files:**
- Create: `scripts/blind-pair.py`
- Test: `tests/test_blind_pair.py`

**Interfaces:**
- Produces:
  `blind_pair(baseline: Path, treatment: Path, *, pair_id: str, seed: int, out_dir: Path) -> dict[str, object]`
  (returns the sealed mapping it writes) and CLI
  `python3 scripts/blind-pair.py --pair-id P --seed N --baseline DIR --treatment DIR --out DIR`.

- [ ] **Step 1: Write failing tests**
  - `test_assignment_is_seeded_and_balanced`: the same `(pair_id, seed)` gives
    the same assignment twice; over 200 pair IDs, `treatment` lands on `A`
    between 80 and 120 times.
  - `test_protocol_files_and_build_outputs_are_removed`: `.polyglot-context/`,
    `AGENTS.md`, `GATES.md`, `PROMPT.md`, `.git/`, `*.log`, `target/`,
    `node_modules/`, `__pycache__/`, `build/`, and `dist/` are absent from `A/`
    and `B/`; source and test files remain byte-identical.
  - `test_leak_scan_flags_protocol_markers`: a source comment `# per polyglot
    edge-case matrix` in the treatment copy appears in `leaks` for its side;
    a clean copy has an empty list. Markers, case-insensitive: `polyglot`,
    `edge-case matrix`, `edge-case protocol`, `mutation probe`, `red run`,
    `G4 Tests`, `.polyglot-context`, `small-model-execution-loop`.
  - `test_mapping_file_is_outside_review_folders`.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement.** Assignment: `random.Random(f"{pair_id}:{seed}")`;
  treatment goes to `A` when `.random() < 0.5`. Never edit source text; only
  delete listed files and report leaks.
- [ ] **Step 4: Run** tests and checks; expect PASS.
- [ ] **Step 5: Commit** `feat(evals): add blind pairing`.

### Task 4: Review pipeline, contracts, and benchmark profile

**Files:**
- Create: `scripts/review-pairs.py`
- Create: `evals/review/auditor-prompt.md`, `evals/review/judge-prompt.md`
- Create: `profiles/uplift-benchmark.md`
- Test: `tests/test_review_pairs.py`

**Interfaces:**
- Consumes: `blind_pair` (Task 3) via `importlib` sibling loading; record and
  measurement formats (Shared Interfaces).
- Produces: functions
  `parse_auditor_output(text: str) -> AuditorResult` and
  `parse_judge_output(text: str) -> JudgeResult` (raise `ContractError` on any
  malformed contract line), CLI
  `python3 scripts/review-pairs.py --run-dir DIR --profile profiles/uplift-benchmark.md --budget-usd 50 [--codex-usd-per-mtok-in X --codex-usd-per-mtok-out Y] [--only-pair P] [--dry-run]`,
  exit codes `0` done, `1` some reviews invalid, `3` budget reached.

**Profile** (`profiles/uplift-benchmark.md`, one ```json block passing
`validate_profile`): roles `worker` = builder (`claude-haiku-5-5`),
`auditor_a` = `gpt-6.2-sol` via harness `codex-high`, `auditor_b` =
`claude-opus-5-5` via `claude-high`, `orchestrator` = judge
`claude-fable-5-2` via `claude-medium`. Commands:

- `codex-high`: `codex exec --ignore-user-config -m {model} -c model_reasoning_effort=high --sandbox read-only --ephemeral --skip-git-repo-check --json -C {workdir} -o {output_file} - < {prompt_file}`
- `claude-high`: `claude -p --model {model} --effort high --tools Read,Glob,Grep --setting-sources project --disable-slash-commands --no-session-persistence --output-format json < {prompt_file}`
  (run with cwd `{workdir}`)
- `claude-medium`: the same with `--effort medium`.

**Auditor contract** (exactly 20 `SCORE` lines, any number of `FINDING`
lines, exactly one `GUESS` line; other lines are ignored unless they start
with a contract keyword, in which case they must parse):

```text
SCORE <A|B> <criterion>: <0-10>
FINDING <CRITICAL|HIGH|MEDIUM|LOW> <A|B> <path>:<line> <evidence> :: <description>
GUESS <A|B> <0-100>
```

`<evidence>` is `test:<name>`, `measure:<name>`, or `code`.

**Judge contract:** one or more `JUDGED` lines and 1 to 10 `INSIGHT` lines
with ranks `1..n` in order:

```text
JUDGED <CRITICAL|HIGH|MEDIUM|LOW> <A|B> <path>:<line> <agreed|sol-only|opus-only> :: <description>
INSIGHT <rank> :: <text>
```

- [ ] **Step 1: Write failing tests**
  - `test_valid_auditor_output_parses`: a fixture with 20 scores, 2 findings,
    and a guess parses to the expected scores, findings, and guess.
  - `test_auditor_contract_errors`: 19 scores, a duplicate score, a score of
    `11`, an unknown criterion, `FINDING SEVERE`, a missing `::`, two `GUESS`
    lines, and `GUESS C 50` each raise `ContractError`.
  - `test_judge_contract_errors`: zero `JUDGED` lines, an `INSIGHT` rank gap,
    and an unknown agreement tag each raise `ContractError`.
  - `test_invalid_review_is_retried_once_then_recorded`: a stub CLI that
    prints prose twice gives one record with `status` `INVALID` and
    `attempts` `2`.
  - `test_auditors_run_in_parallel_then_judge`: stub CLIs that sleep 1 s each
    finish both auditors in under 1.8 s; the judge prompt contains both
    auditor outputs.
  - `test_judge_prompt_contains_measurements_and_grades_but_no_arm_names`:
    the rendered judge and auditor prompts contain no `baseline` or
    `treatment` text.
  - `test_budget_cap_stops_before_next_call`: with `spend.jsonl` summing
    `49.90` and `--budget-usd 50`, when the next call's recorded cost brings
    the total to `50.0` or more, the following call is not made and the
    command exits `3`.
  - `test_claude_cost_and_codex_tokens_are_recorded`: Claude JSON gives
    `cost_usd` from `total_cost_usd`; Codex `--json` events give tokens, and
    cost from the per-Mtok flags (marked `estimated: true`), or `null` when
    no flags are given.
  - `test_benchmark_profile_validates`: `validate_profile` on the profile
    returns no errors.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement.** Render prompts from the two templates with the
  task's `prompt.md`, both sides' gate results, edge-case counts, and
  measurements (labelled `A` and `B` only). Each review runs in its own copy
  of the blind pair folder. Store raw outputs under `reviews/`. The auditor
  prompt asks for the 10-criterion rubric, findings with evidence, and the
  `GUESS` line, and states that contract lines must not be decorated. The
  judge prompt asks it to merge duplicates, tag agreement, check that
  `CRITICAL` and `HIGH` findings name real evidence (downgrade otherwise),
  order findings `CRITICAL` to `LOW`, and write ranked insights.
- [ ] **Step 4: Run** tests and checks; expect PASS.
- [ ] **Step 5: Commit** `feat(evals): add blinded dual-auditor review and judge`.

### Task 5: Report builder

**Files:**
- Create: `scripts/build-uplift-report.py`
- Test: `tests/test_build_uplift_report.py`

**Interfaces:**
- Consumes: run directory layout and all Shared Interfaces formats;
  `clustered_bootstrap_ci` and `exact_two_sided_sign_test` from
  `scripts/analyze-results.py`.
- Produces: CLI `python3 scripts/build-uplift-report.py --run-dir DIR` that
  writes `DIR/report.md` and prints its path.

- [ ] **Step 1: Write failing tests** with a small fixture run directory
  (2 tasks, 2 seeds, both arms):
  - `test_headline_full_pass_rates_and_uplift`: baseline passes 1 of 4,
    treatment 3 of 4; the report shows `25.0%`, `75.0%`, and a mean paired
    delta of `+0.50`, with a CI and sign-test p-value.
  - `test_edge_case_rate_per_arm`: `edge_cases` 10/20 and 18/20 give `50.0%`
    and `90.0%`.
  - `test_runtime_section_uses_medians_and_paired_differences`.
  - `test_rubric_means_per_arm_per_auditor_after_unblinding`: scores given to
    `A` and `B` map back through `sealed-mapping.json`.
  - `test_guess_accuracy_is_reported`.
  - `test_findings_counted_by_severity_and_top_findings_listed`: `CRITICAL`
    listed before `HIGH`, each with task, seed, side's arm, and location.
  - `test_blocked_and_unbuilt_pairs_are_reported`: a pair with a `BLOCKED`
    arm is listed under limits and excluded from the uplift, with its reason.
  - `test_mixed_protocol_sha_is_flagged`.
  - `test_cost_section_sums_spend_ledger_and_marks_estimates`.
  - `test_report_is_identical_when_rebuilt`.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** the sections from the spec's Report section in
  that order, with a "Method and limits" section that states seeds are repeat
  indices, the builder effort, the timeout, and every invalid review.
- [ ] **Step 4: Run** tests and checks; expect PASS.
- [ ] **Step 5: Commit** `feat(evals): add uplift report builder`.

### Tasks 6 to 10: Pilot task packages

Each task creates one package under `evals/tasks/<id>/` in the existing
format (`task.json`, `prompt.md`, `scaffold/`, `hidden-tests/`, `reference/`,
`faulty/`) plus `bench/` and a `measure` block, and adds the ID to both
`tasks` and `held_out_tasks` in `evals/task-inventory.json`.

**Every package must:**

- have a reference solution of about 300 to 800 lines that passes G1 to G6;
- have a faulty solution that builds, lints, passes G5, passes the public
  tests, and fails only G4 on one or more edge cases
  (`expected_faulty_fail_gates: ["G4_tests"]`);
- have hidden tests where each edge-case test is tagged and the G4 command
  prints `EDGE_CASES <passed>/<total>` as its last output line, after the
  `HIDDEN_OK` nonce line, with at least 12 edge-case tests;
- have a `prompt.md` that states every behavior the hidden tests check (exact
  output formats, error messages, exit codes, limits), with no reference to
  the protocol;
- have a deterministic bench input (generator script or committed file under
  `bench/`, at most 5 MiB committed) and a measure command that prints at
  least one `KPI` line;
- pass `python scripts/grade-eval.py --task <id> --submission evals/tasks/<id>/reference`
  (PASS) and `--submission evals/tasks/<id>/faulty` (FAIL at `G4_tests` only),
  and `python scripts/validate-workspace.py`.

- [ ] **Step 1:** Write `prompt.md` and the hidden tests first (tests are the
  spec). **Step 2:** Run the hidden tests against the scaffold; expect FAIL.
  **Step 3:** Write the reference. **Step 4:** Grade the reference; expect
  PASS. **Step 5:** Write the faulty version; grade it; expect FAIL at G4
  only. **Step 6:** Add `bench/` and `measure`; run the measure command by
  hand on the reference and check its `KPI` line. **Step 7:** Commit
  `feat(evals): add <id> task`.

| Task | ID | Language | Subject | Edge cases the hidden tests must cover | KPI |
|---|---|---|---|---|---|
| 6 | `14-python-log-query` | Python 3.14 | CLI that filters, groups, and computes nearest-rank percentiles over JSON Lines logs within a time window | empty input; all lines malformed (counted, reported to stderr); p0, p100, and one-item percentiles; ties in group order; aware timestamps across a DST shift; CRLF; no final newline; Unicode keys; numbers beyond float precision; exit codes | lines/s over 200k lines |
| 7 | `15-rust-text-diff` | Rust | Unified line diff (Myers) CLI with `-U N` context | identical files (exit `0`); empty versus non-empty; no final newline marker `\ No newline at end of file`; CRLF versus LF; `-U 0`; hunks that merge when context overlaps; invalid UTF-8 (exit `2`, message); very long lines | ms for two 20k-line files |
| 8 | `16-c-base64-codec` | C23 | Streaming RFC 4648 base64 encode and strict decode, plus a URL-safe flag | empty input; 1, 2, and 3 byte tails; every chunk boundary from 1 to 7 bytes; bad padding; padding in the middle; non-alphabet byte (error names its offset); whitespace policy; mixing alphabets; input over 4 GiB length math (`size_t`) | MB/s |
| 9 | `17-cpp-order-book` | C++23 | Limit order book with price-time priority, partial fills, cancel, IOC, and market orders | market order on an empty book; exact-quantity fill; partial fill leaving residue; same-price ties in time order; cancel of an unknown or filled ID; IOC residue discarded; quantity overflow guard; zero or negative quantity rejected; deterministic trade output | orders/s over 1M operations |
| 10 | `18-ts-semver-resolver` | TypeScript (Node 26) | SemVer 2.0.0 parse and compare, ranges (`^`, `~`, x-ranges, hyphen, `||`), and `maxSatisfying`, with no dependencies | prerelease ordering (`1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-beta`); build metadata ignored; `^0.0.x` and `^0.x` rules; prerelease excluded unless on the same tuple; leading `v` and whitespace; invalid versions (exact error); empty range list; numeric identifiers above `Number.MAX_SAFE_INTEGER` | resolutions/s |

## Wave 2: Integrate (orchestrator)

### Task 11: Merge, verify, tune, and freeze

- [ ] **Step 1:** Merge the ten worktree branches into
  `feat/protocol-uplift-benchmark`; resolve `evals/task-inventory.json` as the
  union.
- [ ] **Step 2:** Run all Global Constraints checks and
  `python scripts/measure-submission.py` on each new reference; expect PASS
  and `OK` measurements.
- [ ] **Step 3:** Dry-run the review pipeline on the five reference/faulty
  pairs with stub CLIs (`--dry-run`); fix contract or prompt issues.
- [ ] **Step 4 (paid, counts toward $50):** Look up the current per-token
  price for `gpt-6.2-sol` from the provider's pricing page and record it in
  the run's notes. Tune: run Haiku 5.5, baseline arm only, 3 seeds per new
  task. Harden any task above a 60% full-pass rate and simplify any at 0%;
  rerun only the changed task. Stop tuning when every task is in the 20% to
  60% band or after two rounds per task (drop a task that misses).
- [ ] **Step 5:** Freeze: commit tasks and protocol; record the commit SHA as
  the pilot's protocol version.

### Task 12: Pilot run and report (paid)

- [ ] **Step 1:** Run
  `python3 scripts/run-ab-suite.py --tasks <pilot ids> --seeds 0 1 2 --arms baseline treatment --agent-cmd "python3 scripts/claude-trial-agent.py --model claude-haiku-5-5 --effort medium ..." --model-id claude-haiku-5-5 --provider anthropic --cohort small-fast --agent-timeout-seconds 900 --keep-workspaces evals/results/pilot-1/workspaces --out evals/results/pilot-1/records.jsonl`
  (exact flags per the merged scripts' `--help`), appending builder cost to
  `spend.jsonl`.
- [ ] **Step 2:** Run `measure-submission.py` for every kept workspace.
- [ ] **Step 3:** Run `review-pairs.py --run-dir evals/results/pilot-1 --budget-usd 50 ...`.
- [ ] **Step 4:** Run `build-uplift-report.py --run-dir evals/results/pilot-1`.
- [ ] **Step 5:** Add a "Protocol Uplift Benchmark" section to
  `docs/evals/small-model-benchmarks.md` with the commands and the run
  layout; commit the pilot's raw data and report; open the PR with the
  report's headline, the cost per build and review call, and the list of
  pipeline fixes needed before the full run.
