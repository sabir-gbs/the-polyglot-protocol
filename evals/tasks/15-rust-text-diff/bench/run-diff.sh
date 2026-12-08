#!/bin/sh
# Time one textdiff run on the 20,000-line bench pair and print KPI lines.
#
# Run from the measurement workdir (the built crate, with bench/ copied in):
#   sh bench/run-diff.sh
# textdiff exits 1 when the files differ, which is the expected result here;
# any other exit code fails the measurement. The diff must also be minimal:
# every minimal diff of the bench pair removes plus adds exactly
# $want_changes lines, so a wrong or non-minimal diff fails too.
set -u

want_changes=400

bin=./target/release/textdiff
out=bench/diff.out

# Python times the run: nanoseconds from `date` are a GNU extension.
timing=$(python3 -I -S -c '
import subprocess, sys, time
with open(sys.argv[2], "wb") as out:
    start = time.perf_counter_ns()
    done = subprocess.run([sys.argv[1], "bench/a.txt", "bench/b.txt"], stdout=out)
    elapsed = time.perf_counter_ns() - start
print(done.returncode, f"{elapsed / 1e6:.3f}")
' "$bin" "$out") || exit 1
rc=${timing% *}
diff_ms=${timing#* }

if [ "$rc" -ne 1 ]; then
    echo "textdiff exited with $rc, expected 1 (files differ)" >&2
    exit 1
fi

# Arithmetic strips the padding BSD wc adds.
lines=$(($(wc -l < "$out")))
# Body lines start with a tag; skip the two ---/+++ header lines.
changes=$(tail -n +3 "$out" | grep -c '^[-+]')
if [ "$changes" -ne "$want_changes" ]; then
    echo "diff has $changes changed lines, minimal is $want_changes" >&2
    exit 1
fi

echo "KPI diff_ms $diff_ms ms"
echo "KPI diff_output_lines $lines lines"
echo "KPI diff_changed_lines $changes lines"
