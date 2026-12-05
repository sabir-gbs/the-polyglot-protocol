import assert from "node:assert/strict";
import test from "node:test";
import { createRateLimiter } from "../src/rate-limiter.ts";

test("basic allow, deny, and refill", () => {
  let t = 1000;
  const rl = createRateLimiter({ capacity: 2, refillPerSecond: 1, maxTenants: 10 }, () => t);
  assert.equal(rl.consume("a").allowed, true);
  assert.equal(rl.consume("a").allowed, true);
  const denied = rl.consume("a");
  assert.equal(denied.allowed, false);
  t += 1000;
  assert.equal(rl.consume("a").allowed, true);
});
