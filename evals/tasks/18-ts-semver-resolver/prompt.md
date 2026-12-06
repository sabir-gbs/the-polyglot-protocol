# Task 18 (Held-Out): TypeScript SemVer 2.0.0 Parser and Range Resolver

## Public Contract

Implement `src/semver.ts` (ESM TypeScript that Node.js 24 or later runs with
native type stripping; tested on Node 26) and unit tests in
`test/semver.test.ts` (using `node:test` and `node:assert/strict`). Do not
modify the locked `package.json`, `package-lock.json`, `tsconfig.json`, or
`eslint.config.mjs`.

- No runtime dependencies: do not import any npm package (in particular not
  `semver`). Node built-in modules are allowed but not needed; import them
  with the `node:` prefix (`node:assert`), since a bare `"fs"` fails the
  dependency check.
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

export interface RangeOptions {
  readonly includePrerelease?: boolean; // default false
}

export function parse(input: string): SemVer;
export function format(version: SemVer): string;
export function compare(a: string, b: string): -1 | 0 | 1;
export function satisfies(version: string, range: string, options?: RangeOptions): boolean;
export function maxSatisfying(versions: readonly string[], range: string, options?: RangeOptions): string | null;
export function minSatisfying(versions: readonly string[], range: string, options?: RangeOptions): string | null;
```

Every function is pure and synchronous. When `options` is omitted, or
`includePrerelease` is missing or `false`, the default rules below apply.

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
one hyphen range, or one or more whitespace-separated items; a version
satisfies a set when it satisfies **all** comparators the set expands to.

Parsing steps:

1. Split the range string on `||`. Trim each part. In ranges, whitespace
   means the characters `String.prototype.trim` removes.
2. If the whole range string is empty or only whitespace, it means `*`.
   Otherwise, an empty part (as in `"1.x ||"`, `"|| 2"`, or `"1 |||| 2"`) makes
   the range invalid.
3. A trimmed part of the form `<partial> - <partial>` (exactly two partials,
   with one or more whitespace characters on both sides of the `-`) is a
   hyphen range.
4. Otherwise the part is a list of items separated by whitespace. Each item is
   an optional operator, one of `<`, `<=`, `>`, `>=`, `=`, `~`, `^`, followed
   by a partial. Whitespace between an operator and its partial is allowed and
   ignored: `>= 1.2.3` is the single item `>=1.2.3`, and `~ 1.2` is `~1.2`.
   Anything else (`>>1`, `~>1`, `=>1`, a dangling `1.2.3 -`, an operator with
   no partial such as `>=`) is invalid.

A **partial** is an optional single lowercase `v`, then `X`, `X.Y`, or `X.Y.Z`:

- Each of `X`, `Y`, `Z` is a numeric identifier (no leading zeros, any size) or
  a wildcard `x`, `X`, or `*`. A missing part counts as a wildcard.
- After the first wildcard, every later part must also be a wildcard:
  `1.x.3` and `*.2` are invalid.
- Only a full partial (`X.Y.Z` all numeric) may carry `-PRERELEASE` and/or
  `+BUILD`, with the same rules as `parse`. `1.2.x-beta` is invalid. Build
  metadata in a range is accepted and ignored.

### Meaning of items

A full partial names one version. A partial with wildcards names a **block**:
`1.2` (same as `1.2.x`) is every version with major `1` and minor `2`; `1`
(same as `1.x` and `1.x.x`) is every version with major `1`; `*` is every
version. The **start** of a block fills the wildcards with `0` (`1.2.0`,
`1.0.0`). The **next block** after `1.2` is `1.3`, and after `1` it is `2`.

Comparators below are "less than", "at least", and so on, by the precedence
order above. `<V-0` means "less than version `V` with prerelease `0`": `V-0`
is the lowest possible version on the tuple of `V`, so `<V-0` excludes `V`
and every prerelease of `V`. All increments are exact (`bigint`): there is no
size limit in ranges either.

- **No operator or `=`**: a full partial matches versions of equal precedence
  (`1.2.3` and `=1.2.3`; build metadata ignored). A block matches versions at
  least its start and below the `-0` of the next block: `1.2` means
  `>=1.2.0 <1.3.0-0`.
- **`<`, `<=`, `>`, `>=` with a full partial**: the comparator as written.
- **`<`, `<=`, `>`, `>=` with a block** compare against the whole block:
  `>=1.2` is `>=1.2.0`; `>1.2` (above the whole block) is `>=1.3.0`; `<1.2`
  (below the whole block) is `<1.2.0-0`; `<=1.2` (anywhere up to the end of the
  block) is `<1.3.0-0`.
- **Tilde `~`** allows patch-level changes when a minor version is given,
  otherwise minor-level changes. `~1.2.3` means `>=1.2.3 <1.3.0-0`;
  `~1.2.3-beta.2` means `>=1.2.3-beta.2 <1.3.0-0`; `~1.2` means the block
  `1.2`; `~1` means the block `1`.
- **Caret `^`** allows changes that do not modify the left-most non-zero part
  among the **numeric parts that are given** (wildcard parts are not given).
  The lower bound is the full version as written, or the start of the block.
  The upper bound is the `-0` of the next value of that left-most non-zero
  part, with every part after it set to `0`. If every given part is zero, the
  last given part is the one that increments (`^*` has no given part; see
  Wildcards). So `^1.2.3` means
  `>=1.2.3 <2.0.0-0`, `^0.2.3` means `>=0.2.3 <0.3.0-0`, and `^0.0` (as well
  as `^0.0.x`) means `>=0.0.0 <0.1.0-0`.
- **Wildcards**: `*`, `x`, `X`, with no operator or with `=`, `>=`, `<=`, `~`,
  or `^`, match every version (they impose no bound). `>*` and `<*` match
  nothing.

**Hyphen range** `A - B`: the lower bound is `>=A` when `A` is full, or `>=`
the start of the block `A`; there is no lower bound when `A` is a wildcard.
The upper bound is `<=B` when `B` is full, or below the `-0` of the next block
after `B` (so all of block `B` is included); there is no upper bound when `B`
is a wildcard. So `1.2 - 2.3` means `>=1.2.0 <2.4.0-0`.

### Prerelease rule

A version **without** a prerelease satisfies a set when it satisfies every
comparator of the set.

By default, a version **with** a prerelease satisfies a set only when it
satisfies every comparator of the set **and** at least one comparator of that
same set (after expansion) has a prerelease on the same `MAJOR.MINOR.PATCH`
as the version. (Expanded upper bounds such as `<2.0.0-0` carry the prerelease
`0`, but no prerelease of `2.0.0` is below `2.0.0-0`, so in effect only
prereleases written in the range open a tuple. A set with no comparators, such
as `*`, admits no prerelease version.) Each `||` alternative is checked on its
own. Examples:

- `satisfies("1.3.0-beta", "^1.2.3")` is `false` (no comparator has a
  prerelease on `1.3.0`).
- `satisfies("1.2.3-beta.4", "^1.2.3-beta.2")` is `true`; but
  `satisfies("1.2.4-beta", "^1.2.3-beta.2")` is `false`.
- `satisfies("1.0.0-rc.1", "*")` and `satisfies("1.0.0-rc.1", "")` are
  `false`.
- `satisfies("2.0.0-alpha", ">=1.0.0 <2.0.0")` is `false`.

### `includePrerelease`

When `options.includePrerelease` is `true`, two things change; everything else
(parsing, errors, upper bounds) stays the same:

1. The prerelease rule above is skipped: a version with a prerelease satisfies
   a set when it satisfies every comparator of the set. So `*` and `""` match
   every valid version, and `satisfies("1.3.0-beta", "^1.2.3", { includePrerelease: true })`
   is `true`.
2. Every lower bound that is computed from a block (its start, or the start of
   the next block for `>`) becomes the `-0` prerelease of that version, so it
   also admits that version's prereleases. This covers blocks with no operator
   or `=`, `>`, `>=`, `~`, `^`, and the `A` end of a hyphen range: `1.2` then
   means `>=1.2.0-0 <1.3.0-0`, and `>1` means `>=2.0.0-0`. A lower bound
   written as a full version stays exactly as written (`>=1.2.3`, `>1.2.3`,
   `~1.2.3`, `^1.2.3`, `=1.2.3`, and the `A` of `1.2.3 - 2` do not admit
   `1.2.3-rc.1`).

Upper bounds do not change, so a `-0` upper bound still excludes every
prerelease of its version: with `includePrerelease`, `^1.2.3` and `<2` reject
`2.0.0-rc.1`, while `<2.0.0` accepts it.

### Invalid range error

An invalid range throws a `TypeError` whose `message` is exactly:

```ts
`Invalid range: ${JSON.stringify(range)}`
```

where `range` is the original range argument.

## `satisfies`, `maxSatisfying`, and `minSatisfying`

- `satisfies(version, range, options)` parses the range first (throwing the
  invalid range error), then the version (throwing the invalid version error),
  then applies the rules above. Build metadata on the version is ignored
  (`satisfies("1.2.3+build.5", "1.2.3")` is `true`).
- `maxSatisfying(versions, range, options)` parses the range first, so an
  invalid range throws even when `versions` is empty. It then **skips** (does
  not throw on) entries that are not valid versions, and returns the entry with
  the highest precedence that satisfies the range, returned **exactly as it
  appears in `versions`** (same string, not trimmed or reformatted). When
  several satisfying entries share the highest precedence (for example
  `"1.2.3+a"`, `"v1.2.3"`, and `"1.2.3"`), return the one that comes first in
  `versions`. Return `null` when `versions` is empty or nothing satisfies.
- `minSatisfying(versions, range, options)` is the same, but returns the entry
  with the **lowest** precedence that satisfies the range. Ties also go to the
  entry that comes first in `versions`.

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
minSatisfying(["1.2.9", "1.3.0", "v1.2.3"], "~1.2");   // "v1.2.3"
satisfies("1.2.0-rc.1", "1.2.x");                       // false
satisfies("1.2.0-rc.1", "1.2.x", { includePrerelease: true }); // true
parse("1.2.3-01");          // throws TypeError: Invalid version: "1.2.3-01"
satisfies("1.0.0", "1.x ||"); // throws TypeError: Invalid range: "1.x ||"
```

## Performance

Typical ranges and versions are short, but `maxSatisfying` is called many
times over lists of thousands of versions. Keep parsing linear in the input
length and avoid regular expressions with catastrophic backtracking.

Versions can also be very long, since numeric identifiers have no size limit.
On Node 26, `maxSatisfying` and `minSatisfying` must each return within
3 seconds for a list of 40 versions and a range of 40 comparators (each `<`,
`<=`, `>`, or `>=` with a full version), where every version, in the list and
in the range, is at most 100,000 characters long and has at most 3 prerelease
identifiers.
