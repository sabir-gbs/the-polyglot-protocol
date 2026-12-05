export interface RateLimiterConfig {
  readonly capacity: number;
  readonly refillPerSecond: number;
  readonly maxTenants: number;
}

export type LimitVerdict =
  | { readonly allowed: true; readonly remaining: number; readonly resetMs: number }
  | { readonly allowed: false; readonly retryAfterMs: number; readonly resetMs: number };

export interface RateLimiter {
  consume(tenantId: string, cost?: number): LimitVerdict;
  activeTenants(): number;
}

interface BucketState {
  tokens: number;
  lastMs: number;
}

export function createRateLimiter(
  config: RateLimiterConfig,
  nowMs: () => number = () => Date.now(),
): RateLimiter {
  const { capacity, refillPerSecond, maxTenants } = config;
  if (!Number.isSafeInteger(capacity) || capacity < 1) {
    throw new RangeError(`capacity must be a positive safe integer, got ${capacity}`);
  }
  if (!Number.isFinite(refillPerSecond) || refillPerSecond <= 0) {
    throw new RangeError(`refillPerSecond must be finite and > 0, got ${refillPerSecond}`);
  }
  if (!Number.isSafeInteger(maxTenants) || maxTenants < 1) {
    throw new RangeError(`maxTenants must be a positive safe integer, got ${maxTenants}`);
  }

  const buckets = new Map<string, BucketState>();

  function touch(tenantId: string, state: BucketState): void {
    buckets.delete(tenantId);
    if (buckets.size >= maxTenants) {
      const oldest = buckets.keys().next();
      if (!oldest.done) {
        buckets.delete(oldest.value);
      }
    }
    buckets.set(tenantId, state);
  }

  return {
    consume(tenantId: string, cost = 1): LimitVerdict {
      if (tenantId.trim().length === 0) {
        throw new TypeError("tenantId must be a non-empty string");
      }
      if (!Number.isFinite(cost) || cost <= 0 || cost > capacity) {
        throw new RangeError(`cost must be in (0, ${capacity}], got ${cost}`);
      }
      const now = nowMs();
      const existing = buckets.get(tenantId);
      const state: BucketState = existing
        ? {
            tokens: Math.min(
              capacity,
              existing.tokens + (Math.max(0, now - existing.lastMs) / 1000) * refillPerSecond,
            ),
            lastMs: Math.max(existing.lastMs, now),
          }
        : { tokens: capacity, lastMs: now };

      if (state.tokens >= cost) {
        state.tokens -= cost;
        touch(tenantId, state);
        const resetMs = Math.ceil(((capacity - state.tokens) / refillPerSecond) * 1000);
        return { allowed: true, remaining: Math.floor(state.tokens), resetMs };
      }

      touch(tenantId, state);
      const retryAfterMs = Math.max(
        1,
        Math.ceil(((cost - state.tokens) / refillPerSecond) * 1000),
      );
      const resetMs = Math.ceil(((capacity - state.tokens) / refillPerSecond) * 1000);
      return { allowed: false, retryAfterMs, resetMs };
    },
    activeTenants(): number {
      return buckets.size;
    },
  };
}
