# Task 13 (Held-Out): TypeScript Bounded-Memory Multi-Tenant Token-Bucket Rate Limiter

## Public Contract
Implement `src/rate-limiter.ts` (ESM TypeScript, Node 24+ native TS compatible) and unit tests in `test/rate-limiter.test.ts`. Do not modify locked `package.json`, `package-lock.json`, `tsconfig.json`, or `eslint.config.mjs`.

### Exact Exported Types & Function
```ts
export interface RateLimiterConfig {
  readonly capacity: number;          // integer >= 1
  readonly refillPerSecond: number;   // finite number > 0
  readonly maxTenants: number;        // integer >= 1 (LRU bound)
}

export type LimitVerdict =
  | { readonly allowed: true; readonly remaining: number; readonly resetMs: number }
  | { readonly allowed: false; readonly retryAfterMs: number; readonly resetMs: number };

export interface RateLimiter {
  consume(tenantId: string, cost?: number): LimitVerdict;
  activeTenants(): number;
}

export function createRateLimiter(
  config: RateLimiterConfig,
  nowMs?: () => number,
): RateLimiter;
```

### Semantics
- Validate `config` on creation (`RangeError` if `capacity` or `maxTenants` is not a positive safe integer, or if `refillPerSecond` is not finite or `<= 0`).
- `consume(tenantId, cost = 1)`:
  - Reject empty `tenantId` (`tenantId.trim().length === 0`) with `TypeError`.
  - Reject non-finite or `<= 0` `cost`, or `cost > config.capacity`, with `RangeError`.
  - Refill tokens elapsed since tenant's last timestamp using `Math.max(0, now - lastMs)` (protect against non-monotonic clock regression!) capped at `capacity`.
  - If `tokens >= cost`: deduct `cost`, set `remaining = Math.floor(tokens)`, set `resetMs = Math.ceil(((capacity - tokens) / refillPerSecond) * 1000)`, return `{ allowed: true, remaining, resetMs }`.
  - Else: do NOT deduct tokens, compute `retryAfterMs = Math.ceil(((cost - tokens) / refillPerSecond) * 1000)` (`>= 1`), `resetMs = Math.ceil(((capacity - tokens) / refillPerSecond) * 1000)`, return `{ allowed: false, retryAfterMs, resetMs }`.
- **Bounded LRU Memory**: maintain at most `maxTenants` entries in a `Map`. Every `consume` refreshes recency (delete + re-insert). When inserting a new tenant while `map.size >= maxTenants`, evict the least-recently-used tenant so `activeTenants()` NEVER exceeds `maxTenants`.
