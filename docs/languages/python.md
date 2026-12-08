# Python

Use Python as the default language for operational scripts, automation, audits,
migrations, backend services, data pipelines, and glue code. Consult
[python/python.md](python/python.md) on demand for deep surface rules
(packaging, web APIs, observability, supply chain).

## Runtime And Environment

- Target Python `3.14+` syntax (`X | Y`, `list[T]`, PEP 695 `type`, `tomllib`).
- Use a project `.venv`; never install packages globally.
- Invoke tools with `python -m ...`.
- Use `pathlib.Path`, explicit `encoding="utf-8"`, timezone-aware UTC, and
  `subprocess.run(..., timeout=..., check=False)` without `shell=True`.

## Tooling

```sh
python --version
python -m pip install -r requirements-dev.txt
python -m ruff format --check .
python -m ruff check .
python -m mypy --strict .
python -m pytest -v
python -m pip_audit
```

## Generation Rules

Prefer stdlib before dependencies. Use `argparse` for CLIs unless the project
uses another CLI framework. Add `--dry-run` for destructive operations. Keep
stdout machine-readable and send diagnostics to stderr.

## Source Documentation And Comments

Use Google-style docstrings for public modules, classes, functions, CLI entry
points, and non-obvious exceptions (contract, args, returns, raises, complexity
when non-trivial). Use inline comments only for invariants, security decisions,
or portability constraints.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Mutable default args (`def f(x=[])`) | State leaks across calls | Use `x: list[str] \| None = None` |
| Bare `except:` or `except Exception: pass` | Hides bugs and interrupts | Catch specific exceptions; chain with `raise ... from err` |
| `Any` or missing return types | Breaks `mypy --strict` | Annotate all params/returns; use `object`, `Protocol`, or `TypedDict` |
| `open(p)` without `encoding` or `with` | Locale drift / leaked FD | Always `with path.open("r", encoding="utf-8") as fh:` |
| `subprocess.run(cmd, shell=True)` | Shell injection & OS bugs | Pass arg list `[sys.executable, ...]` with explicit `timeout=` |
| `float` or non-finite `Decimal("NaN")` for money | Rounding corruption or `NaN`/`Infinity` leak | Use `Decimal(raw)`, assert `amount.is_finite()`, serialize as `str(amount)` for JSON |
| Naive `datetime.now()` | DST / timezone bugs | Use `datetime.now(UTC)` |

## Idiomatic Code Patterns

```python
# BAD: mutable default, broad catch, float money, unvalidated path
def add_item(path, price, items=[]):
    try:
        items.append(float(price))
        open(path, "w").write(str(items))
    except Exception:
        pass

# GOOD: strict types, finite Decimal check, JSON-safe string serialization, atomic write
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import tempfile

def append_price(
    path: Path,
    raw_price: str,
    existing: list[Decimal] | None = None,
) -> list[Decimal]:
    prices = list(existing) if existing is not None else []
    try:
        amount = Decimal(raw_price.strip())
    except InvalidOperation as err:
        msg = f"invalid decimal price: {raw_price!r}"
        raise ValueError(msg) from err
    if not amount.is_finite():
        msg = f"non-finite decimal price: {raw_price!r}"
        raise ValueError(msg)
    prices.append(amount)
    payload = json.dumps([str(p) for p in prices], indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        # Already gone after a successful replace; removed after a failure.
        tmp_path.unlink(missing_ok=True)
    return prices
```

## Best Practice Examples

- Bad: write a script that reads globals and mutates files immediately. Good:
  parse arguments, validate paths with `pathlib`, support `--dry-run`, and keep
  file-changing logic in testable functions.
- Bad: write output before validating all rows. Good: validate the full input
  first so a late malformed row never corrupts an existing output file.
- Bad: scan a list repeatedly inside a loop. Good: build a `dict` or `set` once,
  state the complexity, and test boundary sizes.

## Project Discovery And Structure

Inspect `pyproject.toml`, `requirements*.txt`, package layout (`src/`), tests,
CLI entry points, and lint/type configs before coding. Keep reusable logic in
importable modules; keep CLI scripts thin.

## Design Patterns And Architecture

Prefer plain functions, frozen `@dataclass`, `Protocol`, and small cohesive
modules before classes or frameworks. Use Strategy/Adapter/Repository only when
isolating real external boundaries. Avoid DI frameworks and deep inheritance.

## Algorithmic Complexity And Dynamic Programming

State time/space complexity for non-trivial algorithms. Prefer `O(n)` single
passes, streaming generators, `dict`/`set` lookups, and `heapq` over nested
loops. Use DP only for overlapping subproblems with optimal substructure; test
boundary sizes (`0`, `1`, large `n`).

## Senior Architecture Decisions

Start synchronous until measured latency or throughput requires background
workers. When queues are needed, require idempotent handlers, bounded retries,
dead-letter handling, backpressure, short DB transactions, and structured logs.

## Concurrency Parallelism And Hardware Acceleration

Use `asyncio` (`TaskGroup`) for concurrent waiting I/O, threads for unavoidable
blocking I/O, and processes or native extensions for CPU-bound work. Require
timeouts, cancellation cleanup, bounded queues, and benchmarks before adding
parallelism or GPU libraries.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `True` / `False` where an `int` is expected: `bool` is a subclass of `int`,
  so `isinstance(True, int)` is `True`; reject bools explicitly.
- `" 7 "`, `"+7"`, `"1_000"`, `"٣"`: `int()` accepts all of them; use a regex
  or `str.isascii()` when the spec wants plain ASCII digits.
- `0.1 + 0.2`, `round(2.5)`, `nan`: float error, banker's rounding
  (`round(2.5) == 2`), and `nan != nan`; use `Decimal` for money.
- `-7 // 2` and `-7 % 2`: floor division gives `-4` and `1`, not `-3` and `-1`.
- `""`, `" "`, `"a  b"`: `"".split(",") == [""]`, and `split()` with no
  argument differs from `split(" ")` on repeated spaces.
- Two calls in a row: a mutable default argument (`def f(x=[])`) keeps state
  between calls.
- Naive versus aware `datetime`, and a daylight saving shift with `zoneinfo`:
  comparing the two raises `TypeError`.
- Property tests: use Hypothesis `@given` if it is already a dev dependency.
  Coverage: `python -m coverage run --branch -m pytest` then
  `python -m coverage report` if coverage is installed.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
python -m ruff format --check .
python -m ruff check .
python -m mypy --strict .
python -m pytest -v
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
