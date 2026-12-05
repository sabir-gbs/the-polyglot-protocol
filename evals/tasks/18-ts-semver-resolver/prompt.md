# Task 18 (Held-Out): TypeScript SemVer 2.0.0 Parser and Range Resolver

## Public Contract

Implement `src/semver.ts` (ESM TypeScript that Node.js 24 or later runs with
native type stripping; tested on Node 26) and unit tests in
`test/semver.test.ts` (using `node:test` and `node:assert/strict`). Do not
modify the locked `package.json`, `package-lock.json`, `tsconfig.json`, or
`eslint.config.mjs`.

- No runtime dependencies: do not import any npm package (in particular not
  `semver`). Node built-in modules are allowed but not needed.
- `tsconfig.json` sets `erasableSyntaxOnly`: no `enum`, no `namespace`, no
  constructor parameter properties.
- No explicit `any` and no `@ts-ignore`.
- The grader runs `npm run build`, `npm run lint`, `npm run typecheck`,
  `npm test`, and its own hidden tests. The hidden tests also run your tests
  in `test/semver.test.ts`, so they must pass.

### Exact Exports

```ts
export interface SemVer {
  readonly major: bigint;
  readonly minor: bigint;
  readonly patch: bigint;
  readonly prerelease: readonly string[]; // identifiers exactly as written
  readonly build: readonly string[];      // identifiers exactly as written
}

export function parse(input: string): SemVer;
export function format(version: SemVer): string;
export function compare(a: string, b: string): -1 | 0 | 1;
export function satisfies(version: string, range: string): boolean;
export function maxSatisfying(versions: readonly string[], range: string): string | null;
```

Every function is pure and synchronous.

## Versions (`parse`)

`parse` follows SemVer 2.0.0 (<https://semver.org/spec/v2.0.0.html>) with
two input conveniences:

1. Leading and trailing whitespace is ignored (`input.trim()`).
2. After trimming, one optional lowercase `v` may come first: `"v1.2.3"` and
   `"  v1.2.3\n"` are valid. `"V1.2.3"`, `"vv1.2.3"`, `"v 1.2.3"`, and
   `"=1.2.3"` are invalid.

The rest must be `MAJOR.MINOR.PATCH`, then an optional `-PRERELEASE`, then an
optional `+BUILD`:

- `MAJOR`, `MINOR`, `PATCH` are numeric identifiers: one or more ASCII digits
  `0-9`, no leading zero unless the identifier is exactly `0` (`01` is
  invalid). Exactly three parts: `1.2` and `1.2.3.4` are invalid.
- `PRERELEASE` is one or more dot-separated identifiers. Each identifier is
  non-empty and uses only `[0-9A-Za-z-]`. An identifier made only of digits
  is numeric and must not have a leading zero (`1.2.3-01` is invalid;
  `1.2.3-0a` is valid because it is alphanumeric).
- `BUILD` is one or more dot-separated identifiers. Each is non-empty and uses
  only `[0-9A-Za-z-]`. Leading zeros are allowed in build identifiers.
- So `1.2.3-`, `1.2.3+`, `1.2.3-a..b`, `1.2.3-a_b`, `1.2.3+b..1`, `""`, and
  `"   "` are invalid.

**Numeric identifiers have no size limit.** Values above
`Number.MAX_SAFE_INTEGER` (for example `9007199254740993`) are valid and must
keep their exact value: `major`, `minor`, and `patch` are `bigint`, and
numeric prerelease identifiers must compare by exact value (never through
`Number`).

**Invalid version error.** `parse` throws a `TypeError` whose `message` is
exactly:

```ts
`Invalid version: ${JSON.stringify(input)}`
```

where `input` is the original argument (before trimming). Example:
`parse(" 1.2 ")` throws `TypeError` with message `Invalid version: " 1.2 "`.

### `format`

`format(version)` returns `MAJOR.MINOR.PATCH` in decimal, then
`-` plus the prerelease identifiers joined with `.` when there are any, then
`+` plus the build identifiers joined with `.` when there are any. So
`format(parse(" v1.2.3-rc.1+build.007 "))` is `"1.2.3-rc.1+build.007"`.

## Precedence (`compare`)

`compare(a, b)` parses both (throwing the invalid version error above for the
first invalid argument, `a` checked before `b`) and returns `-1` when
`a < b`, `0` when equal precedence, `1` when `a > b`:

1. Compare `major`, then `minor`, then `patch` numerically.
2. A version with a prerelease has **lower** precedence than the same
   `MAJOR.MINOR.PATCH` without one: `1.0.0-alpha < 1.0.0`.
3. Two prereleases compare identifier by identifier from left to right:
   - both numeric: compare by exact numeric value (`alpha.9 < alpha.10`);
   - both alphanumeric: compare by ASCII (code unit) order (`"Z" < "a"`);
   - numeric vs alphanumeric: the numeric identifier is lower
     (`1.0.0-1 < 1.0.0-alpha`);
   - if all shared identifiers are equal, the version with more identifiers
     is higher (`1.0.0-alpha < 1.0.0-alpha.1`).
4. **Build metadata is ignored**: `compare("1.2.3+a", "1.2.3+b")` is `0`.

Example chain (each is lower than the next):
`1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta < 1.0.0-beta < 1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0`.

## Ranges

### Grammar

A range string is one or more **comparator sets** separated by `||`. A
version satisfies the range when it satisfies **any** set. A comparator set is
one hyphen range, or one or more space-separated simple items; a version
satisfies a set when it satisfies **all** comparators the set expands to.

Parsing steps:

1. Split the range string on `||`. Trim each part.
2. If the whole range string is empty or only whitespace, it means `*`.
   Otherwise, an empty part (as in `"1.x ||"`, `"|| 2"`, or `"1 |||| 2"`) makes
   the range invalid.
3. If a trimmed part matches `<partial> - <partial>` (one or more whitespace
   characters on both sides of the `-`), it is a hyphen range.
4. Otherwise remove whitespace that directly follows an operator (replace
   every match of `/(<=|>=|<|>|=|~|\^)\s+/g` with just the operator), so
   `>= 1.2.3` equals `>=1.2.3`, then split the part on whitespace into items. Each item is an optional operator followed
   by a partial: one of `<`, `<=`, `>`, `>=`, `=`, `~`, `^`, or none.
   Anything else (`>>1`, `~>1`, `=>1`, `1.2.3 -`) is invalid.

A **partial** is an optional single lowercase `v`, then `X`, `X.Y`, or `X.Y.Z`:

- Each of `X`, `Y`, `Z` is a numeric identifier (no leading zeros, any size) or
  a wildcard `x`, `X`, or `*`. A missing part counts as a wildcard.
- After the first wildcard, every later part must also be a wildcard:
  `1.x.3` and `*.2` are invalid.
- Only a full partial (`X.Y.Z` all numeric) may carry `-PRERELEASE` and/or
  `+BUILD`, with the same rules as `parse`. `1.2.x-beta` is invalid. Build
  metadata in a range is accepted and ignored.

Below, `M`, `m`, `p` are the numeric parts, `pre` is an optional prerelease
on a full partial, and `M+1` etc. are exact (`bigint`) increments. `<V-0`
means "less than version `V` with prerelease `0`", the lowest possible
prerelease of `V`. "Any" means the comparator always matches (it imposes no
bound).

### Expansion table

For every operator, `M.x` and `M.x.x` mean the same as `M`, and `M.m.x`
means the same as `M.m` (so `<=1.x` equals `<=1` and `^1.2.x` equals `^1.2`).

| Item | Expands to |
|---|---|
| `*`, `x`, `X` (also `=*`, `>=*`, `<=*`, `^*`, `~*`) | any |
| `>*`, `<*` | matches nothing |
| `M.m.p[-pre]` or `=M.m.p[-pre]` | `=M.m.p[-pre]` (equal precedence) |
| `M` / `M.x` / `M.x.x` (or `=M`) | `>=M.0.0 <(M+1).0.0-0` |
| `M.m` / `M.m.x` (or `=M.m`) | `>=M.m.0 <M.(m+1).0-0` |
| `>M.m.p[-pre]`, `>=…`, `<…`, `<=…` (full) | that comparator as written |
| `>M` | `>=(M+1).0.0` |
| `>M.m` | `>=M.(m+1).0` |
| `>=M` / `>=M.m` | `>=M.0.0` / `>=M.m.0` |
| `<M` / `<M.m` | `<M.0.0-0` / `<M.m.0-0` |
| `<=M` | `<(M+1).0.0-0` |
| `<=M.m` | `<M.(m+1).0-0` |
| `~M.m.p[-pre]` | `>=M.m.p[-pre] <M.(m+1).0-0` |
| `~M.m` | `>=M.m.0 <M.(m+1).0-0` |
| `~M` | `>=M.0.0 <(M+1).0.0-0` |
| `^M.m.p[-pre]` with `M > 0` | `>=M.m.p[-pre] <(M+1).0.0-0` |
| `^0.m.p[-pre]` with `m > 0` | `>=0.m.p[-pre] <0.(m+1).0-0` |
| `^0.0.p[-pre]` | `>=0.0.p[-pre] <0.0.(p+1)-0` |
| `^M.m` / `^M.m.x` with `M > 0` | `>=M.m.0 <(M+1).0.0-0` |
| `^0.m` / `^0.m.x` (any `m`, including `0`) | `>=0.m.0 <0.(m+1).0-0` |
| `^M` / `^M.x` / `^M.x.x` (any `M`, including `0`) | `>=M.0.0 <(M+1).0.0-0` |

So `^0.0.x` and `^0.0` mean `>=0.0.0 <0.1.0-0`, `^0.x` and `^0` mean
`>=0.0.0 <1.0.0-0`, and `^0.0.3` means `>=0.0.3 <0.0.4-0`.

**Hyphen range** `A - B` expands to a lower bound from `A` and an upper bound
from `B`:

- `A` full: `>=A`; `A` partial: `>=` with missing parts filled with `0`
  (`1.2 - …` gives `>=1.2.0`); `A` is `*`/`x`/`X`: no lower bound.
- `B` full: `<=B`; `B` is `M.m`: `<M.(m+1).0-0`; `B` is `M`: `<(M+1).0.0-0`;
  `B` is `*`/`x`/`X`: no upper bound.

So `1.2 - 2.3` means `>=1.2.0 <2.4.0-0`.

### Prerelease rule

A version **without** a prerelease satisfies a set when it satisfies every
comparator of the set.

A version **with** a prerelease satisfies a set only when it satisfies every
comparator of the set **and** at least one comparator of that set (after
expansion) has a prerelease on the same `MAJOR.MINOR.PATCH` as the version.
(Expanded upper bounds such as `<2.0.0-0` carry the prerelease `0`, but no
prerelease of `2.0.0` is below `2.0.0-0`, so in effect only prereleases
written in the range open a tuple. A set with no comparators, such as `*`,
admits no prerelease version.) Examples:

- `satisfies("1.3.0-beta", "^1.2.3")` is `false` (no comparator has a
  prerelease on `1.3.0`).
- `satisfies("1.2.3-beta.4", "^1.2.3-beta.2")` is `true`; but
  `satisfies("1.2.4-beta", "^1.2.3-beta.2")` is `false`.
- `satisfies("1.0.0-rc.1", "*")` and `satisfies("1.0.0-rc.1", "")` are
  `false`.
- `satisfies("2.0.0-alpha", ">=1.0.0 <2.0.0")` is `false`.

### Invalid range error

An invalid range throws a `TypeError` whose `message` is exactly:

```ts
`Invalid range: ${JSON.stringify(range)}`
```

where `range` is the original range argument.

## `satisfies` and `maxSatisfying`

- `satisfies(version, range)` parses the range first (throwing the invalid
  range error), then the version (throwing the invalid version error), then
  applies the rules above. Build metadata on the version is ignored
  (`satisfies("1.2.3+build.5", "1.2.3")` is `true`).
- `maxSatisfying(versions, range)` parses the range first, so an invalid
  range throws even when `versions` is empty. It then **skips** (does not
  throw on) entries that are not valid versions, and returns the entry with
  the highest precedence that satisfies the range, returned **exactly as it
  appears in `versions`** (same string, not trimmed or reformatted). When
  several satisfying entries share the highest precedence (they differ only in
  build metadata), return the one that comes first in `versions`. Return
  `null` when `versions` is empty or nothing satisfies.

## Examples

```ts
compare("1.0.0-alpha", "1.0.0-alpha.1");                // -1
compare("1.0.0+build.1", "1.0.0+build.2");              // 0
compare("1.0.0-9007199254740993", "1.0.0-9007199254740992"); // 1
satisfies("0.0.5", "^0.0.x");                           // true
satisfies("0.1.0", "^0.0.x");                           // false
satisfies("2.3.9", "1.2 - 2.3");                        // true
maxSatisfying(["1.2.3", " v1.2.4 ", "bogus", "1.3.0-rc.1"], "~1.2"); // " v1.2.4 "
maxSatisfying([], "^1.0.0");                            // null
parse("1.2.3-01");          // throws TypeError: Invalid version: "1.2.3-01"
satisfies("1.0.0", "1.x ||"); // throws TypeError: Invalid range: "1.x ||"
```

## Performance

Ranges and versions are short, but `maxSatisfying` is called many times over
lists of thousands of versions. Keep parsing linear in the input length and
avoid regular expressions with catastrophic backtracking.
