# Edge-Case Protocol Run Plan

Status: **waiting for approval**. This plan needs paid model calls. Nothing in it
has run yet.

## Question

Does `docs/workflow/edge-case-protocol.md` (with the per-card Edge-Case
Checklists) reduce runtime bugs in code from small, fast models?

## Tasks

The three edge-case tasks in `evals/task-inventory.json` (`edge_case_tasks`):

| Task | Language | Faulty fixture's bug | Edge cases the hidden tests cover |
|---|---|---|---|
| `14-python-word-rank` | Python | `Counter.most_common` breaks ties by first appearance | ties, `N` limit and limit+1, empty input, case folding and NFC, malformed `--top`, invalid UTF-8, exit code `2`, byte-exact stdout |
| `15-rust-range-merge` | Rust | `end + 1` overflows at `i64::MAX` (panics in debug) | empty input, adjacency versus a gap of one, ties on `start`, `i64::MIN`/`i64::MAX`, values just outside `i64`, line numbering, malformed lines |
| `16-c-utf8-validator` | C23 | accepts UTF-16 surrogates (`ED A0 80`) | embedded NUL, first and last value of each Table 3-7 row, overlongs, `F4 90`, `F5`, truncation, exact counts and offsets, NULL arguments |

Each `faulty/` fixture compiles, passes lint, types and sanitizers, and passes
its own obvious unit tests, then fails `G4_tests` on one edge case.
`python scripts/grade-eval.py --verify-self` shows `reference/` `6/6 PASS` and
`faulty/` `5/6 FAIL` at `G4_tests` for all three. The tasks need only Python,
Rust and gcc, so they run without Docker.

## Arms

- `baseline`: no protocol files.
- `treatment`: the protocol bundle (`SKILL.md`,
  `small-model-execution-loop.md`, `edge-case-protocol.md`,
  `do-not-generate-policy.md`, and the task's card).
- `baseline-retry`: no protocol files, but `AGENTS.md` says to run every public
  gate and fix failures. It separates "told to check its work" from the
  protocol itself.

Before this change the treatment bundle left out `edge-case-protocol.md`, so a
treatment agent saw only a dead reference to it. `scripts/run-eval.py` now
bundles it and a test checks the link survives.

All arms get the same `PROMPT.md` and `GATES.md`. Each prompt states the exact
rules and says the hidden tests cover them with boundary values, so a failure
means the model did not test what the prompt states, not that it was not told.

## Metric

**Primary: pass@1 on G4**, the share of trials whose first attempt passes
`G4_tests`. Runs use `--max-repairs 0`, so each record is the first attempt and
`gates.G4_tests.status` is the metric directly. (With repairs on, a record keeps
only the first attempt's passed-gate count, not which gate failed.)

Secondary: all-gate pass@1 and the paired sign test from
`scripts/analyze-results.py`, and the G4 failure count per task.

## Models

From `profiles/` (role `worker`, cohort `small-fast`):

| Phase | Model | Harness | Why |
|---|---|---|---|
| 1 | `claude-haiku-5-5`, effort `low` | `scripts/claude-trial-agent.py` | the `default` profile's worker; the adapter is proven by the pilot |
| 2 (optional) | `opencode-go/mimo-v2.6-flash` | OpenCode | the `opencode-open-weights` profile's worker; needs an agent adapter checked with one trial first |

The 2026-12-01 pilot put Haiku at 100% in every arm on the older tasks. These
tasks are built to stop that ceiling. If Phase 0 shows Haiku at 100% in
`baseline` on all three, a ceiling still hides any effect: go to Phase 2 instead
of spending Phase 1.

## Runs

Isolation: Docker needs sudo on the reference machine, so use
`--isolation cli-native`, as the pilot did. In that mode the agent can read
`evals/tasks/*/reference/` on disk if it ignores the instruction to stay in its
workspace; check the transcripts or run from a machine with Docker to rule
that out.

Phase 0, smoke test (1 seed, 2 arms, 6 trials):

```sh
python3 scripts/run-ab-suite.py \
  --tasks 14-python-word-rank 15-rust-range-merge 16-c-utf8-validator \
  --arms baseline treatment --seeds 0 --max-repairs 0 \
  --agent-cmd "python3 scripts/claude-trial-agent.py --model claude-haiku-5-5 --effort low" \
  --model-id claude-haiku-5-5 --provider anthropic --cohort small-fast \
  --isolation cli-native --out evals/results/edge-case-phase0-haiku-5-5.jsonl
```

Phase 1, main run (5 seeds x 3 tasks x 3 arms = 45 trials):

```sh
python3 scripts/run-ab-suite.py \
  --tasks 14-python-word-rank 15-rust-range-merge 16-c-utf8-validator \
  --arms baseline baseline-retry treatment --seeds 0 1 2 3 4 --max-repairs 0 \
  --agent-cmd "python3 scripts/claude-trial-agent.py --model claude-haiku-5-5 --effort low" \
  --model-id claude-haiku-5-5 --provider anthropic --cohort small-fast \
  --isolation cli-native --out evals/results/edge-case-haiku-5-5.jsonl
```

Analysis:

```sh
python3 scripts/analyze-results.py evals/results/edge-case-haiku-5-5.jsonl
python3 -c "import json,collections,sys; c=collections.Counter(); n=collections.Counter()
for l in open(sys.argv[1]):
    r=json.loads(l); k=(r['task_id'],r['arm']); n[k]+=1; c[k]+=r['gates']['G4_tests']['status']=='PASS'
[print(*k, f'{c[k]}/{n[k]}') for k in sorted(n)]" evals/results/edge-case-haiku-5-5.jsonl
```

## Expected Cost

Trial records do not store token counts, so this is an estimate. Assume one
agentic attempt uses about 1.5M input tokens (about 0.2M uncached, 1.3M cache
reads) and 30K output tokens, and that the treatment arm reads about 15K more
tokens of protocol text.

| Phase | Trials | Haiku 5.5 ($0.10 / $0.50 per MTok, cache reads about $0.01) | If it were Sonnet 5.5 ($2 / $10, cache reads $0.10) |
|---|---:|---|---|
| 0 | 6 | about $0.30, at most $1.50 | about $5, at most $12 |
| 1 | 45 | about $2.50, at most $11 | about $38, at most $90 |

The upper bounds assume every prompt crosses Haiku's 100K-token price step
($0.50 / $2.50). Phase 2 costs depend on the OpenCode Go plan and are not
estimated here. Wall time is about 3 to 8 minutes per trial, so Phase 1 takes
about 3 to 6 hours run serially.

## What The Result Can Show

15 pairs per arm comparison detect only a large effect. A pair where both arms
pass, or both fail, is a tie and does not count. The exact two-sided sign test
reaches `p < 0.05` at 10 wins of 12 untied pairs, or 12 of 15: roughly
baseline near 30% and treatment near 90%. Three tasks also make the
task-clustered interval wide. If Phase 1 shows a gap that is not yet
significant, add seeds `5`-`9` with `--append` rather than new tasks.

The run measures the protocol as delivered in the bundle. It does not show
which step (matrix, red run, mutants) does the work. The grader still checks
only hidden tests, not the matrix or mutants.
