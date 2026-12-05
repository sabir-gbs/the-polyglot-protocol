# React

Use React for interactive web UIs when the project uses React (or Next.js,
Remix/React Router, Vite + React). Pair with [typescript.md](typescript.md),
[html.md](html.md), and [css.md](css.md).

## Runtime And Package Management

- Detect React major version (`18` vs `19+`) and meta-framework (Next.js App
  Router, Vite, React Router) from `package.json` before writing code.
- Respect Server Component vs Client Component boundaries (`"use client"` only
  at interactive leaves when using RSC).
- Preserve the repository's styling, routing, form, and data-fetching libraries.

## Tooling

```sh
npm run typecheck
npm run lint
npm test
npm run build
```

## Generation Rules

Keep components pure during render: no mutations, no network calls, and no
side effects in render bodies. Derive state during render instead of syncing
state with `useEffect`. Use semantic HTML elements, `htmlFor` on `<label>`, and
accessible roles/labels for every interactive control.

## Source Documentation And Comments

Use TSDoc for shared components, custom hooks, prop contracts, and accessibility
invariants. Comment non-obvious effect lifecycles, focus management, and
memoization tradeoffs.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `useEffect` to derive state from props/state | Causes extra renders, stale UI, infinite loops | Compute derived values directly in render (or `useMemo` if expensive) |
| Casting `res.json() as Promise<T>` | Untrusted `{}` crashes `.filter()`/`.map()` in render | Decode to `unknown` and validate with a type guard |
| Using `for=` instead of `htmlFor=` in JSX | React warns and label does not associate cleanly | Always use `<label htmlFor="id">` in JSX |
| Using array `index` as `key` on dynamic lists | Corrupts input focus and component state on reorder/delete | Use stable domain IDs (`item.id`) |
| `useEffect` fetch without cancellation | Race conditions & stale responses overwrite fresh UI | Use `AbortController` cleanup or the project's query library |
| Missing `useEffect` dependencies / `eslint-disable` | Stale closures and silent bugs | Fix the dependency or restructure cleanly |
| Clickable `<div onClick={...}>` | Inaccessible to keyboard and screen readers | Use native `<button type="button">` or `<a href>` |

## Idiomatic Code Patterns

```tsx
// BAD: useEffect state sync, JSON cast, index key, clickable div, `for=`
function BadDirectory() {
  const [users, setUsers] = useState<any[]>([]);
  const [q, setQ] = useState("");
  const [shown, setShown] = useState<any[]>([]);
  useEffect(() => { fetch("/api/users").then((r) => r.json() as any).then(setUsers); }, []);
  useEffect(() => { setShown(users.filter((u) => u.name.includes(q))); }, [users, q]);
  return <div><input value={q} onChange={(e) => setQ(e.target.value)} />{shown.map((u, i) => <div key={i}>{u.name}</div>)}</div>;
}

// GOOD: unknown validation, AbortController, htmlFor, derived filter in render, semantic table
import { useEffect, useState } from "react";

export interface CatalogItem {
  readonly sku: string;
  readonly title: string;
  readonly inStock: boolean;
}

function isCatalogArray(value: unknown): value is CatalogItem[] {
  return Array.isArray(value) && value.every(
    (entry) => typeof entry === "object" && entry !== null
      && typeof (entry as Record<string, unknown>).sku === "string"
      && typeof (entry as Record<string, unknown>).title === "string"
      && typeof (entry as Record<string, unknown>).inStock === "boolean",
  );
}

type LoadState =
  | { readonly status: "loading" }
  | { readonly status: "error"; readonly message: string }
  | { readonly status: "ready"; readonly items: readonly CatalogItem[] };

export function ProductCatalog({ endpoint = "/api/catalog" }: { endpoint?: string }) {
  const [query, setQuery] = useState("");
  const [state, setState] = useState<LoadState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    fetch(endpoint, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const body: unknown = await res.json();
        if (!isCatalogArray(body)) throw new Error("Invalid catalog payload");
        setState({ status: "ready", items: body });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", message: err instanceof Error ? err.message : "Load failed" });
      });
    return () => controller.abort();
  }, [endpoint]);

  const term = query.trim().toLowerCase();
  const visible = state.status === "ready"
    ? state.items.filter((i) => i.inStock && i.title.toLowerCase().includes(term))
    : [];

  return (
    <section aria-label="Product catalog">
      <label htmlFor="catalog-search">Filter products</label>
      <input
        id="catalog-search"
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {state.status === "loading" && <p role="status">Loading catalog…</p>}
      {state.status === "error" && <p role="alert">{state.message}</p>}
      {state.status === "ready" && visible.length === 0 && <p>No products found.</p>}
      {state.status === "ready" && visible.length > 0 && (
        <table>
          <thead><tr><th scope="col">Title</th></tr></thead>
          <tbody>
            {visible.map((item) => <tr key={item.sku}><td>{item.title}</td></tr>)}
          </tbody>
        </table>
      )}
    </section>
  );
}
```

## Best Practice Examples

- Bad: spread `{...props}` blindly onto DOM elements. Good: destructure explicit
  props so invalid HTML attributes and unintended overrides cannot leak.
- Bad: query by test-only CSS classes. Good: test observable UI behavior with
  `screen.getByRole("searchbox", { name: /filter users/i })` and `getByRole("alert")`.
- Bad: wrap every value in `useMemo`/`useCallback`. Good: profile first (or rely
  on React Compiler when configured) and memoize only proven bottlenecks.

## Project Discovery And Structure

Inspect `package.json`, React version, router/meta-framework, state library,
ESLint (`eslint-plugin-jsx-a11y`), styling system, and test setup (Vitest/Jest
+ jsdom + `@testing-library/react`) before editing.

## Design Patterns And Architecture

Prefer component composition (`children`, compound components), custom hooks
for reusable stateful logic, and colocated state. Separate server/async cache
state from local UI state. Use Error Boundaries around risky subtrees.

## Algorithmic Complexity And Dynamic Programming

Avoid quadratic renders (`.find()` inside `.map()`—build a `Map` once in `O(n)`).
Virtualize lists with thousands of rows rather than rendering massive DOM trees.
Keep context values stable so consumers do not re-render unnecessarily.

## Senior Architecture Decisions

Use the project's data-fetching/caching layer (e.g., TanStack Query, RSC,
framework loaders) instead of hand-rolling fetch effects in large apps. Keep
client bundles small with route-level code splitting and explicit `"use client"`
boundaries.

## Concurrency Parallelism And Hardware Acceleration

Use `useTransition` / `useDeferredValue` to keep typing and navigation
responsive during expensive renders, and `AbortController` for cancellable
requests. Offload heavy client compute to Web Workers rather than blocking the
main UI thread.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- Each render state: empty list, one item, loading, error, and very long text.
  Each state gets its own test.
- Insert, delete, and reorder list items: stable unique keys keep each row's
  state on the right item (index keys fail this).
- Unmount during a fetch and a change of dependency: effect cleanup aborts the
  request and stops updates; StrictMode runs effects twice in development.
- Two fast requests where the first finishes last: only the latest result may
  render.
- Double-click on submit: one submission only.
- Input value `""` versus `undefined`: switching makes a controlled input
  uncontrolled; number inputs give strings.
- Keyboard-only use, queried with `getByRole` and driven with user-event: every
  action works without a mouse.

## Verification Gate

Run all applicable project scripts (using locally installed tools; if
`GATES.md` exists, it replaces this section):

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
