# Rust

Use Rust for systems software, CLIs, services, WebAssembly, performance-critical
libraries, and repositories that already use Rust.

## Runtime And Package Management

- Use stable Rust (`rustup` stable channel); preserve `Cargo.toml`, `Cargo.lock`,
  workspace layout, and feature flags.
- Use Edition 2024 for new crates unless MSRV/interoperability requires older.

## Tooling

```sh
rustc --version
cargo fmt --all -- --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-targets --all-features
cargo test --doc
cargo install cargo-audit --locked
cargo audit
```

## Generation Rules

Prefer safe Rust, explicit typed `Result<T, E>` errors, and clear ownership.
Document every `unsafe` block with a `// SAFETY:` invariant comment. Enforce
zero-panic production code mechanically with crate lints:
`#![cfg_attr(not(test), deny(clippy::unwrap_used, clippy::expect_used, clippy::panic, clippy::indexing_slicing))]`.

## Source Documentation And Comments

Use rustdoc (`///` and `//!`) for public crates, modules, traits, structs,
functions, errors, feature flags, and examples. Include doctests for key public
APIs (and run `cargo test --doc`). Comment `// SAFETY:` invariants, lifetime
constraints, and concurrency assumptions.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `.unwrap()` / `.expect()` on I/O, parse, or network | Panics and crashes process on bad input | Propagate `Result<T, E>` with `?` and deny `clippy::unwrap_used` in non-test builds |
| Blind `.clone()` to silence borrow checker | Hidden allocations & broken aliasing intent | Borrow slices (`&str`, `&[T]`) or restructure ownership |
| Indexing `slice[i]` directly | Panics out-of-bounds | Use `.get(i)` + pattern match or iterators; deny `clippy::indexing_slicing` |
| Unbounded `BufRead::read_line` on untrusted streams | Single giant line exhausts RAM | Bound line length with `.take(max_bytes)` or return an explicit error |
| Holding `MutexGuard` across `.await` | Deadlocks async executor or fails `Send` | Scope lock in a sync block before `.await` |
| Blocking I/O (`std::fs`, `std::thread::sleep`) inside `async` | Starves Tokio worker threads | Use async I/O or `tokio::task::spawn_blocking` |
| Only running `cargo test --all-targets` | Skips doctests completely | Run `cargo test --doc` alongside `--all-targets` |

## Idiomatic Code Patterns

```rust
// BAD: unwrap panics, String parameter forces allocation, unchecked index
pub fn first_port(cfg: String) -> u16 {
    let line = cfg.lines().collect::<Vec<_>>()[0];
    line.trim().parse::<u16>().unwrap()
}

// GOOD: crate-level panic lints, borrowed input, explicit error enum, zero panics
#![cfg_attr(
    not(test),
    deny(clippy::unwrap_used, clippy::expect_used, clippy::panic, clippy::indexing_slicing)
)]
use std::fmt;

#[derive(Debug, PartialEq, Eq)]
pub enum ParsePortError {
    EmptyInput,
    InvalidNumber(String),
}

impl fmt::Display for ParsePortError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::EmptyInput => write!(f, "configuration input is empty"),
            Self::InvalidNumber(raw) => write!(f, "invalid port value: {raw:?}"),
        }
    }
}

impl std::error::Error for ParsePortError {}

pub fn first_port(cfg: &str) -> Result<u16, ParsePortError> {
    let line = cfg.lines().next().ok_or(ParsePortError::EmptyInput)?.trim();
    line.parse::<u16>()
        .map_err(|_| ParsePortError::InvalidNumber(line.to_owned()))
}
```

## Best Practice Examples

- Bad: use `unwrap()` in production paths. Good: deny `clippy::unwrap_used` in
  non-test code, return `Result`, and handle expected failures at the boundary.
- Bad: clone data to satisfy the borrow checker without measuring. Good: model
  ownership deliberately and borrow `&str`/`&[T]`.
- Bad: introduce async traits or channels for simple sequential work. Good: keep
  synchronous code until I/O concurrency or throughput requires async.

## Project Discovery And Structure

Inspect `Cargo.toml`, workspace members, MSRV, feature flags, error crates
(`thiserror`/`anyhow`), async runtime, and existing tests/benches before coding.

## Design Patterns And Architecture

Prefer traits, enums, newtypes, builders for complex construction, and typestate
when it prevents invalid states at zero runtime cost. Avoid trait-object boxing
or async overhead in hot paths unless justified.

## Algorithmic Complexity And Dynamic Programming

State time and space complexity for non-trivial algorithms. Prefer `O(n)`
iterators, slices, `HashMap`/`HashSet`, `Vec::with_capacity`, and sorted
vectors over repeated linear scans or unnecessary heap allocations.

## Senior Architecture Decisions

Start with synchronous Rust or simple async services before adding brokers.
When using queues or channels, require bounded capacity (`mpsc::channel(cap)`),
idempotent handlers, timeouts, backpressure, and graceful shutdown.

## Concurrency Parallelism And Hardware Acceleration

Use `tokio`/async for concurrent I/O, `rayon` or scoped threads for CPU-bound
parallelism, and bounded channels for backpressure. Never use `unsafe` for
concurrency without `miri`/stress validation.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `u32::MAX + 1`: overflow panics in debug builds but wraps in release; use
  `checked_*` or `saturating_*` and test at the max value in both profiles.
- An empty collection with `len() - 1`: `usize` underflow panics; check
  `is_empty()` first.
- `&s[..1]` on `"é"`: slicing a `str` off a char boundary panics; use
  `char_indices` or `s.get(..n)`.
- Inputs that reach `unwrap`, `expect`, or `v[i]`: each panic is a runtime
  failure; test the bad input and return a `Result` instead.
- `f64::NAN` in sorting: `partial_cmp` returns `None`; use `total_cmp`.
- Output built from a `HashMap`: iteration order changes between runs; sort
  before printing or comparing.
- Property tests: use `proptest` if it is already a dev dependency. Coverage:
  `cargo llvm-cov` if installed.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
cargo fmt --all -- --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-targets --all-features
cargo test --doc
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
