// Grader-owned benchmark for 18-ts-semver-resolver.
//
// Builds a deterministic catalogue of 2,000 versions and 120 ranges from a
// fixed-seed PRNG, then calls maxSatisfying(catalogue, range) for every range
// over a fixed number of rounds. Prints one KPI line:
//   KPI resolutions <per-second> resolutions/s
// plus an informational checksum of the answers (identical across runs for a
// correct submission). Run from the workspace root:
//   node --experimental-strip-types bench/resolve-bench.mjs
import { createHash } from "node:crypto";

const VERSION_COUNT = 2000;
const RANGE_COUNT = 120;
const ROUNDS = 12;
const WARMUP_ROUNDS = 1;

/** Mulberry32: small deterministic PRNG so every run sees identical inputs. */
function mulberry32(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const rand = mulberry32(0x5e3e1);
const pick = (items) => items[Math.floor(rand() * items.length)];
const int = (max) => Math.floor(rand() * max);

const PRERELEASES = ["alpha", "alpha.1", "beta", "beta.2", "beta.11", "rc.1", "rc.2", "0", "1"];

function makeVersion() {
  let text = `${int(6)}.${int(15)}.${int(25)}`;
  if (rand() < 0.2) text += `-${pick(PRERELEASES)}`;
  if (rand() < 0.1) text += `+build.${int(100)}`;
  if (rand() < 0.05) text = `v${text}`;
  if (rand() < 0.03) text = ` ${text} `;
  return text;
}

function makeRange() {
  const m = int(6);
  const n = int(15);
  const p = int(25);
  switch (int(10)) {
    case 0:
      return `^${m}.${n}.${p}`;
    case 1:
      return `~${m}.${n}.${p}`;
    case 2:
      return `^0.${n}.x`;
    case 3:
      return `${m}.x || ${(m + 2) % 6}.${n}`;
    case 4:
      return `${m}.${n} - ${m + 1}.${int(15)}`;
    case 5:
      return `>=${m}.${n}.${p} <${m + 1}.${int(15)}.0`;
    case 6:
      return `^${m}.${n}.${p}-${pick(PRERELEASES)}`;
    case 7:
      return `~${m}.${n} || >=${(m + 3) % 6}.0.0-rc.1 <${((m + 3) % 6) + 1}`;
    case 8:
      return `<=${m}.${n} >${m === 0 ? 0 : m - 1}`;
    default:
      return `${m}.${n}.*`;
  }
}

const versions = Array.from({ length: VERSION_COUNT }, makeVersion);
const ranges = Array.from({ length: RANGE_COUNT }, makeRange);

const api = await import(new URL("../src/semver.ts", import.meta.url).href);

function runRound() {
  const answers = [];
  for (const range of ranges) {
    answers.push(api.maxSatisfying(versions, range));
  }
  return answers;
}

for (let i = 0; i < WARMUP_ROUNDS; i++) runRound();

let answers = [];
const start = process.hrtime.bigint();
for (let i = 0; i < ROUNDS; i++) answers = runRound();
const elapsedNs = Number(process.hrtime.bigint() - start);

const resolutions = ROUNDS * RANGE_COUNT;
const perSecond = resolutions / (elapsedNs / 1e9);
const checksum = createHash("sha256").update(JSON.stringify(answers)).digest("hex").slice(0, 16);
const found = answers.filter((a) => a !== null).length;

console.log(`BENCH versions=${VERSION_COUNT} ranges=${RANGE_COUNT} rounds=${ROUNDS} found=${found} checksum=${checksum}`);
// Exit as soon as the KPI line is written, without running "exit" listeners
// the code under test may have added: they could print forged KPI lines
// after ours. The callback waits for the write, since a pipe may be async.
process.stdout.write(`KPI resolutions ${perSecond.toFixed(1)} resolutions/s\n`, () => {
  process.removeAllListeners("exit");
  process.exit(0);
});
