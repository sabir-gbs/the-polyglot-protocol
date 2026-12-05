# Node.js Codegen Decisions

Purpose: Server-side APIs, workers, streams, CLIs, and JavaScript/TypeScript runtime tooling.

Use this README as the human-readable summary for `../nodejs.md`.

## Quality Controls

- Inspect `package.json`, `engines.node`, lockfile, module system (ESM vs CJS), and existing server/test tooling before generating code.
- Prefer Node.js built-in modules (`node:fs/promises`, `node:stream/promises`, `node:test`, `fetch`) before adding third-party packages.
- Keep the event loop unblocked, enforce timeouts, and handle `SIGTERM` shutdown gracefully.
- Guard filesystem, child-process, and network boundaries against traversal, injection, and unbounded concurrency.

## Completeness Controls

- Update transport handlers, domain logic, tests, config validation, and error handling together.
- Cover streams/backpressure, bounded concurrency, structured logging, and secret redaction.
- Record rollback, compatibility, and justified `N/A` notes when checks do not apply.

## Accuracy Controls

- Do not invent Node.js flags, package scripts, or framework middleware APIs.
- Verify runtime behavior and installed Node version against local tooling and official docs.
- Run `python scripts/validate-workspace.py` from the project root after guidance changes.

## Read Next

- Full runtime guide: `../nodejs.md`
- TypeScript guide: `../typescript.md`
- Decision matrix: `../decision-matrix.md`
- Hard stops: `../do-not-generate-policy.md`
- Universal guardrails: `../universal-guardrails.md`
- LLM guardrails: `../top-llm-coding-nuances.md`
