# TypeScript

Use TypeScript for new JavaScript-family product code unless the repository is
JavaScript-only. Pair with [nodejs.md](nodejs.md) for backend/CLI code or
[react.md](react.md) for React UIs. Consult
[typescript/typescript.md](typescript/typescript.md) on demand for deep surface
rules.

## Runtime And Package Management

- Target Node.js Active LTS (`24+`) for server, CLI, build, and test code.
- Use the package manager implied by the lockfile (`npm`, `pnpm`, or `yarn`).
- Prefer ESM (`"type": "module"`) for new packages.
- Keep `"strict": true`, `"noUncheckedIndexedAccess": true`, and exact lockfiles.

## Tooling

```sh
node --version
npm ci
npm run typecheck
npm run lint
npm test
```

## Generation Rules

Enable strict TypeScript. Never use `any`, non-null `!` assertions without
proven invariants, or `@ts-ignore` to silence compiler errors. Validate all
untrusted JSON/API/env payloads as `unknown` at the boundary.

## Source Documentation And Comments

Use TSDoc for exported functions, types, hooks, components, and package APIs.
Document runtime contracts, generic constraints, thrown errors, and side
effects. Use inline comments only for non-obvious invariants or browser/runtime
workarounds.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Casting JSON with `as User` | Zero runtime validation; crashes later | Parse as `unknown` and validate with a schema/type guard |
| Result-returning function that still throws | Callers expect `{ ok: false }` but get unhandled rejection | Wrap `fetch` and `res.json()` in `try/catch`; map `TimeoutError`/`AbortError`/parse errors |
| `any` or `@ts-ignore` to pass `tsc` | Hides real type bugs | Narrow `unknown`, fix the interface, or use generics |
| Boolean flag soup (`isLoading, isError, data`) | Allows impossible states | Use discriminated unions (`{ status: "ok"; data: T } \| ...`) |
| Unchecked array/record indexing | `undefined` runtime dereference | Guard indexed values (`noUncheckedIndexedAccess`) |
| Floating promises (missing `await`) | Unhandled rejections / race bugs | `await` every promise or explicitly handle rejection |
| Runtime `enum` quirks | Non-erasable syntax, nominal traps | Prefer `as const` objects or string literal unions |

## Idiomatic Code Patterns

```ts
// BAD: unchecked cast, throws on network/JSON error despite result return type
async function fetchUser(url: string): Promise<any> {
  const res = await fetch(url);
  return (await res.json()) as { id: string; email: string };
}

// GOOD: unknown boundary, type guard, timeout + caller signal, never throws
export type FetchResult<T> =
  | { readonly ok: true; readonly data: T }
  | { readonly ok: false; readonly code: "timeout" | "aborted" | "http" | "network" | "invalid-json" | "invalid-shape"; readonly message: string };

export interface User {
  readonly id: string;
  readonly email: string;
}

function isUser(value: unknown): value is User {
  if (typeof value !== "object" || value === null) return false;
  const rec = value as Record<string, unknown>;
  return typeof rec.id === "string" && typeof rec.email === "string";
}

export async function fetchUser(
  url: string,
  timeoutMs = 5_000,
  signal?: AbortSignal,
): Promise<FetchResult<User>> {
  if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1) {
    return { ok: false, code: "network", message: `invalid timeoutMs: ${timeoutMs}` };
  }
  if (signal?.aborted) return { ok: false, code: "aborted", message: "request aborted" };
  const combined = signal
    ? AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)])
    : AbortSignal.timeout(timeoutMs);
  let res: Response;
  try {
    res = await fetch(url, { signal: combined });
  } catch (err: unknown) {
    if (signal?.aborted) return { ok: false, code: "aborted", message: "request aborted" };
    if (err instanceof DOMException && err.name === "TimeoutError") {
      return { ok: false, code: "timeout", message: `timed out after ${timeoutMs}ms` };
    }
    return { ok: false, code: "network", message: err instanceof Error ? err.message : "network error" };
  }
  if (!res.ok) return { ok: false, code: "http", message: `HTTP ${res.status}` };
  let body: unknown;
  try {
    body = await res.json();
  } catch (err: unknown) {
    if (signal?.aborted) return { ok: false, code: "aborted", message: "request aborted" };
    if (err instanceof DOMException && err.name === "TimeoutError") {
      return { ok: false, code: "timeout", message: `timed out after ${timeoutMs}ms` };
    }
    if (err instanceof SyntaxError) {
      return { ok: false, code: "invalid-json", message: "malformed JSON body" };
    }
    return { ok: false, code: "network", message: err instanceof Error ? err.message : "body stream failed" };
  }
  if (!isUser(body)) return { ok: false, code: "invalid-shape", message: "invalid user payload" };
  return { ok: true, data: body };
}
```

## Best Practice Examples

- Bad: accept `any` from an API and use it directly. Good: validate `unknown`
  at the boundary, convert to typed domain objects, and handle unknown states.
- Bad: use boolean flags for multiple states. Good: use discriminated unions
  with exhaustive `never` checks where invalid combinations are impossible.
- Bad: scan arrays repeatedly in render or request paths. Good: pre-index with
  `Map`/`Set` for `O(1)` lookup and test boundary sizes.

## Project Discovery And Structure

Inspect `package.json`, lockfile, `tsconfig.json`, bundler/framework config,
existing import extensions (`.js` vs extensionless), and test runner before
editing. Preserve workspace boundaries and public exports.

## Design Patterns And Architecture

Prefer pure typed functions, small modules, discriminated unions, and
composition over class hierarchies. Use Adapter for external SDKs/APIs and
Strategy via function types. Avoid decorative OOP patterns in UI/Node code.

## Algorithmic Complexity And Dynamic Programming

Document time/space complexity for non-trivial transforms. Prefer `O(n)` single
passes, `Map`/`Set`, and streaming over nested `.find()`/`.filter()` loops.
Use DP only for overlapping subproblems with typed state transitions.

## Senior Architecture Decisions

In browsers, use framework-native state, caching, and request cancellation. In
Node.js services, add queues only for slow/retryable work with idempotency keys,
bounded retries, dead-letter handling, and backpressure.

## Concurrency Parallelism And Hardware Acceleration

Use async I/O with `AbortSignal` timeouts and bounded concurrency (never
unbounded `Promise.all` on large inputs). Offload measured CPU-heavy work to
Node worker threads or Web Workers; use WebGPU/WebGL only when justified.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `2 ** 53 + 1`: `number` loses integer precision past
  `Number.MAX_SAFE_INTEGER`; check `Number.isSafeInteger` or use `bigint`.
- `""`, `" "`, `"12px"`: `Number("") === 0` and `parseInt("12px") === 12`;
  validate with a strict regex before converting.
- `[10, 9, 1].sort()`: sorts as strings to `[1, 10, 9]`; always pass a
  comparator such as `(a, b) => a - b`.
- `arr[arr.length]` and missing map keys: the value is `undefined` at runtime
  even when the type says `T`; enable `noUncheckedIndexedAccess` or check.
- Untrusted JSON: `JSON.parse` output is unchecked at runtime; validate its
  shape. `JSON.stringify` drops `undefined` and turns `NaN` into `null`.
- `"😀"`: `.length` is `2` (UTF-16 units); use `[...s]` or `Intl.Segmenter`
  for user-visible characters.
- One rejected promise in `Promise.all`, a timeout, and an abort: each must
  clean up and report the right error.

## Verification Gate

Run all applicable project scripts (using the repo's detected package manager;
if `GATES.md` exists, it replaces this section):

```sh
npm run typecheck
npm run lint
npm test
npm run build
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
