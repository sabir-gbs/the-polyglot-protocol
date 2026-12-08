# Node.js

Use Node.js for JavaScript/TypeScript backend APIs, CLIs, workers, build tools,
and BFF services. Pair this runtime card with [typescript.md](typescript.md)
(preferred) or [javascript.md](javascript.md).

## Runtime And Package Management

- Target Node.js Active LTS (`26+`); pin `engines.node` in `package.json`.
- Prefer built-in Node APIs (`node:fs/promises`, `node:path`, `node:test`,
  `node:stream/promises`, `fetch`, `AbortSignal.timeout`) before adding deps.
- Use `node:` protocol specifiers for built-in modules (`import fs from "node:fs/promises"`).
- Preserve the repository's lockfile and package manager (`npm`, `pnpm`, `yarn`).

## Tooling

```sh
node --version
npm ci
npm run typecheck
npm run lint
npm test
```

## Generation Rules

Never block the event loop with synchronous `*Sync` I/O inside request handlers
or workers. Always propagate `AbortSignal` timeouts, enforce request body size
limits, handle `SIGTERM`/`SIGINT` cleanly, and keep secrets in validated env
config.

## Source Documentation And Comments

Document exported handlers, CLI flags, env variables, shutdown contracts, and
retry/timeout semantics with TSDoc/JSDoc. Comment backpressure limits, stream
lifecycle, and security boundaries.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `fs.readFileSync` in HTTP handler | Freezes the entire event loop for all users | Use `node:fs/promises` or `stream/promises.pipeline` |
| Reading huge files into memory | OOM crash on large uploads/logs | Stream with `pipeline(readable, transform, writable)` |
| `child_process.exec(userInput)` | Command injection vulnerability | Use `execFile` / `spawn` with arg arrays and `shell: false` |
| `limit < 1` without integer check (`NaN`, `1.5`) | `NaN < 1` is `false`, spawning 0 workers and sparse arrays | Validate `Number.isSafeInteger(limit) && limit >= 1` |
| Rejecting entire batch on one item error | Drops sibling results and leaves unawaited work | Catch per-item errors into `{ ok: false, error }` results; respect `signal.aborted` |
| Missing `SIGTERM` graceful shutdown | Drops in-flight requests and corrupts state | Close HTTP server, drain workers, close DB pools with timeout |
| Ignoring `err` on `EventEmitter` / streams | Uncaught `'error'` event crashes process | Use `stream/promises.pipeline` or attach error listeners |

## Idiomatic Code Patterns

```ts
// BAD: unbounded Promise.all, rejects whole batch, non-null assertion, NaN bypass
export async function badPool<T, R>(items: T[], limit: number, fn: (x: T) => Promise<R>) {
  return Promise.all(items.map(fn));
}

// GOOD: safe integer limit, zero non-null assertions, per-item settled results, clean abort
export type ItemOutcome<R> =
  | { readonly ok: true; readonly value: R }
  | { readonly ok: false; readonly error: string };

export async function mapWithConcurrency<T, R>(
  items: readonly T[],
  limit: number,
  worker: (item: T, signal: AbortSignal) => Promise<R>,
  signal?: AbortSignal,
): Promise<ItemOutcome<R>[]> {
  if (!Number.isSafeInteger(limit) || limit < 1) {
    throw new RangeError(`limit must be a positive safe integer, got ${limit}`);
  }
  const results: ItemOutcome<R>[] = new Array(items.length);
  // One iterator shared by every worker, so each item is taken exactly once.
  const queue = items.entries();

  async function runWorker(): Promise<void> {
    for (const [idx, item] of queue) {
      if (signal?.aborted) {
        results[idx] = { ok: false, error: "aborted" };
        continue;
      }
      try {
        const value = await worker(item, signal ?? new AbortController().signal);
        results[idx] = { ok: true, value };
      } catch (err: unknown) {
        const message = signal?.aborted
          ? "aborted"
          : err instanceof Error
            ? err.message
            : "unknown error";
        results[idx] = { ok: false, error: message };
      }
    }
  }

  const workerCount = Math.min(limit, items.length);
  await Promise.all(Array.from({ length: workerCount }, () => runWorker()));
  return results;
}
```

## Best Practice Examples

- Bad: start `http.createServer` with no timeouts or shutdown handler. Good:
  set `requestTimeout`, `headersTimeout`, `keepAliveTimeout`, and drain cleanly
  on `SIGTERM`.
- Bad: join user paths with `path.join(base, userPath)` directly. Good:
  `path.resolve` and verify the target stays inside `base` to block traversal.
- Bad: log `req.headers` verbatim. Good: redact `authorization`, `cookie`, and
  tokens in structured JSON logs.

## Project Discovery And Structure

Inspect `package.json`, `engines`, `"type"`, lockfile, framework (Express,
Fastify, Hono, Nest, built-in `http`), env validation, and test runner
(`node --test`, Vitest, Jest) before coding.

## Design Patterns And Architecture

Separate HTTP/CLI transport from domain logic and persistence adapters. Validate
env vars once at startup into a frozen config object. Keep middleware thin and
explicit.

## Algorithmic Complexity And Dynamic Programming

Avoid quadratic buffer concatenation (`Buffer.concat` inside loops—collect
chunks and concat once or stream). Bound caches (`LRU` with max entries) and
avoid blocking the event loop with large synchronous JSON parses.

## Senior Architecture Decisions

Use bounded DB connection pools, short transactions, request-ID propagation via
`AsyncLocalStorage`, health/readiness endpoints, and backpressure-aware streams.
Add external queues only when synchronous handling cannot meet reliability or
latency budgets.

## Concurrency Parallelism And Hardware Acceleration

Node.js excels at concurrent I/O on a single event loop. Offload measured
CPU-bound work (crypto, compression, image/ML processing) to `node:worker_threads`
with bounded pool size and explicit timeouts.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- A multi-byte character split across two stream chunks: decode with
  `setEncoding("utf8")` or `StringDecoder`, not chunk-by-chunk `toString()`.
- A slow consumer: `write()` returns `false`; wait for `"drain"` or use
  `stream.pipeline` so memory stays bounded.
- `ENOENT`, `EACCES`, an empty file, and a path with `..`: each gives a clear
  error and never reads outside the allowed root.
- Env vars `"0"` and `"false"`: both are truthy strings; parse them explicitly.
- `SIGINT` / `SIGTERM` and an uncaught rejection: cleanup runs and the exit code
  is non-zero (`process.exitCode`).
- A timeout with `AbortSignal.timeout(ms)`: the timer, listeners, and sockets
  are released after abort.
- `Buffer.byteLength(s)` versus `s.length`: size limits must count bytes.
- Coverage: `node --test --experimental-test-coverage` if the project uses
  `node:test`.

## Verification Gate

Run all applicable project scripts (if `GATES.md` exists, it replaces this
section; offline `npm audit` is predeclared `N/A` in offline profiles, or
`BLOCKED` when security audit is required):

```sh
npm run typecheck
npm run lint
npm test
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
