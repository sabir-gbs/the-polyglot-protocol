# JavaScript

Use JavaScript when the project is already JavaScript-only, the target runtime
requires plain JS, or the user explicitly requests it. Prefer
[typescript.md](typescript.md) for new JavaScript-family code. Pair with
[nodejs.md](nodejs.md) or [react.md](react.md) when applicable.

## Runtime And Package Management

- Target Node.js Active LTS (`26+`) for server, CLI, and tooling code.
- Preserve the existing package manager and module format (ESM vs CommonJS).
- Use ESM (`"type": "module"`) for new standalone JavaScript.
- Keep `"use strict"` in CommonJS scripts and avoid implicit globals.

## Tooling

```sh
node --version
npm ci
npm run typecheck
npm run lint
npm test
```

## Generation Rules

Add JSDoc type annotations (`@param`, `@returns`, `@typedef`) on exported APIs
so editors and `tsc --noEmit --allowJs --checkJs` verify contracts. Never use
`var`, `==`, `eval`, `new Function`, or prototype mutation.

## Source Documentation And Comments

Use JSDoc for exported functions, event payloads, callbacks, and options
objects. Document async failure modes, browser assumptions, and side effects.
Keep inline comments focused on invariants and non-obvious edge cases.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Loose equality (`==` / `!=`) | Surprising coercion (`"" == 0`) | Always use `===` and `!==` |
| Prototype pollution (`obj[key] = v`) | Untrusted keys (`__proto__`, `constructor`, `prototype`) mutate prototypes | Reject forbidden keys explicitly; use `Object.create(null)` or `Map` |
| Reference aliasing or shallow spread on nested objects | Mutating nested keys corrupts caller inputs | Deep-clone with `structuredClone` or copy-on-write at every modified nesting level |
| Unhandled promise rejections | Crashes Node or fails silently in browser | `await` inside `try/catch` or attach error handler |
| `parseInt(s)` without radix / `Number("") === 0` | Silent partial or empty-string coercion | Validate finite numbers with `Number.isFinite` and strict string checks |
| Unbounded `Promise.all(items.map(...))` | Exhausts sockets/memory on large arrays | Bound concurrency with a worker queue or batching |

## Idiomatic Code Patterns

```js
// BAD: mutates caller nested objects, vulnerable to __proto__ pollution
function badMerge(base, overlay) {
  const out = { ...base };
  for (const k in overlay) {
    out[k] = overlay[k];
  }
  return out;
}

// GOOD: JSDoc contract, validates both base & overlay recursively, rejects forbidden keys
const FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);

/** @param {unknown} v @returns {v is Record<string, unknown>} */
function isPlainObject(v) {
  if (typeof v !== "object" || v === null || Array.isArray(v)) {
    return false;
  }
  const proto = Object.getPrototypeOf(v);
  return proto === Object.prototype || proto === null;
}

/** @param {unknown} node @returns {unknown} */
function cloneSafe(node) {
  if (Array.isArray(node)) {
    return node.map((item) => cloneSafe(item));
  }
  if (!isPlainObject(node)) {
    return structuredClone(node);
  }
  /** @type {Record<string, unknown>} */
  const copy = Object.create(null);
  for (const [k, v] of Object.entries(node)) {
    if (FORBIDDEN_KEYS.has(k)) {
      throw new TypeError(`Forbidden config key: ${k}`);
    }
    copy[k] = cloneSafe(v);
  }
  return copy;
}

/**
 * Safely deep-merge plain objects without mutating inputs or polluting prototypes.
 * @param {Record<string, unknown>} base
 * @param {Record<string, unknown>} overlay
 * @returns {Record<string, unknown>}
 */
export function safeMerge(base, overlay) {
  if (!isPlainObject(base) || !isPlainObject(overlay)) {
    throw new TypeError("Both base and overlay must be plain objects");
  }
  const out = /** @type {Record<string, unknown>} */ (cloneSafe(base));
  for (const [key, value] of Object.entries(overlay)) {
    if (FORBIDDEN_KEYS.has(key)) {
      throw new TypeError(`Forbidden config key: ${key}`);
    }
    const prev = out[key];
    out[key] =
      isPlainObject(prev) && isPlainObject(value)
        ? safeMerge(prev, value)
        : cloneSafe(value);
  }
  return out;
}
```

## Best Practice Examples

- Bad: rely on implicit coercion and unvalidated objects. Good: validate inputs
  at boundaries and use strict equality (`===`).
- Bad: fire async work without awaiting or handling errors. Good: await,
  propagate, cancel with `AbortSignal`, and surface structured failures.
- Bad: mutate shared objects across modules. Good: return new values via
  copy-on-write / `structuredClone` and test nested/malformed inputs.

## Project Discovery And Structure

Inspect `package.json`, lockfile, `"type"` field, `jsconfig.json`, ESLint
config, test runner (`node --test`, Vitest, Jest), and browser matrix before
editing.

## Design Patterns And Architecture

Prefer plain functions, ES modules, and closures before classes. Use Adapter
for runtime/browser differences and Strategy via passed functions. Avoid hidden
event buses or global mutable singletons.

## Algorithmic Complexity And Dynamic Programming

Document complexity for non-trivial loops and transforms. Prefer `O(n)` single
passes and `Map`/`Set` over repeated `.includes()`/`.find()` inside loops. Use
memoization/DP only for proven overlapping subproblems with bounded caches.

## Senior Architecture Decisions

Keep browser JavaScript progressive, small, and cancellable. In Node.js, use
queues only for slow/retryable background work with idempotency, bounded
retries, and backpressure.

## Concurrency Parallelism And Hardware Acceleration

Async/await handles I/O concurrency, not CPU parallelism. Keep the event loop
unblocked; move measured CPU-heavy tasks to Worker Threads or Web Workers with
timeouts and cancellation.

## Phones, Tablets, And Desktop

These apply to browser code.

- Handle input with `click` or Pointer Events (`pointerdown`, `pointerup`,
  `pointercancel`), not separate mouse and touch paths. Set CSS `touch-action`
  on anything a script drags or swipes.
- Detect features, not devices: use `matchMedia` and capability checks. Do not
  read the user agent; iPad Safari can report itself as a Mac.
- Pass `{ passive: true }` to `touchstart`, `touchmove`, and `wheel` listeners
  that never call `preventDefault()`.
- Save state on `visibilitychange`, not `unload`: phones close background tabs
  without firing it.
- The on-screen keyboard can cover fixed controls. Read `window.visualViewport`
  to find the part of the page still visible.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `0`, `""`, `false` with `||`: `count || 10` replaces a valid `0`; use `??`.
- `null`: `typeof null === "object"`; check `value === null` first.
- `==` comparisons: `"0" == false` is `true`; use `===` and test mixed types.
- `[10, 9, 1].sort()`: sorts as strings to `[1, 10, 9]`; pass a comparator.
- Keys `__proto__`, `constructor`, `prototype` in merged input: prototype
  pollution; use `Object.create(null)` or skip those keys.
- `new Date("2026-01-01")` is UTC but `new Date("2026-01-01T00:00")` is local
  time, and months are 0-based in `new Date(y, m, d)`.
- `2 ** 53 + 1` and `"😀".length === 2`: integer precision and UTF-16 length.
- Unhandled promise rejection and a rejected `await` inside a loop: the error
  must reach the caller.
- A touch that turns into a scroll (`pointercancel`) and a double tap on
  submit: no stuck state and no double action.

## Verification Gate

Run all applicable project scripts (using locally installed tools; if
`GATES.md` exists, it replaces this section):

```sh
npm run typecheck
npm run lint
npm test
```

If the change runs in a browser page, also run the
[device check](html.md#device-check).

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
