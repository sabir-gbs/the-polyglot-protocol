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

export function createRateLimiter(
  config: RateLimiterConfig,
  nowMs: () => number = () => Date.now(),
): RateLimiter {
  const { capacity, refillPerSecond, maxTenants } = config;
  if (!Number.isSafeInteger(capacity) || capacity < 1) throw new RangeError("bad capacity");
  if (!Number.isFinite(refillPerSecond) || refillPerSecond <= 0) throw new RangeError("bad refill");
  if (!Number.isSafeInteger(maxTenants) || maxTenants < 1) throw new RangeError("bad maxTenants");

  // Near-miss bug: never evicts LRU tenants -> unbounded Map memory growth
  const buckets = new Map<string, { tokens: number; lastMs: number }>();

  return {
    consume(tenantId: string, cost = 1): LimitVerdict {
      if (tenantId.trim().length === 0) throw new TypeError("empty tenant");
      if (!Number.isFinite(cost) || cost <= 0 || cost > capacity) throw new RangeError("bad cost");
      const now = nowMs();
      const prev = buckets.get(tenantId) ?? { tokens: capacity, lastMs: now };
      const tokens = Math.min(capacity, prev.tokens + ((now - prev.lastMs) / 1000) * refillPerSecond);
      if (tokens >= cost) {
        const nextTokens = tokens - cost;
        buckets.set(tenantId, { tokens: nextTokens, lastMs: now });
        return {
          allowed: true,
          remaining: Math.floor(nextTokens),
          resetMs: Math.ceil(((capacity - nextTokens) / refillPerSecond) * 1000),
        };
      }
      buckets.set(tenantId, { tokens, lastMs: now });
      return {
        allowed: false,
        retryAfterMs: Math.max(1, Math.ceil(((cost - tokens) / refillPerSecond) * 1000)),
        resetMs: Math.ceil(((capacity - tokens) / refillPerSecond) * 1000),
      };
    },
    activeTenants(): number {
      return buckets.size;
    },
  };
}
