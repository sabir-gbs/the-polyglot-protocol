# Development Workflow

## Purpose

This document defines the optional formal workflow for complex, multi-artifact
requests (Docker, Lighthouse, browser QA, formal multi-round plans).

- **Fast-path & eval precedence**: For day-to-day coding and benchmark evals,
  `docs/workflow/small-model-execution-loop.md` **overrides** this document
  (using progressive disclosure, the 1+3 repair budget, and the 4-state
  `PASS / FAIL / BLOCKED / N/A` gate taxonomy where missing applicable tools
  are `BLOCKED`, never `N/A`).
- Keep workflow steps proportional to risk: never fabricate checks, and reserve
  `N/A` strictly for predeclared or objectively inapplicable surfaces.

## Guidance Priority

Apply repository guidance in this order. It matches the precedence rule in
`SKILL.md`, which is the entrypoint:

1. Direct user request for the current task
2. During benchmark evals: `evals/tasks/<id>/task.json` gates and `prompt.md`
   contracts
3. `SKILL.md` (entrypoint, precedence rule, and progressive-disclosure load
   order)
4. `docs/workflow/small-model-execution-loop.md` (fast path, repair budget, and
   binary gate states)
5. `docs/workflow/dev-workflow.md` (only for formal multi-artifact work: Docker,
   Lighthouse, browser QA, multi-round plans)
6. `docs/workflow/artifact-group-audit-workflow.md` (dual-auditor gate per
   artifact group)
7. Root `AGENTS.md` (and `docs/AGENTS.md`)
8. `docs/language-guidelines.md`
9. `docs/languages/universal-guardrails.md` and the relevant `docs/languages/<lang>.md`
10. `docs/languages/python/python.md` or `docs/languages/typescript/typescript.md`
11. Agent adapter guidance (`adapters/claude-code/CLAUDE.md`, `adapters/codex/AGENTS.md`, `adapters/opencode/AGENTS.md`)
12. Other repository docs and scripts

Load these on demand, as `SKILL.md` describes; this list ranks sources when
they conflict and is not a reading list.

If two guidance files overlap, preserve useful constraints and resolve conflicts
in favor of the higher-priority source.

## Capability Profiles (Optional / Conditional)

Installations and repositories vary. Verify only the capabilities required by
the current request and target repository, using fresh local version or path
evidence rather than hardcoded assumptions:

- **Core repository validation** (always applicable when present): local
  language toolchain, linters, type checkers, test runner, and
  `python scripts/validate-workspace.py` when working inside this protocol repo.
- **External documentation lookup (e.g., Context7)**: use when verifying
  current third-party framework, library, or tooling APIs.
- **Workflow skills (e.g., superpowers)**: invoke when installed and relevant
  to planning, TDD, debugging, review, or verification.
- **Container review environment (Docker / Compose)**: required only when the
  repository defines a Docker development or review stack.
- **Performance auditing (Lighthouse)**: required only when the repository
  exposes a web review URL and frontend performance is in scope.
- **Browser QA (CloakBrowser / Playwright)**: required only when interactive
  browser UI flows are in scope.

If a required capability for the current task is missing, record the evidence
showing it is missing, install or configure it if permitted, or document it as a
blocker before continuing.

## Workflow Artifacts And Naming

For complex, multi-file, or high-risk changes (or when the user requests formal
workflow tracking), store artifacts under `docs/workflow/` using kebab-case
filenames without dates:

- plan: `docs/workflow/<request-slug>-plan.md`
- implementation plan: `docs/workflow/<request-slug>-implementation-plan.md`
- execution plan: `docs/workflow/<request-slug>-execution-plan.md`
- audit log: `docs/workflow/<request-slug>-audits.md`

For narrow, low-risk changes, keep planning and verification notes concise in
the task summary or PR description unless formal artifacts are requested.

## Required Inputs And Preflight

- Inspect repository structure, lockfiles, configs, tests, and conventions
  before proposing or writing code.
- Read `docs/language-guidelines.md`, `docs/languages/pre-codegen-checklist.md`,
  `docs/languages/do-not-generate-policy.md`,
  `docs/languages/universal-guardrails.md`, and the relevant individualized
  language file under `docs/languages/` before generating language-specific
  code.
- Default operational scripts to Python unless the repository already
  standardizes on another script runner.
- For refactor requests, review `## Refactoring Playbook` in
  `docs/languages/universal-guardrails.md` and identify which playbook item
  applies before editing code. Keep multiple refactor types scoped and verified
  separately.
- Run `python scripts/validate-workspace.py` after guidance or documentation
  changes inside this repository.

## N/A And Blocker Rules

- Never fabricate a Docker URL, Lighthouse run, browser UI flow, test run,
  deployment step, or Git action just to satisfy a checklist.
- For every unsupported step, record:
  `status`, `reason`, `evidence`, and `follow-up requirement if scope changes`.
- If the directory is not a Git repository, record commit and push as blocked
  rather than claiming they were completed.
- If the repository has no local web app or review URL, mark Docker review
  deployment, Lighthouse comparison, and frontend browser QA as `N/A` with the
  local evidence supporting that conclusion.

## Planning And Audit Loop

For formal workflow runs, draft the planning artifacts before coding, including:

- request summary and success criteria
- affected files, systems, URLs, and environments
- required tools and external references
- validation, rollback, and risk notes
- relevant refactoring playbook item when refactoring
- applicable Docker, Lighthouse, browser QA, and deployment expectations (or
  explicit `N/A` rationale)

### Planning Audit Criteria

Audit planning artifacts before execution against these 10 criteria (`0–10`
each, `100` total):

1. Request coverage
2. Instruction compliance
3. Technical accuracy
4. Completeness of file and system touchpoints
5. Dependency and tooling readiness
6. Risk, rollback, and failure handling
7. Verification and test design
8. Performance baseline and comparison plan (or justified `N/A`)
9. Environment and deployment clarity (or justified `N/A`)
10. Documentation and reviewer usability

Revise until all criteria reach `10/10` (or record objective blockers) before
executing changes.

## Execution Rules

- Execute the approved plan completely; do not skip planned verification,
  review, or rollback checks without documenting why.
- Follow test-first red-green-refactor for bug fixes and behavior changes as
  specified in `docs/languages/universal-guardrails.md`.
- Keep changes scoped; avoid unrelated churn.

## Artifact-Group Dual-Auditor Gate

Split multi-artifact work into artifact groups and run each group through the
dual-auditor gate before starting the next group. The full procedure, roles,
output contract, and criteria sources are in
`docs/workflow/artifact-group-audit-workflow.md`.

Summary:

1. Prep: up to 8 workers read, list, and grep the group's files.
2. Audit: Auditor A and Auditor B, from different model families, score the
   group independently, in parallel, read-only, across 10 criteria out of `100`.
3. Check: a worker copies verdict lines and severity tags verbatim.
4. Score: the orchestrator runs `scripts/score-audit-gate.py`, which re-adds
   each total and takes the mean.
5. Gate: pass at a mean of `85` or more with no `CRITICAL` finding. When two
   model families are not available the gate runs in degraded independence and
   the bar is `90`. Models come from `profiles/`; see
   `docs/workflow/role-resolution.md`.
6. Fix every finding and re-audit as round + 1. If the gate still fails after
   round 3, stop and report findings and scores to the maintainer.

The gate is additive. It does not replace the Planning And Audit Loop, the
Post-Codegen Protocol Audit, or the binary verification gates. Passing a group
lets work continue; it is not a completion claim. Record each group's gate
rounds in the audit log.

## Post-Codegen Protocol Audit

After generating or changing code, audit the entire affected codebase against
The Polyglot Protocol before reporting completion.

1. Run every applicable binary verification gate (`G1` to `G6`) as defined in
   `docs/workflow/small-model-execution-loop.md`. Each is `PASS`, `FAIL`,
   `BLOCKED`, or `N/A`; generated code is not scored on a rubric.
2. Audit the change for defects and label each finding `CRITICAL`, `MAJOR`, or
   `MINOR`, with the file, line, and evidence.
3. Fix every finding and rerun the affected gates. When a fix is out of scope
   or blocked, record the finding, the reason, the evidence from local files,
   commands, or primary documentation, and the follow-up requirement.

The final report lists each gate's state with its command, the open findings,
and all justified `N/A` items. Do not claim completion while a gate is `FAIL`
or `BLOCKED` without saying so, or while a `CRITICAL` or `MAJOR` finding is
open. `docs/languages/scoring-rubric.md` audits language guidance documents
only.

### Code Audit Criteria

The artifact-group gate scores generated code, after its gates pass, on these
10 criteria (`0–10` each, `100` total):

1. Feature completeness against the request or plan
2. Behavioral correctness
3. Regression safety
4. Test and verification coverage
5. Performance outcome (against a baseline when one applies)
6. UI and UX fidelity (or justified `N/A`)
7. DOM correctness and accessibility impact (or justified `N/A`)
8. Environment and dependency parity
9. Documentation and operational alignment
10. Release readiness

### Guidance-File Audit Criteria

Workflow and guidance files (`AGENTS.md`, `SKILL.md`, workflow docs) are
scored on these 10 criteria (`0–10` each, `100` total):

1. Priority clarity
2. Instruction consistency
3. Content preservation
4. Cross-reference quality
5. Workflow discoverability
6. Local-environment accuracy
7. Security and credential safety
8. Verification guidance quality
9. Maintenance usability
10. Reviewer readability

## Optional Frontend, Container, And Browser Profiles

### Docker Development Environment (When Applicable)

- Build the latest local image and deploy it to the local Docker development
  environment before review.
- Document exact compose files, image tags, profiles, service names, and local
  review URLs.
- Do not rely on stale containers or untracked local state as evidence.

### Lighthouse Baseline And Regression Control (When Applicable)

- Establish a baseline on the local review URL before editing frontend code;
  capture at least median `TBT` and `TTI` across repeatable runs.
- Save artifacts with kebab-case filenames without dates; put timestamps inside
  the artifact content.
- Rebuild, redeploy, re-run under identical conditions, and treat any `TBT` or
  `TTI` regression as blocking unless explicitly approved.

### Browser Verification And QA (When Applicable)

- Verify interactive UI/UX behavior, DOM correctness, accessibility, and
  critical user flows against the local review URL using Playwright-compatible
  locators and web-first assertions (via CloakBrowser or Playwright as configured
  by the project).
- Record assertions, screenshots, or failure notes as evidence.

## Git And Release Controls

- Never commit secrets, tokens, private keys, or credentials into source,
  remotes, repository config, shell history, or workflow documents.
- Use `gh auth` for Git and GitHub operations, and check the login with
  `gh auth status`. Do not use `GITHUB_PAT` or other personal access tokens.
  Avoid interactive password prompts in automated workflows.
- Do not push or deploy to production without explicit approval.
- Verify deployment targets and rollback procedures before any approved release.

## Final Pass

Before completing a task, verify:

1. Requested outcomes versus shipped changes
2. Validation, lint, type-check, and test output
3. Applicable container, performance, or browser QA evidence (or `N/A` notes)
4. Documentation and cross-reference updates
5. Artifact-group gate results, round counts, and any unavailable auditor
6. Remaining risks, blockers, or follow-ups
