# R

Use R for statistical analysis, reproducible research, reporting, and projects
that already use R.

## Runtime And Dependency Management

- Use stable R, currently `4.6.0`, unless the project or platform pins another
  version.
- Use `renv` for dependency isolation.
- Keep data, scripts, reports, and generated artifacts separated.

## Tooling

```sh
R --version
Rscript -e 'renv::restore()'
Rscript -e 'styler::style_dir()'
Rscript -e 'lintr::lint_dir()'
Rscript -e 'testthat::test_local()'
```

## Generation Rules

Be explicit about column types, encodings, locale, time zones, and missing
values. Avoid hidden global state and set seeds for randomized analysis.

- Run R code and data from trusted sources only. Never `eval(parse(text = x))` on external input, because it runs that input as code.
- Use `readRDS` only on trusted files. A crafted RDS file could run code on R versions before 4.4.0.
- Do not paste untrusted input into a `system()` command, because Unix passes it to a shell. With `system2()`, wrap each argument in `shQuote()`.

## Source Documentation And Comments

Use roxygen2 comments for package functions, datasets, parameters, return
values, examples, and exported objects. In scripts and notebooks, document data
sources, statistical assumptions, filtering rationale, seeds, and reproducibility
constraints. Avoid comments that merely describe assignment syntax.

## Best Practice Examples

- Bad: transform data with implicit column names and side effects. Good: validate
  inputs, keep transformations explicit, and test expected data frames.
- Bad: use loops for simple vectorized operations without measuring. Good: use
  vectorized functions or clear data.table/dplyr pipelines with benchmarks.
- Bad: save outputs to ambient working directories. Good: pass paths explicitly,
  create directories deliberately, and document generated artifacts.

## Project Discovery And Structure

Before generating R, inspect project layout, `renv.lock`, package structure,
notebooks, data directories, report targets, tests, and style tooling. Preserve
data provenance, analysis pipeline boundaries, and reproducibility conventions.

## Design Patterns And Architecture

Prefer pure functions, explicit data frames, pipelines, and small package
functions. Use S3/S4/R6 only when the project already uses them or stateful
objects are truly needed. Avoid hidden global options and mutation-heavy designs
that make analysis irreproducible.

## Algorithmic Complexity And Dynamic Programming

Document complexity for data transformations and statistical routines. Prefer
vectorized operations, joins, grouping, and indexed data structures over nested
R loops. Use dynamic programming only when recurrence state is clear and memory
use is acceptable. For large data, document row counts, memory expectations, and
when to move work to database, data.table, or compiled code.

## Senior Architecture Decisions

R should usually consume queued or scheduled work rather than host production
brokers. For analytics pipelines, use reproducible batch jobs, durable inputs,
checkpointed outputs, and explicit retry/idempotency rules. Move orchestration,
backpressure, and long-running queue workers to Python, the database, or a
workflow scheduler.

## Concurrency Parallelism And Hardware Acceleration

Use vectorization first, then parallel packages or batch schedulers for measured CPU-bound work. Keep random seeds, chunking, and result ordering reproducible. Use GPU packages only for large matrix, ML, or numeric workloads where data transfer overhead is justified. Avoid parallelism that exceeds memory capacity or makes analysis non-reproducible.

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
