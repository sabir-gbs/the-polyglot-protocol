# Protocol Uplift Report: uplift-pilot

> WARNING: UNCONTAINED builds. 30 trial(s) ran with `--isolation home` or `cli-native`, where the builder could read every task's `reference/` and `hidden-tests/`. Treat their pass rates and reviews as possibly contaminated (see Method and limits).

## Headline

15 paired trials counted; 0 excluded from the uplift (see Method and limits).

### claude-haiku-5-5

| Arm | Full pass | First attempt |
| --- | --- | --- |
| baseline | 100.0% (15/15) | 100.0% (15/15) |
| treatment | 100.0% (15/15) | 93.3% (14/15) |

Paired uplift (treatment minus baseline): +0.00 over 15 paired trials across 5 tasks; task-clustered bootstrap 95% CI [+0.00, +0.00]; wins 0, losses 0, ties 15; sign test p = 1.0000.

## Edge cases

Trials with no edge-case output count as 0 passed of the task's known total.

| Arm | Edge-case tests passed | Trials counted |
| --- | --- | --- |
| baseline | 100.0% (507/507) | 15 |
| treatment | 100.0% (507/507) | 15 |

## Runtime

Medians are over pairs where both arms passed G4 and measured OK; each value is the median over that measurement's repeats, and the difference is the median of per-pair treatment minus baseline.

| Task | Command | Metric | Pairs | Baseline | Treatment | Paired diff |
| --- | --- | --- | --- | --- | --- | --- |
| 14-python-log-query | query-200k | cpu_s | 3 | 1.20 | 0.95 | -0.25 |
| 14-python-log-query | query-200k | wall_s | 3 | 1.19 | 0.95 | -0.25 |
| 14-python-log-query | query-200k | max_rss_kib | 3 | 37564.00 | 37568.00 | +36.00 |
| 14-python-log-query | query-200k | kept_records | 3 | 152183.00 | 152183.00 | +0.00 |
| 14-python-log-query | query-200k | lines_per_s | 3 | 173825.00 | 221151.90 | +47326.90 |
| 15-rust-text-diff | diff-20k | cpu_s | 3 | 0.02 | 0.02 | -0.00 |
| 15-rust-text-diff | diff-20k | wall_s | 3 | 0.02 | 0.02 | -0.00 |
| 15-rust-text-diff | diff-20k | max_rss_kib | 3 | 12408.00 | 12532.00 | +124.00 |
| 15-rust-text-diff | diff-20k | diff_changed_lines | 3 | 400.00 | 400.00 | +0.00 |
| 15-rust-text-diff | diff-20k | diff_ms | 3 | 7.89 | 7.93 | +0.03 |
| 15-rust-text-diff | diff-20k | diff_output_lines | 3 | 2403.00 | 2403.00 | +0.00 |
| 16-c-base64-codec | codec-32mib | cpu_s | 3 | 0.99 | 0.90 | -0.08 |
| 16-c-base64-codec | codec-32mib | wall_s | 3 | 0.99 | 0.91 | -0.08 |
| 16-c-base64-codec | codec-32mib | max_rss_kib | 3 | 110884.00 | 110708.00 | -176.00 |
| 16-c-base64-codec | codec-32mib | decode_throughput | 3 | 122.20 | 131.60 | +9.40 |
| 16-c-base64-codec | codec-32mib | encode_throughput | 3 | 1241.80 | 1656.70 | +414.90 |
| 17-cpp-order-book | orders-1m | cpu_s | 3 | 0.06 | 0.06 | +0.00 |
| 17-cpp-order-book | orders-1m | wall_s | 3 | 0.06 | 0.06 | +0.00 |
| 17-cpp-order-book | orders-1m | max_rss_kib | 3 | 12536.00 | 12436.00 | -72.00 |
| 17-cpp-order-book | orders-1m | orders_per_s | 3 | 19076706.00 | 18846837.00 | -529634.00 |
| 18-ts-semver-resolver | resolve-2k | cpu_s | 3 | 0.92 | 1.07 | +0.17 |
| 18-ts-semver-resolver | resolve-2k | wall_s | 3 | 0.85 | 1.00 | +0.19 |
| 18-ts-semver-resolver | resolve-2k | max_rss_kib | 3 | 88892.00 | 89200.00 | +356.00 |
| 18-ts-semver-resolver | resolve-2k | resolutions | 3 | 1981.90 | 1687.60 | -432.20 |

## Review scores

Scores are unblinded through `sealed-mapping.json`.

| Auditor | Criterion | baseline | treatment |
| --- | --- | --- | --- |
| auditor_a | correctness | 9.47 | 9.33 |
| auditor_a | edge_cases | 9.00 | 8.73 |
| auditor_a | errors | 8.40 | 8.40 |
| auditor_a | performance | 8.13 | 8.20 |
| auditor_a | memory | 8.53 | 8.27 |
| auditor_a | safety | 8.93 | 9.20 |
| auditor_a | clarity | 8.00 | 8.40 |
| auditor_a | tests | 7.47 | 8.67 |
| auditor_a | scope | 9.53 | 9.53 |
| auditor_a | maintainability | 7.80 | 8.33 |
| auditor_b | correctness | 9.20 | 9.20 |
| auditor_b | edge_cases | 8.67 | 9.00 |
| auditor_b | errors | 8.13 | 8.53 |
| auditor_b | performance | 7.73 | 8.00 |
| auditor_b | memory | 8.60 | 8.40 |
| auditor_b | safety | 8.80 | 8.93 |
| auditor_b | clarity | 7.87 | 8.33 |
| auditor_b | tests | 7.40 | 8.80 |
| auditor_b | scope | 8.67 | 8.47 |
| auditor_b | maintainability | 7.53 | 8.40 |

Auditor disagreement (same pair and arm scored by both auditors):

| Criterion | Mean absolute gap | Cases with gap >= 2 |
| --- | --- | --- |
| correctness | 0.67 | 0 |
| edge_cases | 1.10 | 4 |
| errors | 0.87 | 4 |
| performance | 0.90 | 5 |
| memory | 0.50 | 2 |
| safety | 0.60 | 1 |
| clarity | 0.50 | 0 |
| tests | 0.30 | 0 |
| scope | 0.97 | 4 |
| maintainability | 0.50 | 0 |

### Blinding check: guess accuracy

- auditor_a: 93.3% (14/15)
- auditor_b: 100.0% (15/15)
- all: 96.7% (29/30)

Near 50% means the blinding held.

## Findings

Judge findings (merged by the judge across both auditors, so a defect both found counts once), over 15 pair(s) with an OK judge review:

| Severity | baseline | treatment |
| --- | --- | --- |
| CRITICAL | 0 | 0 |
| HIGH | 8 | 7 |
| MEDIUM | 34 | 29 |
| LOW | 82 | 80 |

Raw auditor findings (each auditor's own list, summed over both auditors and not deduplicated):

| Severity | baseline | treatment |
| --- | --- | --- |
| CRITICAL | 0 | 0 |
| HIGH | 14 | 18 |
| MEDIUM | 66 | 49 |
| LOW | 81 | 73 |

Top 10 findings (judge; auditor findings if no judge ran):

- HIGH (baseline, 14-python-log-query, seed 0) src/log_query.py:234: each kept metric's sort key embeds the fully expanded positional text instead of the literal as written, so short exponent literals cost memory in proportion...
- HIGH (treatment, 14-python-log-query, seed 0) src/log_query.py:219: Fraction(item) parses through int(), which has a 4300-digit limit, and the ValueError is not caught; a valid percentile padded with thousands of leading zero...
- HIGH (treatment, 14-python-log-query, seed 0) src/log_query.py:506: _emit collects every group's serialized row in a list, then joins and encodes it before one write, so peak memory is several times the total output size; sol...
- HIGH (baseline, 14-python-log-query, seed 1) src/log_query.py:152: Fraction(item) on a regex-valid percentile longer than Python's 4300-digit int conversion limit (5,000 leading zeros then 50) raises an uncaught ValueError, ...
- HIGH (baseline, 14-python-log-query, seed 1) src/log_query.py:253: RecursionError from json.loads is caught and reported as "not valid JSON", so a valid record under 1 MiB with very deep nesting in an unused field is counted...
- HIGH (baseline, 14-python-log-query, seed 1) src/log_query.py:289: Decimal(number.text) is unguarded, and _run catches only _Malformed, so a metric with an exponent beyond Decimal's limit (1e99999999999999999999, or sol's 0e...
- HIGH (baseline, 14-python-log-query, seed 1) src/log_query.py:384: The finally block evaluates sys.stdin.buffer even for a file-path input, so with stdin closed (sys.stdin is None) it raises AttributeError after the output i...
- HIGH (treatment, 14-python-log-query, seed 1) src/log_query.py:214: Same defect as A: Fraction(item) on a regex-valid percentile longer than the int conversion limit raises a ValueError that main does not catch, giving a trac...
- HIGH (treatment, 14-python-log-query, seed 1) src/log_query.py:280: RecursionError from the decoder is deliberately mapped to a malformed line ("JSON nested too deeply"), so a valid record under 1 MiB with very deep nesting i...
- HIGH (baseline, 14-python-log-query, seed 2) src/log_query.py:244: json.loads with parse_int/parse_float=Decimal (line 238) lets decimal.InvalidOperation escape for a valid JSON number whose exponent exceeds Decimal limits (...

Patterns (judge insights, per pair):

- 14-python-log-query seed 0 (A = treatment, B = baseline) #1: Both versions pass all six gates and all 22 hidden tests, so the differences between them lie only in pathological inputs, tests and structure.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #2: A crashes with an uncaught ValueError on a percentile item longer than 4300 digits because it calls Fraction on the raw text, while B converts through Decimal and handles such items.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #3: A stores each kept metric as its written literal but buffers the whole output before writing, whereas B streams output per group but stores each kept value fully expanded, so each breaks the 128 MiB cap on a different extreme-exponent input.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #4: B's memory weakness is the more disproportionate one, since it can exhaust memory while producing about 2 MB of output, whereas A's failure needs the output itself to exceed the cap.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #5: B ran about 6% faster on query-200k (1.241 s against 1.322 s median wall time) with the same kept-record count and near-identical peak RSS.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #6: A's test suite is stronger, with subprocess runs of the script and a seeded check that sort-key order matches numeric order, while B's tests only call main() in-process.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #7: A reports a stdout write failure as an input read error with exit 2 because one handler wraps both reading and writing, while B keeps output outside its input error handler.
- 14-python-log-query seed 0 (A = treatment, B = baseline) #8: B is the shorter and leaner program at 360 lines against A's 591, and A carries fallback and defensive paths the CLI never uses, though A documents every function and B mostly does not.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #1: B is about 36% faster on query-200k (0.753 s against 1.180 s median, 281,716 against 174,863 lines/s) at the same peak RSS, because A rebuilds a JSON decoder on every line and byte-encodes every kept value.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #2: A crashes with a traceback and stops processing on a metric whose exponent exceeds Decimal's limit, while B catches the same error and skips the line as malformed.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #3: A raises AttributeError in cleanup when stdin is closed even for a file-path input, turning a successful run into exit 1, while B only touches stdin when INPUT is "-".
- 14-python-log-query seed 1 (A = baseline, B = treatment) #4: The two memory designs trade off in opposite directions: A's byte keys are smaller for short metrics but store long digit strings twice, while B's Decimal objects are heavier per short value but leaner for long ones, and the measured benchmark shows no RSS difference.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #5: Both share the same unhandled corner cases: percentile items longer than the int conversion limit crash, deeply nested valid JSON is called malformed, and one huge-exponent metric is expanded into several full-length strings at output.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #6: B invents exit code 3 for MemoryError, outside the contract's 0/1/2, while A lets such failures surface as a traceback.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #7: B's tests cover validation-before-filtering with a filtered-out malformed line, which A's tests lack, but B's repeated --where and `--` terminator tests are too weak to catch the bugs they target.
- 14-python-log-query seed 1 (A = baseline, B = treatment) #8: B splits validation into small documented helpers with one reused decoder, while A is more compact but carries a custom number encoding and a dead is_finite check.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #1: Both versions pass all six gates and all 22 hidden tests, so the differences that remain are speed and behaviour on extreme inputs.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #2: B is about 20% faster on query-200k (0.95 s against 1.19 s median) at the same peak RSS of about 37 MiB, most likely because B builds its JSON decoder once while A rebuilds it for every line.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #3: A crashes with an uncaught decimal.InvalidOperation traceback on a valid number with an out-of-range exponent in any field, while B skips that line as malformed and finishes the query.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #4: B crashes with a traceback on a percentile item of several thousand digits because Fraction goes through int conversion, while A's Decimal parsing handles it; this is B's only crash path and it is on the command line, not in log data.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #5: B selects percentiles with standard-library sorted runs and heapq.merge, which is bounded at O(n log n), while A's hand-written quickselect with a float prefilter is quadratic in the worst case and harder to verify.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #6: A keeps one copy of the stored metric text plus 16 bytes of side arrays per value, while B briefly holds more than two copies when sealing a run, so A tolerates long metric values better and B is leaner for short ones.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #7: A's usage-error tests can pass for the wrong reason because they use a nonexistent input path and run in-process; opus reports that B's tests run the program as a subprocess and cover more of the contract, which I did not check.
- 14-python-log-query seed 2 (A = baseline, B = treatment) #8: Both versions share the same remaining weaknesses: deeply nested valid JSON is reported as malformed, and huge-exponent metrics are expanded to positional text in memory.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #1: The supplied results do not separate the versions: both pass all gates and all 27 hidden tests, and the diff-20k medians (17.6 ms for A, 16.9 ms for B, about 12.4 MiB each) overlap.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #2: A adds a Hunt–Szymanski path for inputs with at most 4M matching pairs, so the typical "little in common" 100k case costs work proportional to the pairs, while B always runs Myers and faces a search near distance 20,000 whenever the shared lines are out of order.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #3: Both can still reach an expensive Myers search on a qualifying low-overlap input, but A needs heavily repeated shared lines to get there and B only needs reordered ones; neither case was measured.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #4: A reports a stdout write failure with exit code 2, while B ignores it and exits 1 as if the diff had been delivered.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #5: A guards the "no middle snake found" case with a correct remove-all/add-all fallback, while B's `(0,0,0,0)` fallback would recurse forever if it were ever reached.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #6: A's tests check both search algorithms and the full pipeline against a dynamic-programming LCS on thousands of random inputs, while B's random tests are fewer and smaller; neither tests file loading or the UTF-8 line number.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #7: B is more compact and easier to read with direct indexing, while A denies indexing in non-test code and pays for it with helper functions that clutter the Myers loop and could mask a bug by returning 0.
- 15-rust-text-diff seed 0 (A = treatment, B = baseline) #8: A's Hunt–Szymanski path can use about 96 MB of nodes at its cutoff, while B's memory stays linear in the input, though both buffer the whole rendered diff before writing.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #1: Both versions pass all 6 gates and all 27 hidden tests, and their `diff-20k` medians are effectively equal (A 17.9 ms, B 17.6 ms wall, about 12.5 MiB RSS each), so the measured results do not separate them.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #2: B uses Hunt–Szymanski when there are at most 2,000,000 equal-line pairs and Myers otherwise, which makes the low-overlap and 20,000-change 100,000-line workloads cheap for typical inputs, while A always pays the Myers cost that grows with the square of the edit distance.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #3: A wraps stdout in a `BufWriter` and flushes once, while B writes through line-buffered stdout and makes roughly one system call per output line on large diffs.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #4: A's memory use is linear and predictable (two reused search buffers, `u32` ids), while B's can reach tens of MiB of match nodes near its pair cutoff and it reallocates search arrays on each recursive call.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #5: B's own tests are broader: end-to-end `run()` tests with captured stdout and stderr covering file and UTF-8 errors, an oracle check of both LCS methods, and hunk-grouping cases, where A's CLI tests cover argument parsing only.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #6: B splits the code into args, diff, output and main with `run` generic over its writers, which makes it easier to test and change than A's two files where diff and output share one module.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #7: A's Myers search checks grid bounds explicitly but hides any internal failure behind a silent "everything changed" fallback, while B's search has no bounds clamp and relies on its oracle tests for confidence.
- 15-rust-text-diff seed 1 (A = baseline, B = treatment) #8: A validates UTF-8 with one whole-buffer pass and splits each file once, while B splits each file twice, a small extra cost on large inputs.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #1: Tests and measurements do not separate the two: both pass 6/6 gates and 27/27 hidden tests, and the diff-20k wall times (A 17.9 ms, B 16.8 ms) and peak memory (about 12.4 MiB each) overlap within noise.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #2: Both use the same algorithm (line interning, dropping unmatched lines, linear-space Myers with near-identical loop bounds), so they share the same unmeasured worst-case risk on the 100,000-line workloads.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #3: A streams the diff through a BufWriter while B builds the entire diff in memory first, so A's peak memory stays lower when the output is large.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #4: B keeps argument parsing in its own module returning typed errors, whereas A parses inside run() and prints directly, which leaves A's usage and error-order logic untestable in isolation.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #5: B's own tests cover hunk splitting at exactly 2*N and 2*N+1 unchanged lines and removed-before-added ordering, while A tests neither.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #6: A's randomized test checks the full edit script for minimality against a dynamic-programming oracle over 3,000 cases, where B's checks only the LCS pairs over 500.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #7: B splits the code into args, lcs and diff modules while A keeps everything in one 623-line file, which makes B easier to navigate and change.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #8: A tests its UTF-8 line-number function directly, while B's read_checked has no tests at all.
- 15-rust-text-diff seed 2 (A = baseline, B = treatment) #9: B computes hunk line numbers with running counters, while A allocates two prefix arrays the size of the whole edit script.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #1: B encodes whole groups straight from the input and measures 1656.7 MB/s encode against A's 1241.8 MB/s, while A stages every byte through a 3-byte array.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #2: B guards the cumulative decoder byte count against overflow, whereas A lets it go unchecked and returns B64_ERR_BUFFER_TOO_SMALL where the spec's overflow rule calls for B64_ERR_OVERFLOW, though no hidden test separates the two.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #3: B's tests are stronger, with a table of error cases run one-shot and in chunks of 1 to 7, exact overflow boundaries, and 400 seeded inputs checked against a separate reference encoder, while A's streaming tests compare only against A's own one-shot output.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #4: B tests that a refused encode_final keeps held bytes and that a refused in-place encode leaves the buffer intact; A tests neither.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #5: Both decoders use per-byte comparison chains rather than a lookup table and are about ten times slower than their encoders, with B slightly ahead at 131.6 MB/s against 122.2 MB/s.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #6: A handles full and padded groups in a single encode_quad helper, while B duplicates the padding logic between encode_final and the one-shot encoder; A in turn duplicates the decoder's padded-completion reset.
- 16-c-base64-codec seed 0 (A = baseline, B = treatment) #7: Both versions are equal on the grader's evidence, passing all six gates and 30/30 hidden tests with near-identical memory use, so the differences are speed, one overflow edge and test depth.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #1: A encodes about 62% faster than B (1741.9 vs 1074.3 MB/s) because it finishes the held group once and then encodes triplets straight from the input, while B tests every byte's source and copies each group to a temporary.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #2: Both versions pass all six gates and all 30 hidden edge-case tests, and reading the code found no correctness difference between them in reachable cases.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #3: A's own tests check output length and bytes on decode errors, in-place error parity with separate buffers, and buffer preservation on a refused in-place encode, while B's error tests check only status and offset.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #4: A decodes slightly faster than B (138.7 vs 128.3 MB/s), though both decode one byte at a time through a range-compare symbol lookup and are far slower at decoding than encoding.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #5: A keeps per-byte decode logic in a helper function with explicit parameters, while B uses macros that return from the caller and touch its locals, making B's decoder harder to change safely.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #6: Both versions share the same unchecked wrap of the cumulative byte counter after SIZE_MAX stream bytes, so that defect does not separate them.
- 16-c-base64-codec seed 1 (A = treatment, B = baseline) #7: A uses `uint32_t` for 24-bit group values while B uses plain `unsigned`, which is only correct where int is at least 32 bits.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #1: Both versions pass all six gates and all 30 hidden tests, so the differences are in speed, one ambiguous rule, and test depth rather than in demonstrated correctness.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #2: B encodes about 2.2 times faster than A (2309.2 against 1067.2 MB/s) because it reads full groups straight from the input, where A stages each group through a temporary array.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #3: Decode throughput is the same in both (about 115 MB/s) and far below encode, because both look up each symbol with a branch chain instead of a table.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #4: The two differ on whether the decoder's running byte count belongs in the overflow check: B guards it and returns OVERFLOW, A omits it and returns the required size, and the hidden tests do not decide between them.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #5: A's tests are stronger: they cover huge-length size queries on both update functions with held state and a refused in-place call, none of which B's tests cover.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #6: A's decoder is split into feed_byte and emit_quantum with one copy of the bit arithmetic, while B's is a single long loop with that arithmetic repeated three times.
- 16-c-base64-codec seed 2 (A = treatment, B = baseline) #7: B's encoder assumes unsigned is at least 24 bits wide, while A's per-byte shifts carry no such assumption.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #1: Hidden tests and gates do not separate the two: both pass 47/47 edge cases and 6/6 gates with the same map-plus-list-plus-hash-index design.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #2: B's tests prove queue position with competing orders for a growing amend, a reused id and a 100,000-order level, while A's grow-amend and resubmit checks run on single-order or empty levels and would pass a wrong implementation.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #3: Throughput is equal within noise (A 19.08M, B 19.49M orders/s, overlapping wall-time ranges), so A's extra per-match hash lookup has no measured cost on this workload.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #4: B stores order data in the queue node and reads the maker directly while matching; A stores only ids in the queue and must look each maker up in the hash map.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #5: B tests that a trade made before a self-trade stop still stands and that a rejected amend leaves depth unchanged; A covers the first but not the second.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #6: Both share the same robustness gaps under allocation failure and the same average-case-only hash index, so neither has an edge there.
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #7: B's error_name falls back to the distinct "unknown_error" for an invalid enum value, while A falls back to the valid-looking "unknown_order".
- 17-cpp-order-book seed 0 (A = baseline, B = treatment) #8: A erases an emptied level through the iterator it already holds on cancel; B looks the price up a second time.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #1: Both versions pass all six gates and all 47 hidden tests with the same design (a price map per side, a list queue per level, a hash index of list iterators), so no test separates them on correctness.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #2: Measured throughput is effectively tied, with A at 19.4 million orders/s and B at 18.8 million, a gap of about 3% whose wall-time ranges overlap, and peak memory is the same within noise.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #3: Both share the same exception-safety gaps on allocation failure in submit (orphaned queue entry, empty level left in the map, lost trades), so neither gives a strong guarantee there.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #4: A checks number tokens digit by digit before calling std::from_chars, while B relies on from_chars alone to reject '+' and signed ids; both behave correctly, but A's intent is explicit.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #5: The auditors rate B's tests slightly stronger, since its reject helper checks the order count is unchanged and it covers more matching scenarios, while A's rejection tests check no state at all.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #6: B's unreachable error_name fallback returns "unknown_error" while A's returns the real name "unknown_order", which would misreport an out-of-range enum value.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #7: A builds the malformed-line message only when needed and reuses its level iterator on cancel, while B allocates the message on every line and searches the price map twice when a cancel empties a level; A in turn hashes the id twice on cancel.
- 17-cpp-order-book seed 1 (A = baseline, B = treatment) #8: B documents its layout and complexity in a header comment and comments each helper, while A is more compact through templated per-side helpers; this is a matter of clarity, not behavior.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #1: Both versions are functionally equivalent on the evidence, passing all 6 gates and 47/47 hidden tests with the same map-of-levels, list-queue and hash-index design.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #2: B is about 6% faster on orders-1m (18.73M vs 17.68M orders/s) because it matches in a single pass with order data stored in the queue node, while A plans then commits with a map search and two hash lookups per trade.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #3: A's submit is safe under allocation failure because it does all throwing work before changing the book and rolls back a failed rest, whereas B can lose trades or leave an empty level or unindexed order.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #4: A's commit pass makes submit O(T log P), which technically misses the stated O(log P + T) bound that B's front-of-book loop meets.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #5: A's move operations are truly non-throwing pointer moves, while B allocates a fresh `Impl` inside noexcept moves and would terminate if that allocation failed.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #6: A's `error_name` falls back safely for an out-of-range enum value, while B indexes an array unchecked.
- 17-cpp-order-book seed 2 (A = treatment, B = baseline) #7: The test suites are comparable in strength, with A covering equal-quantity amend and more parser cases and B including a 100,000-order scale test, and each missing one priority assertion.
- 18-ts-semver-resolver seed 0 (A = baseline, B = treatment) #1: A keeps numeric parts as canonical decimal strings and converts to bigint only in parse(), while B converts every candidate with BigInt, and resolve-2k shows A at 2119.8 resolutions/s against B's 1687.6.
- 18-ts-semver-resolver seed 0 (A = baseline, B = treatment) #2: Both versions pass all 6 gates and all 43 hidden tests, and neither auditor nor my reading found a spec-level correctness defect in either.
- 18-ts-semver-resolver seed 0 (A = baseline, B = treatment) #3: A skips non-string entries in maxSatisfying/minSatisfying through a typeof guard, while B throws an unrelated TypeError on them.
- 18-ts-semver-resolver seed 0 (A = baseline, B = treatment) #4: B's test suite is broader and better organised than A's, covering wildcard hyphen ends, more invalid ranges, tie-breaking in both orders and big numbers in the resolvers.
- 18-ts-semver-resolver seed 0 (A = baseline, B = treatment) #5: Neither long-input performance test checks correctness: A's asserts null from a range whose first comparator rejects everything, and B's accepts null or any list member, though B at least times all four operators and both option modes with a per-call budget.
- 18-ts-semver-resolver seed 0 (A = baseline, B = treatment) #6: A validates with small anchored regexes and does bound arithmetic on strings, while B uses hand-written char-code scanners and bigint arithmetic with fuller JSDoc; both are linear and readable, so this is mostly taste.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #1: A wrongly accepts `< =1.0.0` and `> =1.0.0` as valid ranges because it glues a bare operator onto the next token, while B rejects them as the grammar requires; the hidden tests missed this.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #2: A is about 34% faster on the measured resolve-2k workload (2577 vs 1921 resolutions/s), with memory use essentially equal.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #3: Both versions pass all six gates and all 43 hidden tests, so the only confirmed behavioural difference on valid typed input is the operator-gluing defect in A.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #4: A's tests check exact error messages and more of the stated rules, while B's malformed-range tests mostly check only the error class.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #5: Neither timing test asserts a result, and B's is weaker still because a tenth of its versions are invalid.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #6: A types its operators as a union with exhaustive switches, while B passes plain strings whose default branches silently impose no bound.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #7: B guards against non-string entries at runtime and so skips sparse-array holes, where A throws on them.
- 18-ts-semver-resolver seed 1 (A = treatment, B = baseline) #8: Both share the same core design of canonical decimal strings internally with `bigint` only in `parse`, so their range expansion logic is nearly identical and equally wasteful on block bounds.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #1: Both versions passed all 6 gates and all 43 hidden tests, so the differences below lie outside what the grader checked for correctness.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #2: A is about 34% faster on resolve-2k (1981.9 vs 1479.6 resolutions/s) with essentially equal peak memory.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #3: B accepts the invalid ranges "> =1.2.3" and "< =1.2.3" as ">=1.2.3" and "<=1.2.3" because it joins a bare operator to the next token as text, while A parses the next token as a partial and correctly rejects them.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #4: A validates a version with one whole-string regex whose group repeats per identifier, which may fail with a non-TypeError on versions with millions of identifiers, while B's split-and-check parser has no such risk.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #5: B's tests are markedly stronger, with seeded random checks against an independent reference and a timing test near the 100,000-character limit, whereas A's stress test stops at about 10,000 characters with no prerelease identifiers.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #6: B models "match nothing" as a flag on the comparator set and keeps comparators non-nullable, while A uses a "never" operator with a nullable bound that needs extra null checks.
- 18-ts-semver-resolver seed 2 (A = baseline, B = treatment) #7: B is more thoroughly documented but does more redundant work per range item (eager bound computation, array re-copying, a SemVer-to-partial round trip), while A's expansion is leaner.

## Cost

| Stage | Spend |
| --- | --- |
| build (trial records) | $7.44 |
| build (crashed trials) | $0.47 |
| judge | $11.35 |
| review | $11.04 ($4.29 estimated) |

Total spend: $30.30 (includes $4.29 estimated).

Campaign spend: $36.13 over this run and 6 earlier run dir(s) (`uplift-tune-r1`, `uplift-tune-r2`, `uplift-tune-r2b`, `uplift-tune-r3`, `uplift-tune-r3b`, `uplift-tune-r3c`), the total the `--budget-usd` cap counts.

0 trial(s) with unknown cost counted at $1.00 each (`--unknown-trial-usd`).

Builder usage per arm (from trial records). Uncached input leaves out prompt-cache reads and writes, which have their own column; trials from before harness 2.3.0 did not record them.

| Arm | Trials | Uncached input tokens | Cached input tokens (cache reads + writes) | Output tokens | Calls | Cost |
| --- | --- | --- | --- | --- | --- | --- |
| baseline | 15 | 352 | not recorded | 942813 | 15 | $2.57 |
| treatment | 15 | 594 | not recorded | 1250176 | 16 | $4.86 |

## Method and limits

- Models: claude-haiku-5-5.
- Protocol git SHA (information only; `-dirty` also counts untracked run data): 00600d8c830900d9ee23016bcc749fa413db0221-dirty, be0943e77493d483e00c90f00924e5bf3e0e7c2b-dirty.
- Seeds are repeat indices (0, 1, 2), not sampling seeds: they label repeated runs of the same task.
- Builder effort: medium. Timeout per trial: 900.
- Builder containment: cli-native (30 trials).
- WARNING: 30 trial(s) ran without filesystem containment (`home` or `cli-native`, `host_repo_access`): their builders could read every task's `reference/` and `hidden-tests/`, so their results may be contaminated.
- Blinding: reviewers saw code and tests as sides A and B; the sealed mapping was applied only when building this report.
- Delivered instructions (`instructions_sha256`): one hash per task and arm, so every trial of a task and arm got the same text.

### Pairs excluded from the uplift

None.

### Builds that failed or were blocked (kept in the uplift)

None.

### Invalid or errored reviews

None.

### Pairs excluded from review (LEAK)

None.

### Edge-case count unknown

None.

### Reviews without a sealed mapping

None.

### Protocol text leaks found after blinding

None.

## Rerun kit

- `records.jsonl`: present
- `records.crashed.jsonl`: present
- `measurements.jsonl`: present
- `reviews.jsonl`: present
- `spend.jsonl`: present
- `mappings.jsonl`: present

`mappings.jsonl` is the side mapping copied from the sealed mappings after the reviews. The builder `workspaces/`, the blinded `blind/` copies, and the raw `reviews/` answers stay local; the report does not need them.

Rebuild this report from the raw data with:

```sh
python3 scripts/build-uplift-report.py \
  --run-dir evals/results/uplift-pilot \
  --builder-effort medium \
  --timeout-seconds 900 \
  --unknown-trial-usd 1.00 \
  --budget-run-dirs evals/results/uplift-tune-r1 evals/results/uplift-tune-r2 evals/results/uplift-tune-r2b evals/results/uplift-tune-r3 evals/results/uplift-tune-r3b evals/results/uplift-tune-r3c
```
