# Do Not Generate Policy

These are hard stops for code generation.

## Hard Stops

- Do not invent APIs, flags, package names, configuration keys, or cloud
  services.
- Do not add infrastructure without evidence that simpler supported paths fail.
- Do not create unbounded queues, retries, thread pools, caches, or memory
  growth.
- Do not store secrets, tokens, credentials, or private keys in source.
- Do not write destructive scripts without `--dry-run`, an explicit `--yes` or
  `--force` guard (or interactive confirmation), and rollback notes.
- Do not add dependencies without justification, exact versions, license review,
  and vulnerability consideration.
- Do not ignore tests, type checks, linting, or security checks when they exist.
- Do not hide errors with broad catches, silent retries, or swallowed failures.
- Do not report a goal as met without the output that shows it (the
  "delusion" trap). "100x faster" needs a before and after timing from the
  same command. "Deleted code without breaking anything" needs the same test
  count with no test deleted, skipped, or weakened. "Proven" needs proof tool
  output or a counterexample, not prose. Report what you measured; mark the
  rest not met. Full entry: `top-llm-coding-nuances.md`.
- Do not use preview, nightly, beta, or deprecated runtimes for production
  unless explicitly approved.

## Required Response To A Hard Stop

Pause implementation, document the blocker, and choose the shortest reliable
supported alternative. Ask the user only when interactive and when the safe
path cannot be inferred; in non-interactive evals or automation, proceed with
explicitly documented safe assumptions or report `BLOCKED`.
