# Changelog

All notable changes to The Polyglot Protocol are recorded here. The newest
entry is first. Dates use `YYYY-MM-DD`.

## 1.0.0-rc.1 - 2026-12-08

First release candidate. It closes the 30 findings of a repository-wide gap
review (the `CRIT`, `HIGH`, `MED` and `LOW` IDs below), apart from the Zig eval
task noted under known limits, and adds eight eval tasks.

### Security fixes from the pre-release review

- Submitted code is no longer run unjailed when bubblewrap cannot start. The
  grader, measure step, trials, suites and stripped-copy check now stop unless
  `POLYGLOT_ALLOW_UNJAILED=1`; the eval Docker image sets it. On a host without
  bubblewrap, including macOS, set it only inside a disposable container or VM.
- A run directory from someone else can no longer reach outside itself: a
  `task_id` must be a plain name, stored review paths and the run's own links
  must stay inside it, reviewers get no links, and a `task.json` path with `..`
  or a leading `/` stops grading.
- Gate commands get only listed host variables. The old filter dropped names
  that looked like keys, so `DATABASE_URL`, `DOCKER_HOST` and the like reached
  submitted code, and from there gate evidence, the builder and saved records.
- Gate evidence now writes the repository and home paths as `<repo>` and `~`,
  and a committed pilot record that named a home folder was cleaned.
- Builders can no longer connect to the host's abstract Unix sockets, such as
  the X server's, on Linux 6.12 or newer (Landlock). TCP services on localhost
  stay reachable.
- Sandboxed code and builders are limited to 4096 processes, 4 GiB files and no
  core dumps, are first in line when memory runs out, and a gate or benchmark
  that floods its output now fails instead of filling the harness's memory.
- Codex reviewers in the shipped profiles can read only their work folder and
  system files, and their commands no longer see the caller's environment.
  `--sandbox read-only` stopped writes but let them read any file on the host.
  Copy the new `-c` flags into your own profiles.
- A sandboxed builder's login file is no longer copied back if any account
  field changed or appeared, so a builder cannot move your Codex login to
  another account. Claude logins carry no such field and stay swappable.
- `home` and `cli-native` builders no longer get other providers' API keys.
  They still get the rest of the host environment.
- Sandboxed code and builders can no longer read `/mnt`, `/media` or `/srv`.
  A toolchain installed under one of them is no longer visible there.
- `install-skill.py` skips symlinks and secret files (`*.pem`, `*.key`,
  `*.env`, `.npmrc`, `.netrc`, `.aws`, `credentials.json`) instead of copying
  what a stray link or key file held into the installed skill.
- CI checkouts no longer keep the workflow token in the git config, and
  `requirements-dev.txt` pins every tool by hash (`--require-hashes`).
- The OpenCode profile now warns that its web-enabled auditor can read outside
  the project, and says how to turn that off. Its behaviour is unchanged.

### Known limits

- No model uplift is established: the one pilot of the benchmark tasks passed
  every build in both arms, so pass rate could not separate them.
- A determined submission can still cheat the hidden tests, most simply on the
  C and C++ tasks, where a load-time hook the pattern checks miss can run before
  the nonce is read ([details](docs/evals/small-model-benchmarks.md)). The last
  review of the grader stopped before it finished. Accepted for this release
  candidate.
- Zig has no eval task. Accepted for this release candidate.
- The Bash, PHP and Ruby tasks have no type-check gate, and the eval image's PHP
  and Ruby are older than their cards' baselines.
- The harness has run on Linux only, and the grading jail exposes no GPU.
- A measured program that ignores `SIGCHLD` hides its children's CPU time and
  memory from the figures.

### Changes

- `CRIT-01`: builders can no longer read the grader's files. A new
  `--isolation sandbox` mode (bubblewrap) hides the repository, the user's
  home, and temporary dirs from the builder while keeping its login, and is
  the `run-ab-suite.py` default. The suite refuses `home` and `cli-native`
  unless `--allow-host-repo-access` is passed; records carry
  `host_repo_access` (harness `2.4.0`) and the report flags uncontained
  trials.
- `CRIT-01` follow-up (deep scan, 2026-12-07): closed four sandbox holes. A
  link made on one attempt could mount `evals/` on the next; `/run`, with the
  Docker socket, was visible; the builder could choose what replaced the host
  login file; and it got every login and host variable. A builder now gets
  only its `--provider`'s login and credential variables.
- `CRIT-02`: launch and login failures stop the run instead of corrupting
  it. A builder that never reaches a model on attempt 0 raises a
  `launch_error` crash (no repairs, no `FAIL` record); `run-ab-suite.py`
  stops with exit 4 and a clear message, and `--continue-on-crash` logs other
  crashed trials and runs the rest. `review-pairs.py` charges such a reviewer
  call $0.00, saves it as `LAUNCH_ERROR`, stops with exit 4, and retries it on
  a rerun. The profile's builder command uses `{repo_root}` so it starts from
  any workspace.
- `CRIT-03`: the spend cap holds under concurrency and failures.
  `review-pairs.py` reserves the unknown-call ceiling under a lock before
  each call and settles it in a `finally` block, so parallel auditors cannot
  both pass the cap and a call whose output cannot be saved, or that is
  interrupted (its process group is killed), is still charged. The suite
  passes the remaining budget into each trial, which refuses a repair
  attempt that could pass it. `grade-eval.py` rejects a NaN or infinite
  `usage.cost_usd`.
- `CRIT-02`/`CRIT-03` follow-up (deep scan, 2026-12-07): a signal-killed
  reviewer is charged instead of treated as free; a rejected Codex login stops
  the run free; a logout during a repair stops the suite instead of grading
  `FAIL`; Ctrl-C stops parallel auditors and the builder and keeps their
  spend; one unknown-cost call no longer hides a trial's known spend; a
  builder program that does not exist costs nothing; huge integer costs no
  longer crash; `run-trial.py` now defaults to `--isolation sandbox`.
- `CRIT-04`: `measure-submission.py` no longer leaks secrets or trusts the
  submission's layout. Measured commands get an allowlisted environment with
  a private `HOME` and `TMPDIR`; the work folder starts from `scaffold/`,
  takes only regular files matching `required_files` or `source_globs`
  (symlinks skipped, unsafe manifest paths rejected), restores the grader's
  `bench/` and `locked_files` over any file or folder in the way, and links
  `node_modules`. A KPI printed twice in one repeat fails the measurement, and
  the bench harnesses of tasks `16`, `17` and `18` exit without running
  submission exit hooks, so those hooks cannot forge a KPI line.
- `CRIT-05`: the eval image no longer bakes in secrets or local state.
  `.dockerignore` now drops `.env` and `.env.*` (keeping `.env.example`),
  agent and IDE folders (`.claude` with its worktrees, `.codex`, `.opencode`,
  `.superpowers`, `.idea`, `.vscode`), caches, logs and process files at any
  depth, plus `evals/results` and build output; the image's `/workspace` fell
  from 161 MB to 7.1 MB. A test checks the file with Docker's own pattern
  rules against the installer's exclusions and every tracked file.
- `CRIT-06`: submission code can no longer forge `HIDDEN_OK` or
  `EDGE_CASES`. The nonce now reaches only the hidden phase, on standard
  input, never in an environment variable. `G4` runs every code task's own
  tests first through a new `builder_command` with no nonce, then the hidden
  tests in a fresh staging copy, and kills each gate's process group.
  `EDGE_CASES` lines must carry the nonce (`EDGE_CASES <p>/<t> <nonce>`); any
  other `HIDDEN_OK` or `EDGE_CASES` line fails `G4` as forged, and
  `edge_cases` is `null` when `HIDDEN_OK` is missing, `G6` finds tampering,
  or the total differs from the new `expected_edge_cases` (tasks `14`–`21`).
  Every task's hidden harness reads the nonce before submission code runs
  and keeps it masked: shared parent runners for Python and Node, guards for
  C/C++, Rust, Go, Java and C#, and a hardened in-process harness for task
  `18`. C/C++ hidden builds reject submission objects that define symbols
  outside the task API and, for header-only task `07`, macros beyond the
  standard library. `G6` also flags Rust `no_mangle`, `export_name` and
  `global_asm` and C# module initializers. Adversarial forge tests cover
  tasks `07`, `08`, `15`–`21`; remaining in-process limits are listed in
  `docs/evals/small-model-benchmarks.md`.
- `CRIT-04`..`CRIT-06` follow-up (deep scan, 2026-12-07): graded and measured
  commands now run under bubblewrap with no network and no sight of the
  repository, home or host processes (records carry `grading_jail`; where
  bubblewrap cannot start, such as the eval image, it is `false`). The timing
  helper signs its report; flagged submissions are not measured; task `18`
  runs the submission in a child that never gets the nonce; the Python runner
  rejects unsigned result records; `G6` catches more load-hook spellings,
  cgo, `node:test` in product code and patched built-ins; `.dockerignore`
  drops more secret file names. A determined submission can still cheat inside
  its own test process.
- `HIGH-01`: blind review no longer gives the arm away so easily.
  `blind-pair.py --strip-mode code-only` (the `review-pairs.py` default)
  removes both sides' own tests, Rust test items, and notes, and strips
  comments and docstrings without changing the code (Go stays
  `gofmt`-clean); files it cannot parse
  safely are listed as `strip_errors`. Every mode now also removes
  `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, and `.venv`, and flags four
  more protocol terms. `review-pairs.py` skips pairs with a `BLOCKED` arm or
  a `task_id`/`model_id` mismatch, and runs each reviewer with its prompt and
  answer in a temp folder, so the run directory never appears in its
  arguments, working directory, environment, or prompt. The report counts
  reviews only for pairs in the uplift that did not leak, lists each leaking
  pair once (sealed-mapping leaks included), states the strip mode, drops
  code-only `tests` scores, and warns when the guess rate is above 70% with
  binomial p < 0.05.
- `HIGH-01` follow-up (deep scan, 2026-12-07): code-only blinding no longer
  deletes or changes code (Rust fields and match arms under test attributes,
  regexes after a block, TypeScript `!`, multi-line strings, docstrings the
  code reads). Stripped copies are graded again, and any difference or
  unparseable file puts both sides in `standard` mode. Only graded files are
  shown. A pair blinded again with other code is reviewed again, the report
  takes the last review and record, and its blinding test counts a pair once.
- `HIGH-02`: the builder and the default roles run isolated.
  `claude-trial-agent.py` passes `--strict-mcp-config` and drops
  `POLYGLOT_USAGE_FILE` and every `EVAL_*` variable from the builder's
  environment. `profiles/default.md` runs Claude Code roles with the read-only
  allowlist `--tools Read,Glob,Grep --strict-mcp-config --setting-sources
  project --disable-slash-commands --no-session-persistence` instead of a
  denylist, and Codex with `--ignore-user-config --ephemeral`; Auditor A moves
  to `gpt-6.2-sol`. `validate-workspace.py` now rejects a `claude -p` profile
  command missing any of those flags or using `--disallowedTools`,
  `--mcp-config`, or `--dangerously-skip-permissions`. The three stale
  profiles were re-verified against the CLIs and model catalogs on
  2026-12-07.
- `HIGH-02` follow-up (deep scan, 2026-12-07): the builder could still read its
  usage file's path from the adapter through `/proc`, and a repair attempt
  could erase earlier spend; the adapter now hides itself and each attempt
  writes its own file. The validator also rejects write tools in `--tools`,
  permission bypass and `--add-dir`, however `claude` is started.
- `HIGH-03`: several builder models can share a run directory. Workspaces,
  blinded pairs and reviews are keyed by model and pair in slugged folders (no
  `:`), review rows carry `builder_model_id`, the report shows every section per
  model, and `measure-submission.py --run-dir --overwrite` re-measures cleanly.
  Old model-less folders are used only when one model can own them.
- `HIGH-04`: the G5 scan lexes each language properly, so a comment marker in a
  JavaScript regex, a C++ raw string or a Python f-string no longer hides code,
  nested Rust comments and `pub(crate)` test modules no longer fail it, and a
  file that cannot be lexed is scanned whole. Task 18 catches every package
  import form and `createRequire` and ignores prose in literals. Added the
  missing rules to tasks 03, 05, 08 (`TestMain` in any Go file), 10b and 12.
  The G6 stub scan covers required and source files, except locked ones.
- `HIGH-05`: the sanitizer builds of tasks 06 and 07 stop on the first UBSan
  report, in the public commands and the gates, so signed overflow now fails
  them. A test checks every task's commands and prompt for the flag.
- `HIGH-06`: knobs to calibrate difficulty. `claude-trial-agent.py` takes
  `--max-turns` and `--allowed-tools` (passed as `claude --tools`, which
  removes the other tools); the suite takes `--baseline-gates-mode minimal`.
  Records carry them and the report states them. The docs define two regimes:
  quality uplift with full tools, and pass-rate uplift with a constrained
  builder.
- `HIGH-07`: generated code is no longer told to score itself on the guidance
  rubric. The dev workflow gates it with the six binary gates and a
  defect-severity audit, defines the three audit criteria sets the group audit
  cites, and the group audit table points to them. The Python deep guide says
  the fast path overrides its ten rounds.
- `HIGH-08`: lean installs and the validator agree. The validator's dev-only
  script list and fallback task list match the installer and the task
  inventory, `bench/` is an eval fixture folder, and lean installs leave out
  `profiles/uplift-benchmark.md`. Backticked paths are checked in all five
  installed workflow docs. Profile checks now cover `pins`, role-to-harness
  membership and constraint types. The model-neutral check covers two more
  workflow docs and more model names, and the execution loop names no model.
- `HIGH-09`: CI checks what it ships. The workflow token is read-only, a new
  push to a pull request cancels its older run, and the eval container now runs
  on pull requests that touch evals, scripts or its inputs. New
  `grade-eval.py --verify-bench` runs every measure bench once against its
  reference (`measure-submission.py --repeats-override` for a single
  submission), and a `measure` task needs a `bench/`. The container pins
  Node.js 26.14.0, Go 1.27.4 and Rust 1.100.1 to match the language baselines,
  and checks a published checksum for every download.
- `HIGH-10`: the ten Tier-2 cards have the four sections the workflow tells a
  builder to read: failure traps, bad and good code, an edge-case checklist and
  a verification gate. The validator holds all 24 cards to that contract (at
  least four traps, no placeholder commands, at most 260 lines).
- `MED-01`: the C and C++ tasks that require `CHECK` (16, 17, 21) now fail
  `G4_tests` when the builder's test program calls none, instead of passing on
  an empty `main`. The hidden phase still runs, so the edge-case tally is kept.
- `MED-02`: usage and spend edge cases. A list-wrapped error result keeps its
  cost; a cut-off or malformed `usage.jsonl` line counts as a call of unknown
  cost instead of vanishing; a half-written character no longer crashes the
  timeout path. The report ignores non-finite numbers, lists superseded
  reviews, and charges unknown costs in the per-arm table as it does in the
  stage table. Codex usage stays last-event-wins because it is cumulative.
- `MED-03`: a Claude result with `is_error` is an `ERROR` review, not a broken
  or even accepted one. Arm names in a task prompt or review are redacted only
  where they identify an arm (gate evidence stays fully redacted), and a
  prefixed contract line (`Auditor A: FINDING HIGH ...`) is rejected instead
  of being silently skipped.
- `MED-04`: harness 2.5.0 records `temperature` as null unless one is set,
  and times each trial, measured command and reviewer call. The report
  states that temperature was not controlled, adds mean cost per run and per
  call and wall-clock time per stage, takes `--headline-note`, and lists
  one-sided measurements. A KPI missing from any repeat fails the command.
- `MED-05`: the eval CLIs reject bad input with exit 2 and a message on
  stderr, before any builder or reviewer runs: repeated tasks, seeds or arms,
  `--append` onto recorded trials, zero timeouts, unknown tasks, a missing
  `--context-file`, and trial records without a pair or task id. The record
  validator covers every schema field and checks the gate counts.
  `run-trial.py` gains `--max-repairs` and `--keep-workspace`,
  `run-ab-suite.py` gains `--shuffle-seed`.
- `MED-06`: the text-diff bench times itself with Python instead of GNU
  `date`, peak memory is KiB on macOS too, GPU sampling copes without
  `/proc`, and the benchmark guide names Linux or the eval container as the
  supported host.
- An end-to-end test runs the five uplift commands (build, measure, blind review,
  report, spend) as real subprocesses with stub models and rebuilds the report
  from its own rerun command. `uplift-spend.py` gained a command line that prints
  the same totals the budget cap and the report use.
- Language baselines re-verified on 2026-12-08: Node.js 26 everywhere,
  current TypeScript tooling, Python development pins, and the Zig, PHP, Ruby,
  R, Lua, Dart, Kotlin, Java, Swift and .NET versions. Fixed three card
  snippets (unpinned `govulncheck`, a leaked temp file, an unchecked cast),
  synced the navigation docs, and moved the last `unittest` files to pytest.
- Added Gemini CLI, Cursor, and GitHub Copilot adapters and install targets.
  Adapters use `python3` and say the validator is for work on the skill itself.
  Finished plans and audit logs moved to `docs/workflow/archive/`, which
  installs leave out; `docs/workflow/readme.md` lists the active workflows.
- Eight held-out eval tasks (`22`–`29`) for cards that had none: Go, Java, C#,
  SQL, JavaScript with React, HTML and CSS, Bash, PHP and Ruby. Each runs the
  submission as a separate process, keeps the nonce and expected output away
  from it, reports `EDGE_CASES`, and has a `measure` benchmark. The eval image
  adds ShellCheck, PHP and Ruby. Measuring now uses the image's preinstalled
  Node dependencies. Zig still has no task.
- `run-ab-suite.py --require-clean-git` stops with exit 2 before the first trial
  when the checkout has changed or untracked files, or when `git status` cannot
  run. `.gitignore` now covers agent, harness and editor folders and
  background-run `.out` and `.pid` scratch files.
- Tasks `01` to `10b` now declare `"split": "core"`, and
  `validate-language-guidance.py` fails on a `task.json` split that is missing or
  differs from `evals/task-inventory.json`, or a split list naming an unknown task.
- A kept trial workspace is now copied to a temporary sibling and renamed, so a
  failed copy leaves nothing behind. Links in the bundled protocol text are
  resolved as text, never against the host's files; the bundle is unchanged.
- Runtime measurement records `gpu_time_ms` beside `gpu_mem_mib` for GPU tasks,
  from sampled per-process utilisation, and the measure jail now lets those
  tasks open the GPU (it could not before). The report and the judge show it and
  drop negative or non-finite figures. The grading jail still has no GPU.
- Release review, hidden tests: a submission could fake a pass on the Python
  tasks by planting a module beside the grader's runner, and on tasks `22`–`29`
  also by compiling the hidden cases into itself. Grader scripts now run as
  `python3 -I`, the black-box runner deletes the cases before it builds, and
  the Node runners ignore `SIGUSR1`, which opened a debugger in the Vitest
  runner.
- Release review, measurements: a submission could rewrite the benchmark
  between repeats or write its own figure into task `14`'s output. Every repeat
  now starts from the post-build state, Python harnesses are isolated, and
  task `14`'s harness is non-dumpable.
- Release review, tasks: `27` now catches a recursive search and a followed
  link; `26` accepts composition-event IME handling and nested CSS and rejects
  `outline: none`; `25` rejects a trigger in `index.sql`; `22` tests the longest
  allowed key.
- Second release review: the kernel keyring passed data between sandboxes, so
  the submission's own tests could hand the hidden cases to the graded run, and
  sandboxed code could see the caller's keys. The grading and builder sandboxes
  now refuse the keyring calls, and the submission's tests run without
  `hidden-tests/`. Task `15`'s benchmark is a non-dumpable Python harness (its
  binary could write the timing), work left to an orphaned process now counts
  in CPU and memory, and `25` accepts `ANALYZE` in `index.sql`.
- Third release review: on compiled tasks the compiler could read the nonce off
  the gate shell's standard input, so a faulty C submission passed `G4`. Hidden
  tests are now built by a step that gets no nonce. The keyring change had also
  left `SIGPIPE` ignored in every sandbox, which broke shell pipelines; the
  sandboxes now pass on default signals and an unchanged environment, blank the
  key listings and refuse `cachestat`. `G1`–`G3` run without `hidden-tests/`
  unless they need them, `G5` and `G6` scan an unexecuted copy, and task `15`'s
  benchmark times output that a child writes after the binary exits.
- Fourth release review: the C and C++ symbol check read a different object
  from the one linked; the Go task reported success when its test was skipped;
  and submitted C# could add a static constructor that ran before the harness.
  All three are fixed.
- Fifth release review, for regressions only: a C or C++ solution that exported
  a variable of its own API failed the symbol check, and a caller's
  `CARGO_TARGET_DIR` made every Rust hidden build fail. Both are fixed.
- Sixth release review, of those fixes: a caller's Cargo folder settings could
  still fail the other Rust gates, which are read-only outside their stage. No
  gate receives them now. The C++ symbol check also
  failed correct code in the API namespace (explicit template specializations,
  virtual-function thunks, `thread_local` variables and reference temporaries),
  accepted a function outside it that returned a type from it, and listed an
  outside variable twice.
- The first CI run on GitHub showed that every C# gate failed where the .NET
  CLI had not yet run for that SDK: the jail mounted `~/.dotnet` read-only and
  the CLI writes first-run files there. The folder is now writable inside the
  jail, its contents are not, and what is written is thrown away.
  Links in the folder stay links, so a `dotnet` linked from a system install
  still finds it (a link into a folder the jail hides leads nowhere there), and
  a folder that cannot be listed is mounted whole. The next run showed .NET 11
  failing on `XDG_RUNTIME_DIR`, a folder under the hidden `/run`; each grading
  sandbox now has an empty one of its own.

## Unreleased: protocol uplift benchmark

Branch `feat/protocol-uplift-benchmark`, 2026-12-05.

### Why this change exists

The eval suite checked that the protocol's files are sound, not whether they
help a low-end model build better software. This benchmark builds each task
twice with Haiku 5.5, once without the protocol and once with it, then
grades both with hidden tests and runtime measurements and has two blind
auditors from different model families review each pair before a judge merges
their findings.

### Changes

- Five held-out tasks, `14-python-log-query` to `18-ts-semver-resolver`, with
  reference and faulty solutions and edge-case tallies, hardened in up to two
  tuning passes each (see the pilot deviation in
  `docs/workflow/archive/protocol-uplift-benchmark-design.md`).
- Scripts to run arms in pairs, measure submissions, blind and review pairs,
  total campaign spend against a cap, and build the report; the
  `uplift-benchmark` profile names the model stack.
- `validate-workspace.py` skips the builder workspaces and blinded copies a
  run keeps under `evals/results/<run>/`, and `.gitignore` excludes them.

## Unreleased: delusion antipattern

Branch `feat/delusion-antipattern`, 2026-12-05.

### Why this change exists

Big, "delusional" goals in a prompt can pull out big work, but a model can
then report the goal instead of what it measured. The idea comes from a post
by `@poteto` on X (2026-11-28) and the replies saying it did not work.

### Changes

- `docs/languages/top-llm-coding-nuances.md` names **Delusion** as a failure
  mode, with how it shows up, a bad and a good report, and the check: each
  claim sits next to the command output that backs it, or is marked not met.
- `docs/languages/do-not-generate-policy.md` adds a hard stop for it, so it is
  loaded on the fast path and in the eval treatment bundle.

## Unreleased: edge-case eval tasks

Branch `feat/edge-case-eval-tasks`, 2026-12-05. Builds on
`feat/edge-case-runtime-correctness`.

### Why this change exists

The edge-case protocol had no way to be measured: the existing tasks hit
`100%` in every arm for `claude-haiku-5-5`, and the treatment bundle did not
include the protocol doc.

### Changes

- Three edge-case tasks, `19-python-word-rank`, `20-rust-range-merge`, and
  `21-c-utf8-validator` (IDs `14`-`18` are reserved for the protocol uplift
  benchmark pilot). Their hidden tests cover ties, limit and limit+1,
  `i64` overflow, Unicode normalization, malformed UTF-8, exact exit codes, and
  byte-exact output. Each faulty fixture passes its own obvious tests and fails
  one edge case at `G4_tests`.
- `scripts/run-eval.py` adds `docs/workflow/edge-case-protocol.md` to the
  treatment bundle.
- `scripts/run-ab-suite.py --max-repairs 0` records only the first attempt, so a
  record's `G4_tests` status is pass@1 on G4.
- Each new task's hidden tests run every edge case even after one fails, then
  print `EDGE_CASES <passed>/<total>` as the last `G4` stdout line, after
  `HIDDEN_OK <nonce>` (printed only when every case passes).

### Known limits

- A smoke run of `claude-haiku-5-5` (effort `low`, first attempt only, 1 seed,
  `cli-native` isolation) passed all three tasks in both `baseline` and
  `treatment`: the same ceiling as the earlier pilot. The records are not
  published, because they predate the renumbering and the `EDGE_CASES` line.

## Unreleased: edge-case protocol for runtime correctness

Branch `feat/edge-case-runtime-correctness`, 2026-12-05.

### Why this change exists

Small and fast models iterate until code compiles, then stop. The code builds
but gives wrong output on edge cases because nothing made them test those
cases. Gate G4 now needs runtime proof, not only a passing build.

### Changes

- New `docs/workflow/edge-case-protocol.md`: an edge-case matrix written before
  code with expected outputs taken from the spec, a ten-class edge-case
  catalog, red-first tests seen failing on a stub, runs of the real entrypoint
  on every spec example, a three-mutant probe, changed-line branch coverage of
  `90%` where a coverage tool exists, property or differential tests for
  parsers and math, and optional independent tests from a second model.
- `SKILL.md`, `docs/workflow/small-model-execution-loop.md`, and
  `docs/languages/pre-codegen-checklist.md` load the protocol and tighten G4.
- Every Tier-1 card has a new `## Edge-Case Checklist` with language-specific
  inputs to test. The language validator requires it, with at least 5 items,
  and requires the protocol doc. Lean installs keep the protocol doc.

### Known limits

- The eval suite has not yet measured the effect. The grader still checks G4
  with hidden tests only; it does not check the matrix, red run, or mutants.
- Tier-2 cards do not have the checklist yet.

## Unreleased: model-agnostic audit gate and round one fixes

Branch `feat/model-agnostic-roles`, 2026-10-11. This is a large change. It adds
an audit gate, makes the audit roles work with any capable model, and fixes
the problems a full audit of the repository found. Each section says what
changed and why. The last sections say what was not done and where the known
limits are.

### Why this change exists

The protocol's default workflow uses Claude Code with Codex. Users who run
OpenCode or another harness with open-weight models (DeepSeek, Kimi, GLM and
others) need the same quality gate without being tied to one model name. New
models also appear often, so the protocol describes roles by capability and
keeps model names in small profile files that are easy to replace.

### Changes to the required workflow

These change what a user of the protocol is told to do.

- `SKILL.md` has a new step 9: split work into artifact groups and pass each
  group through the dual-auditor gate. Validation is now step 10, and it says
  to run from the skill root and that it checks the protocol repository, not
  the project being generated.
- `docs/workflow/dev-workflow.md` has a new "Artifact-Group Dual-Auditor Gate"
  section, a new item in the final pass, and the audit workflow in its guidance
  priority list.
- `docs/workflow/dev-workflow.md`, "Git And Release Controls": the rule to use
  `GITHUB_PAT` strictly and to refuse cached credentials is replaced. Git and
  GitHub operations now use `gh auth`, checked with `gh auth status`, and
  personal access tokens are not used. The rule that a token is never written
  into a remote, repository config, shell history, or document is kept.
  Earlier audit logs still mention `GITHUB_PAT` because they record what was
  true at the time.
- `contributing.md`: "Do not submit changes that reduce the validation score
  below `100/100`" is now "Do not submit changes that make
  `python scripts/validate-workspace.py` fail". The validator has no score.
- `readme.md`: the one-line install commands use `mktemp -d` instead of a fixed
  `/tmp` folder and no longer pass `--force`. Adding `--force` replaces an
  existing install. A Windows note was added.

### Added

**Audit gate (per artifact group, two independent auditors)**
- `docs/workflow/artifact-group-audit-workflow.md`: the procedure. An
  orchestrator splits work into artifact groups. Two auditors from different
  model families score each group. Only the orchestrator edits files; auditors
  and workers are read-only. The gate passes when the mean of the two totals is
  at least `85` and no auditor raised a CRITICAL finding. A group that still
  fails after gate round 3 stops and is reported to the maintainer.
- `scripts/score-audit-gate.py`: the scorer. It reads two auditor outputs,
  adds up each criterion score itself, and ignores the total the auditor
  wrote. Exit codes: `0` gate passed, `1` gate failed, `2` invalid input. The
  scorer does not count rounds; that is a workflow rule.
- Degraded independence mode for harnesses that have only one model family.
  It is labeled in the audit log and needs a mean of at least `90`.
- Output contract: exactly ten `VERDICT <criterion>: n/10` lines and any
  number of `FINDING <CRITICAL|MAJOR|MINOR> file:line text` lines. A
  `TOTAL: n/100` line is optional and advisory. The scorer ignores it. A
  contract line that is malformed, indented, or decorated (bulleted, quoted,
  bold, numbered) makes the scorer exit `2` instead of being skipped.

**Model-agnostic roles**
- `docs/workflow/archive/model-agnostic-roles-design.md`: the approved design. Four
  roles by capability: orchestrator, auditor A, auditor B, worker.
- `docs/workflow/role-resolution.md`: harness classes, what a harness must
  provide, a table of observed harnesses (12 rows: 11 harnesses and one model
  runner), and rules for unknown harnesses.
- `profiles/default.md`, `profiles/opencode-open-weights.md`,
  `profiles/template.md`: where model names belong. Each profile holds a JSON
  block that the validator checks.
- Adapters for Claude Code, Codex, and OpenCode now point to `SKILL.md` and
  the profiles instead of repeating the rules.

**Validator and tests**
- `scripts/validate-workspace.py` now also checks: profile structure; that
  `SKILL.md`, the dev workflow, and the audit workflow name no model; that
  `SKILL.md`, the dev workflow, `readme.md`, and `docs/AGENTS.md` link the
  audit workflow; that the audit workflow, the dev workflow, and `SKILL.md`
  state the `85` threshold; that the scorer file exists; and that the script
  tests pass.
- New tests: 39 for the scorer, 26 for the validator, 5 for the installer.
  All use the standard library `unittest`.

**Protocol rules**
- Basic rule, now the first rule in `SKILL.md` and
  `docs/language-guidelines.md`: take the minimal path, with the minimal
  change, that produces the desired effect.
- Comment rule: code comments and docstrings use plain US English at about a
  6th grade level, say why and not what, and avoid filler, hype, edit
  narration, banners, and emoji. The canonical text is in
  `docs/language-guidelines.md`. Short pointers are in `SKILL.md`, the
  pre-code checklist (new steps 11 and 12), the scoring rubric (criterion 4),
  the language file template, and the failure modes in
  `docs/languages/top-llm-coding-nuances.md`. The rule is applied by review
  and scoring. No script checks it.

**Planning records (all under `docs/workflow/archive/`)**
- The round one upgrade plan (ranked P0 to P3 items), the implementation
  plans for each wave, and the audit logs. These are history. Some lines in
  them are out of date now (for example test counts and a hardcoded score that
  was later removed). Read the workflow and profile files above for current
  behavior.

### Changed

**Scripts**
- `scripts/install-skill.py`: the OpenCode and Codex default install paths
  are now `~/.config/opencode/skills` and `~/.agents/skills`. A forced
  replace refuses a target unless it is named `the-polyglot-protocol`, is not
  the source folder or one of its parents, and holds a `SKILL.md`. No longer
  copied: `.git`, `.venv`, caches, `.superpowers`, `node_modules`, `tests/`,
  any `.env*` file, and every `docs/workflow/` file except `dev-workflow.md`,
  `artifact-group-audit-workflow.md`, and `role-resolution.md`.
- `scripts/validate-language-guidance.py`: removed a hardcoded perfect score
  line it printed after every run. The validator checks structure, not
  quality.
- Comments and docstrings in `scripts/score-audit-gate.py`,
  `scripts/validate-workspace.py`, and two test files were rewritten to follow
  the comment rule. The code is identical, which was checked by comparing the
  syntax trees before and after. The scorer's `--help` text is its module
  docstring, so that text changed. One deliberate code change was made in its
  own commit: the validator's top note is now a real module docstring and no
  longer cites a `PYTHON.md` guide under docs, which does not exist.

**Documentation fixes from the round one audit**
- Required paths and skill references that pointed to files or skills that do
  not exist were corrected in `docs/AGENTS.md`, the dev workflow,
  `docs/languages/index.md`, `docs/languages/maintenance-policy.md`, and
  `docs/languages/pre-codegen-checklist.md`.
- `docs/languages/score-report.md` and the readme describe the report as a
  structural check, not a quality score. The `SKILL.md` label is now
  `Current status:`.
- Node.js baselines: the Active LTS pin is now `24.21.0` (was `24.16.0`) and
  npm `11.19.0` (was `11.13.0`) in the language guidelines, the JavaScript and
  TypeScript guides, and the dev workflow.
- A correction section was added to
  `docs/workflow/archive/validate-scripts-packaged-skill-coverage-changelog-entry.md`
  listing claims in that earlier entry that were not true.
- Two audit records showed a local home directory. They now use `~/`.

**Language guidance**
- Tooling blocks that failed on a clean checkout were fixed for Swift (lint
  and format commands), C and C++ (configure step), Rust (`cargo test --doc`,
  `cargo install cargo-audit --locked`), Go (`govulncheck`), R
  (`testthat::test_local()`), and Dart (Flutter packages use
  `flutter pub get`). The Zig guide now says not to generate `@cImport`,
  which is deprecated in Zig 0.16 and removed in 0.17.
- Security bullets were added to the HTML, Java, Kotlin, R, and SQL files,
  and tightened after review.
- TypeScript guide: the ESLint baseline uses `@eslint/js@10.0.1` and ignores
  `dist`. The `tsconfig` sets `"types": ["node"]` and adds `rootDir`,
  `outDir`, and `include`. The guide explains `declarationMap`, the `Bundler`
  resolution pairing, and the TypeScript 6.0.x and typescript-eslint peer
  range.
- Python guide: the `pip_audit` command was fixed and the `S101` ignore is
  applied where tests live. An invented `str.masked` example was removed.
  `git clone` uses `--` before untrusted values, and a URL scheme allow-list
  comes before cloning. `requests` is pinned to 2.34.2 (versions before 2.32.4
  have CVE-2024-47081). The scrypt example uses `n=2**17` with
  `maxmem=2**28`, and Argon2id is listed first. The bcrypt 72-byte limit is
  noted, `itertools.batched` and PEP 695 syntax are marked as Python 3.12, and
  Windows batch-file subprocess risks were added. The `secure_delete`
  overwrite example was removed. The guide now says overwriting does not work
  on SSDs or on journaling and snapshot filesystems, and recommends
  encryption at rest.

### Fixed before release

None of the files below existed in a release. These are defects found by
review while building this change and fixed before it ships.

- Scorer bypass: a CRITICAL finding written with decoration (`- FINDING
  CRITICAL ...`, a quote, bold, or a number) was ignored and let the gate
  pass. It now exits `2`. Later commits widened detection (`0f38e5a`,
  `58fdcf5`).
- Scorer crash: a lock file with a non-string `independence` value raised an
  exception. It now exits `2`. Undecodable audit and lock files also exit `2`.
- Profile validator: wrong-typed JSON no longer crashes the check. A profile
  that gives both auditors the same model in `fallback` is an error. The same
  model in `pins` is not checked.
- OpenCode profile: the command used an agent name defined nowhere and a
  `--format json` flag that prints raw events. The profile now documents the
  agents to add to `opencode.json` and requires `mode: "all"`.
- Claude Code profile: the disallowed tools now include Bash and
  NotebookEdit, so read-only roles cannot write files.
- Workspace validator: hidden directories (such as `.git` and
  `.superpowers`) are skipped when checking file names.

### Security

- Read-only auditors: the workflow requires the orchestrator to snapshot the
  working tree before and after each auditor or worker run and to reject the
  run if it changed. This is a procedure in the documents. No script performs
  it yet.
- Guidance fixes above add safer defaults for untrusted input in Python
  (`git clone --`, URL scheme allow-list, password hashing parameters,
  dependency audit command), R, SQL, Java, Kotlin, and HTML.
- Scan on 2026-10-11: no secrets, tokens, or keys in the tracked files at HEAD
  or in the lines this branch adds. The current tree has no machine-specific
  paths. Earlier commits still contain a local home path in a few lines (one
  added by this branch in `8ec4ec5`, a few already on `main`), and commit
  metadata includes the maintainer's author email.

### Not done in this change

- A full version-pin refresh. Only the Node.js LTS and npm baselines and the
  `requests` example pin were updated. The other pins in the P1 table of the
  upgrade plan (Python, Go, Rust, Zig and similar) are unchanged and each
  needs a maintainer decision. Node 24 enters Maintenance on 2026-10-20 and
  the plan proposes re-pinning to Node 26 on 2026-10-28.
- About 1,900 MAJOR and MINOR findings from the per-language audits. Only the
  highest-ranked items were fixed. The individual findings are not recorded
  in the repository.
- De-duplicating the boilerplate that repeats across language files.
- The dynamic role resolver, dispatcher, and qualification probe. The design
  describes them. Today the user or the profile picks the models.
- A dry-run mode and staged replace for the installer.
- A validator check for the comment rule. The rule is applied by review and
  the scoring rubric.
- The GitHub setting for private vulnerability reporting. A maintainer must
  turn it on in the repository settings.

### Known limits

- This branch was not put through its own gate. The audit log
  `docs/workflow/archive/model-agnostic-roles-audits.md` records the gate as `N/A`
  for these groups. Per-task and whole-branch reviews stood in. The only gate
  run on record is round 1 on the repository before these fixes, and the fixes
  were not re-scored.
- The scorer rejects a decorated line only when it contains `VERDICT`,
  `TOTAL`, or `FINDING` with a capital severity word. A CRITICAL finding
  written without the word `FINDING` (for example `- CRITICAL: a:1 text`),
  with a lowercase severity, or in mixed case is treated as prose and is not
  caught. The step where a worker greps the auditor output for CRITICAL lines
  and the orchestrator reads them is the backstop.
- Degraded independence reduces how independent the two audits are. The log
  says so and the pass mark is higher, but it is not equal to two model
  families.
- Profiles hold dated facts about harnesses. The validator warns when
  `verified_on` is more than 30 days old. A project profile at
  `.polyglot/profile.md` is not validated yet.
- `SKILL.md` says model names live only in `profiles/`. Model and harness
  names also appear in the design record and the harness table. The validator
  checks only `SKILL.md`, the dev workflow, and the audit workflow.
- The installed copy does not include `model-agnostic-roles-design.md`, which
  `role-resolution.md` mentions.
- The Go guide uses `govulncheck@latest`, a floating tag.
- Pre-existing inconsistencies that were not changed: `docs/AGENTS.md` still
  says the workspace has no source or test directories, and
  `docs/languages/python/python.md` says not to use `unittest.TestCase` while
  all three test files use `unittest`.
- Guidance changes were checked against primary sources and reviewed.
  Examples were not built or run as a test matrix.
