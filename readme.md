# The Polyglot Protocol

![The Polyglot Protocol featured graphic](assets/polyglot-protocol-featured.png)

A senior-engineer protocol for polyglot code generation (codebases that span
multiple programming languages, frameworks, or runtimes), built specifically so
**smaller, faster, and cost-efficient coding models**—such as Gemini 4 Hydrogen,
GPT-6 Luna, Claude Haiku, GPT Terra, Claude Sonnet, DeepSeek Flash, Qwen, GLM,
and Inkling—can consistently produce **high-performance, well-designed, accurate,
verified production code**.

This project packages a portable, low-token skill for Codex, Claude Code,
OpenCode, and other skill-capable coding agents. Through progressive disclosure,
compact Tier-1 language cards, concrete Bad-vs-Good code patterns, failure-trap
tables, and binary compiler/linter/test verification gates, it turns fast models
into disciplined senior engineers without context overload or guesswork.

The Polyglot Protocol is a protocol, not a framework: it does not replace an
agent runtime, command system, planner, or orchestration layer. Instead, it
defines the engineering standards those systems should follow. Frameworks such
as OAC Framework and other agent-control systems can use it as a complementary
quality layer for language choice, repository discovery, dependency discipline,
testing, security, validation, and final review.

## The Problem

Most coding agents can write code quickly, but speed is not the same as
engineering judgment. In polyglot projects (projects that use multiple
programming languages, frameworks, or runtimes), agents often guess at APIs,
ignore repository conventions, choose the wrong language for the job, add
unnecessary dependencies, skip validation, or produce code that looks plausible
but fails under review.

Without explicit guardrails, LLMs and coding agents do a lot of guesswork. Some
models guess well enough to get by. Others burn tokens chasing dead ends:
invented package names, unsupported flags, stale API assumptions, mismatched
framework patterns, or fixes that solve the wrong problem.

That problem compounds across languages and tools. A useful agent has to know
when to preserve TypeScript patterns, when an operational script should be
Python, when SQL needs parameterized queries and rollback notes, when
platform-native code is required, and when a missing test, unsafe dependency, or
unsupported toolchain is a hard stop.

Without a protocol, every agent session becomes a one-off negotiation. You
spend time re-explaining standards, correcting invented behavior, tightening
vague plans, and asking for the validation the agent should have run already.

## The Solution

The Polyglot Protocol gives coding agents a portable senior-engineer operating
standard before they generate code.

It tells agents how to inspect the repository, preserve existing conventions,
choose the right language, verify current tooling, avoid invented APIs,
document risk, handle unsupported checks honestly, and validate the result
before calling work complete.

The result is not a new agent framework. It is the quality layer you can place
inside the tools and frameworks you already use: Codex, Claude Code, OpenCode,
OAC Framework, custom agent workflows, or team-specific automation.

Frameworks control the workflow. The Polyglot Protocol controls the engineering
bar.

## Why Use A Protocol?

| Without A Protocol | With The Polyglot Protocol |
|---|---|
| Agents guess at APIs and flags | Agents verify before relying on tools or APIs |
| Generic code ignores repository conventions | Code follows existing language, framework, and project patterns |
| Language and runtime choices drift | Language choice follows documented decision rules |
| Validation is skipped or vague | Validation is required: checks that do not apply are predeclared `N/A`, and applicable checks with a missing tool are `BLOCKED`, never `PASS` |
| Dependencies get added casually | Dependencies require justification, version checks, and risk review |
| Every session needs the same standards explained again | Standards are portable and reusable across agents |

## How It Works

```text
Your coding request
↓
Repository discovery
↓
Language and framework decision rules
↓
Security, dependency, and validation guardrails
↓
Agent implementation
↓
Protocol audit and final verification
```

## Best Used With Agent Frameworks

The Polyglot Protocol does not replace frameworks such as OAC Framework,
OpenCode workflows, Claude Code plugins, or custom agent systems. It gives
those systems a stronger engineering standard to follow.

Use your framework for orchestration, commands, approvals, and agent routing.
Use The Polyglot Protocol for language choice, dependency discipline,
repository conventions, validation, security, and final review.

## Is This For You?

Use The Polyglot Protocol if you:

- Work across multiple languages, frameworks, or runtimes.
- Use coding agents for production code, not just prototypes.
- Want agents to stop guessing at APIs, dependencies, and project conventions.
- Need repeatable validation, security, testing, and review expectations.
- Already use Codex, Claude Code, OpenCode, OAC Framework, or custom agent
  workflows.

Skip it if you:

- Only want a fully autonomous agent framework.
- Do not care whether generated code follows existing repository conventions.
- Are experimenting with throwaway prototypes where validation does not matter.

## Try This Test

Ask your coding agent to modify a real project that uses more than one language
or framework. Then check:

- Did it inspect the repository before choosing an approach?
- Did it preserve existing conventions?
- Did it invent any APIs, flags, package names, or config keys?
- Did it justify new dependencies?
- Did it run the right validation?
- Did it explain unsupported checks honestly?

If you have to ask for these things manually, you need a protocol.

## What It Includes

- `SKILL.md`: progressive-disclosure skill entrypoint (load only what the task needs)
- `docs/workflow/small-model-execution-loop.md`: compact 5-step execution loop,
  error-driven repair protocol, and binary completion gates built for smaller
  and fast models
- `docs/workflow/edge-case-protocol.md`: edge-case matrix, edge-case catalog,
  red-first tests, real entrypoint runs, and a three-mutant probe so code that
  compiles also gives the right output
- `docs/languages/`: individualized guidance for **24 languages, runtimes, and
  frameworks** — **14 Tier-1 2026 priority cards** and 10 Tier-2 cards, each
  with small-model failure traps, idiomatic Bad-vs-Good code patterns, an
  edge-case checklist, a runnable verification gate, and a strict
  `<= 260`-line compact limit
- `docs/languages/universal-guardrails.md`: shared test-first, refactoring,
  senior decision, final guardrail, and LLM coding guardrail standards
- `docs/languages/<language>/readme.md`: human-readable quality,
  completeness, and accuracy decisions for each language and runtime
- `evals/` + `docs/evals/small-model-benchmarks.md`: **31 executable A/B eval
  task packages** (pinned scaffolds, grader-owned hidden tests, reference &
  faulty fixtures, JSON schema, Dockerfile) plus `scripts/run-eval.py` and
  `scripts/grade-eval.py`
- `docs/language-guidelines.md`: language selection and default-script policy
- `docs/workflow/dev-workflow.md`: optional formal workflow, Docker, Lighthouse,
  and browser QA profiles
- `docs/workflow/artifact-group-audit-workflow.md`: per-group dual-auditor
  audit gate, roles, output contract, and pass rules
- `docs/workflow/role-resolution.md`: how audit roles map to models and
  harnesses
- `profiles/`: default and open-weight model profiles, and a blank template
- `scripts/validate-workspace.py`: full local validation (structure, naming,
  frontmatter, Tier-1 line/section contracts, eval manifests, profiles, and
  link/path integrity)
- `scripts/score-audit-gate.py`: scores a dual-auditor artifact-group gate
- `scripts/install-skill.py`: portable skill installer with `--dry-run`, atomic
  staged replacement, and path/unrelated-directory safety guards
- `tests/`: automated `pytest` suite for repository scripts
- `adapters/`: lightweight guidance and human-readable README files for Codex,
  Claude Code, OpenCode, Gemini CLI, Cursor, and GitHub Copilot

## Quick Start

Use the skill folder directly from an agent that supports local skill folders.
Install the whole skill folder. Adapter files link to `SKILL.md` and `profiles/`,
so an adapter copied on its own cannot find them.

## One-Line Install

Requires `git` and `python3` (uses a unique temporary directory and atomic
staged replacement):

Codex (macOS/Linux):

```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/sabir-gbs/the-polyglot-protocol.git "$tmp/repo" && python3 "$tmp/repo/scripts/install-skill.py" --agent codex && rm -rf "$tmp"
```

Claude Code (macOS/Linux):

```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/sabir-gbs/the-polyglot-protocol.git "$tmp/repo" && python3 "$tmp/repo/scripts/install-skill.py" --agent claude-code && rm -rf "$tmp"
```

OpenCode (macOS/Linux — installs to `~/.config/opencode/skills/the-polyglot-protocol`):

```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/sabir-gbs/the-polyglot-protocol.git "$tmp/repo" && python3 "$tmp/repo/scripts/install-skill.py" --agent opencode && rm -rf "$tmp"
```

Gemini CLI (macOS/Linux — installs to `~/.gemini/skills/the-polyglot-protocol`):

```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/sabir-gbs/the-polyglot-protocol.git "$tmp/repo" && python3 "$tmp/repo/scripts/install-skill.py" --agent gemini-cli && rm -rf "$tmp"
```

Cursor (macOS/Linux — installs to `~/.cursor/skills/the-polyglot-protocol`):

```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/sabir-gbs/the-polyglot-protocol.git "$tmp/repo" && python3 "$tmp/repo/scripts/install-skill.py" --agent cursor && rm -rf "$tmp"
```

GitHub Copilot (macOS/Linux — installs to `~/.copilot/skills/the-polyglot-protocol`):

```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/sabir-gbs/the-polyglot-protocol.git "$tmp/repo" && python3 "$tmp/repo/scripts/install-skill.py" --agent copilot && rm -rf "$tmp"
```

Custom location (add `--dry-run` to preview without modifying files):

```sh
python3 scripts/install-skill.py --target ~/path/to/skills/the-polyglot-protocol
```

Add `--force` to replace an existing install. It only replaces an empty
directory or a previous install of this skill, never a git clone. On Windows,
create a directory yourself instead of `$(mktemp -d)`.

Validate the project and verify the executable eval grader:

```sh
python3 scripts/validate-workspace.py
python3 scripts/grade-eval.py --verify-self
```

Expected structural validation result:

```text
language guidance validation: PASS
language files: 24 (tier-1: 14, tier-2: 10)
language readmes: 24
operational files: 13
eval tasks: 31
workspace validation: PASS
```

## Language & Runtime Coverage (2026 Priority)

- **Tier-1 Priority Cards (Small-Model Optimized — Traps + Idiomatic Code + Binary Gates)**:
  Python, TypeScript, JavaScript, Node.js, React, Rust, C, C++, Go, Java, C#,
  SQL, HTML, and CSS.
- **Tier-2 Production & Platform-Native Guides**:
  Bash, Dart, Kotlin, Lua, PHP, R, Ruby, Shopify Liquid, Swift, and Zig.

## Core Principles

- Preserve existing repository conventions.
- Default operational scripts to Python unless the project already has a better
  native script runner.
- Use platform-native languages for product surfaces.
- Prefer the shortest reliable supported path.
- Verify dependency, runtime, and API claims from local code or official docs.
- Mark inapplicable checks as predeclared `N/A` with a reason, and applicable
  checks whose tool is missing as `BLOCKED`; never report either as `PASS`.

## Human-Readable Decision Guides

Each language has a dedicated README folder, for example:

- `docs/languages/python/readme.md`
- `docs/languages/typescript/readme.md`
- `docs/languages/rust/readme.md`

These README files summarize the decisions that control codegen quality,
completeness, and accuracy. The full enforceable rules remain in the matching
top-level language file such as `docs/languages/python.md`.

Each coding environment adapter also has a README:

- `adapters/codex/readme.md`
- `adapters/claude-code/readme.md`
- `adapters/opencode/readme.md`
- `adapters/gemini-cli/readme.md`
- `adapters/cursor/readme.md`
- `adapters/copilot/readme.md`

## Project Status

Version `1.0.0-rc.1`, a release candidate. `changelog.md` in the repository lists
what changed and the known limits.

- Structural & contract validation: `PASS` (`python3 scripts/validate-workspace.py`)
- Executable eval grader self-check: `PASS` for all 31 tasks, none `BLOCKED`, in
  the eval container (`python3 scripts/grade-eval.py --verify-self --strict`,
  2026-12-08); a host without a task's toolchain reports it as `BLOCKED`
- Live LLM A/B trial results: two exploratory pilots are published, and every
  arm passed every build in both. They are too small and too easy to support an
  uplift claim, so no model-uplift result is published (see
  [docs/languages/score-report.md](docs/languages/score-report.md) and
  [docs/evals/small-model-benchmarks.md](docs/evals/small-model-benchmarks.md))

## License

Copyright (C) 2026 Growth by Sabir Inc.

Licensed under the Apache License, Version 2.0 (`Apache-2.0`). Commercial and
non-commercial use are permitted under the license terms.
