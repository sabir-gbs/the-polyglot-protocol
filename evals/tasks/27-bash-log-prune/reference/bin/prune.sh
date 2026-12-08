#!/usr/bin/env bash
# Delete all but the newest <keep> *.log files directly inside <dir>.
#
# Usage: prune.sh [--dry-run] <dir> <keep>
# Needs: Bash 5, GNU find and sort. Destructive: removes files unless
# --dry-run is given. Prints each removed name followed by a NUL byte.
set -euo pipefail
export LC_ALL=C

usage() {
  printf 'usage: prune.sh [--dry-run] <dir> <keep>\n' >&2
  exit 2
}

dry_run=0
if [[ ${1-} == --dry-run ]]; then
  dry_run=1
  shift
fi
[[ $# -eq 2 ]] || usage
[[ $2 =~ ^[0-9]{1,9}$ ]] || usage
# 10# forces base ten, so "08" is not read as a bad octal number.
keep=$((10#$2))
dir=$1
if [[ ! -d $dir ]]; then
  printf 'not a directory: %s\n' "$dir" >&2
  exit 1
fi
# find would read a leading dash as an option.
if [[ $dir == -* ]]; then
  dir=./$dir
fi

# One "<mtime><TAB><name><NUL>" record per file: newest first, then by name.
mapfile -d '' -t entries < <(
  find -H "$dir" -mindepth 1 -maxdepth 1 -type f -name '*.log' ! -name '.*' -printf '%T@\t%f\0' |
    sort -z -t $'\t' -k1,1gr -k2
)
# mapfile hides a failure inside the process substitution; wait reports it.
wait "$!"

doomed=()
for ((i = keep; i < ${#entries[@]}; i++)); do
  doomed+=("${entries[i]#*$'\t'}")
done
if ((${#doomed[@]} == 0)); then
  exit 0
fi

mapfile -d '' -t ordered < <(printf '%s\0' "${doomed[@]}" | sort -z)
wait "$!"
for name in "${ordered[@]}"; do
  if ((dry_run == 0)); then
    # ":?" stops the script rather than let an empty value widen the path.
    rm -- "${dir:?}/${name:?}"
  fi
  printf '%s\0' "$name"
done
