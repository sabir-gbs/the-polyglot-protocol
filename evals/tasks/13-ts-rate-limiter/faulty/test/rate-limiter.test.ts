import assert from "node:assert/strict";
import test from "node:test";
import { createRateLimiter } from "../src/rate-limiter.ts";

test("basic allow", () => {
  const rl = createRateLimiter({ capacity: 1, refillPerSecond: 1, maxTenants: 2 }, () => 0);
  assert.equal(rl.consume("a").allowed, true);
});
