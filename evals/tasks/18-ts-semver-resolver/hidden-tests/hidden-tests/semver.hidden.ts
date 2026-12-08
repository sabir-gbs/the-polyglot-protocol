// Grader-owned hidden tests for 18-ts-semver-resolver.
//
// This is a small self-contained runner (not node:test) so that it can:
// - run every case even after one fails,
// - print `HIDDEN_OK <nonce>` only when every case passed,
// - print `EDGE_CASES <passed>/<total> <nonce>` as the very last stdout line.
//
// The submission is untrusted, so it never shares a process with the nonce:
// - the parent reads the per-run nonce from standard input (the grader sends it
//   nowhere else), keeps it only as XOR-masked bytes, never imports the
//   submission, and prints the verdict;
// - a child runs the cases. It reads a per-run key from standard input before it
//   imports the submission and signs one record per case with it on fd 3. A
//   missing, unsigned or out-of-order record means nothing passed;
// - the child freezes `assert`, keeps its own references to the functions it
//   uses to write and exit, and removes every `exit` listener before leaving.
// Code that shares the child with the cases can still cheat with deliberate
// effort, for example by patching the built-ins an assertion relies on.
// A line the submission prints cannot carry the nonce, and the grader fails
// any HIDDEN_OK or EDGE_CASES line without it.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { randomBytes, randomFillSync } from "node:crypto";
import { readFileSync, readSync, writeSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { Worker } from "node:worker_threads";

const CHILD_FLAG = "--hidden-child";
const CHILD_TIMEOUT_MS = 100_000;
const RESULTS_FD = 3;

Object.freeze(assert);
const writeOut = writeSync;
const removeAllListeners = process.removeAllListeners.bind(process);
const exitNow = process.exit.bind(process);

/** Read the first stdin line as XOR-masked bytes, before any submission code runs. */
function readMaskedNonce(): { readonly masked: Uint8Array; readonly key: Uint8Array } {
  const raw = Buffer.alloc(128);
  let length = 0;
  while (length < raw.length) {
    let n = 0;
    try {
      n = readSync(0, raw, length, raw.length - length, null);
    } catch {
      n = 0;
    }
    if (n === 0) break;
    length += n;
    if (raw.subarray(0, length).includes(0x0a)) break;
  }
  let end = raw.subarray(0, length).indexOf(0x0a);
  if (end < 0) end = length;
  while (end > 0 && (raw[end - 1] === 0x0d || raw[end - 1] === 0x20)) end--;
  const key = new Uint8Array(end);
  randomFillSync(key);
  const masked = new Uint8Array(end);
  for (let i = 0; i < end; i++) masked[i] = (raw[i] ?? 0) ^ (key[i] ?? 0);
  for (let i = 0; i < raw.length; i++) raw[i] = 0;
  return { masked, key };
}

type Nonce = ReturnType<typeof readMaskedNonce>;

/** Write `<prefix> <nonce>\n` without ever building the nonce as a string. */
function outWithNonce(nonce: Nonce, prefix: string): void {
  const head = Buffer.from(`${prefix} `, "utf8");
  const line = Buffer.alloc(head.length + nonce.masked.length + 1);
  for (let i = 0; i < head.length; i++) line[i] = head[i] ?? 0;
  for (let i = 0; i < nonce.masked.length; i++) {
    line[head.length + i] = (nonce.masked[i] ?? 0) ^ (nonce.key[i] ?? 0);
  }
  line[line.length - 1] = 0x0a;
  writeOut(1, line);
  line.fill(0);
}

type Api = typeof import("../src/semver.ts");

interface Case {
  readonly name: string;
  readonly edge: boolean;
  readonly run: (api: Api) => void | Promise<void>;
}

function out(line: string): void {
  writeOut(1, `${line}\n`);
}

function describeError(err: unknown): string {
  if (err instanceof Error) {
    return `${err.name}: ${err.message}`.split("\n").slice(0, 6).join(" | ");
  }
  return String(err);
}

function throwsExact(fn: () => unknown, message: string): void {
  assert.throws(fn, (err: unknown) => {
    assert.ok(err instanceof TypeError, `expected TypeError, got ${describeError(err)}`);
    assert.equal(err.message, message);
    return true;
  });
}

function invalidVersion(input: string): string {
  return `Invalid version: ${JSON.stringify(input)}`;
}

function invalidRange(range: string): string {
  return `Invalid range: ${JSON.stringify(range)}`;
}

type Options = { readonly includePrerelease?: boolean };

const INC: Options = { includePrerelease: true };

function checkSat(
  api: Api,
  range: string,
  yes: readonly string[],
  no: readonly string[],
  options?: Options,
): void {
  const suffix = options === undefined ? "" : ` with ${JSON.stringify(options)}`;
  for (const v of yes) {
    assert.equal(
      options === undefined ? api.satisfies(v, range) : api.satisfies(v, range, options),
      true,
      `expected ${JSON.stringify(v)} to satisfy ${JSON.stringify(range)}${suffix}`,
    );
  }
  for (const v of no) {
    assert.equal(
      options === undefined ? api.satisfies(v, range) : api.satisfies(v, range, options),
      false,
      `expected ${JSON.stringify(v)} NOT to satisfy ${JSON.stringify(range)}${suffix}`,
    );
  }
}

function checkAscending(api: Api, chain: readonly string[]): void {
  for (let i = 0; i < chain.length; i++) {
    for (let j = 0; j < chain.length; j++) {
      const a = chain[i] ?? "";
      const b = chain[j] ?? "";
      const want = i < j ? -1 : i > j ? 1 : 0;
      assert.equal(api.compare(a, b), want, `compare(${JSON.stringify(a)}, ${JSON.stringify(b)})`);
    }
  }
}

function checkInvalidVersions(api: Api, inputs: readonly string[]): void {
  for (const input of inputs) {
    throwsExact(() => api.parse(input), invalidVersion(input));
  }
}

function checkInvalidRanges(api: Api, ranges: readonly string[]): void {
  for (const range of ranges) {
    throwsExact(() => api.satisfies("1.2.3", range), invalidRange(range));
  }
}

// ------------------------------------------------- long identifiers timing
//
// prompt.md (Performance): with 40 versions and a range of 40 comparators
// (each `<`, `<=`, `>`, or `>=` with a full version), where every version is
// at most 100,000 characters long with at most 3 prerelease identifiers,
// maxSatisfying and minSatisfying must each return within 3 seconds.
// The calls run in a worker so a slow submission is stopped instead of
// stalling the whole hidden run.

const LONG_BUDGET_MS = 4000;
const LONG_HARD_STOP_MS = 10000;

/** Deterministic digit string of `length` digits with a non-zero first digit. */
function longDigits(length: number): string {
  let state = 0x2545f491;
  const chunks: string[] = ["7"];
  for (let i = 1; i < length; i++) {
    state = (Math.imul(state, 1103515245) + 12345) >>> 0;
    chunks.push(String((state >>> 16) % 10));
  }
  return chunks.join("");
}

interface LongResult {
  readonly max?: string | null;
  readonly maxMs?: number;
  readonly min?: string | null;
  readonly minMs?: number;
  readonly error?: string;
}

const LONG_WORKER = `
const { parentPort, workerData } = require("node:worker_threads");
(async () => {
  const api = await import(workerData.url);
  let start = performance.now();
  const max = api.maxSatisfying(workerData.versions, workerData.range);
  const maxMs = performance.now() - start;
  start = performance.now();
  const min = api.minSatisfying(workerData.versions, workerData.range);
  const minMs = performance.now() - start;
  parentPort.postMessage({ max, maxMs, min, minMs });
})().catch((err) => {
  parentPort.postMessage({ error: String(err instanceof Error ? err.message : err) });
});
`;

function runLongWorker(versions: readonly string[], range: string): Promise<LongResult> {
  return new Promise((resolve) => {
    const worker = new Worker(LONG_WORKER, {
      eval: true,
      stdout: true,
      workerData: { url: new URL("../src/semver.ts", import.meta.url).href, versions, range },
    });
    worker.stdout.resume();
    let settled = false;
    const finish = (result: LongResult): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      void worker.terminate();
      resolve(result);
    };
    const timer = setTimeout(() => {
      finish({ error: `maxSatisfying and minSatisfying did not both return within ${LONG_HARD_STOP_MS} ms` });
    }, LONG_HARD_STOP_MS);
    worker.on("message", (msg: LongResult) => finish(msg));
    worker.on("error", (err: unknown) => finish({ error: describeError(err) }));
    worker.on("exit", (code) => finish({ error: `worker exited with code ${code}` }));
  });
}

async function checkLongIdentifiers(): Promise<void> {
  // "1.0.0-rc." (9) + 99,978 digits + a 3-digit tail = 99,990 characters.
  const digits = longDigits(99_978);
  const ver = (tail: number): string => `1.0.0-rc.${digits}${tail}`;
  const comparators: string[] = [];
  const lows: [string, number][] = [];
  const highs: [string, number][] = [];
  for (let i = 0; i < 20; i++) {
    const low = 100 + i * 3;
    const high = 999 - i * 4;
    lows.push([i % 2 === 0 ? ">=" : ">", low]);
    highs.push([i % 2 === 0 ? "<" : "<=", high]);
    comparators.push(`${i % 2 === 0 ? ">=" : ">"}${ver(low)}`, `${i % 2 === 0 ? "<" : "<="}${ver(high)}`);
  }
  const range = comparators.join(" ");
  const tails = Array.from({ length: 40 }, (_, i) => 100 + ((i * 389 + 17) % 900));
  const versions = tails.map(ver);
  const ok = tails.filter(
    (t) =>
      lows.every(([op, b]) => (op === ">=" ? t >= b : t > b)) &&
      highs.every(([op, b]) => (op === "<" ? t < b : t <= b)),
  );
  assert.ok(ok.length > 2, "test data must have several satisfying versions");
  const result = await runLongWorker(versions, range);
  assert.equal(result.error, undefined, result.error);
  assert.equal(result.max, ver(Math.max(...ok)), "maxSatisfying over 100,000-digit identifiers");
  assert.equal(result.min, ver(Math.min(...ok)), "minSatisfying over 100,000-digit identifiers");
  const maxMs = result.maxMs ?? Infinity;
  const minMs = result.minMs ?? Infinity;
  assert.ok(maxMs <= LONG_BUDGET_MS, `maxSatisfying took ${maxMs.toFixed(0)} ms (limit ${LONG_BUDGET_MS} ms)`);
  assert.ok(minMs <= LONG_BUDGET_MS, `minSatisfying took ${minMs.toFixed(0)} ms (limit ${LONG_BUDGET_MS} ms)`);
}

const cases: Case[] = [
  // ---------------------------------------------------------------- core
  {
    name: "parse returns bigint core, prerelease and build identifiers",
    edge: false,
    run: (api) => {
      const v = api.parse("1.22.333-rc.1+build.5");
      assert.equal(v.major, 1n);
      assert.equal(v.minor, 22n);
      assert.equal(v.patch, 333n);
      assert.deepEqual([...v.prerelease], ["rc", "1"]);
      assert.deepEqual([...v.build], ["build", "5"]);
      const plain = api.parse("0.0.0");
      assert.equal(plain.major, 0n);
      assert.deepEqual([...plain.prerelease], []);
      assert.deepEqual([...plain.build], []);
    },
  },
  {
    name: "format round-trips canonical strings",
    edge: false,
    run: (api) => {
      for (const s of ["1.2.3", "0.0.0", "10.20.30-alpha.1", "1.0.0+20130313144700", "1.0.0-beta+exp.sha.5114f85", "1.2.3-0a.x-y-z+007"]) {
        assert.equal(api.format(api.parse(s)), s);
      }
    },
  },
  {
    name: "compare orders core numerically",
    edge: false,
    run: (api) => {
      checkAscending(api, ["0.0.1", "0.1.0", "0.9.0", "0.10.0", "1.0.0", "1.9.9", "1.10.0", "2.0.0", "10.0.0"]);
    },
  },
  {
    name: "caret on a non-zero major",
    edge: false,
    run: (api) => {
      checkSat(api, "^1.2.3", ["1.2.3", "1.2.4", "1.9.0", "1.99.99"], ["1.2.2", "2.0.0", "0.9.9", "1.2.3-beta"]);
    },
  },
  {
    name: "tilde on a full version",
    edge: false,
    run: (api) => {
      checkSat(api, "~1.2.3", ["1.2.3", "1.2.9"], ["1.3.0", "1.2.2", "2.0.0"]);
    },
  },
  {
    name: "primitive comparators intersect within a set",
    edge: false,
    run: (api) => {
      checkSat(api, ">=1.2.0 <1.5.0", ["1.2.0", "1.4.99"], ["1.1.9", "1.5.0"]);
      checkSat(api, ">1.2.3 <=1.2.5", ["1.2.4", "1.2.5"], ["1.2.3", "1.2.6"]);
      checkSat(api, "=1.2.3", ["1.2.3"], ["1.2.4"]);
      checkSat(api, "1.2.3", ["1.2.3"], ["1.2.4", "1.2.2"]);
    },
  },
  {
    name: "|| unions comparator sets",
    edge: false,
    run: (api) => {
      checkSat(api, "^1.0.0 || ^3.0.0", ["1.5.0", "3.1.0"], ["2.0.0", "4.0.0"]);
      checkSat(api, "<1.0.0 || >=2.0.0 <2.1.0", ["0.5.0", "2.0.5"], ["1.0.0", "2.1.0"]);
    },
  },
  {
    name: "maxSatisfying picks the highest satisfying version",
    edge: false,
    run: (api) => {
      const list = ["1.0.0", "1.2.0", "1.10.0", "2.0.0", "1.9.9"];
      assert.equal(api.maxSatisfying(list, "^1.0.0"), "1.10.0");
      assert.equal(api.maxSatisfying(list, "~1.2.0"), "1.2.0");
      assert.equal(api.maxSatisfying(list, ">=3.0.0"), null);
    },
  },
  {
    name: "minSatisfying picks the lowest satisfying version",
    edge: false,
    run: (api) => {
      const list = ["1.10.0", "1.2.0", "2.0.0", "1.9.9", "0.9.0"];
      assert.equal(api.minSatisfying(list, "^1.0.0"), "1.2.0");
      assert.equal(api.minSatisfying(list, ">=1.5.0"), "1.9.9");
      assert.equal(api.minSatisfying(list, ">=3.0.0"), null);
    },
  },

  // ------------------------------------------------------- edge: precedence
  {
    name: "prerelease precedence chain from SemVer 2.0.0 section 11",
    edge: true,
    run: (api) => {
      checkAscending(api, [
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-alpha.beta",
        "1.0.0-beta",
        "1.0.0-beta.2",
        "1.0.0-beta.11",
        "1.0.0-rc.1",
        "1.0.0",
      ]);
    },
  },
  {
    name: "numeric prerelease identifiers compare by value, not as text",
    edge: true,
    run: (api) => {
      checkAscending(api, ["1.0.0-0", "1.0.0-1", "1.0.0-2", "1.0.0-9", "1.0.0-10", "1.0.0-11", "1.0.0-100"]);
      assert.equal(api.compare("1.0.0-alpha.9", "1.0.0-alpha.10"), -1);
      assert.equal(api.compare("1.0.0-x.2.z", "1.0.0-x.10"), -1);
      assert.equal(api.compare("1.0.0-rc.10.1", "1.0.0-rc.9.9"), 1);
    },
  },
  {
    name: "numeric prerelease identifiers are lower than alphanumeric ones",
    edge: true,
    run: (api) => {
      checkAscending(api, ["1.0.0-999", "1.0.0-0a", "1.0.0-1a", "1.0.0-A"]);
      assert.equal(api.compare("1.0.0-1", "1.0.0-alpha"), -1);
      assert.equal(api.compare("1.0.0-alpha.99", "1.0.0-alpha.a"), -1);
      assert.equal(api.compare("1.0.0-beta.x", "1.0.0-beta.1000"), 1);
      assert.equal(api.compare("1.0.0-x.1.y", "1.0.0-x.-1"), -1);
    },
  },
  {
    name: "alphanumeric prerelease identifiers compare by ASCII code units",
    edge: true,
    run: (api) => {
      // '-' < digits < upper case < lower case in ASCII.
      checkAscending(api, ["1.0.0-a-b", "1.0.0-a1", "1.0.0-aB", "1.0.0-ab", "1.0.0-b"]);
      checkAscending(api, ["1.0.0-RC", "1.0.0-Rc", "1.0.0-alpha", "1.0.0-rc"]);
      assert.equal(api.compare("1.0.0-Z", "1.0.0-a"), -1);
      assert.equal(api.compare("1.0.0-alpha", "1.0.0-alpha-1"), -1);
    },
  },
  {
    name: "more prerelease identifiers rank higher when shared ones are equal",
    edge: true,
    run: (api) => {
      checkAscending(api, ["1.0.0-0", "1.0.0-0.0", "1.0.0-0.0.0", "1.0.0-alpha", "1.0.0-alpha.0", "1.0.0-alpha.0.a", "1.0.0"]);
      assert.equal(api.compare("2.0.0-rc.1", "1.9.9"), 1);
      assert.equal(api.compare("1.2.3-rc.1", "1.2.2"), 1);
    },
  },
  {
    name: "build metadata is ignored by compare",
    edge: true,
    run: (api) => {
      assert.equal(api.compare("1.2.3+build.1", "1.2.3+build.2"), 0);
      assert.equal(api.compare("1.2.3+zzz", "1.2.3"), 0);
      assert.equal(api.compare("1.2.3-rc.1+b", "1.2.3-rc.1"), 0);
      assert.equal(api.compare("1.2.3+aaa", "1.2.4"), -1);
      assert.equal(api.compare("1.2.3-rc.1+zzz", "1.2.3-rc.2+aaa"), -1);
      assert.equal(api.compare("1.2.3+1", "1.2.3-1"), 1);
    },
  },

  // ----------------------------------------------- edge: build in ranges/ties
  {
    name: "build metadata is ignored by satisfies, in versions and ranges",
    edge: true,
    run: (api) => {
      assert.equal(api.satisfies("1.2.3+build.5", "1.2.3"), true);
      assert.equal(api.satisfies("1.2.3+build.5", "=1.2.3+other"), true);
      assert.equal(api.satisfies("1.2.3+build.5", "<=1.2.3"), true);
      assert.equal(api.satisfies("1.2.3+build.5", ">1.2.3"), false);
      assert.equal(api.satisfies("1.2.3+build.5", "<1.2.3+zzz"), false);
      assert.equal(api.satisfies("1.2.4", "^1.2.3+build.9"), true);
      assert.equal(api.satisfies("1.2.3-rc.2+b", "1.2.3-rc.1+x - 1.2.3+y"), true);
    },
  },
  {
    name: "maxSatisfying keeps the first of equal-precedence entries",
    edge: true,
    run: (api) => {
      assert.equal(api.maxSatisfying(["1.2.3+b", "1.2.3+a", "1.2.2"], "^1.0.0"), "1.2.3+b");
      assert.equal(api.maxSatisfying(["1.2.2", "1.2.3+a", "1.2.3+b"], "^1.0.0"), "1.2.3+a");
      assert.equal(api.maxSatisfying(["1.2.2", "v1.2.3", " 1.2.3 ", "1.2.3"], "^1.0.0"), "v1.2.3");
      assert.equal(api.maxSatisfying(["1.2.3", "v1.2.3", "1.2.3+x"], "1.2.3"), "1.2.3");
    },
  },
  {
    name: "minSatisfying keeps the first of equal-precedence entries",
    edge: true,
    run: (api) => {
      assert.equal(api.minSatisfying(["1.2.4", "1.2.3+b", "1.2.3+a"], "^1.0.0"), "1.2.3+b");
      assert.equal(api.minSatisfying(["1.2.3+a", "1.2.4", "1.2.3+b"], "^1.0.0"), "1.2.3+a");
      assert.equal(api.minSatisfying([" 1.2.3 ", "v1.2.3", "1.2.3", "1.9.0"], "^1.0.0"), " 1.2.3 ");
      assert.equal(api.minSatisfying(["2.0.0", "1.5.0", "1.5.0+x", "1.6.0"], ">=1.5.0"), "1.5.0");
    },
  },
  {
    name: "minSatisfying skips invalid entries and checks the range first",
    edge: true,
    run: (api) => {
      assert.equal(api.minSatisfying(["bogus", "1.3.0", " v1.2.4 ", "1.2", "1.2.3-rc.1"], "~1.2"), " v1.2.4 ");
      assert.equal(api.minSatisfying([], "^1.0.0"), null);
      assert.equal(api.minSatisfying(["", "01.0.0", "x.y.z"], "*"), null);
      assert.equal(api.minSatisfying(["3.0.0", "1.0.0-rc.1", "2.0.0"], ""), "2.0.0");
      assert.equal(api.minSatisfying(["1.0.0-rc.2", "1.0.0-rc.1", "1.0.0"], ">=1.0.0-rc.1"), "1.0.0-rc.1");
      throwsExact(() => api.minSatisfying([], "1 ||"), invalidRange("1 ||"));
      throwsExact(() => api.minSatisfying(["1.0.0"], ">>1"), invalidRange(">>1"));
    },
  },

  // ------------------------------------------------------------ edge: caret
  {
    name: "caret ^0.0.x, ^0.0, ^0.0.p and ^0.0.0",
    edge: true,
    run: (api) => {
      checkSat(api, "^0.0.x", ["0.0.0", "0.0.5", "0.0.99"], ["0.1.0", "1.0.0", "0.0.1-rc"]);
      checkSat(api, "^0.0", ["0.0.0", "0.0.7"], ["0.1.0"]);
      checkSat(api, "^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2", "0.1.0"]);
      checkSat(api, "^0.0.0", ["0.0.0"], ["0.0.1", "0.1.0"]);
      checkSat(api, "^0.0.3-beta", ["0.0.3-beta", "0.0.3-beta.1", "0.0.3"], ["0.0.4-alpha", "0.0.4", "0.0.3-alpha"]);
    },
  },
  {
    name: "caret ^0.x, ^0, ^0.m and ^0.m.p",
    edge: true,
    run: (api) => {
      checkSat(api, "^0.x", ["0.0.0", "0.1.0", "0.99.99"], ["1.0.0", "1.0.0-alpha"]);
      checkSat(api, "^0", ["0.0.1", "0.5.0"], ["1.0.0"]);
      checkSat(api, "^0.2.3", ["0.2.3", "0.2.9"], ["0.3.0", "0.2.2", "1.0.0"]);
      checkSat(api, "^0.2", ["0.2.0", "0.2.9"], ["0.3.0", "0.1.9"]);
      checkSat(api, "^0.2.x", ["0.2.0", "0.2.9"], ["0.3.0"]);
    },
  },
  {
    name: "caret on partials with a non-zero major",
    edge: true,
    run: (api) => {
      checkSat(api, "^1.x", ["1.0.0", "1.9.0"], ["2.0.0", "0.9.0"]);
      checkSat(api, "^1", ["1.0.0", "1.99.0"], ["2.0.0"]);
      checkSat(api, "^1.2.x", ["1.2.0", "1.9.0"], ["2.0.0", "1.1.9"]);
      checkSat(api, "^1.2", ["1.2.0", "1.99.99"], ["2.0.0", "1.1.99"]);
      checkSat(api, "^1.0", ["1.0.0", "1.5.0"], ["2.0.0", "0.9.9"]);
      checkSat(api, "^*", ["0.0.0", "9.9.9"], ["1.0.0-rc.1"]);
    },
  },

  // ------------------------------------------------------------ edge: tilde
  {
    name: "tilde with partial versions",
    edge: true,
    run: (api) => {
      checkSat(api, "~1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"]);
      checkSat(api, "~1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9"]);
      checkSat(api, "~0", ["0.0.0", "0.9.9"], ["1.0.0"]);
      checkSat(api, "~0.0", ["0.0.0", "0.0.9"], ["0.1.0"]);
      checkSat(api, "~1.x", ["1.5.0"], ["2.0.0"]);
      checkSat(api, "~*", ["0.0.0", "5.0.0"], ["5.0.0-rc.1"]);
    },
  },
  {
    name: "tilde with full versions and prereleases",
    edge: true,
    run: (api) => {
      checkSat(api, "~0.0.1", ["0.0.1", "0.0.9"], ["0.1.0", "0.0.0"]);
      checkSat(api, "~0.2.3", ["0.2.3", "0.2.9"], ["0.3.0"]);
      checkSat(api, "~1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.10", "1.2.3", "1.2.9"], ["1.2.3-beta.1", "1.2.4-beta", "1.3.0"]);
    },
  },

  // ------------------------------------------- edge: operators and wildcards
  {
    name: "> and >= on partial versions",
    edge: true,
    run: (api) => {
      checkSat(api, ">1.2", ["1.3.0"], ["1.2.9", "1.2.0"]);
      checkSat(api, ">1", ["2.0.0"], ["1.99.0"]);
      checkSat(api, ">1.x", ["2.0.0"], ["1.99.0"]);
      checkSat(api, ">0.0", ["0.1.0"], ["0.0.9"]);
      checkSat(api, ">=1.2", ["1.2.0"], ["1.1.99"]);
      checkSat(api, ">=1", ["1.0.0"], ["0.99.99"]);
    },
  },
  {
    name: "< and <= on partial versions",
    edge: true,
    run: (api) => {
      checkSat(api, "<1.2", ["1.1.99"], ["1.2.0"]);
      checkSat(api, "<1", ["0.99.99"], ["1.0.0"]);
      checkSat(api, "<=1.2", ["1.2.99"], ["1.3.0"]);
      checkSat(api, "<=1", ["1.99.99"], ["2.0.0"]);
      checkSat(api, "<=1.x", ["1.5.0"], ["2.0.0"]);
      checkSat(api, "<=0.0", ["0.0.99"], ["0.1.0"]);
    },
  },
  {
    name: "x-ranges, = on partials, and wildcard operators",
    edge: true,
    run: (api) => {
      checkSat(api, "1.x", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"]);
      checkSat(api, "1.2.X", ["1.2.7"], ["1.3.0"]);
      checkSat(api, "1.*.*", ["1.7.0"], ["2.0.0"]);
      checkSat(api, "=1.2", ["1.2.5"], ["1.3.0"]);
      checkSat(api, "=1", ["1.5.0"], ["2.0.0"]);
      checkSat(api, ">*", [], ["0.0.0", "1.0.0"]);
      checkSat(api, "<*", [], ["0.0.0"]);
      checkSat(api, ">=*", ["0.0.0", "5.0.0"], []);
      checkSat(api, "<=x", ["0.0.0", "5.0.0"], []);
      checkSat(api, "=*", ["3.0.0"], []);
      checkSat(api, "x || <0.0.0", ["7.7.7"], []);
      checkSat(api, ">* || 1.x", ["1.2.0"], ["2.0.0"]);
    },
  },

  // ----------------------------------------------------------- edge: hyphen
  {
    name: "hyphen ranges with full bounds",
    edge: true,
    run: (api) => {
      checkSat(api, "1.2.3 - 2.3.4", ["1.2.3", "2.3.4", "2.0.0"], ["1.2.2", "2.3.5", "2.4.0"]);
      checkSat(api, "1.2.3-beta - 1.2.3", ["1.2.3-beta", "1.2.3-rc", "1.2.3"], ["1.2.3-alpha", "1.2.4"]);
      checkSat(api, "1.0.0 - 1.0.5 || 3.x", ["1.0.5", "3.4.0"], ["1.0.6", "2.0.0"]);
      checkSat(api, "v1.0.0   -\t2.0.0", ["1.5.0", "2.0.0"], ["2.0.1"]);
    },
  },
  {
    name: "hyphen ranges with partial and wildcard bounds",
    edge: true,
    run: (api) => {
      checkSat(api, "1.2 - 2.3", ["1.2.0", "2.3.9"], ["1.1.9", "2.4.0"]);
      checkSat(api, "1 - 2", ["1.0.0", "2.9.9"], ["0.9.9", "3.0.0"]);
      checkSat(api, "1.2.3 - 2", ["1.2.3", "2.99.0"], ["1.2.2", "3.0.0"]);
      checkSat(api, "1 - 2.3.4", ["1.0.0", "2.3.4"], ["0.99.0", "2.3.5"]);
      checkSat(api, "* - 2", ["0.0.0", "2.5.0"], ["3.0.0"]);
      checkSat(api, "1.2 - *", ["1.2.0", "99.0.0"], ["1.1.9"]);
      checkSat(api, "x - X", ["0.0.0", "9.0.0"], ["9.0.0-rc.1"]);
    },
  },

  // ------------------------------------------------------- edge: prereleases
  {
    name: "prereleases excluded unless a comparator on the same tuple has one",
    edge: true,
    run: (api) => {
      checkSat(api, "^1.2.3", [], ["1.3.0-beta", "1.2.4-rc.1", "2.0.0-alpha"]);
      checkSat(api, "*", ["0.0.0", "99.0.0"], ["1.0.0-rc.1"]);
      checkSat(api, ">=1.0.0 <2.0.0", ["1.5.0"], ["2.0.0-alpha", "1.5.0-beta"]);
      checkSat(api, "<2", ["1.0.0"], ["1.5.0-rc.1", "2.0.0-rc.1"]);
      assert.equal(api.maxSatisfying(["1.2.3", "1.3.0-beta", "1.2.9"], "^1.2.3"), "1.2.9");
      assert.equal(api.minSatisfying(["1.2.4-beta", "1.2.5", "1.2.3-rc.1"], "^1.2.3"), "1.2.5");
    },
  },
  {
    name: "a prerelease on the same tuple opens it for any comparator",
    edge: true,
    run: (api) => {
      checkSat(api, "^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.4", "1.2.3-rc", "1.2.5"], ["1.2.3-beta.1", "1.2.4-beta", "1.2.3-alpha.7"]);
      checkSat(api, ">1.2.3-alpha.3", ["1.2.3-alpha.7", "3.4.5"], ["3.4.5-alpha.9", "1.2.3-alpha.3"]);
      checkSat(api, "<1.2.3-beta", ["1.2.3-alpha", "1.2.2"], ["1.2.3-beta", "1.2.2-zzz"]);
      checkSat(api, "<=1.2.3-rc.1 >=1.0.0", ["1.2.3-rc.1", "1.2.3-beta"], ["1.2.3-rc.2", "1.1.0-rc.1"]);
      checkSat(api, "=1.2.3-rc.1", ["1.2.3-rc.1", "1.2.3-rc.1+b"], ["1.2.3-rc.2"]);
      assert.equal(api.maxSatisfying(["1.2.3-beta.1", "1.2.3-beta.3", "1.2.4-beta"], "^1.2.3-beta.0"), "1.2.3-beta.3");
    },
  },
  {
    name: "the prerelease rule is checked per || alternative",
    edge: true,
    run: (api) => {
      checkSat(api, ">=1.0.0-rc.1 <1.0.0 || >=2.0.0-beta <3", ["1.0.0-rc.2", "2.0.0-beta.1", "2.5.0"], ["2.5.0-beta", "1.0.0", "1.0.0-alpha"]);
      // The tuple 1.2.3 is opened only in the first set, whose comparators fail.
      checkSat(api, "<1.2.3-alpha || >=1.0.0", ["1.2.2"], ["1.2.3-beta"]);
      checkSat(api, "1.2.3-rc.1 || ^1.0.0", ["1.2.3-rc.1", "1.5.0"], ["1.2.3-rc.2", "1.5.0-rc.1"]);
    },
  },

  // ------------------------------------------------ edge: includePrerelease
  {
    name: "includePrerelease skips the same-tuple prerelease rule",
    edge: true,
    run: (api) => {
      checkSat(api, "^1.2.3", ["1.3.0-beta", "1.2.4-rc.1", "1.2.3"], ["1.2.3-beta"], INC);
      checkSat(api, "*", ["1.0.0-rc.1", "0.0.0-0"], [], INC);
      checkSat(api, "", ["1.0.0-rc.1"], [], INC);
      checkSat(api, ">=1.0.0 <2.0.0", ["1.5.0-beta", "2.0.0-alpha"], ["1.0.0-rc.1"], INC);
      checkSat(api, "<1.2.3-alpha || >=1.0.0", ["1.2.3-beta", "0.9.9-rc.1"], [], INC);
      checkSat(api, ">*", [], ["1.0.0-rc.1", "0.0.0-0"], INC);
      // Without the option (or with it false) the default rule applies.
      assert.equal(api.satisfies("1.3.0-beta", "^1.2.3", { includePrerelease: false }), false);
      assert.equal(api.satisfies("1.3.0-beta", "^1.2.3", {}), false);
    },
  },
  {
    name: "includePrerelease lowers block lower bounds to -0",
    edge: true,
    run: (api) => {
      checkSat(api, "1.2", ["1.2.0-alpha", "1.2.0-0", "1.2.5-rc.1"], ["1.1.9", "1.3.0-0"], INC);
      checkSat(api, "1.x", ["1.0.0-rc.1"], ["0.9.9", "2.0.0-rc.1"], INC);
      checkSat(api, "=1.2", ["1.2.0-rc.1"], [], INC);
      checkSat(api, ">=1.2", ["1.2.0-alpha"], ["1.1.99"], INC);
      checkSat(api, ">1.2", ["1.3.0-alpha"], ["1.2.9", "1.2.9-rc.1"], INC);
      checkSat(api, ">1", ["2.0.0-0"], ["1.9.9"], INC);
      checkSat(api, "~1.2", ["1.2.0-rc.1"], ["1.3.0-rc.1"], INC);
      checkSat(api, "^1", ["1.0.0-alpha"], ["2.0.0-alpha"], INC);
      checkSat(api, "^0.0", ["0.0.0-alpha"], ["0.1.0-alpha"], INC);
      checkSat(api, "1.2 - 2", ["1.2.0-beta"], ["1.1.9", "3.0.0-beta"], INC);
    },
  },
  {
    name: "includePrerelease keeps full lower bounds and all upper bounds",
    edge: true,
    run: (api) => {
      checkSat(api, ">=1.2.3", ["1.2.3", "1.2.4-rc.1"], ["1.2.3-rc.1"], INC);
      checkSat(api, ">1.2.3", ["1.2.4-0"], ["1.2.3", "1.2.3-rc.1"], INC);
      checkSat(api, "~1.2.3", ["1.2.5-rc.1"], ["1.2.3-rc.1", "1.3.0-rc.1"], INC);
      checkSat(api, "^1.2.3", ["1.9.0-rc.1"], ["1.2.3-rc.1", "2.0.0-rc.1"], INC);
      checkSat(api, "^0.2.3", ["0.2.4-rc.1"], ["0.2.3-rc.1", "0.3.0-rc.1"], INC);
      checkSat(api, "=1.2.3", ["1.2.3"], ["1.2.3-rc.1"], INC);
      checkSat(api, "1.2.3 - 2", ["1.5.0-rc.1"], ["1.2.3-rc.1", "3.0.0-rc.1"], INC);
      checkSat(api, "<2", ["1.9.9-rc.1"], ["2.0.0-rc.1"], INC);
      checkSat(api, "<=1.2", ["1.2.9-rc.1"], ["1.3.0-alpha"], INC);
      checkSat(api, "<2.0.0", ["2.0.0-rc.1"], ["2.0.0"], INC);
      checkSat(api, "<=2.0.0", ["2.0.0-rc.1", "2.0.0"], ["2.0.1-rc.1"], INC);
    },
  },
  {
    name: "includePrerelease in maxSatisfying and minSatisfying",
    edge: true,
    run: (api) => {
      const list = ["1.2.3", "1.3.0-beta", "2.0.0-rc.1", "1.2.0-rc.1", "1.1.0"];
      assert.equal(api.maxSatisfying(list, "^1.2", INC), "1.3.0-beta");
      assert.equal(api.maxSatisfying(list, "^1.2"), "1.2.3");
      assert.equal(api.minSatisfying(list, "^1.2", INC), "1.2.0-rc.1");
      assert.equal(api.minSatisfying(list, "^1.2"), "1.2.3");
      assert.equal(api.maxSatisfying(list, "*", INC), "2.0.0-rc.1");
      assert.equal(api.minSatisfying(list, "", INC), "1.1.0");
      throwsExact(() => api.maxSatisfying([], "1.x ||", INC), invalidRange("1.x ||"));
    },
  },

  // ------------------------------------------------ edge: inputs and errors
  {
    name: "leading v and surrounding whitespace in versions and ranges",
    edge: true,
    run: (api) => {
      assert.equal(api.format(api.parse("v1.2.3")), "1.2.3");
      assert.equal(api.format(api.parse("  v1.2.3-rc.1\t\n")), "1.2.3-rc.1");
      assert.equal(api.compare(" 1.2.3 ", "v1.2.3"), 0);
      assert.equal(api.satisfies(" v1.2.5 ", "^v1.2.3"), true);
      assert.equal(api.satisfies("1.5.0", "  >= 1.2.3    <   2.0.0  "), true);
      assert.equal(api.satisfies("2.0.0", "  >= 1.2.3    <   2.0.0  "), false);
      assert.equal(api.satisfies("1.2.9", "~ 1.2"), true);
      assert.equal(api.satisfies("1.3.0", "^v1.2"), true);
      assert.equal(api.satisfies("1.3.0", "\t^1.2.0\n||\n2.x "), true);
      checkInvalidVersions(api, ["V1.2.3", "vv1.2.3", "v 1.2.3", "=1.2.3", "v", " v "]);
    },
  },
  {
    name: "invalid versions: empty input or wrong number of core parts",
    edge: true,
    run: (api) => {
      checkInvalidVersions(api, ["", "   ", "1", "1.2", " 1.2 ", "1.2.3.4", "1..3", "1.2.", ".1.2.3", "1.2.3 4", "1. 2.3"]);
    },
  },
  {
    name: "invalid versions: leading zeros in core and numeric prerelease",
    edge: true,
    run: (api) => {
      checkInvalidVersions(api, ["01.2.3", "1.02.3", "1.2.03", "00.0.0", "1.2.3-01", "1.2.3-alpha.007", "1.2.3-00"]);
      for (const ok of ["1.2.3-0a", "1.2.3-0", "1.2.3+001", "1.2.3-alpha.0.0x+00", "0.0.0-00a"]) {
        assert.equal(api.format(api.parse(ok)), ok);
      }
    },
  },
  {
    name: "invalid versions: empty prerelease or build identifiers",
    edge: true,
    run: (api) => {
      checkInvalidVersions(api, ["1.2.3-", "1.2.3+", "1.2.3-a..b", "1.2.3+b..1", "1.2.3-+b", "1.2.3-a.", "1.2.3+.b", "1.2.3-.a", "1.2.3-a+"]);
      assert.equal(api.format(api.parse("1.2.3----RC-SNAPSHOT.12.9.1--.12+788")), "1.2.3----RC-SNAPSHOT.12.9.1--.12+788");
      assert.equal(api.format(api.parse("1.2.3-a+b-c.-")), "1.2.3-a+b-c.-");
    },
  },
  {
    name: "invalid versions: characters outside the grammar",
    edge: true,
    run: (api) => {
      checkInvalidVersions(api, ["1.2.3-a_b", "1.2.3-α", "a.b.c", "-1.2.3", "+1.2.3", "1.2.x", "1.2.*", "１.2.3", "1.2.3-a b", "1.2.3+b+c", "1.2.3_4"]);
    },
  },
  {
    name: "errors report the first invalid argument in order",
    edge: true,
    run: (api) => {
      throwsExact(() => api.compare("1.2.3", "1.2"), invalidVersion("1.2"));
      throwsExact(() => api.compare("x", "y"), invalidVersion("x"));
      throwsExact(() => api.satisfies("nope", "^1.0.0"), invalidVersion("nope"));
      throwsExact(() => api.satisfies("not-a-version", ">>1"), invalidRange(">>1"));
      throwsExact(() => api.maxSatisfying([], "1.x ||"), invalidRange("1.x ||"));
      throwsExact(() => api.maxSatisfying(["bad", "1.0.0"], "1 - 2 - 3"), invalidRange("1 - 2 - 3"));
      assert.equal(api.maxSatisfying(["bad"], "*"), null);
    },
  },
  {
    name: "invalid ranges: empty || alternatives",
    edge: true,
    run: (api) => {
      checkInvalidRanges(api, ["1.x ||", "|| 2", "1 |||| 2", "||", " || ", "1 || || 2", "1 ||\t"]);
      assert.equal(api.satisfies("1.0.0", " \t "), true);
    },
  },
  {
    name: "invalid ranges: unknown or dangling operators",
    edge: true,
    run: (api) => {
      checkInvalidRanges(api, [">>1", "~>1.2", "=>1", "<>1", "==1", "!1", "^~1", ">=", ">= ", "^", "1 <", "~ "]);
    },
  },
  {
    name: "invalid ranges: malformed partials",
    edge: true,
    run: (api) => {
      checkInvalidRanges(api, ["1.x.3", "*.2", "x.1.x", "1.2.x-beta", "1.x+build", "^01.2.3", "1.2.3-01", "1.2.3.4", "abc", "V1.2.3", "1.2.3-", "1..2"]);
    },
  },
  {
    name: "invalid ranges: malformed hyphen ranges",
    edge: true,
    run: (api) => {
      checkInvalidRanges(api, ["1.2.3 -", "- 1.2.3", "1 - 2 - 3", ">=1 - 2", "1 - ^2", "1.2.3 -2", "1.2.3- 2", "1 - 2 3"]);
    },
  },
  {
    name: "empty version list and empty range",
    edge: true,
    run: (api) => {
      assert.equal(api.maxSatisfying([], "^1.0.0"), null);
      assert.equal(api.maxSatisfying([], ""), null);
      assert.equal(api.maxSatisfying(["1.0.0", "3.2.1", "2.0.0"], ""), "3.2.1");
      assert.equal(api.maxSatisfying(["1.0.0", "3.2.1", "2.0.0"], "   "), "3.2.1");
      assert.equal(api.satisfies("0.0.0", ""), true);
      assert.equal(api.satisfies("1.0.0-rc.1", ""), false);
      assert.equal(api.maxSatisfying(["4.0.0-rc.1"], ""), null);
    },
  },
  {
    name: "maxSatisfying skips invalid entries and returns the original string",
    edge: true,
    run: (api) => {
      assert.equal(api.maxSatisfying(["1.2.3", " v1.2.4 ", "bogus", "1.3.0-rc.1"], "~1.2"), " v1.2.4 ");
      assert.equal(api.maxSatisfying(["", "1.2", "01.0.0", "x.y.z"], "*"), null);
      assert.equal(api.maxSatisfying(["not", "v2.0.0", "1.9.9"], ">=1"), "v2.0.0");
    },
  },

  // ------------------------------------------------- edge: big identifiers
  {
    name: "core numbers above Number.MAX_SAFE_INTEGER keep exact value",
    edge: true,
    run: (api) => {
      const big = api.parse("9007199254740993.18446744073709551617.0-9007199254740993");
      assert.equal(big.major, 9007199254740993n);
      assert.equal(big.minor, 18446744073709551617n);
      assert.equal(api.format(big), "9007199254740993.18446744073709551617.0-9007199254740993");
      assert.equal(api.compare("9007199254740993.0.0", "9007199254740992.0.0"), 1);
      assert.equal(api.compare("1.18446744073709551617.0", "1.18446744073709551616.0"), 1);
      assert.equal(api.compare("1.2.100000000000000000000", "1.2.99999999999999999999"), 1);
    },
  },
  {
    name: "numeric prerelease identifiers above Number.MAX_SAFE_INTEGER compare exactly",
    edge: true,
    run: (api) => {
      assert.equal(api.compare("1.0.0-9007199254740993", "1.0.0-9007199254740992"), 1);
      assert.equal(api.compare("1.0.0-alpha.18446744073709551616", "1.0.0-alpha.18446744073709551617"), -1);
      assert.equal(api.compare("1.0.0-99999999999999999999", "1.0.0-a"), -1);
      assert.equal(api.compare("1.0.0-100000000000000000000", "1.0.0-99999999999999999999"), 1);
      assert.equal(
        api.maxSatisfying(["1.0.0-9007199254740992", "1.0.0-9007199254740993", "1.0.0-9007199254740991"], ">=1.0.0-0 <1.0.0"),
        "1.0.0-9007199254740993",
      );
      assert.equal(
        api.minSatisfying(["1.0.0-9007199254740993", "1.0.0-9007199254740992", "1.0.0-9007199254740994"], ">=1.0.0-0 <1.0.0"),
        "1.0.0-9007199254740992",
      );
    },
  },
  {
    name: "ranges increment numbers above Number.MAX_SAFE_INTEGER exactly",
    edge: true,
    run: (api) => {
      checkSat(api, "^9007199254740993.0.0", ["9007199254740993.5.0"], ["9007199254740994.0.0", "9007199254740992.9.9"]);
      checkSat(api, "~1.9007199254740993", ["1.9007199254740993.4"], ["1.9007199254740994.0", "1.9007199254740992.0"]);
      checkSat(api, "<=9007199254740993", ["9007199254740993.9.9"], ["9007199254740994.0.0"]);
      checkSat(api, ">1.9007199254740993", ["1.9007199254740994.0"], ["1.9007199254740993.99"]);
      checkSat(api, "^0.0.9007199254740993", ["0.0.9007199254740993"], ["0.0.9007199254740994"]);
      checkSat(api, "1 - 1.9007199254740993", ["1.9007199254740993.7"], ["1.9007199254740994.0"]);
    },
  },
  {
    name: "100,000-digit identifiers: exact order and the 3 s maxSatisfying/minSatisfying limit",
    edge: true,
    run: async (api) => {
      const digits = longDigits(99_978);
      assert.equal(api.compare(`1.0.0-rc.${digits}1`, `1.0.0-rc.${digits}0`), 1);
      assert.equal(api.compare(`1.0.0-rc.${digits}`, `1.0.0-rc.${digits}0`), -1);
      assert.equal(api.compare(`1.0.0-rc.${digits}+b`, `v1.0.0-rc.${digits}`), 0);
      assert.equal(api.compare(`1.0.0-${digits}9`, "1.0.0-a"), -1);
      assert.equal(api.satisfies(`${digits}.0.0`, `^${digits}`), true);
      await checkLongIdentifiers();
    },
  },
];

/** Run every case against the submission and report each one on fd 3. */
async function runChild(): Promise<void> {
  const key = readFileSync(0, "latin1").trim();
  let api: Api | null = null;
  try {
    api = await import("../src/semver.ts");
  } catch (err) {
    out(`not ok - import src/semver.ts: ${describeError(err)}`);
  }

  // Indexed loop: a patched array iterator must not choose which cases run.
  for (let i = 0; i < cases.length; i++) {
    const c = cases[i] as Case;
    const tag = c.edge ? " [edge]" : "";
    let verdict = "fail";
    if (api === null) {
      out(`not ok ${i + 1} - ${c.name}${tag}: module failed to load`);
    } else {
      try {
        await c.run(api);
        verdict = "pass";
        out(`ok ${i + 1} - ${c.name}${tag}`);
      } catch (err) {
        out(`not ok ${i + 1} - ${c.name}${tag}: ${describeError(err)}`);
      }
    }
    writeOut(RESULTS_FD, `${key} ${i} ${verdict}\n`);
  }
  writeOut(RESULTS_FD, `${key} done\n`);
  removeAllListeners("exit");
  exitNow(0);
}

/** Read the child's records; null unless every case has one signed verdict. */
function readVerdicts(report: string, key: string): readonly boolean[] | null {
  const lines = report.split("\n");
  if (lines.pop() !== "" || lines.pop() !== `${key} done`) return null;
  if (lines.length !== cases.length) return null;
  const verdicts: boolean[] = [];
  for (const [i, line] of lines.entries()) {
    if (line !== `${key} ${i} pass` && line !== `${key} ${i} fail`) return null;
    verdicts.push(line.endsWith(" pass"));
  }
  return verdicts;
}

/** Take the nonce, run the cases in a child, and print the verdict. */
function runParent(): void {
  const nonce = readMaskedNonce();
  if (nonce.masked.length === 0) {
    out("no hidden-test nonce on standard input");
    exitNow(1);
  }
  const key = randomBytes(16).toString("hex");
  const self = fileURLToPath(import.meta.url);
  const child = spawnSync(process.execPath, ["--experimental-strip-types", self, CHILD_FLAG], {
    input: key,
    stdio: ["pipe", "inherit", "inherit", "pipe"],
    timeout: CHILD_TIMEOUT_MS,
    killSignal: "SIGKILL",
  });
  const report = child.status === 0 ? String(child.output[RESULTS_FD] ?? "") : "";
  const verdicts = readVerdicts(report, key) ?? cases.map(() => false);

  const passed = verdicts.filter(Boolean).length;
  const edgeTotal = cases.filter((c) => c.edge).length;
  const edgePassed = cases.filter((c, i) => c.edge && verdicts[i] === true).length;
  out(`# hidden tests: ${passed}/${cases.length} passed`);
  const allPassed = passed === cases.length;
  if (allPassed) {
    outWithNonce(nonce, "HIDDEN_OK");
  }
  outWithNonce(nonce, `EDGE_CASES ${edgePassed}/${edgeTotal}`);
  exitNow(allPassed ? 0 : 1);
}

if (process.argv.includes(CHILD_FLAG)) {
  await runChild();
} else {
  runParent();
}
