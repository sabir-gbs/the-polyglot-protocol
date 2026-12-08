# Bash

Use Bash only for thin local glue, shell startup snippets, or commands that must
run directly in a POSIX-like shell. Prefer Python for reusable, cross-platform,
or complex automation.

## Runtime

- Verify Bash when Bash-specific features are used.
- Do not assume GNU tools on macOS.
- Do not use Bash for Windows-native automation unless explicitly required.

## Tooling

```sh
bash --version
shellcheck script-name.sh
```

## Generation Rules

Start scripts with `set -euo pipefail`. Quote expansions, check command
availability, avoid parsing `ls`, use arrays for argument lists, and keep sudo
commands explicit. Add a dry-run mode for destructive or bulk operations.

## Source Documentation And Comments

Document script purpose, required environment variables, external commands,
privilege requirements, and destructive side effects at the top of reusable
scripts. Comment non-obvious quoting, traps, subshells, sudo boundaries, and
platform-specific behavior. Avoid comments that merely translate a command name.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `local out=$(cmd)` | `local` returns `0`, so the failure of `cmd` is lost | Declare first: `local out; out=$(cmd)` |
| `((count++))` under `set -e` | Returns status `1` when `count` is `0`, so the script exits | `count=$((count + 1))` |
| Relying on `set -e` in a function used by `if`, `&&`, or `\|\|` | errexit is off there, so later commands still run | Check each critical command: `step \|\| return 1` |
| `for f in $(ls *.log)` | Word splitting breaks names that hold spaces | `for f in ./*.log; do [ -e "$f" ] \|\| continue` |
| `rm -rf "$dir/"*` with an unset `dir` | Expands to `/*` | `set -u` and `"${dir:?}"` |

## Idiomatic Code Patterns

```bash
# BAD: unquoted, hides the curl failure, overwrites the target with junk
bad_fetch() {
  local body=$(curl $1)
  echo $body > $2
}
```

GOOD:

```bash
#!/usr/bin/env bash
set -euo pipefail

# fetch URL DEST: DEST changes only when the whole download succeeds.
fetch() {
  local url=$1 dest=$2 tmp
  tmp=$(mktemp "${dest}.XXXXXX") || return 1
  if ! curl --fail --silent --show-error --max-time 30 --output "$tmp" -- "$url"; then
    rm -f -- "$tmp"
    return 1
  fi
  mv -f -- "$tmp" "$dest"
}
```

## Best Practice Examples

- Bad: parse JSON with `grep`, `cut`, and fragile word splitting. Good: call
  `jq` when it is an approved dependency or move the parsing into Python.
- Bad: run `rm -rf "$path"` without validation. Good: require `--dry-run`,
  validate the path, print the planned deletion, and require explicit approval.
- Bad: loop over command output with `for item in $(cmd)`. Good: read lines with
  `while IFS= read -r item; do ...; done` and quote every expansion.

## Project Discovery And Structure

Before generating shell code, inspect existing scripts, shebangs, ShellCheck
config, Makefiles, task runners, and supported platforms. Keep reusable logic in
Python when it grows beyond simple command orchestration. Place scripts where the
repo already keeps automation and document required environment variables.

## Design Patterns And Architecture

Avoid design-pattern abstractions in Bash. Use small functions, clear command
pipelines, explicit cleanup traps, and argument parsing. For state machines,
complex parsing, retries, or cross-platform logic, switch to Python instead of
building a Bash framework.

## Algorithmic Complexity And Dynamic Programming

Do not implement dynamic programming or complex algorithms in Bash. Keep shell
work linear over files or arguments when possible. Avoid nested command
substitution loops, repeated process spawning inside large loops, and parsing
large data with shell text tricks. Move non-trivial `O(n)`, indexing, or dynamic
programming work to Python.

## Senior Architecture Decisions

Do not build queueing, orchestration, retries, or distributed workflows in Bash.
Use Bash only to invoke well-defined tools. For background jobs, scheduling,
state tracking, backpressure, or idempotent processing, use Python or an
existing scheduler/queue system. Keep shell scripts restartable and safe to run
twice.

## Concurrency Parallelism And Hardware Acceleration

Avoid complex concurrency in Bash. Use `xargs -P`, `parallel`, or background jobs only for simple independent commands with bounded parallelism and clear failure handling. Do not manage GPU work directly in shell beyond invoking tested tools. For coordination, retries, queues, or shared state, use Python or the platform scheduler.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- A file name with spaces, a newline, or a leading `-`: quote it, pass `--`,
  and pair `find -print0` with `xargs -0`.
- A glob that matches nothing stays literal: test `[ -e "$f" ]`.
- A last line with no newline: `while IFS= read -r line || [ -n "$line" ]`.
- `n=08`: `$((n))` fails as bad octal; use `$((10#$n))`.
- A run stopped by Ctrl-C or `SIGTERM`: a `trap` removes temp files and a
  second run still works.
- BSD and GNU tools differ (`sed -i`, `date -d`): test on each target OS.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
git ls-files -z '*.sh' | xargs -0 -r -n1 bash -n
git ls-files -z '*.sh' | xargs -0 -r shellcheck
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
