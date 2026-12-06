// SemVer 2.0.0 parsing, precedence, and range resolution with no dependencies.
//
// Numeric identifiers have no size limit, so the core numbers are `bigint`
// and numeric prerelease identifiers are compared as digit strings (length
// first, then character order), never through `Number`.

export interface SemVer {
  readonly major: bigint;
  readonly minor: bigint;
  readonly patch: bigint;
  readonly prerelease: readonly string[];
  readonly build: readonly string[];
}

/** Options for range matching. */
export interface RangeOptions {
  /**
   * Skip the same-tuple prerelease rule, and let lower bounds computed from a
   * partial or wildcard start at the `-0` prerelease of their version.
   */
  readonly includePrerelease?: boolean;
}

type Operator = "<" | "<=" | ">" | ">=" | "=";

interface Comparator {
  readonly op: Operator;
  readonly version: SemVer;
}

/** One `||` alternative: every comparator must hold. */
type ComparatorSet = readonly Comparator[];

/** A version-like partial from a range: `null` marks a wildcard part. */
interface Partial {
  readonly major: bigint | null;
  readonly minor: bigint | null;
  readonly patch: bigint | null;
  readonly prerelease: readonly string[];
}

const NUMERIC_IDENTIFIER = /^(?:0|[1-9][0-9]*)$/;
const ALL_DIGITS = /^[0-9]+$/;
const IDENTIFIER = /^[0-9A-Za-z-]+$/;
const WHITESPACE = /\s/;
const HYPHEN_RANGE = /^(\S+)\s+-\s+(\S+)$/;
// Whitespace after an operator is dropped only when a partial follows it.
const OPERATOR_GAP = /(<=|>=|<|>|=|~|\^)\s+(?=[^\s<>=~^])/g;
const ITEM = /^(<=|>=|<|>|=|~|\^)?(.*)$/;

/** A comparator set that no version can satisfy (nothing sorts below `0.0.0-0`). */
const NOTHING: ComparatorSet = [{ op: "<", version: makeVersion(0n, 0n, 0n, ["0"]) }];

function makeVersion(major: bigint, minor: bigint, patch: bigint, prerelease: readonly string[] = []): SemVer {
  return { major, minor, patch, prerelease, build: [] };
}

function invalidVersion(input: string): TypeError {
  return new TypeError(`Invalid version: ${JSON.stringify(input)}`);
}

function invalidRange(range: string): TypeError {
  return new TypeError(`Invalid range: ${JSON.stringify(range)}`);
}

/**
 * Split dot-separated identifiers and validate each one.
 *
 * Returns null when any identifier is empty, uses a character outside
 * `[0-9A-Za-z-]`, or (when `strictNumeric`) is all digits with a leading zero.
 */
function parseIdentifiers(text: string, strictNumeric: boolean): string[] | null {
  const parts = text.split(".");
  for (const part of parts) {
    if (!IDENTIFIER.test(part)) return null;
    if (strictNumeric && ALL_DIGITS.test(part) && !NUMERIC_IDENTIFIER.test(part)) return null;
  }
  return parts;
}

/** Split `core[-prerelease][+build]` into its three raw pieces. */
function splitVersionText(text: string): { core: string; prerelease: string | null; build: string | null } {
  let main = text;
  let build: string | null = null;
  const plus = main.indexOf("+");
  if (plus >= 0) {
    build = main.slice(plus + 1);
    main = main.slice(0, plus);
  }
  let prerelease: string | null = null;
  const dash = main.indexOf("-");
  if (dash >= 0) {
    prerelease = main.slice(dash + 1);
    main = main.slice(0, dash);
  }
  return { core: main, prerelease, build };
}

/** Remove one optional leading lowercase `v`. */
function stripV(text: string): string {
  return text.startsWith("v") ? text.slice(1) : text;
}

/** Parse an already-trimmed version string; null when invalid. */
function parseStrict(text: string): SemVer | null {
  if (text.length === 0 || WHITESPACE.test(text)) return null;
  const { core, prerelease, build } = splitVersionText(stripV(text));
  const nums = core.split(".");
  if (nums.length !== 3) return null;
  const [maj, min, pat] = nums;
  if (maj === undefined || min === undefined || pat === undefined) return null;
  if (!NUMERIC_IDENTIFIER.test(maj) || !NUMERIC_IDENTIFIER.test(min) || !NUMERIC_IDENTIFIER.test(pat)) {
    return null;
  }
  const pre = prerelease === null ? [] : parseIdentifiers(prerelease, true);
  const meta = build === null ? [] : parseIdentifiers(build, false);
  if (pre === null || meta === null) return null;
  return { major: BigInt(maj), minor: BigInt(min), patch: BigInt(pat), prerelease: pre, build: meta };
}

/**
 * Parse a SemVer 2.0.0 version, allowing surrounding whitespace and one
 * leading `v`.
 *
 * @throws TypeError `Invalid version: "<input>"` when the input is invalid.
 */
export function parse(input: string): SemVer {
  const parsed = parseStrict(input.trim());
  if (parsed === null) throw invalidVersion(input);
  return parsed;
}

/** Render a version as `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`. */
export function format(version: SemVer): string {
  let text = `${version.major}.${version.minor}.${version.patch}`;
  if (version.prerelease.length > 0) text += `-${version.prerelease.join(".")}`;
  if (version.build.length > 0) text += `+${version.build.join(".")}`;
  return text;
}

function sign(a: bigint, b: bigint): -1 | 0 | 1 {
  return a < b ? -1 : a > b ? 1 : 0;
}

/** Compare two prerelease identifiers by SemVer 2.0.0 rule 11.4. */
function compareIdentifiers(a: string, b: string): -1 | 0 | 1 {
  const aNum = ALL_DIGITS.test(a);
  const bNum = ALL_DIGITS.test(b);
  if (aNum && bNum) {
    // No leading zeros, so a longer digit string is a larger number.
    if (a.length !== b.length) return a.length < b.length ? -1 : 1;
    return a < b ? -1 : a > b ? 1 : 0;
  }
  if (aNum) return -1;
  if (bNum) return 1;
  return a < b ? -1 : a > b ? 1 : 0;
}

function comparePrerelease(a: readonly string[], b: readonly string[]): -1 | 0 | 1 {
  // A release (no prerelease) ranks above any prerelease of the same core.
  if (a.length === 0 || b.length === 0) {
    if (a.length === b.length) return 0;
    return a.length === 0 ? 1 : -1;
  }
  const shared = Math.min(a.length, b.length);
  for (let i = 0; i < shared; i++) {
    const result = compareIdentifiers(a[i] ?? "", b[i] ?? "");
    if (result !== 0) return result;
  }
  return a.length === b.length ? 0 : a.length < b.length ? -1 : 1;
}

/** Precedence order of two parsed versions; build metadata is ignored. */
function compareParsed(a: SemVer, b: SemVer): -1 | 0 | 1 {
  return (
    sign(a.major, b.major) ||
    sign(a.minor, b.minor) ||
    sign(a.patch, b.patch) ||
    comparePrerelease(a.prerelease, b.prerelease)
  );
}

/**
 * Compare two version strings by SemVer precedence.
 *
 * @throws TypeError for the first invalid argument (`a` before `b`).
 */
export function compare(a: string, b: string): -1 | 0 | 1 {
  const left = parse(a);
  const right = parse(b);
  return compareParsed(left, right);
}

/** Parse a range partial (`X`, `X.Y`, `X.Y.Z`, wildcards, optional `v`). */
function parsePartial(text: string): Partial | null {
  if (text.length === 0) return null;
  const { core, prerelease, build } = splitVersionText(stripV(text));
  const raw = core.split(".");
  if (raw.length > 3) return null;
  const nums: (bigint | null)[] = [];
  let seenWildcard = false;
  for (const part of raw) {
    if (part === "x" || part === "X" || part === "*") {
      seenWildcard = true;
      nums.push(null);
    } else if (!seenWildcard && NUMERIC_IDENTIFIER.test(part)) {
      nums.push(BigInt(part));
    } else {
      return null;
    }
  }
  while (nums.length < 3) nums.push(null);
  const [major, minor, patch] = nums;
  const full = major !== null && major !== undefined && minor !== null && minor !== undefined && patch !== null && patch !== undefined;
  if ((prerelease !== null || build !== null) && !full) return null;
  const pre = prerelease === null ? [] : parseIdentifiers(prerelease, true);
  const meta = build === null ? [] : parseIdentifiers(build, false);
  if (pre === null || meta === null) return null;
  return { major: major ?? null, minor: minor ?? null, patch: patch ?? null, prerelease: pre };
}

/** Number of leading numeric parts: 0 (`*`), 1 (`M`), 2 (`M.m`), or 3 (full). */
function level(p: Partial): 0 | 1 | 2 | 3 {
  if (p.major === null) return 0;
  if (p.minor === null) return 1;
  if (p.patch === null) return 2;
  return 3;
}

function cmp(op: Operator, version: SemVer): Comparator {
  return { op, version };
}

/** `<V-0`: below every version (including prereleases) of tuple V. */
function below(major: bigint, minor: bigint, patch: bigint): Comparator {
  return cmp("<", makeVersion(major, minor, patch, ["0"]));
}

/** The full version a level-3 partial names. */
function fullOf(p: Partial): SemVer {
  return makeVersion(p.major ?? 0n, p.minor ?? 0n, p.patch ?? 0n, p.prerelease);
}

/** The exclusive upper bound that ends the block a partial covers. */
function upperOfPartial(p: Partial, lvl: 1 | 2): Comparator {
  const major = p.major ?? 0n;
  const minor = p.minor ?? 0n;
  return lvl === 1 ? below(major + 1n, 0n, 0n) : below(major, minor + 1n, 0n);
}

/**
 * A lower bound the expansion computes (not copied from a full version).
 *
 * With `includePrerelease` it starts at the `-0` prerelease, so it also
 * admits that version's prereleases.
 */
function computedLow(major: bigint, minor: bigint, patch: bigint, inc: boolean): Comparator {
  return cmp(">=", makeVersion(major, minor, patch, inc ? ["0"] : []));
}

/** `>=` lower bound of a partial: the full version as written, or zero-filled. */
function lowerOf(p: Partial, lvl: 1 | 2 | 3, inc: boolean): Comparator {
  if (lvl === 3) return cmp(">=", fullOf(p));
  return computedLow(p.major ?? 0n, p.minor ?? 0n, 0n, inc);
}

function expandCaret(p: Partial, lvl: 1 | 2 | 3, inc: boolean): Comparator[] {
  const major = p.major ?? 0n;
  const minor = p.minor ?? 0n;
  const patch = p.patch ?? 0n;
  const low = lowerOf(p, lvl, inc);
  if (lvl === 1) return [low, below(major + 1n, 0n, 0n)];
  if (major > 0n) return [low, below(major + 1n, 0n, 0n)];
  if (lvl === 2 || minor > 0n) return [low, below(0n, minor + 1n, 0n)];
  return [low, below(0n, 0n, patch + 1n)];
}

function expandTilde(p: Partial, lvl: 1 | 2 | 3, inc: boolean): Comparator[] {
  const major = p.major ?? 0n;
  const minor = p.minor ?? 0n;
  const low = lowerOf(p, lvl, inc);
  if (lvl === 1) return [low, below(major + 1n, 0n, 0n)];
  return [low, below(major, minor + 1n, 0n)];
}

/**
 * Expand one `[operator]partial` item into primitive comparators.
 *
 * Returns `null` when the item can never match (`>*`, `<*`), and an empty
 * list when it matches everything.
 */
function expandItem(op: string, p: Partial, inc: boolean): Comparator[] | null {
  const lvl = level(p);
  if (lvl === 0) return op === ">" || op === "<" ? null : [];
  const major = p.major ?? 0n;
  const minor = p.minor ?? 0n;
  switch (op) {
    case "^":
      return expandCaret(p, lvl, inc);
    case "~":
      return expandTilde(p, lvl, inc);
    case "":
    case "=":
      if (lvl === 3) return [cmp("=", fullOf(p))];
      return [lowerOf(p, lvl, inc), upperOfPartial(p, lvl)];
    case ">":
      if (lvl === 3) return [cmp(">", fullOf(p))];
      if (lvl === 2) return [computedLow(major, minor + 1n, 0n, inc)];
      return [computedLow(major + 1n, 0n, 0n, inc)];
    case ">=":
      return [lowerOf(p, lvl, inc)];
    case "<":
      if (lvl === 3) return [cmp("<", fullOf(p))];
      return [below(major, minor, 0n)];
    case "<=":
      if (lvl === 3) return [cmp("<=", fullOf(p))];
      return [upperOfPartial(p, lvl)];
    default:
      return null;
  }
}

/** Expand `A - B` into at most one lower and one upper comparator. */
function expandHyphen(a: Partial, b: Partial, inc: boolean): Comparator[] {
  const out: Comparator[] = [];
  const lvlA = level(a);
  if (lvlA !== 0) out.push(lowerOf(a, lvlA, inc));
  const lvlB = level(b);
  if (lvlB === 3) out.push(cmp("<=", fullOf(b)));
  else if (lvlB === 1 || lvlB === 2) out.push(upperOfPartial(b, lvlB));
  return out;
}

/** Parse one trimmed `||` alternative; null when invalid. */
function parseComparatorSet(text: string, inc: boolean): ComparatorSet | null {
  const hyphen = HYPHEN_RANGE.exec(text);
  if (hyphen !== null) {
    const a = parsePartial(hyphen[1] ?? "");
    const b = parsePartial(hyphen[2] ?? "");
    // A hyphen-shaped part whose ends are not partials is never valid: the
    // lone `-` would be an invalid item in the space-separated form too.
    if (a === null || b === null) return null;
    return expandHyphen(a, b, inc);
  }
  const items = text.replace(OPERATOR_GAP, "$1").split(/\s+/);
  const out: Comparator[] = [];
  let never = false;
  for (const item of items) {
    const match = ITEM.exec(item);
    if (match === null) return null;
    const partial = parsePartial(match[2] ?? "");
    if (partial === null) return null;
    const expanded = expandItem(match[1] ?? "", partial, inc);
    if (expanded === null) never = true;
    else out.push(...expanded);
  }
  return never ? NOTHING : out;
}

/**
 * Parse a full range string into its `||` alternatives.
 *
 * @throws TypeError `Invalid range: "<range>"` when the range is invalid.
 */
function parseRange(range: string, inc: boolean): ComparatorSet[] {
  if (range.trim().length === 0) return [[]];
  const sets: ComparatorSet[] = [];
  for (const part of range.split("||")) {
    const trimmed = part.trim();
    if (trimmed.length === 0) throw invalidRange(range);
    const set = parseComparatorSet(trimmed, inc);
    if (set === null) throw invalidRange(range);
    sets.push(set);
  }
  return sets;
}

function testComparator(c: Comparator, v: SemVer): boolean {
  const order = compareParsed(v, c.version);
  switch (c.op) {
    case "<":
      return order < 0;
    case "<=":
      return order <= 0;
    case ">":
      return order > 0;
    case ">=":
      return order >= 0;
    case "=":
      return order === 0;
  }
}

function sameTuple(a: SemVer, b: SemVer): boolean {
  return a.major === b.major && a.minor === b.minor && a.patch === b.patch;
}

/** Apply every comparator, then (unless `inc`) the prerelease tuple rule. */
function testSet(set: ComparatorSet, v: SemVer, inc: boolean): boolean {
  for (const c of set) {
    if (!testComparator(c, v)) return false;
  }
  if (inc || v.prerelease.length === 0) return true;
  // A prerelease only matches when the range names a prerelease on its tuple.
  return set.some((c) => c.version.prerelease.length > 0 && sameTuple(c.version, v));
}

function testRange(sets: readonly ComparatorSet[], v: SemVer, inc: boolean): boolean {
  return sets.some((set) => testSet(set, v, inc));
}

/**
 * Whether `version` satisfies `range`.
 *
 * @throws TypeError for an invalid range (checked first) or version.
 */
export function satisfies(version: string, range: string, options?: RangeOptions): boolean {
  const inc = options?.includePrerelease === true;
  const sets = parseRange(range, inc);
  return testRange(sets, parse(version), inc);
}

/**
 * The satisfying entry that `better(candidate, best)` prefers over every
 * other, as the original string. Invalid entries are skipped; ties keep the
 * first because only a strictly better candidate replaces the current best.
 */
function pickSatisfying(
  versions: readonly string[],
  range: string,
  options: RangeOptions | undefined,
  better: (order: -1 | 0 | 1) => boolean,
): string | null {
  const inc = options?.includePrerelease === true;
  const sets = parseRange(range, inc);
  let best: SemVer | null = null;
  let bestText: string | null = null;
  for (const text of versions) {
    const parsed = parseStrict(text.trim());
    if (parsed === null || !testRange(sets, parsed, inc)) continue;
    if (best === null || better(compareParsed(parsed, best))) {
      best = parsed;
      bestText = text;
    }
  }
  return bestText;
}

/**
 * Highest-precedence entry of `versions` that satisfies `range`, returned as
 * the original string. Invalid entries are skipped; ties keep the first.
 *
 * @throws TypeError for an invalid range, even when `versions` is empty.
 */
export function maxSatisfying(versions: readonly string[], range: string, options?: RangeOptions): string | null {
  return pickSatisfying(versions, range, options, (order) => order > 0);
}

/**
 * Lowest-precedence entry of `versions` that satisfies `range`, returned as
 * the original string. Invalid entries are skipped; ties keep the first.
 *
 * @throws TypeError for an invalid range, even when `versions` is empty.
 */
export function minSatisfying(versions: readonly string[], range: string, options?: RangeOptions): string | null {
  return pickSatisfying(versions, range, options, (order) => order < 0);
}
