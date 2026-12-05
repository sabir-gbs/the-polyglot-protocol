# Task 02: TypeScript + Node.js Bounded-Concurrency Fetch Worker

## Public Contract
Implement `src/worker.ts` (ESM TypeScript, Node 24+ native TS compatible) and unit tests in `test/worker.test.ts`. Do not modify locked `package.json`, `package-lock.json`, `tsconfig.json`, or `eslint.config.mjs`.

### Exported Types & Function
```ts
export interface ItemPayload { readonly id: string; readonly value: number; }
export type FetchOutcome =
  | { readonly ok: true; readonly url: string; readonly data: ItemPayload }
  | { readonly ok: false; readonly url: string; readonly code: "http" | "timeout" | "aborted" | "network" | "invalid-json" | "invalid-shape"; readonly message: string };
export interface FetchOptions { readonly concurrency: number; readonly timeoutMs: number; readonly signal?: AbortSignal; }
export async function fetchAllWithLimit(urls: readonly string[], options: FetchOptions): Promise<FetchOutcome[]>;
```
- Reject with `RangeError` if `!Number.isSafeInteger(concurrency) || concurrency < 1` or `!Number.isSafeInteger(timeoutMs) || timeoutMs < 1`.
- Preserve input order, bound in-flight requests to `concurrency`, validate `unknown` payload (`string` `id`, finite `number` `value`).
- Classify errors across BOTH `fetch()` AND `res.json()` (body timeout -> `"timeout"`, caller abort -> `"aborted"`, non-2xx -> `"http"`, bad JSON -> `"invalid-json"`, bad shape -> `"invalid-shape"`, transport -> `"network"`).
