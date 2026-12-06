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

start=$(date +%s%N)
"$bin" bench/a.txt bench/b.txt > "$out"
rc=$?
end=$(date +%s%N)

if [ "$rc" -ne 1 ]; then
    echo "textdiff exited with $rc, expected 1 (files differ)" >&2
    exit 1
fi

lines=$(wc -l < "$out")
# Body lines start with a tag; skip the two ---/+++ header lines.
changes=$(tail -n +3 "$out" | grep -c '^[-+]')
if [ "$changes" -ne "$want_changes" ]; then
    echo "diff has $changes changed lines, minimal is $want_changes" >&2
    exit 1
fi

elapsed_ns=$((end - start))
awk -v ns="$elapsed_ns" 'BEGIN { printf "KPI diff_ms %.3f ms\n", ns / 1000000 }'
echo "KPI diff_output_lines $lines lines"
echo "KPI diff_changed_lines $changes lines"
