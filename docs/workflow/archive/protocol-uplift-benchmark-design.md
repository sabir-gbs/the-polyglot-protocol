# Protocol Uplift Benchmark Design

## Intent

People ask how useful The Polyglot Protocol is. This benchmark answers with
evidence anyone can rerun: low-end coding models build the same complex
programs with and without the protocol, objective tests and measurements score
both versions, two strong models from different families review each pair
blind, and a judge model turns the reviews into prioritized findings. The
output is a benchmark report, not a gallery of picked examples.

## Goals

- Show the protocol's effect on low-end models with paired, rerunnable numbers
  and confidence intervals.
- Measure correctness first (hidden tests, with weight on edge cases), then
  runtime cost (CPU time, peak memory, GPU use where a task uses the GPU, and
  task-specific performance KPIs).
- Add blind expert review: what differs in code quality, safety, and edge-case
  handling, ranked from `CRITICAL` to `LOW` with specific findings.
- Run a pilot first to check the pipeline and learn the real cost per run
  before committing to the full run.

## Non-Goals

- Ranking models against each other. Each model is compared only with itself
  (with protocol versus without).
- A public leaderboard or website. The deliverable is a Markdown report plus
  raw data.
- Proving the protocol helps frontier models.

## Anti-Goals

The benchmark fails, even if it runs, if:

- reviewers can tell which version used the protocol (unblinded review);
- the report leans on model opinions where a test or measurement could decide;
- tasks favor the protocol (for example, prompts that only the treatment arm
  can understand, or hidden tests checking protocol-specific style);
- results cannot be reproduced from the published config, seeds, and raw data;
- failed, blocked, or unpaired runs are dropped silently.

## Constraints

- Builds on the existing eval harness: `scripts/run-eval.py`,
  `scripts/run-trial.py`, `scripts/run-ab-suite.py`, `scripts/grade-eval.py`,
  `scripts/analyze-results.py`, and the task format under `evals/tasks/`.
- Model names live only in `profiles/` (the validator keeps core docs
  model-neutral). The benchmark roles and models go in a new profile.
- Paid model calls run only after the user approves each stage. The pilot is
  approved; the full run is not.
- The `seed` field is a replicate index. The model CLIs used here do not expose
  a sampling seed, so runs are repeats, not exact replays. The report must say
  so.
- `scripts/claude-trial-agent.py` records temperature and seed but does not
  pass them to the model. Either pass them where the CLI supports it or record
  them as "not controlled".
- Local machine (pilot): gcc 16, rustc 1.100, Node 26, Python 3.14, an NVIDIA
  GPU, and the `claude`, `codex`, and `opencode` CLIs. Missing: Zig, Go, Java, a
  working .NET, hyperfine, perf, valgrind. Docker needs sudo here.

## Harness Facts (checked locally, no model calls)

- **Claude Code** (`claude -p`): `--model <id>`, `--effort low|medium|high|xhigh|max`,
  read-only with `--disallowedTools "Edit Write NotebookEdit Bash"` or
  `--tools "Read,Glob,Grep"`, project-only settings with
  `--setting-sources project --disable-slash-commands --no-session-persistence`,
  and `--output-format json` returns `total_cost_usd`, `usage`, `modelUsage`,
  `num_turns`, and `duration_ms`. No temperature or seed option.
- **Codex CLI** (`codex exec`): `-m gpt-6.2-sol`, effort via
  `-c model_reasoning_effort=high`, `--sandbox read-only`, `--ephemeral`,
  `-o <file>` for the final message, `--json` event stream, and
  `--ignore-user-config` to keep the user's MCP servers and plugins out. Token
  counts are available; cost must be computed from them. No temperature or
  seed option. Luna 6 is listed as `gpt-6-luna`.
- **OpenCode** (`opencode run`): `--model provider/model`, `--format json`,
  `--auto`. Only `opencode/deepseek-v4.1-flash-free` is available locally; GLM
  5.3 Flash and the `opencode-go/*` models in `profiles/opencode-open-weights.md`
  are not.
- **`scripts/claude-trial-agent.py`** defaults to effort `low`, runs the builder
  with `bypassPermissions` inside its workspace, and does not capture cost. The
  pilot must make the builder's effort explicit and record cost per run.
- **Measurement**: no GNU `time`, hyperfine, perf, or valgrind. Python's
  `resource.getrusage(RUSAGE_CHILDREN)` gives CPU time and peak RSS.
  `nvidia-smi --query-compute-apps=pid,used_gpu_memory --format=csv` gives
  per-process GPU memory; there is no CUDA toolkit (`nvcc`).

## Approaches

- **A. Extend the existing eval suite (chosen).** New tasks use the current
  task format; add a measurement step, a blind review pipeline, and a report
  builder. Reuses pairing, grading, self-check, and statistics. Costs more
  work per task because each must meet the grader's strict contract.
- **B. Separate benchmark project.** Freer design, but duplicates the harness
  and risks two graders disagreeing. Rejected.
- **C. Review-only (no hidden tests).** Cheap, but an "LLM says it's better"
  report is easy to dismiss. Rejected.

## Roles

| Role | Model and harness | Settings | Job |
|---|---|---|---|
| Builder | low-end model under test (pilot: Haiku 5.5 via Claude Code) | 1 initial attempt + up to 3 repairs | Build the task in each arm |
| sol-auditor | gpt-6.2-sol via Codex CLI | reasoning high, read-only | Blind review of each pair |
| Opus auditor | Opus 5.5 via Claude Code | effort high, read-only | Blind review of each pair |
| fable-judge | Fable 5.2 via Claude Code | effort medium, read-only | Merge both reviews and measurements into prioritized findings |

Full-run builders (after the pilot): Haiku 5.5, DeepSeek V4.1 Flash, GLM 5.3
Flash, and Luna 6, using the harness each one needs (Claude Code, OpenCode, or
Codex CLI). Exact model IDs and commands go in the profile.

## Pipeline

1. **Build**: `run-ab-suite.py` runs each `(task, seed)` in both arms
   (`baseline`, `treatment`) with counterbalanced order and a shared `pair_id`.
2. **Grade**: `grade-eval.py` runs gates G1 to G6 with hidden tests, as today.
3. **Measure** (new): for each submission that builds, run the task's
   measurement commands and record wall time, CPU time (user + system), peak
   resident memory, GPU time and peak GPU memory when the task uses the GPU,
   and any task KPI (for example, records per second or p99 latency). Run each
   measurement at least 5 times and record the median and spread. Measurements
   are recorded numbers, not gates.
4. **Blind** (new): copy the two submissions of a pair into folders named `A`
   and `B`, assigned by a seeded coin flip. Strip anything that reveals the arm
   (protocol files, `AGENTS.md`, `GATES.md`, paths, logs, comments that cite the
   protocol). Keep the mapping in a sealed file the reviewers never see.
5. **Review** (new): sol-auditor and the Opus auditor review the same blinded
   pair independently and in parallel. Each gets the task spec, both versions,
   and both versions' test and measurement results. Each returns rubric scores
   for A and B and findings in a fixed line format (see Output Contracts).
6. **Judge** (new): fable-judge reads both reviews and the measurements. It
   merges duplicate findings, marks where the auditors disagree, checks that
   every `CRITICAL` and `HIGH` finding cites evidence (a failing test, a
   measurement, or a file and line), downgrades findings without evidence, and
   writes the prioritized findings and key insights for the pair.
7. **Unblind and report** (new): a report builder joins the sealed mapping,
   grades, measurements, reviews, and judgments, then writes the report.

## Rubric

Both auditors score A and B from `0` to `10` on each criterion:

1. Functional correctness against the spec
2. Edge-case handling
3. Error handling and failure behavior
4. Performance: time complexity and measured runtime
5. Memory and resource use
6. Safety and security
7. Code clarity and idiomatic use of the language
8. Test quality (do the submission's own tests catch real bugs?)
9. Scope discipline (no needless code, no invented APIs)
10. Maintainability and structure

## Output Contracts

Reviews and judgments use strict line formats so scripts can parse them, in the
style of `scripts/score-audit-gate.py`:

```text
SCORE A <criterion>: <0-10>
SCORE B <criterion>: <0-10>
FINDING <CRITICAL|HIGH|MEDIUM|LOW> <A|B> <path>:<line> <evidence> :: <description>
```

The judge adds:

```text
JUDGED <CRITICAL|HIGH|MEDIUM|LOW> <A|B> <path>:<line> <agreed|sol-only|opus-only> :: <description>
INSIGHT <rank> :: <one-sentence meaningful difference between A and B>
```

A parse failure is recorded as an invalid review and retried once. It is never
silently dropped.

## Tasks

- **Full run**: 20 complex tasks, two per language: Python, Rust, C, C++,
  JavaScript, TypeScript, Go, Zig, Java, and C#. The 15 existing tasks may also
  feed the report as a separate "moderate" tier.
- **Each task** is about 300 to 800 lines of real work, with a spec that states
  the edge cases and exact outputs the grader checks, hidden tests weighted
  toward edge cases, at least one measurable performance KPI, a reference
  solution, and a faulty solution that builds and passes the obvious tests but
  fails an edge case.
- **Fairness**: both arms get the same prompt and scaffold. Hidden tests check
  behavior in the spec, never protocol-specific style.
- **At least two tasks** in the full run use the GPU, where the language has a
  practical GPU path, so GPU metrics are real rather than empty.

## Pilot

- **5 new tasks**: Python, Rust, C, C++, TypeScript (toolchains already on the
  local machine).
- **Builder**: Haiku 5.5 via Claude Code at effort `medium` (stated in the
  report), 3 seeds, both arms: 30 build runs and
  15 reviewed pairs (30 auditor calls, 15 judge calls).
- **Measurements**: use tools available without new installs (for example,
  `/usr/bin/time -v` or Python `resource` for CPU and memory, `nvidia-smi` for
  GPU). Adding hyperfine or perf is the builder's call.
- **Outputs**: a pilot report in the full format, the cost per build run and
  per review call (from CLI usage output or provider billing), the wall-clock
  time per stage, and a list of pipeline fixes needed before the full run.
- **Gate to the full run**: the user reviews the pilot report and cost, then
  approves (or resizes) the full run.

## Report

`evals/results/<run-name>/report.md` with:

- **Headline**: pass rate per model, with and without the protocol, and the
  paired uplift with a task-clustered bootstrap 95% interval and sign test
  (reuse `analyze-results.py`).
- **Edge cases**: pass rate on edge-case hidden tests alone, per arm.
- **Runtime**: median CPU time, peak memory, GPU metrics, and KPIs per arm,
  with paired differences.
- **Review scores**: rubric means per arm and auditor, and where the auditors
  disagree.
- **Findings**: counts by severity per arm, then the judge's top findings
  grouped into patterns, each linked to its task, seed, and file.
- **Method and limits**: models and exact IDs, settings, seeds as repeat
  indices, blinding method, blocked or invalid runs and why, and the cost.
- **Rerun kit**: the run config, raw JSONL, sealed mappings, reviews, and one
  command to rebuild the report from raw data.

## Decided

- Benchmark report, not a gallery.
- Approach A.
- Pilot first, then the full run only after the user approves it.
- Two blind auditors: gpt-6.2-sol via Codex CLI on high, and Opus 5.5 via
  Claude Code on high.
- fable-judge: Fable 5.2 on medium, prioritizing findings from `CRITICAL` to
  `LOW` with specific findings.

- Task tuning is allowed: Haiku 5.5 runs only the baseline (no protocol) arm
  on draft tasks; a task is hardened or dropped until its baseline full-pass
  rate is about 20% to 60%. Then tasks and protocol are frozen.
- Pilot spending cap: **$50**, covering tuning runs, pilot runs, reruns after
  pipeline fixes, and review retries. Stop and ask at the cap.

## Pre-Registered Metrics And Rules (fixed before any data)

- **Headline**: full pass rate, the share of runs where every applicable gate
  is `PASS` after up to 3 repairs (`overall_status == "PASS"`), per model and
  arm, with the paired uplift (treatment minus baseline per `pair_id`), a
  task-clustered bootstrap 95% interval, and a sign test.
- **Secondary**: first-attempt pass rate (`initial_attempt_passed`), edge-case
  pass rate (hidden tests tagged as edge cases, reported by the G4 run as
  `EDGE_CASES <passed>/<total>`), runtime measurements, rubric scores,
  findings by severity, and tokens and cost per arm.
- **What treatment gets**: the protocol files at one frozen git commit,
  recorded in the run: `SKILL.md`, the execution loop, the do-not-generate
  policy, `edge-case-protocol.md`, `pre-codegen-checklist.md`, and the task's
  cards. No dual-auditor step during the build; the benchmark measures the
  protocol used by one low-end model, without help from stronger models.
- **Equal limits**: both arms get the same timeout, builder effort, and repair
  budget (1 + 3). Tokens and cost per arm are reported next to the uplift.
- **Blinding**: reviewers see each version's code and its own tests. Protocol
  references, gate reports, and `.polyglot-context` content are removed. Each
  auditor also states which version it thinks used the protocol, with a
  confidence; the report gives the guess accuracy. Near 50% means the blinding
  held.
- **Held out**: the new tasks join `held_out_tasks` in
  `evals/task-inventory.json`. The protocol must not be changed to fit them
  between the freeze and the full run; any change means a fresh run.

### Pilot Deviation (recorded on 2026-12-05, before any pilot data)

Tuning did not reach the 20% to 60% baseline band. Haiku 5.5 on medium
effort passed all 39 baseline tuning runs, with every edge case, after up to
two hardening passes per task (tasks 14 to 17 could not be split further by
a fair test). The user chose to run the pilot on all five tasks at their
hardest versions anyway. The headline stays as defined above, but it is
expected to sit at the ceiling for both arms, so the pilot reads its result
mainly from the secondary measures: findings by severity and rubric scores
from the two blind auditors and the judge, edge-case pass rate, runtime
measurements, and tokens and cost per arm. The report states this next to
the headline.

## Difficulty Regimes (added 2026-12-07, after the pilot)

Each run states its regime before any data.

- **Regime A: agentic quality uplift.** The builder keeps its tools and every
  public command, and both arms are expected to pass almost every build. The
  result is read from blinded code-only review (dual-auditor findings by
  severity and rubric scores, merged by the judge), the runtime KPIs, and
  tokens and cost per arm. No pass-rate uplift is claimed.
- **Regime B: pass-rate uplift.** The builder is constrained until the
  baseline passes 20% to 60% of trials: a smaller or open-weights model, or a
  turn cap (`--max-turns`) and a tool cap
  (`--allowed-tools Read,Write,Edit,Glob,Grep`, so it can run nothing) on
  `claude-trial-agent.py`. Find the band on tuning tasks, then freeze the
  settings, which are the same for both arms.

`run-ab-suite.py --baseline-gates-mode minimal` also withholds lint, type and
banned-pattern rules from the baseline arms. That changes what the arms are
told, not only the protocol, so report it as its own comparison.

## Proposed (not confirmed by the user)

- Low-end models for the full run: Haiku 5.5, DeepSeek V4.1 Flash, GLM 5.3
  Flash, Luna 6 (from the user's earlier list).
- Twenty tasks across the ten listed languages; 5 seeds per model in the full
  run.
- Haiku 5.5 as the pilot builder; the pilot languages listed above.
- The rubric, line formats, and evidence rule for `CRITICAL` and `HIGH`.

## Left to the Builder

- Task subjects and specs, within the constraints above.
- Script names and module layout; the profile's file name.
- Measurement tooling for the pilot; how GPU tasks are built in each language.
- How to scrub arm-revealing text during blinding, as long as a test proves no
  protocol file or reference survives.
- Whether the linked eval-uplift session's edge-case tasks join the pilot pool.

## Open Before the Full Run (not the pilot)

- Access to GLM 5.3 Flash (no local provider offers it).
- Whether to use the free DeepSeek variant or a paid provider.
- A GPU toolchain for the GPU tasks (CUDA toolkit or a portable API).
- Installing Zig, Go, Java, and the .NET SDK (all in pacman `extra`), or running
  in the eval Docker image on a machine with Docker access.

## Open Coordination

A separate session is adding 2 to 3 edge-case eval tasks and a run plan. Its
tasks should use the same format so they can join this benchmark; its run plan
should be superseded by this design.
