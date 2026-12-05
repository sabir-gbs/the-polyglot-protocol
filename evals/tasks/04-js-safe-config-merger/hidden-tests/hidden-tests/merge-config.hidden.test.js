import assert from "node:assert/strict";
import test from "node:test";
import { mergeConfigObjects, mergeConfigStream } from "../src/merge-config.js";

function makeNested(depth) {
  let obj = { leaf: 1 };
  for (let i = 0; i < depth; i++) obj = { n: obj };
  return obj;
}

test("hidden: immutability, prototype guard, Date rejection, depth 32/33, UTF-8 byte split", async () => {
  const base = { db: { host: "a", port: 5432 }, tags: ["v1"] };
  const overlay = { db: { port: 6432 }, tags: ["v2"] };
  const merged = mergeConfigObjects(base, overlay);
  assert.deepEqual(merged, { db: { host: "a", port: 6432 }, tags: ["v2"] });
  merged.db.host = "mutated";
  assert.equal(base.db.host, "a");

  const evil = JSON.parse('{"nested": {"__proto__": {"polluted": true}}}');
  assert.throws(() => mergeConfigObjects({}, evil), TypeError);
  assert.throws(() => mergeConfigObjects(new Date(), {}), TypeError);

  assert.ok(mergeConfigObjects({}, makeNested(31)));
  assert.throws(() => mergeConfigObjects({}, makeNested(33)), TypeError);

  const full = new TextEncoder().encode('{"msg":"🚀"}\n{"ok":true}\n');
  async function* byteChunks() {
    yield full.subarray(0, 10);
    yield full.subarray(10);
  }
  assert.deepEqual(await mergeConfigStream(byteChunks()), { msg: "🚀", ok: true });

  async function* paddedOverlong() {
    yield `${" ".repeat(65537)}{}\n`;
  }
  await assert.rejects(() => mergeConfigStream(paddedOverlong()), RangeError);

  console.log(`HIDDEN_OK ${process.env.POLYGLOT_HIDDEN_NONCE ?? ""}`);
});
