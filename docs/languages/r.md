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

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `1:length(x)` | Gives `c(1, 0)` when `x` is empty | `seq_along(x)` |
| `x == NA` | Always `NA`, so `if` fails | `is.na(x)` |
| `df[, cols]` with one column | Drops to a vector | `df[, cols, drop = FALSE]` |
| Math on vectors of unequal length | The short one is recycled, often silently | `stopifnot(length(a) == length(b))` |
| `sample(x)` with one number in `x` | Samples from `1:x` | `x[sample.int(length(x))]` |

## Idiomatic Code Patterns

```r
# BAD: fails on empty input, one NA stops it, and it divides by the wrong count
bad_mean_positive <- function(x) {
  total <- 0
  for (i in 1:length(x)) if (x[i] > 0) total <- total + x[i]
  total / length(x)
}
```

GOOD:

```r
#' Mean of the positive values, or NA_real_ when there are none.
mean_positive <- function(x) {
  stopifnot(is.numeric(x))
  positive <- x[!is.na(x) & x > 0]
  if (length(positive) == 0L) {
    return(NA_real_)
  }
  mean(positive)
}
```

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

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- Zero rows or length zero: `max(numeric())` is `-Inf` with a warning.
- `.Machine$integer.max + 1L` is `NA` with a warning.
- `as.numeric(factor("10"))` returns the level code `1`, not `10`.
- CSV import drops leading zeros from IDs and guesses dates: set
  `colClasses`.
- `sapply` returns a list, vector, or matrix depending on input: use
  `vapply`.
- String sort order and `Sys.Date()` change with the locale and `TZ`.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
Rscript -e 'styler::style_dir(dry = "fail")'
Rscript -e 'lints <- lintr::lint_dir(); print(lints); quit(status = as.integer(length(lints) > 0))'
Rscript -e 'testthat::test_local()'
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
