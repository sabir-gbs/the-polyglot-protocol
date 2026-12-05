# Eval Grader Hardening Audits

Audit date: 2026-12-04. Scope: [eval-grader-hardening-plan.md](eval-grader-hardening-plan.md).

## Red Phase Evidence

`tests/test_grader_integrity.py` was written before the fixes. On the
unmodified grader 17 of 25 cases failed, including:

- A `conftest.py` that forces pytest results to `passed` and prints the nonce
  made the `01-python-ledger-cli` faulty fixture pass `G4_tests`.
- `SEP = "#"; amount = float(x)`, `"http://x"; strcpy(d, s);`, and
  `// #[cfg(test)]` before `unsafe` all passed `G5_safety`.
- `_build_env` kept `ANTHROPIC_API_KEY`; the trial driver did not detect an
  agent editing `hidden-tests/`.

## Binary Gate Report (After Fixes)

| Gate | Command | Outcome |
|---|---|---|
| G1 Build | `python -m compileall -q scripts tests` | PASS |
| G2 Format & Lint | `python -m ruff format --check scripts tests` and `python -m ruff check scripts tests` | PASS |
| G3 Types | `python -m mypy --strict scripts tests` | PASS |
| G4 Tests | `python -m pytest tests/` (97 passed) | PASS |
| G4 Grader self-check | `python scripts/grade-eval.py --verify-self` | PASS for 11 tasks; BLOCKED for 08, 09a, 09b, 10b (Go, JDK, .NET SDK, PostgreSQL not installed on this host) |
| G5 Safety | Credential scrubbing and integrity scan covered by regression tests | PASS |
| G6 Hygiene | `python scripts/validate-workspace.py` | PASS |

## CI Verification (Docker Matrix)

The strict container self-check (`python3 scripts/grade-eval.py --verify-self
--strict`, run by the `docker-eval-matrix` job on commit `a36d0a9`) passed:
15/15 references `PASS`, 0 `BLOCKED`, every faulty fixture `FAIL`. Reaching
that result required three fixes found only once every toolchain ran:

- `09b-csharp-money-service` reference tripped analyzer rule CA1859 under
  `AnalysisLevel=latest-recommended`; the currency table is now a
  `FrozenDictionary`.
- `evals/environment/Dockerfile`: `rustup-init` needs
  `--component clippy,rustfmt`, and the uv-managed Python now lives in
  `/opt/uv-python` so the non-root `evaluser` can run it.
- `10b-sql-postgres-ledger` hidden verifier: psql 15+ prints every statement's
  status in a multi-statement `-c` string; the verifier now runs psql with `-q`
  and `SHOW_ALL_RESULTS=off`.

## Open Items

- Resolved on `fix/eval-prompt-fairness`: the 09b prompt now discloses that
  `G3` builds with `AnalysisLevel=latest-recommended`, and the command is a
  public command in `GATES.md`.
- Residual risk documented in `docs/evals/small-model-benchmarks.md`: in-process
  submissions can still read the nonce through obfuscated code, and host-mode
  trials can modify unguarded paths.
