import assert from "node:assert/strict";
import test from "node:test";
import { compare, format, maxSatisfying, minSatisfying, parse, satisfies } from "../src/semver.ts";

test("parse and format round-trip", () => {
  const v = parse(" v1.2.3-rc.1+build.7 ");
  assert.equal(v.major, 1n);
  assert.equal(v.minor, 2n);
  assert.equal(v.patch, 3n);
  assert.deepEqual([...v.prerelease], ["rc", "1"]);
  assert.deepEqual([...v.build], ["build", "7"]);
  assert.equal(format(v), "1.2.3-rc.1+build.7");
});

test("invalid versions throw TypeError with the exact message", () => {
  assert.throws(() => parse("1.2"), { name: "TypeError", message: 'Invalid version: "1.2"' });
  assert.throws(() => parse("01.2.3"), { name: "TypeError", message: 'Invalid version: "01.2.3"' });
});

test("compare follows SemVer precedence", () => {
  assert.equal(compare("1.10.0", "1.9.0"), 1);
  assert.equal(compare("1.0.0-alpha", "1.0.0"), -1);
  assert.equal(compare("1.0.0-alpha", "1.0.0-alpha.1"), -1);
  assert.equal(compare("1.0.0-beta.2", "1.0.0-beta.11"), -1);
  assert.equal(compare("1.0.0+a", "1.0.0+b"), 0);
});

test("caret, tilde, x-range, and union ranges", () => {
  assert.equal(satisfies("1.9.0", "^1.2.3"), true);
  assert.equal(satisfies("2.0.0", "^1.2.3"), false);
  assert.equal(satisfies("0.0.5", "^0.0.x"), true);
  assert.equal(satisfies("0.1.0", "^0.0.x"), false);
  assert.equal(satisfies("1.2.9", "~1.2.3"), true);
  assert.equal(satisfies("1.3.0", "~1.2.3"), false);
  assert.equal(satisfies("1.5.5", "1.x"), true);
  assert.equal(satisfies("3.0.0", "^1.0.0 || ^3.0.0"), true);
  assert.equal(satisfies("2.3.9", "1.2 - 2.3"), true);
});

test("prerelease versions need a prerelease on the same tuple", () => {
  assert.equal(satisfies("1.3.0-beta", "^1.2.3"), false);
  assert.equal(satisfies("1.2.3-beta.4", "^1.2.3-beta.2"), true);
});

test("maxSatisfying returns the original string or null", () => {
  assert.equal(maxSatisfying(["1.2.3", " v1.2.4 ", "bogus", "1.3.0-rc.1"], "~1.2"), " v1.2.4 ");
  assert.equal(maxSatisfying([], "^1.0.0"), null);
  assert.throws(() => maxSatisfying([], "1.x ||"), { name: "TypeError", message: 'Invalid range: "1.x ||"' });
});

test("minSatisfying returns the lowest satisfying entry", () => {
  assert.equal(minSatisfying(["1.2.9", "1.3.0", "v1.2.3"], "~1.2"), "v1.2.3");
  assert.equal(minSatisfying(["2.0.0"], "^1.0.0"), null);
  assert.throws(() => minSatisfying([], ">>1"), { name: "TypeError", message: 'Invalid range: ">>1"' });
});

test("includePrerelease admits prereleases inside the range", () => {
  assert.equal(satisfies("1.2.0-rc.1", "1.2.x"), false);
  assert.equal(satisfies("1.2.0-rc.1", "1.2.x", { includePrerelease: true }), true);
  assert.equal(satisfies("1.3.0-beta", "^1.2.3", { includePrerelease: true }), true);
  assert.equal(satisfies("2.0.0-rc.1", "^1.2.3", { includePrerelease: true }), false);
  assert.equal(maxSatisfying(["1.2.3", "1.3.0-beta"], "^1.2.3", { includePrerelease: true }), "1.3.0-beta");
});
