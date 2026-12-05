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

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
