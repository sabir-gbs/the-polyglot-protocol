import assert from "node:assert/strict";
import test from "node:test";
import { fetchAllWithLimit } from "../src/worker.ts";
test("rejects invalid concurrency", async () => {
  await assert.rejects(() => fetchAllWithLimit([], { concurrency: 0, timeoutMs: 100 }), RangeError);
});
