import assert from "node:assert/strict";
import test from "node:test";
import { mergeConfigObjects } from "../src/merge-config.js";
test("flat", () => { assert.deepEqual(mergeConfigObjects({ a: 1 }, { b: 2 }), { a: 1, b: 2 }); });
