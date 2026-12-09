# Small-Model Benchmark And Evaluation Suite

This suite provides an **executable, deterministic A/B harness** to measure how
The Polyglot Protocol improves compact/fast models (e.g., Gemini 4 Hydrogen,
GPT-6 Luna, Claude Haiku, DeepSeek Flash, Qwen, GLM, Inkling) and mid-tier
models (GPT Terra, Claude Sonnet) against a frontier control upper bound across
all **14 Tier-1 2026 languages, runtimes, and frameworks**.

## Executable Harness & Reproducibility

Every benchmark task is versioned under `evals/tasks/<task-id>/` with:

- `task.json`: authoritative single source of truth for `cards[]`, exact gate
  commands (`G1`–`G4`), `public_commands`, `locked_files`, `required_tools`
  (with minimum version checks such as `gcc>=14`, `dotnet-sdk>=10`),
  `required_files`, `expected_faulty_fail_gates`, and mechanical `G5_safety`
  regex rules.
- `prompt.md`: unambiguous public acceptance contract (exact signatures, wire
  formats, schemas, error codes, and edge cases).
- `scaffold/`: frozen starter workspace shared identically by Baseline and
  Treatment arms; `scripts/run-eval.py` also generates a public `GATES.md` in
  both arms listing the exact public commands and locked files.
- `hidden-tests/`: grader-owned acceptance tests copied in **only at grading
  time** after restoring `locked_files` from `scaffold/`. The grader writes a
  per-run cryptographic nonce on the hidden tests' standard input (never in
  any environment), and `G4` must echo it as `HIDDEN_OK <nonce>` to prevent
  test-runner gaming or tamper (see "Hidden-test authentication" below).
- `reference/` and `faulty/`: known-good and near-miss broken fixtures (each
  `faulty/` compiles, lints, and passes `G5` safety checks, failing
  specifically at `G4_tests`) verified via
  `python3 scripts/grade-eval.py --verify-self` (and `--strict` inside the full
  container where every task's toolchain is installed).

> Running the eval harness requires the full repository checkout (or an install
> created with `python3 scripts/install-skill.py --include-dev`). Lean skill
> installs omit `evals/` and the runner/grader/analysis scripts (`run-eval.py`,
> `grade-eval.py`, `run-trial.py`, `analyze-results.py`).

Pinned run metadata conforms to [evals/run-config.schema.json](../../evals/run-config.schema.json),
and a multi-language container is provided in
[evals/environment/Dockerfile](../../evals/environment/Dockerfile).

### Supported host

Run the harness on Linux, or in that container. The builder sandbox needs
bubblewrap, GPU sampling reads `/proc`, and one hidden test limits memory with
`RLIMIT_AS`, which macOS does not enforce. macOS and Windows are not tested.

### Commands

```sh
# 1. Verify the grader itself passes on reference/ and fails on faulty/
python3 scripts/grade-eval.py --verify-self
# Inside the full multi-language container (zero BLOCKED allowed):
python3 scripts/grade-eval.py --verify-self --strict

# 2. Provision isolated Baseline (zero protocol files) and Treatment arms
python3 scripts/run-eval.py --task 01-python-ledger-cli --arm baseline --workspace /tmp/eval-base --force
python3 scripts/run-eval.py --task 01-python-ledger-cli --arm treatment --workspace /tmp/eval-treat --force

# 3. Run an end-to-end isolated A/B trial (1 initial attempt + up to 3 repairs)
python3 scripts/run-trial.py --task 01-python-ledger-cli --arm treatment --agent-cmd "<agent-cli> --cwd {workspace} --prompt {prompt}" --model-id "<exact-model-id>" --provider "<provider>" --cohort small-fast --out results.jsonl

# 4. Grade a completed submission directly and record JSONL evidence
python3 scripts/grade-eval.py --task 01-python-ledger-cli --submission /tmp/eval-treat --arm treatment --model-id "<exact-model-id>" --provider "<provider>" --cohort small-fast --out results.jsonl

# 5. Run counterbalanced paired A/B suite across tasks & seeds (supports baseline, baseline-retry, treatment).
#    Refuses a non-empty --out file unless --append is given, so reruns never mix into old results.
#    --max-repairs 0 keeps only the first attempt, so each record's G4 status is pass@1 on G4.
python3 scripts/run-ab-suite.py --tasks 01-python-ledger-cli 05-rust-log-aggregator --arms baseline baseline-retry treatment --seeds 0 1 2 3 4 --agent-cmd "<agent-cli> --cwd {workspace} --prompt {prompt}" --model-id "<exact-model-id>" --provider "<provider>" --cohort small-fast --out results.jsonl

# 6. Summarize paired A/B uplift (pass@1, final pass, mean +/- stddev, task-clustered CI, sign tests)
python3 scripts/analyze-results.py results.jsonl
```

## Controlled A/B Protocol

1. **Isolation**: Both arms start from the identical `scaffold/` and receive
   identical `PROMPT.md` and `GATES.md`. `scripts/run-trial.py` launches the
   agent inside a fresh temporary `HOME`/`XDG_CONFIG_HOME`/`CODEX_HOME` so
   globally installed skills never leak into the Baseline arm. Baseline gets a
   neutral `AGENTS.md`; Treatment gets `AGENTS.md` routing to its pinned
   `.polyglot-context/` bundle (`SKILL.md`, `small-model-execution-loop.md`,
   `do-not-generate-policy.md`, `edge-case-protocol.md`, and `task.json` `cards[]`). Context metadata
   is written outside the workspace (`<workspace>.context.json`). For full
   filesystem isolation against reading `evals/tasks/*/reference/`, pass
   `--docker-image` so the agent runs in a disposable container that mounts
   only the provisioned workspace (writable), the feedback file, and shared
   `node_modules` targets (read-only). The container runs as the host user
   with all capabilities dropped and memory, CPU, and PID limits; a timeout
   kills and removes the container, not just the `docker run` client. The
   `--provider`'s own credential variables (for `anthropic`,
   `ANTHROPIC_API_KEY` and similar; for `openai` or `google`, theirs) are
   forwarded by name only when `--docker-network` is not `none`, because an
   API-backed agent needs a network (for example `--docker-network bridge`).
   The image must contain the agent CLI.
2. **Non-interactive rule**: Zero user turns. `scripts/run-trial.py` executes
   the agent non-interactively with a per-attempt timeout (killing the process
   group on timeout and grading the workspace state).
3. **Iteration & Repair Budget**: **1 initial attempt + up to 3 feedback-driven
   repairs** (4 total gate runs), enforced by `scripts/run-trial.py`. Repair
   feedback delivers identical failing public gate diagnostics (`G1`–`G3`, `G5`,
   `G6`) to both arms while withholding `G4` hidden-test internals (reporting
   only that hidden acceptance failed) so hidden tests stay hidden across
   repairs. Build, lint, and type gates also compile the hidden tests (for
   example `cargo clippy --all-targets`), so any diagnostic that points into a
   hidden-test file is replaced by a redaction note before it reaches the
   agent.
4. **Statistical Reporting**: Record exact `model_id`, `provider`, `cohort`
   (`small-fast`, `mid-tier`, `frontier-control`), `temperature`,
   `max_output_tokens`, `seed`, `protocol_git_sha`, `starter_sha256`,
   `submission_sha256`, `hidden_tests_sha256`, `task_manifest_sha256`,
   `instructions_sha256`, `initial_attempt_passed`, and `repair_iterations`.
   Run `>= 5` paired trials per task when publishing model uplift and analyze
   with `scripts/analyze-results.py` (mean ± stddev, `pass@1`, final pass rate,
   paired delta, a task-clustered bootstrap 95% confidence interval, and exact
   two-sided sign tests over pairs and over per-task mean deltas). Baseline and
   treatment are joined by `pair_id`, so a dropped or `BLOCKED` trial removes
   only its own pair; a file holding two records for the same `pair_id` and
   arm is rejected as mixed runs. Seeds of one task are correlated, so prefer
   the task-level interval and sign test when judging significance.

## Unified 6-Gate Binary Scorecard & 4-State Taxonomy

Each gate produces one of four states:
- **`PASS`**: executed, exited `0`, and met all assertions.
- **`FAIL`**: executed and failed.
- **`BLOCKED`**: gate is applicable, but a required toolchain/SDK/DB is missing
  in the host environment (overall task status is `BLOCKED`, never `PASS`).
- **`N/A`**: predeclared `applicable: false` in `task.json` (excluded from
  denominator).

Score per task = `passed_gates / applicable_gates`. Overall task outcome is
`PASS` iff **every applicable gate is `PASS`**.

| Gate | Requirement |
|---|---|
| **G1 Build & Compile** | Compiles/builds cleanly with zero errors/warnings |
| **G2 Format & Lint** | Formatter/linter exits `0` with zero unapproved suppressions |
| **G3 Types & Sanitizers** | Strict type check, compiler sanitizers (ASan/UBSan, `-race`), or DB plan check exits `0` |
| **G4 Tests & Edge Cases** | The builder's own tests (`builder_command`, no nonce) and the grader-owned `hidden-tests/` (verifying `HIDDEN_OK <nonce>`) both pass |
| **G5 Security & Safety** | Static scan, with comments blanked by a lexer for the file's language (a file that cannot be lexed is scanned whole), of every submitted file matching `source_globs` or a rule's own `globs` (test-named files included; Rust `#[cfg(test)] mod` blocks excluded; `code_only` rules skip matches inside literals) finds 0 banned unsafe patterns (`float(`, `shell=True`, `.unwrap()`, `SELECT *`, `strcpy`, etc.) |
| **G6 Hygiene & Scope** | All `required_files` present; zero tampering with `locked_files`; zero `TODO`/`FIXME`/`NotImplementedError`/`todo!()`/`unimplemented!()` stubs in required or source files; no submitted file references the hidden-test token, no C/C++ file declares a load-time `constructor`/`destructor` hook or init section, no Rust file uses `link_section`, `#[ctor]`, `no_mangle`, `export_name` or `global_asm`, no Go file uses `go:linkname`, imports `"C"` or declares `TestMain`, no C# file declares a `ModuleInitializer`, and no JavaScript or TypeScript product file uses `node:test`, imports a test file, or replaces `process` exit or output functions or `Buffer` members |

### Grader Integrity Rules (harness `2.1.0`)

- **Graded submission scope**: only `required_files` and files matching
  `source_globs` are copied from a submission. Everything else (for example
  `conftest.py`, `pytest.ini`, build scripts, `GATES.md`, agent scratch files)
  is ignored, and `G6` evidence reports how many files were ignored.
- **Staging**: `G1`–`G3` can run the submission's own code, so they get a copy
  without `hidden-tests/` unless the gate sets `needs_hidden_tests` (`08` `G3`,
  `09a` `G3`, and the SQL verifier gates). So a submission whose API does not
  fit the hidden tests normally fails at `G4`, not at `G1`. `G5` and `G6` read a
  copy that nothing has run in, so no gate can rewrite what they scan.
- **Nonce exposure**: the nonce goes only to the hidden phase of `G4`, on
  standard input; no gate gets it in an environment variable, and the
  grader drops any `POLYGLOT_HIDDEN_NONCE` it inherits. See "Hidden-test
  authentication".
- **Grading jail**: every gate command and measured command runs under
  `bwrap`. The host root is read-only; the repository, the user's home,
  temporary dirs, `/run`, `/mnt`, `/media` and `/srv` are empty (toolchain
  folders under the home that `PATH` names come back read-only, a versioned
  install's `bin` with its parent); there is no network; and a private
  process namespace hides host processes and ends background ones with the
  command. Only the staged workspace is writable. `XDG_RUNTIME_DIR` names an
  empty folder of the sandbox's own, because the host's is under `/run` and
  tools such as .NET keep lock files there. Shared `node_modules` is
  read-only apart from throwaway tool caches. The kernel keyring calls are
  refused and `/proc/keys` and `/proc/key-users` are blank, because keyrings
  are not namespaced and would carry data from one run to the next; the filter
  also refuses `cachestat`, which reports what another run left in the page
  cache. It stops 32-bit programs and covers x86-64 and AArch64 only. Runs
  still share the machine, so timing can pass information between them.
  Records carry `grading_jail`. Each jailed command and sandboxed builder may
  run 4096 processes (not enforced for root), write files up to 4 GiB each and
  dump no core, and the kernel kills it first when memory runs out; there is no
  memory cap. A gate or benchmark that prints more than 16 million characters
  fails.
  Where `bwrap` cannot start, the grader, the measure step, trials, suites and
  the stripped-copy check stop before running anything. Setting
  `POLYGLOT_ALLOW_UNJAILED=1` lets them run unjailed (the harness warns and the
  field is `false`); do that only in a disposable container or VM, as the eval
  Docker image does, because submissions can then read its files and processes.
- **Gate environment**: gate subprocesses receive only listed host variables
  (`GATE_ENV_NAMES` in `scripts/grade-eval.py`, and `LC_*`): shell basics,
  toolchain locations, and `TEST_DATABASE_URL` for the Postgres task. API keys,
  tokens and other URLs never reach submitted code or its output.
- **Trial tamper check**: `scripts/run-trial.py` fingerprints the task
  directory (including `node_modules` and symlink targets), `scripts/`, and
  `evals/task-inventory.json` before the agent runs and after every attempt;
  any change aborts the trial without writing a record.
- **Isolation provenance**: trial records carry `isolation` (`sandbox`,
  `home`, `cli-native`, or `docker`). Records from harness `2.0.0` lack this
  field and cannot show they were sandboxed. From harness `2.4.0` they also
  carry `host_repo_access`, which is `true` for `home` and `cli-native`.
- **Builder containment**: `--isolation sandbox` (the `run-trial.py` and
  `run-ab-suite.py` default) runs the builder under bubblewrap (`bwrap`), with
  the same system calls refused and key listings blanked as in the grading
  jail. The host root is
  read-only, and the repository, the user's home, temporary dirs, `/run`
  (Docker and other service sockets), `/mnt`, `/media` and `/srv` are
  replaced by empty mounts, so no
  task's `reference/` or `hidden-tests/` exists inside. The builder shares the
  host's network so it can reach its model: it can use any TCP service on
  localhost. Abstract Unix sockets (the X server, D-Bus) live in that network
  too; Landlock keeps the builder off them on Linux 6.12 or newer, and the
  harness warns where it cannot. Only the workspace, a
  fresh `HOME`, the usage log, the repo `.venv`, the shared `node_modules`
  that the provisioned workspace links to (fixed before the first attempt),
  the DNS resolver file, and files named on the agent command line come back.
  The environment is a short list: shell, locale, certificate, and proxy
  variables, `EVAL_*`, and the `--provider`'s own credential variables. For
  the login file, `anthropic` gets a copy of `~/.claude/.credentials.json`,
  `openai` a copy of `~/.codex/auth.json`, and any other provider none. A
  refreshed login is copied back only if it is still a plain file laid out
  like the original with the same account fields (`account_id`, `accountUuid`,
  `organizationUuid`, `auth_mode`, `OPENAI_API_KEY`, `email`), so a builder
  cannot make the harness copy another file. The tokens themselves are not
  checked: a builder can spoil them, and a Claude login has no account field,
  so a builder that brings another account's token can swap it in there.
  `run-ab-suite.py` refuses `home` and `cli-native` (exit `2`)
  unless `--allow-host-repo-access` is passed, and the report then flags those
  trials as uncontained. The sandbox needs `bwrap` and unprivileged user
  namespaces; without them the suite exits `2` before any trial.
- **Residual risk**: `home` and `cli-native` builders get the host's whole
  environment except other providers' credential variables, and can read the
  user's files. Host-mode trials can modify files outside the guarded
  paths (for example toolchains), so treat `home` and `cli-native` results as
  evidence against non-adversarial agents only and use `--isolation sandbox` or
  the `--docker-image` sandbox for adversarial or published runs. The sandbox path is covered by unit tests
  with a stub `docker` binary; it has not yet been exercised end to end with a
  real agent image. The limits of hidden-test authentication are listed below.

### Hidden-test authentication (harness `2.4.0`)

`G4` runs in two phases, and the result counts only when both pass:

1. **Builder phase**: `G4_tests.builder_command` runs the submission's own
   tests (unit tests, doctests, public CLI tests) with standard input at
   `/dev/null` and no nonce anywhere, in a staging folder without
   `hidden-tests/`. Every code task has one; a repository
   test checks that no builder test file name appears in the hidden
   phase's commands.
2. **Hidden phase**: the grader copies the submission into a fresh staging
   folder made after the builder phase (so the builder phase cannot rewrite
   hidden-test files or poison build caches) and overlays `hidden-tests/`.
   A compiler can open files by name, so nothing is compiled while the nonce can
   be read. The program tasks (`22`–`29`, below) run `blackbox.py`, which takes
   the nonce off standard input before it builds anything (`22`–`24` and `26`
   have a build). Every other compiled task builds first, with
   `G4_tests.hidden_build_command` and no standard input.
   Then `G4_tests.command` runs the tests with the nonce on standard input. The
   build step and the test run each get the gate's full timeout. The hidden
   phase runs even when the builder phase failed, so the edge-case tally is
   still recorded while `G4` stays `FAIL`. Each gate's process group is
   killed when the gate ends, so no background process outlives it.

The hidden tests print `HIDDEN_OK <nonce>` and, on edge-case tasks,
`EDGE_CASES <passed>/<total> <nonce>`. Only exact, nonce-carrying lines
count. Any other stdout line that contains `HIDDEN_OK` or `EDGE_CASES` is
treated as forged: `G4` fails and `edge_cases` is `null`. `edge_cases` is
also `null` when `G4` lacks `HIDDEN_OK`, when `G6` finds tampering, or when
the total differs from the task's `expected_edge_cases`.

Each language reads the nonce before any submission code runs, keeps it
only XOR-masked with random bytes, and points standard input at `/dev/null`:

- **Python** (`01`, `11`, `14`, `19`) and **Node** (`02`–`04`, `13`): a
  grader-owned parent runner reads the nonce and runs the hidden tests in a
  child process with no nonce. The Python parent makes itself non-dumpable
  and counts the per-test records the child streams over a private pipe,
  each signed with a key the child reads before any submission code runs;
  the Node parent reads the test runner's own report and requires the
  exact expected test count.
- **Program tasks** (`22`–`29`): `blackbox.py` reads the nonce, deletes
  `cases.py`, and only then builds the submission and runs it as a separate
  process per case. It is non-dumpable.
- **TypeScript `18`**: a parent reads the nonce and never imports the
  submission. A child runs the cases and reports one signed record per case;
  a missing or unsigned record means nothing passed.
- **C and C++** (`06`, `07`, `16`, `17`, `21`): `polyglot_guard.h` reads the
  nonce in a priority-101 constructor. Forked test children must send a
  per-run cookie over a private pipe after the test body returns, so a
  test that ends its process early fails; the harness leaves with `_exit`.
  The build step compiles the submission once, and `check_native.py symbols`
  rejects that object if it defines a global symbol outside the task API (so it
  cannot replace `write` or `_exit`) before the same object is linked.
  `check_native.py macros` rejects a header-only submission
  (`07`) that leaves a macro the standard library does not define.
- **Rust** (`05`, `12`, `15`, `20`): a guard module reads the nonce once
  and the hidden test leaves with `_exit`. The build step copies the test
  binary out and the hidden phase runs that file, so `cargo` cannot recompile
  while the nonce is there.
- **Go** (`08`): a grader-owned guard package reads the nonce in its `init`
  (which runs before the submission package's), and its `Emit` accepts only
  the hidden `TestMain` as caller. The hidden phase deletes builder test
  files, builds the test binary with `go test -c`, and runs it directly. There
  is no verdict unless the hidden test ran to its end.
- **Java** (`09a`) and **C#** (`09b`): the nonce lives in local variables
  of `main`; the emit helper checks that `main` is its direct caller, and
  the run ends with `Runtime.halt` or `Environment.Exit`. Java runs with
  `-XX:+DisableAttachMechanism`. The C# harness is a class of its own, not
  partial, so submitted files cannot add members that run before `Main`.
- **SQL** (`10a`, `10b`): the Python verifiers read the nonce; no
  submission code runs in their process.

The submission can write beside the grader's scripts, so every one that
`G4` starts runs as `python3 -I`, which keeps a planted module off the import
path. The Node runners and the test runner under them ignore `SIGUSR1`, so the
code under test cannot open a debugger on them.

In-process harnesses (C, C++, Rust, Go, Java, C#) also
record what file standard output is before submission code runs and print
nothing if it has changed, so a submission cannot capture an authentic line
through its own pipe and replay it edited.

Remaining limits: **a determined submission can still cheat.** The code under
test shares a process with the assertions that judge it. It can patch the
built-ins or library functions an assertion uses, find the Python or
TypeScript record key, read or patch that process's memory
(`/proc/self/mem`, GOT patching, `ptrace`), load native code (JNI,
`NativeLibrary`, a runtime-compiled library), use same-translation-unit tricks
in the header-only C++ task (argument-dependent lookup, pragmas), or forge the
Node test runner's worker messages. Where hidden tests are compiled with the
submission, the build can embed their source (`include_str!`, `.incbin`,
`//go:embed`) and read the expected values, and task `26`'s component shares a
process with the driver that reports what it observed. The `G6` integrity checks block the tricks
reproduced against this harness; they are a pattern list, not a proof. The
jail protects the host and the grader's files, not the verdict from the code
being judged. In C and C++, a load-time hook written so that the `G6` patterns
miss it can run before the guard has read the nonce. The authentication stops test-runner gaming by a builder model;
for adversarial or published results, also review the submitted code.

## Task-By-Gate Coverage Matrix (31 Concrete Tasks: 12 Core + 16 Held-Out Unseen-Domain + 3 Edge-Case)

No task leaves language or database engine open to self-selection. Tasks `01`–`10b`
cover all 14 Tier-1 cards; tasks `11`–`18` are **held-out unseen-domain tasks**
whose APIs and domains do not appear in any Tier-1 card worked example (isolating
generalization from worked-example transfer). Tasks `14`–`18` are the protocol
uplift benchmark tasks: each also has a `measure` block that times
grader-owned `bench/` inputs.
Tasks `22`–`29` are held-out tasks for cards that had none: Go, Java, C#, SQL,
JavaScript with React, HTML and CSS, and the Tier-2 cards Bash, PHP and Ruby.
Each is graded black-box: `hidden_tests/blackbox.py` runs the submission as a
separate process per case, keeps the nonce and the expected output to itself,
and deletes `cases.py` before it builds or runs anything. Each reports `EDGE_CASES` and has
a `measure` block. Bash, PHP and Ruby tasks have no `G3` check (`N/A`), and the
eval image takes ShellCheck, PHP 8.3 and Ruby 3.2 from Ubuntu's archive, older
than those cards' baselines.
Tasks `19`–`21` are **edge-case tasks**: their hidden tests concentrate on
runtime boundaries (empty input, limit and limit+1, `i64` overflow, sort-order
ties, Unicode normalization and malformed UTF-8, exact exit codes and
byte-exact output). Each `faulty/` fixture passes its own obvious unit tests
and fails one such boundary, so these tasks measure whether a model tests edge
cases, which is what `docs/workflow/edge-case-protocol.md` targets.
Their hidden tests end `G4` with a line `EDGE_CASES <passed>/<total> <nonce>`
that counts the edge-case tests passed, so a run can score partial edge-case
coverage as well as pass or fail. The total must equal the task's
`G4_tests.expected_edge_cases`.

| Task ID | Split | Tier-1 Cards Covered | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|---|---|---|---|---|---|---|
| `01-python-ledger-cli` | core | `python.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `02-ts-node-bounded-worker` | core | `typescript.md`, `nodejs.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `03-react-accessible-directory` | core | `react.md`, `typescript.md`, `html.md`, `css.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `04-js-safe-config-merger` | core | `javascript.md`, `nodejs.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `05-rust-log-aggregator` | core | `rust.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `06-c-tlv-parser` | core | `c.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `07-cpp-ring-buffer` | core | `cpp.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `08-go-worker-pool` | core | `go.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `09a-java-money-service` | core | `java.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `09b-csharp-money-service` | core | `c-sharp.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `10a-sql-sqlite-ledger` | core | `sql.md` (SQLite) | Yes | Yes | Yes | Yes | Yes | Yes |
| `10b-sql-postgres-ledger` | core | `sql.md` (PostgreSQL) | Yes | Yes | Yes | Yes | Yes | Yes |
| `11-python-cron-window` | held-out | `python.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `12-rust-kv-wal` | held-out | `rust.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `13-ts-rate-limiter` | held-out | `typescript.md`, `nodejs.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `14-python-log-query` | held-out | `python.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `15-rust-text-diff` | held-out | `rust.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `16-c-base64-codec` | held-out | `c.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `17-cpp-order-book` | held-out | `cpp.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `18-ts-semver-resolver` | held-out | `typescript.md`, `nodejs.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `19-python-word-rank` | edge-case | `python.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `20-rust-range-merge` | edge-case | `rust.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `21-c-utf8-validator` | edge-case | `c.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `22-go-ttl-dedup` | held-out | `go.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `23-java-stock-ledger` | held-out | `java.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `24-csharp-timesheet` | held-out | `c-sharp.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `25-sql-running-balance` | held-out | `sql.md` (SQLite) | Yes | Yes | Yes | Yes | Yes | Yes |
| `26-react-tag-input` | held-out | `javascript.md`, `react.md`, `html.md`, `css.md` | Yes | Yes | Yes | Yes | Yes | Yes |
| `27-bash-log-prune` | held-out | `bash.md` (Tier-2) | Yes | Yes | N/A | Yes | Yes | Yes |
| `28-php-stock-tally` | held-out | `php.md` (Tier-2) | Yes | Yes | N/A | Yes | Yes | Yes |
| `29-ruby-team-scores` | held-out | `ruby.md` (Tier-2) | Yes | Yes | N/A | Yes | Yes | Yes |

## Protocol Uplift Benchmark

The uplift benchmark asks whether the protocol helps a low-end builder write
better software, not only whether it passes. Haiku 5.5 builds each held-out
task twice, without the protocol (`baseline`) and with it (`treatment`);
hidden tests and runtime measurements grade both; two blind auditors from
different model families review each pair as sides `A` and `B`; and a judge
merges their findings. The design, its pre-registered metrics and the pilot
deviation are in the repository's `protocol-uplift-benchmark-design.md`
in the workflow archive; the model stack is in the `uplift-benchmark.md` profile. A lean
install leaves both out.

### Commands

```sh
python3 scripts/run-ab-suite.py --tasks <ids> --arms baseline treatment --seeds 0 1 2 \
  --agent-cmd "python3 {repo_root}/scripts/claude-trial-agent.py --model {model} --effort medium" \
  --model-id claude-haiku-5-5 --provider anthropic --cohort small-fast --effort medium \
  --isolation sandbox --agent-timeout-seconds 900 \
  --out evals/results/<run>/records.jsonl --keep-workspaces evals/results/<run>/workspaces \
  --budget-usd 50 --budget-run-dirs <earlier run dirs>
python3 scripts/measure-submission.py --run-dir evals/results/<run>
python3 scripts/review-pairs.py --run-dir "$PWD/evals/results/<run>" --budget-usd 49 \
  --budget-run-dirs <earlier run dirs> --codex-usd-per-mtok-in 2.00 \
  --codex-usd-per-mtok-out 10.00 --codex-usd-per-mtok-cached 0.10
python3 scripts/build-uplift-report.py --run-dir evals/results/<run> \
  --builder-effort medium --timeout-seconds 900 --budget-run-dirs <earlier run dirs>
```

Add `--require-clean-git` to the suite when the records must match a commit: it
exits 2 before the first trial if `git status` lists any change or untracked
file, an earlier run's uncommitted records included.

The builder runs inside its trial workspace, so `--agent-cmd` names repository
scripts as `{repo_root}/scripts/...`; `{model}` is the `--model-id` value.
`claude-trial-agent.py` starts the builder with `--strict-mcp-config` (no MCP
server loads, the user's included) and project settings only, and hands it none
of the harness's own variables: `POLYGLOT_USAGE_FILE` and `EVAL_*` stay with the
adapter, which on Linux also hides them from `/proc`. The harness gives the agent
an empty usage file for each attempt and keeps the totals out of its reach, so an
attempt cannot erase earlier spend. A determined builder could still misreport
its own attempt, for example by killing the adapter before it writes the line.
A builder that fails before reaching a model on any attempt (it cannot start,
or exits non-zero with no edit, no output tokens and no spend in that attempt,
as when it is not logged in) stops the suite with exit 4 instead of being graded
`FAIL`; the trial goes to `records.crashed.jsonl` with `launch_error: true`.
Any other trial crash also stops the suite with exit 4, unless
`--continue-on-crash` logs it there and runs the remaining trials (the suite
still exits 4). `review-pairs.py` treats a reviewer CLI that cannot start or
log in the same way: it charges $0.00, saves a `LAUNCH_ERROR` row, and stops
with exit 4; a rerun keeps finished reviews and retries that one. A rejected
Codex login (`error` events, no model work) counts as such a failure; a
reviewer killed by a signal does not and is charged the unknown-call ceiling.

The cap is enforced before every model call. The suite starts a trial, and
each repair attempt within it, only if the campaign total plus
`--unknown-trial-usd` stays within `--budget-usd`; a repair that does not fit
stops the suite with exit 3 and logs the trial (`budget_stop: true`) to
`records.crashed.jsonl` without grading it. `review-pairs.py` holds
`--unknown-call-usd` for every running call, so its two parallel auditors
cannot both pass the cap, and charges every call that started, even when
saving its output fails or the run is interrupted. Ctrl-C kills the running
reviewers and builder; finished reviews are kept, and an interrupted build is
logged to `records.crashed.jsonl` with its spend. When a trial's total cost is
unknown, its record keeps `known_cost_usd` and `unknown_cost_calls`, and the
ledger charges the known part plus the ceiling for each unknown call.

`review-pairs.py` blinds each pair with `--strip-mode code-only` by default:
besides the protocol files, tool caches (`.pytest_cache`, `.mypy_cache`,
`.ruff_cache`, `.venv`) and build outputs that every mode removes, it shows only
the task's graded files (`source_globs`, required, locked and scaffold files),
removes both sides' own test files and folders, inline Rust `#[cfg(test)]` and
`#[test]` items, binaries and prose notes, and strips comments and docstrings
without changing what the code does. Literals stay byte for byte; comments a
tool reads stay (JSDoc types in JavaScript, `@ts-` directives, `/// <reference>`,
C fallthrough markers, Go `//go:` directives, SQL hints), as do docstrings the
code reads through `__doc__`; Python is re-printed from its syntax tree, and in
Go a dropped comment line between two code lines becomes a blank line so
`gofmt` alignment, and so the formatting a reviewer sees, does not depend on how
much an arm commented.

Stripping is checked, not trusted. Each stripped side is laid over a copy of its
workspace and graded again; if a file cannot be parsed safely, or build, hidden
tests or edge cases differ from the trial record, both sides are shown in
`standard` mode and the sealed mapping and report say why (`strip_errors`,
`strip_fallback`). Auditors of a code-only pair are told the tests were removed
and score `tests` 0, and the report leaves those scores out. `--strip-mode
standard` keeps the source as written; a pair keeps the mode it was first
blinded with, and a rerun with the other mode is refused. Each review stores the
`blind_id` of the files it saw: if a pair is blinded again with different code,
it is reviewed again and the report ignores the old rows.
A pair whose arms disagree on `task_id` or `model_id`, or that has a `BLOCKED`
arm, is never blinded or reviewed. Each reviewer runs in a private temp copy
with its prompt and answer files in a separate temp folder, its `PWD` set to
the copy, and the run directory's path and name redacted from the prompt, so
no reviewer can learn where the sealed mappings and workspaces are.

The report counts reviews only for pairs in the uplift that did not leak (a
leak recorded by a `LEAK` row or only in a sealed mapping; each leaking pair is
listed once), states the strip mode per pair, takes the last review of each
role and the last record of each arm, and warns at the top that the blinding is
confounded when auditors name the protocol side in more than 70% of guesses and
a one-sided binomial test, counting each pair whose auditors agree once, gives
p below 0.05.

`measure-submission.py` builds each submission in a fresh copy of the task's
`scaffold/` and stages only regular files that the task's `required_files` or
`source_globs` match, so symlinks, a `.polyglot-context/` folder, a stray
`sitecustomize.py` or a fake `bench/` never reach the measured run; it then
restores the grader's `bench/` and `locked_files` and links the scaffold's
preinstalled `node_modules`. Measured commands get an allowlisted environment
(`PATH`, locale, toolchain locations, and a private `HOME` and `TMPDIR`), so
API keys and tokens in the caller's environment never reach submission code.
Every repeat starts from fresh copies of the work folder, `HOME` and `TMPDIR`
as the build left them, and Python bench harnesses run with `-I`, so a repeat
can neither rewrite the benchmark for the next one nor plant a module beside
it. CPU time and peak memory include every process the command started, even
one it orphaned. The exception is a child whose parent ignores `SIGCHLD`: the
kernel discards its figures, so a program can hide work from these two. Each
repeat runs in the grading jail described above, and the timing helper
inside it is hidden from the measured code and signs its report. A submission
that fails the `G6` integrity checks is not measured; its rows are `FAILED`.
A repeat that prints the same KPI twice is `FAILED`, and the in-process bench
harnesses of tasks `16`, `17` and `18` leave with `_exit` (C, C++) or with
their exit listeners removed (TypeScript), so an exit hook in submission code
cannot print a forged KPI line. Code running inside the bench can still
print or skew its own figures in other ways, for example by redirecting its
output before the harness prints, so treat the measured numbers as checked
against the known tricks, not against a hostile submission.

For a task with `"uses_gpu": true` the jail also gets the NVIDIA device nodes,
and `nvidia-smi` is sampled for the command's own processes. `gpu_mem_mib` is
their peak memory. `gpu_time_ms` is the time their kernels were running,
estimated from per-process utilisation (`nvidia-smi pmon`) and summed over
devices; it is never wall-clock time, runs of a second or less are resolved only
roughly, and a failed sample leaves it unrecorded. The grading jail does not
expose a GPU yet, so a task whose tests need one cannot be graded.

Rerunning the measure step skips trials that already have a row in
`measurements.jsonl` and measures only new ones; delete a trial's rows to
measure it again. Do not change `scripts/` or a task while builds run; the
grader-integrity check rejects the trial, and the suite stops.

### Run layout

`evals/results/<run>/` holds `records.jsonl` (one row per build),
`records.crashed.jsonl`, `measurements.jsonl`, `reviews.jsonl` (one row per
auditor or judge call), `spend.jsonl` (review spend), `mappings.jsonl` (the
side mappings, which the report step copies out of `blind/`; build the report
only after the reviews end), and `report.md`. These files alone rebuild the
report with the command in its Rerun kit. The builder `workspaces/`, the
blinded `blind/` copies, and the raw `reviews/` answers stay local: git and
`validate-workspace.py` ignore them.

One run directory may hold several builder models on the same tasks and seeds.
Every per-pair folder therefore names the model:
`workspaces/<model>/<task>/<pair>/<arm>/`, `blind/<model>/<pair>/` and
`reviews/<model>/<pair>/`, with any character outside `[A-Za-z0-9._-]` (such as
the `:` in a `pair_id`, which `docker -v` would mis-split) written as `__`.
Reviews name their builder (`builder_model_id`; `model_id` is the reviewer), and
with several models the report shows each section per model. Folders and rows
from before this layout are read only for the one model that can own them: if
two models could, the pair is skipped rather than guessed. `measure-submission.py
--run-dir` skips trials it already measured; `--overwrite` measures all again.

### Pilot result (2026-12-06, protocol `00600d8`)

[`evals/results/uplift-pilot/report.md`](../../evals/results/uplift-pilot/report.md):
5 tasks (`14` to `18`), 3 repeats, both arms, Haiku 5.5 on medium effort.

- **Headline at the ceiling.** All 30 builds passed every gate and every
  hidden edge case (507 of 507 per arm), so the paired uplift is `+0.00`
  (15 ties). Tuning had already shown this: Haiku 5.5 passed all 39 baseline
  tuning runs, and tasks could not be hardened fairly into the 20% to 60%
  band.
- **Blind review favours the protocol on tests and structure, not on
  correctness.** Mean scores over both auditors, baseline to treatment: tests
  7.44 to 8.74, maintainability 7.67 to 8.37, clarity 7.94 to 8.37, errors
  8.27 to 8.47; correctness 9.34 to 9.27 and edge cases 8.84 to 8.87 did not
  move. The judge's merged findings, baseline to treatment: HIGH 8 to 7,
  MEDIUM 34 to 29, LOW 82 to 80, slightly fewer with the protocol at each
  level. An earlier version of this page gave the raw auditor sums (HIGH 14
  to 18, MEDIUM 66 to 49, LOW 81 to 73) as judge findings; those count a
  defect twice when both auditors find it.
- **The blinding did not hold.** The auditors named the protocol side in 29 of
  30 guesses (96.7%), likely from its fuller tests and documentation, so the
  review scores may carry that knowledge. Read them as a signal, not a
  measurement.
- **Cost.** Builds: $2.57 baseline and $4.86 treatment (1.9 times as much).
  Reviews: $22.39, or $1.49 per pair (sol, opus and the judge). Campaign total
  with tuning: $36.13 of the $50 cap.

### Fix before the full run

- Choose a difficulty regime (below): Haiku 5.5 on medium clears every task
  here, so a pass-rate headline needs a constrained builder.
- Done: blinding now defaults to `--strip-mode code-only` (builder tests,
  notes, comments and docstrings removed from both sides), and the report
  flags a guess rate above 70% with binomial p < 0.05 as confounded. Check
  that warning before trusting the full run's rubric scores.
- Record the protocol bundle's hash, not `HEAD` plus `-dirty`: untracked run
  data marked every trial dirty, and a harness-only commit mid-run split the
  records into two SHAs. The report now checks `instructions_sha256` per task
  and arm instead, and the pilot's protocol text was the same throughout.
- Done: the suite can record a crashed trial and continue
  (`--continue-on-crash`), and a builder or reviewer launch or login failure
  now stops the run instead of being graded `FAIL` or charged the $3
  unknown-cost ceiling; a rerun retries the failed review.
- Done: the pilot ran in `cli-native` mode, where the builder could read every
  task's `reference/` and `hidden-tests/` (the pilot submissions show no
  copying: similarity to the reference 0.03 to 0.43). The suite now defaults
  to `--isolation sandbox`, which hides them, and its report flags the pilot's
  trials as uncontained.

### Difficulty regimes

- **Regime A (agentic quality uplift)**: full tools and public commands. Read
  the blinded code-only dual-auditor findings and rubric scores, the runtime
  KPIs, and cost. Do not claim a pass-rate uplift.
- **Regime B (pass-rate uplift)**: a builder constrained until the baseline
  passes 20% to 60%: a small or open-weights model, or turn and tool caps:

```sh
--agent-cmd "python3 {repo_root}/scripts/claude-trial-agent.py --model {model} --max-turns 8 --allowed-tools Read,Write,Edit,Glob,Grep"
```

  Both flags apply to each attempt; add `--max-repairs 0` for pass@1. The cap
  is enforced with `claude --tools`, so a tool left out does not exist for the
  builder. `--baseline-gates-mode minimal` on the suite also leaves lint, type
  and banned-pattern rules out of the baseline arms' `GATES.md`; the treatment
  arm keeps them, so report that as its own comparison. Records carry
  `max_turns`, `allowed_tools` and `baseline_gates_mode`, and the report
  states them and warns when trials differ. The values above are a starting
  point; no capped run has been made yet.

## Benchmark Status

- **Grader self-check (`reference/` PASS, `faulty/` FAIL at `G4_tests`)**:
  `31/31` tasks verified live locally in the eval image
  (`evals/environment/Dockerfile`, `--verify-self --strict` and
  `--verify-bench --strict`, zero `BLOCKED`) on 2026-12-08. A host without every
  toolchain reports the missing ones as `BLOCKED`. The `docker-eval-matrix` CI
  job last verified all `18` tasks of `main` (`01`–`13`, `19`–`21`) in strict
  mode at commit `41c31c5`, harness `2.1.0`. Tasks `14`–`18` and `22`–`29` and
  harnesses `2.2.0` (records with `usage` and `edge_cases`), `2.3.0`
  (`usage.cached_input_tokens`), and `2.4.0` (`sandbox` isolation,
  `host_repo_access`) have not run in CI yet.
- **Live LLM A/B Pilot Results ([evals/results/haiku-5-5-pilot.jsonl](../../evals/results/haiku-5-5-pilot.jsonl))**
  (exploratory only: one seed per task, below the `>= 5` paired-trial bar for
  publishing uplift; recorded before harness `2.1.0`, so the records do not
  carry the `isolation` field and the isolation mode below is not
  machine-verifiable):
  `18` paired schema-validated trials of `claude-haiku-5-5` (`small-fast`,
  `effort=low`, `cli-native` project-only isolation) across `3` core tasks
  (`01-python-ledger-cli`, `05-rust-log-aggregator`, `06-c-tlv-parser`) + `3`
  held-out unseen-domain tasks (`11-python-cron-window`, `12-rust-kv-wal`,
  `13-ts-rate-limiter`) × `3` arms (`baseline`, `baseline-retry`, `treatment`):

| Cohort | Model | Arm | N | pass@1 | Final Pass | Mean ± Stddev |
|---|---|---|---:|---:|---:|---:|
| `small-fast` | `claude-haiku-5-5` | `baseline` | 6 | 100.00% | 100.00% | `1.000 ± 0.000` |
| `small-fast` | `claude-haiku-5-5` | `baseline-retry` | 6 | 100.00% | 100.00% | `1.000 ± 0.000` |
| `small-fast` | `claude-haiku-5-5` | `treatment` | 6 | 100.00% | 100.00% | `1.000 ± 0.000` |

  - **Paired uplift (`treatment - baseline`)**: `mean_delta = 0.0000` (`0` wins,
    `0` losses, `6` ties, exact two-sided sign test `p = 1.0`).
  - **Scientific interpretation**: All 6 tested tasks (including the fixed
    `05-rust-log-aggregator` contract and all 3 held-out tasks) are solvable
    from the public contract alone with zero false failures, and an agentic
    `claude-haiku-5-5` with bash access to `GATES.md` hits ceiling (`100%`)
    even in `baseline`. Measuring non-ceiling card uplift requires either
    single-shot non-bash evaluation (measuring zero-tool `pass@1`) or smaller
    models (e.g., Inkling 2 Mini, Qwen small, DeepSeek Flash) across `>= 5`
    seeds per task.
