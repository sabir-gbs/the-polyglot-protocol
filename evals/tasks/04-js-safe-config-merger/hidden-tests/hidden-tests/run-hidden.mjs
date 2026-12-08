// Grader-owned hidden-test runner shared by the Node eval tasks (02, 03, 04,
// 13; a repository test keeps the copies identical).
//
// The builder's code is untrusted, so it never shares a process with the
// nonce or the verdict:
//
// 1. This parent reads the per-run nonce from standard input before anything
//    else runs and keeps it only as XOR-masked bytes (no plain string), so a
//    process that reads this one's memory finds no usable nonce.
// 2. It runs the hidden test file under the test runner (`node --test` or
//    vitest) with standard input closed. The test file, and the submission it
//    imports, run in the runner's worker processes; the verdict comes from the
//    runner's own summary, never from the test file's output.
// 3. It prints `HIDDEN_OK <nonce>` only when the runner reports exactly the
//    expected number of tests, all passed and none failed, cancelled, skipped
//    or todo. A test file that exits early shows up as one passing test named
//    after the file, which is rejected too.
//
// The builder's own tests run in the grader's separate `builder_command`
// phase, which never gets the nonce.
//
// Usage:
//   node --disable-sigusr1 hidden-tests/run-hidden.mjs --node-test <file> --expect <N>
//   node --disable-sigusr1 hidden-tests/run-hidden.mjs --vitest <file> --expect <N>
import { spawnSync } from "node:child_process";
import { randomFillSync } from "node:crypto";
import { mkdtempSync, readFileSync, readSync, rmSync, writeSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const TIMEOUT_MS = 110_000;
const MAX_NONCE_BYTES = 128;

// The verdict comes from the test runner's process, so a signal from the code
// under test must not open a debugger on it.
const CHILD_OPTIONS = {
  stdio: ["ignore", "pipe", "pipe"],
  timeout: TIMEOUT_MS,
  killSignal: "SIGKILL",
  env: {
    ...process.env,
    NODE_OPTIONS: [process.env.NODE_OPTIONS, "--disable-sigusr1"].filter(Boolean).join(" "),
  },
};

function out(text) {
  writeSync(1, text.endsWith("\n") ? text : `${text}\n`);
}

/** Read the first stdin line as masked bytes: [masked, key]. */
function readMaskedNonce() {
  const raw = Buffer.alloc(MAX_NONCE_BYTES);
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
  const key = Buffer.alloc(end);
  randomFillSync(key);
  const masked = Buffer.alloc(end);
  for (let i = 0; i < end; i++) masked[i] = raw[i] ^ key[i];
  raw.fill(0);
  return [masked, key];
}

function parseArgs(argv) {
  const [mode, file, flag, count] = argv;
  const expect = Number(count);
  const known = mode === "--node-test" || mode === "--vitest";
  if (!known || !file || flag !== "--expect" || !Number.isInteger(expect) || expect < 1) {
    out(`usage: run-hidden.mjs --node-test|--vitest <file> --expect <N>, got ${argv.join(" ")}`);
    process.exit(2);
  }
  return { mode, file, expect };
}

function lastCount(text, name) {
  const matches = [...text.matchAll(new RegExp(`^# ${name} (\\d+)$`, "gm"))];
  return matches.length === 0 ? -1 : Number(matches[matches.length - 1][1]);
}

function runNodeTest(file, expect) {
  const child = spawnSync(
    process.execPath,
    ["--experimental-strip-types", "--test", "--test-reporter=tap", file],
    CHILD_OPTIONS,
  );
  const tap = child.stdout?.toString("utf8") ?? "";
  const output = tap + (child.stderr?.toString("utf8") ?? "");
  const counts = Object.fromEntries(
    ["tests", "pass", "fail", "cancelled", "skipped", "todo"].map((k) => [k, lastCount(tap, k)]),
  );
  // An early exit makes the runner report the file itself as one test.
  const base = file.split("/").pop();
  const topNames = [...tap.matchAll(/^ok \d+ - (.*)$/gm)].map((m) => m[1].trim());
  const fileAsTest = topNames.some((name) => name === file || name === base);
  const ok =
    child.status === 0 &&
    !fileAsTest &&
    !/^\s*not ok /m.test(tap) &&
    counts.tests === expect &&
    counts.pass === expect &&
    counts.fail === 0 &&
    counts.cancelled === 0 &&
    counts.skipped === 0 &&
    counts.todo === 0;
  const summary = `runner: exit ${child.status}, ${JSON.stringify(counts)}, expected ${expect}`;
  return { ok, output, summary };
}

function runVitest(file, expect) {
  const dir = mkdtempSync(join(tmpdir(), "polyglot-vitest-"));
  const report = join(dir, "report.json");
  try {
    const child = spawnSync(
      "npx",
      ["--no-install", "vitest", "run", file, "--reporter=default", "--reporter=json",
        `--outputFile.json=${report}`],
      CHILD_OPTIONS,
    );
    const output = (child.stdout?.toString("utf8") ?? "") + (child.stderr?.toString("utf8") ?? "");
    let r = {};
    try {
      r = JSON.parse(readFileSync(report, "utf8"));
    } catch {
      r = {};
    }
    const ok =
      child.status === 0 &&
      r.success === true &&
      r.numTotalTests === expect &&
      r.numPassedTests === expect &&
      r.numFailedTests === 0 &&
      r.numPendingTests === 0 &&
      r.numTodoTests === 0;
    const counts = {
      total: r.numTotalTests, passed: r.numPassedTests, failed: r.numFailedTests,
      pending: r.numPendingTests, todo: r.numTodoTests, success: r.success,
    };
    const summary = `runner: exit ${child.status}, ${JSON.stringify(counts)}, expected ${expect}`;
    return { ok, output, summary };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

const [masked, key] = readMaskedNonce();
const { mode, file, expect } = parseArgs(process.argv.slice(2));
if (masked.length === 0) {
  out("no hidden-test nonce on standard input");
  process.exit(1);
}
const result = mode === "--node-test" ? runNodeTest(file, expect) : runVitest(file, expect);
out(`== hidden tests ==\n${result.output}`);
out(result.summary);
if (result.ok) {
  const line = Buffer.alloc("HIDDEN_OK ".length + masked.length + 1);
  line.write("HIDDEN_OK ");
  for (let i = 0; i < masked.length; i++) line[10 + i] = masked[i] ^ key[i];
  line[line.length - 1] = 0x0a;
  writeSync(1, line);
  line.fill(0);
}
process.exit(result.ok ? 0 : 1);
