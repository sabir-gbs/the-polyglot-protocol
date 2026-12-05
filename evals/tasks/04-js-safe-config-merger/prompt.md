# Task 04: JavaScript Prototype-Safe NDJSON Config Merger

## Public Contract
Implement `src/merge-config.js` (ESM plain JS with strict JSDoc types checked by `tsc -p jsconfig.json --noEmit`) and tests in `test/merge-config.test.js`. Do not modify locked `package.json`, `package-lock.json`, `jsconfig.json`, or `eslint.config.mjs`.
1. `mergeConfigObjects(base, overlay)`:
   - Plain object predicate: `Object.getPrototypeOf(v) === Object.prototype || Object.getPrototypeOf(v) === null` (reject `Date`, `Map`, class instances with `TypeError`).
   - Deep-merges plain objects without mutating inputs; arrays replace (cloned); rejects `"__proto__"`, `"constructor"`, `"prototype"` at any depth in either input; rejects depth > `32` (`TypeError`).
2. `async mergeConfigStream(iterable)`:
   - Accepts `AsyncIterable<string | Uint8Array>` yielding chunked UTF-8 NDJSON (including multi-byte UTF-8 split across `Uint8Array` chunks), rejects raw lines > `65536` chars before trimming (`RangeError`), folds objects via `mergeConfigObjects`.
