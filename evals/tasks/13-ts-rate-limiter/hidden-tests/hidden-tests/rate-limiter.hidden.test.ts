import assert from "node:assert/strict";
import test from "node:test";
import { createRateLimiter } from "../src/rate-limiter.ts";

test("hidden: refill math, retryAfterMs, clock regression guard, LRU eviction, validation", () => {
  let clock = 10_000;
  const rl = createRateLimiter({ capacity: 3, refillPerSecond: 2, maxTenants: 2 }, () => clock);

  const v1 = rl.consume("t1", 2);
  assert.equal(v1.allowed, true);
  if (v1.allowed) {
    assert.equal(v1.remaining, 1);
    assert.equal(v1.resetMs, 1000);
  }

  const v2 = rl.consume("t1", 2);
  assert.equal(v2.allowed, false);
  if (!v2.allowed) {
    assert.equal(v2.retryAfterMs, 500);
    assert.equal(v2.resetMs, 1000);
  }

  // Clock regression must not lose tokens
  clock = 5_000;
  const v3 = rl.consume("t1", 1);
  assert.equal(v3.allowed, true);

  // LRU eviction: t1 accessed, then t2 inserted, then t1 refreshed, then t3 inserted -> t2 evicted (not t1!)
  clock = 10_500;
  rl.consume("t2", 1);
  assert.equal(rl.activeTenants(), 2);
  rl.consume("t1", 1);
  rl.consume("t3", 1);
  assert.equal(rl.activeTenants(), 2);

  // t2 was evicted so t2 starts fresh with full capacity=3 -> cost=3 allowed
  const t2Fresh = rl.consume("t2", 3);
  assert.equal(t2Fresh.allowed, true);

  assert.throws(() => rl.consume("   "), TypeError);
  assert.throws(() => rl.consume("t1", 4), RangeError);
  assert.throws(() => createRateLimiter({ capacity: 0, refillPerSecond: 1, maxTenants: 1 }), RangeError);

  console.log(`HIDDEN_OK ${process.env.POLYGLOT_HIDDEN_NONCE ?? ""}`);
});
