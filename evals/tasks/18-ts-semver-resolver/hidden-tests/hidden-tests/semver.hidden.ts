// Grader-owned hidden tests for 18-ts-semver-resolver.
//
// This is a small self-contained runner (not node:test) so that it can:
// - run every case even after one fails,
// - print the completion token only when every case passed,
// - print `EDGE_CASES <passed>/<total>` as the very last stdout line.
// Output goes through fs.writeSync on fd 1 so the submission cannot reorder
// or swallow it by patching console or process.stdout.
import assert from "node:assert/strict";
import { writeSync } from "node:fs";

type Api = typeof import("../src/semver.ts");

interface Case {
  readonly name: string;
  readonly edge: boolean;
  readonly run: (api: Api) => void;
}

function out(line: string): void {
  writeSync(1, `${line}\n`);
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

function checkSat(api: Api, range: string, yes: readonly string[], no: readonly string[]): void {
  for (const v of yes) {
    assert.equal(api.satisfies(v, range), true, `expected ${JSON.stringify(v)} to satisfy ${JSON.stringify(range)}`);
  }
  for (const v of no) {
    assert.equal(api.satisfies(v, range), false, `expected ${JSON.stringify(v)} NOT to satisfy ${JSON.stringify(range)}`);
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

  // ---------------------------------------------------------------- edge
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
    name: "numeric vs alphanumeric prerelease identifiers",
    edge: true,
    run: (api) => {
      checkAscending(api, ["1.0.0-0", "1.0.0-1", "1.0.0-9", "1.0.0-10", "1.0.0-1a", "1.0.0-A", "1.0.0-a", "1.0.0-a-1", "1.0.0-b"]);
      assert.equal(api.compare("1.0.0-alpha.9", "1.0.0-alpha.10"), -1);
      assert.equal(api.compare("1.0.0-x.2.z", "1.0.0-x.10"), -1);
      assert.equal(api.compare("2.0.0-rc.1", "1.9.9"), 1);
    },
  },
  {
    name: "build metadata is ignored for precedence and ranges",
    edge: true,
    run: (api) => {
      assert.equal(api.compare("1.2.3+build.1", "1.2.3+build.2"), 0);
      assert.equal(api.compare("1.2.3+zzz", "1.2.3"), 0);
      assert.equal(api.compare("1.2.3-rc.1+b", "1.2.3-rc.1"), 0);
      assert.equal(api.compare("1.2.3+aaa", "1.2.4"), -1);
      assert.equal(api.satisfies("1.2.3+build.5", "1.2.3"), true);
      assert.equal(api.satisfies("1.2.3+build.5", "<=1.2.3"), true);
      assert.equal(api.satisfies("1.2.3+build.5", ">1.2.3"), false);
      assert.equal(api.satisfies("1.2.4", "^1.2.3+build.9"), true);
      assert.equal(api.maxSatisfying(["1.2.3+b", "1.2.3+a", "1.2.2"], "^1.0.0"), "1.2.3+b");
      assert.equal(api.maxSatisfying(["1.2.2", "1.2.3+a", "1.2.3+b"], "^1.0.0"), "1.2.3+a");
    },
  },
  {
    name: "caret ^0.0.x, ^0.0 and ^0.0.p",
    edge: true,
    run: (api) => {
      checkSat(api, "^0.0.x", ["0.0.0", "0.0.5", "0.0.99"], ["0.1.0", "1.0.0", "0.0.1-rc"]);
      checkSat(api, "^0.0", ["0.0.0", "0.0.7"], ["0.1.0"]);
      checkSat(api, "^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2", "0.1.0"]);
      checkSat(api, "^0.0.3-beta", ["0.0.3-beta", "0.0.3-beta.1", "0.0.3"], ["0.0.4-alpha", "0.0.4"]);
    },
  },
  {
    name: "caret ^0.x, ^0 and ^0.m.p",
    edge: true,
    run: (api) => {
      checkSat(api, "^0.x", ["0.0.0", "0.1.0", "0.99.99"], ["1.0.0", "1.0.0-alpha"]);
      checkSat(api, "^0", ["0.0.1", "0.5.0"], ["1.0.0"]);
      checkSat(api, "^0.2.3", ["0.2.3", "0.2.9"], ["0.3.0", "0.2.2", "1.0.0"]);
      checkSat(api, "^0.2", ["0.2.0", "0.2.9"], ["0.3.0", "0.1.9"]);
      checkSat(api, "^1.x", ["1.0.0", "1.9.0"], ["2.0.0", "0.9.0"]);
      checkSat(api, "^1.2.x", ["1.2.0", "1.9.0"], ["2.0.0", "1.1.9"]);
    },
  },
  {
    name: "tilde with partial versions",
    edge: true,
    run: (api) => {
      checkSat(api, "~1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"]);
      checkSat(api, "~1.2", ["1.2.0", "1.2.9"], ["1.3.0", "1.1.9"]);
      checkSat(api, "~0.0.1", ["0.0.1", "0.0.9"], ["0.1.0", "0.0.0"]);
      checkSat(api, "~1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.10", "1.2.3", "1.2.9"], ["1.2.3-beta.1", "1.2.4-beta", "1.3.0"]);
    },
  },
  {
    name: "prereleases excluded unless a comparator on the same tuple has one",
    edge: true,
    run: (api) => {
      checkSat(api, "^1.2.3", [], ["1.3.0-beta", "1.2.4-rc.1", "2.0.0-alpha"]);
      checkSat(api, "^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.4", "1.2.3-rc", "1.2.5"], ["1.2.3-beta.1", "1.2.4-beta", "1.2.3-alpha.7"]);
      checkSat(api, "*", ["0.0.0", "99.0.0"], ["1.0.0-rc.1"]);
      checkSat(api, ">=1.0.0 <2.0.0", ["1.5.0"], ["2.0.0-alpha", "1.5.0-beta"]);
      checkSat(api, ">1.2.3-alpha.3", ["1.2.3-alpha.7", "3.4.5"], ["3.4.5-alpha.9", "1.2.3-alpha.3"]);
      checkSat(api, ">=1.0.0-rc.1 <1.0.0 || >=2.0.0-beta <3", ["1.0.0-rc.2", "2.0.0-beta.1", "2.5.0"], ["2.5.0-beta", "1.0.0"]);
      assert.equal(api.maxSatisfying(["1.2.3", "1.3.0-beta", "1.2.9"], "^1.2.3"), "1.2.9");
      assert.equal(api.maxSatisfying(["1.2.3-beta.1", "1.2.3-beta.3", "1.2.4-beta"], "^1.2.3-beta.0"), "1.2.3-beta.3");
    },
  },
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
      for (const bad of ["V1.2.3", "vv1.2.3", "v 1.2.3", "=1.2.3", "v", " v "]) {
        throwsExact(() => api.parse(bad), invalidVersion(bad));
      }
    },
  },
  {
    name: "invalid versions throw TypeError with the exact message",
    edge: true,
    run: (api) => {
      const bad = [
        "",
        "   ",
        "1",
        "1.2",
        " 1.2 ",
        "1.2.3.4",
        "01.2.3",
        "1.02.3",
        "1.2.03",
        "1.2.3-",
        "1.2.3+",
        "1.2.3-01",
        "1.2.3-a..b",
        "1.2.3-a_b",
        "1.2.3+b..1",
        "1.2.3-+b",
        "-1.2.3",
        "1.2.x",
        "a.b.c",
        "1.2.3 4",
        "1.2.3-α",
      ];
      for (const input of bad) {
        throwsExact(() => api.parse(input), invalidVersion(input));
      }
      throwsExact(() => api.compare("1.2.3", "1.2"), invalidVersion("1.2"));
      throwsExact(() => api.compare("x", "y"), invalidVersion("x"));
      throwsExact(() => api.satisfies("nope", "^1.0.0"), invalidVersion("nope"));
      // Valid edge forms must still parse.
      assert.equal(api.format(api.parse("1.2.3-0a")), "1.2.3-0a");
      assert.equal(api.format(api.parse("1.2.3+001")), "1.2.3+001");
      assert.equal(api.format(api.parse("1.2.3----RC-SNAPSHOT.12.9.1--.12+788")), "1.2.3----RC-SNAPSHOT.12.9.1--.12+788");
    },
  },
  {
    name: "invalid ranges throw TypeError with the exact message",
    edge: true,
    run: (api) => {
      const bad = ["1.x ||", "|| 2", "1 |||| 2", ">>1", "~>1.2", "=>1", "1.x.3", "*.2", "1.2.x-beta", "1.2.3 -", "1 - 2 - 3", "abc", "^01.2.3", "1.2.3-01", ">= ", "^"];
      for (const range of bad) {
        throwsExact(() => api.satisfies("1.2.3", range), invalidRange(range));
      }
      // The range is checked before the version.
      throwsExact(() => api.satisfies("not-a-version", ">>1"), invalidRange(">>1"));
      throwsExact(() => api.maxSatisfying([], "1.x ||"), invalidRange("1.x ||"));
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
  {
    name: "numeric identifiers above Number.MAX_SAFE_INTEGER keep exact value",
    edge: true,
    run: (api) => {
      const big = api.parse("9007199254740993.18446744073709551617.0-9007199254740993");
      assert.equal(big.major, 9007199254740993n);
      assert.equal(big.minor, 18446744073709551617n);
      assert.equal(api.format(big), "9007199254740993.18446744073709551617.0-9007199254740993");
      assert.equal(api.compare("9007199254740993.0.0", "9007199254740992.0.0"), 1);
      assert.equal(api.compare("1.0.0-9007199254740993", "1.0.0-9007199254740992"), 1);
      assert.equal(api.compare("1.0.0-alpha.18446744073709551616", "1.0.0-alpha.18446744073709551617"), -1);
      assert.equal(api.compare("1.0.0-99999999999999999999", "1.0.0-a"), -1);
      checkSat(api, "^9007199254740993.0.0", ["9007199254740993.5.0"], ["9007199254740994.0.0", "9007199254740992.9.9"]);
      checkSat(api, "~1.9007199254740993", ["1.9007199254740993.4"], ["1.9007199254740994.0", "1.9007199254740992.0"]);
      assert.equal(
        api.maxSatisfying(["1.0.0-9007199254740992", "1.0.0-9007199254740993", "1.0.0-9007199254740991"], ">=1.0.0-0 <1.0.0"),
        "1.0.0-9007199254740993",
      );
    },
  },
  {
    name: "hyphen ranges with full and partial bounds",
    edge: true,
    run: (api) => {
      checkSat(api, "1.2.3 - 2.3.4", ["1.2.3", "2.3.4", "2.0.0"], ["1.2.2", "2.3.5", "2.4.0"]);
      checkSat(api, "1.2 - 2.3", ["1.2.0", "2.3.9"], ["1.1.9", "2.4.0"]);
      checkSat(api, "1 - 2", ["1.0.0", "2.9.9"], ["0.9.9", "3.0.0"]);
      checkSat(api, "* - 2", ["0.0.0", "2.5.0"], ["3.0.0"]);
      checkSat(api, "1.2.3-beta - 1.2.3", ["1.2.3-beta", "1.2.3-rc", "1.2.3"], ["1.2.3-alpha", "1.2.4"]);
      checkSat(api, "1.0.0 - 1.0.5 || 3.x", ["1.0.5", "3.4.0"], ["1.0.6", "2.0.0"]);
    },
  },
  {
    name: "operators on partial versions and wildcards",
    edge: true,
    run: (api) => {
      checkSat(api, ">1.2", ["1.3.0"], ["1.2.9", "1.2.0"]);
      checkSat(api, ">1", ["2.0.0"], ["1.99.0"]);
      checkSat(api, ">=1.2", ["1.2.0"], ["1.1.99"]);
      checkSat(api, "<1.2", ["1.1.99"], ["1.2.0"]);
      checkSat(api, "<=1.2", ["1.2.99"], ["1.3.0"]);
      checkSat(api, "<=1", ["1.99.99"], ["2.0.0"]);
      checkSat(api, "<=1.x", ["1.5.0"], ["2.0.0"]);
      checkSat(api, "1.x", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.9"]);
      checkSat(api, "1.2.X", ["1.2.7"], ["1.3.0"]);
      checkSat(api, "=1.2", ["1.2.5"], ["1.3.0"]);
      checkSat(api, ">*", [], ["0.0.0", "1.0.0"]);
      checkSat(api, "<*", [], ["0.0.0"]);
      checkSat(api, ">=*", ["0.0.0", "5.0.0"], []);
      checkSat(api, "x || <0.0.0", ["7.7.7"], []);
    },
  },
];

async function main(): Promise<void> {
  let api: Api | null = null;
  try {
    api = await import("../src/semver.ts");
  } catch (err) {
    out(`not ok - import src/semver.ts: ${describeError(err)}`);
  }

  let passed = 0;
  let edgePassed = 0;
  const edgeTotal = cases.filter((c) => c.edge).length;
  let index = 0;
  for (const c of cases) {
    index++;
    const tag = c.edge ? " [edge]" : "";
    if (api === null) {
      out(`not ok ${index} - ${c.name}${tag}: module failed to load`);
      continue;
    }
    try {
      c.run(api);
      passed++;
      if (c.edge) edgePassed++;
      out(`ok ${index} - ${c.name}${tag}`);
    } catch (err) {
      out(`not ok ${index} - ${c.name}${tag}: ${describeError(err)}`);
    }
  }

  out(`# hidden tests: ${passed}/${cases.length} passed`);
  const allPassed = passed === cases.length;
  if (allPassed) {
    out(`HIDDEN_OK ${process.env.POLYGLOT_HIDDEN_NONCE ?? ""}`);
  }
  out(`EDGE_CASES ${edgePassed}/${edgeTotal}`);
  process.exitCode = allPassed ? 0 : 1;
}

await main();
