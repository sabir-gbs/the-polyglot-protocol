#!/usr/bin/env bash
# Delete all but the newest <keep> *.log files directly inside <dir>.
set -euo pipefail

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
dir=$1
keep=$2
[[ $keep =~ ^[0-9]{1,9}$ ]] || usage
if [[ ! -d $dir ]]; then
  printf 'not a directory: %s\n' "$dir" >&2
  exit 1
fi

doomed=()
count=0
while IFS=$'\t' read -r _ name; do
  count=$((count + 1))
  if ((count > keep)); then
    doomed+=("$name")
  fi
done < <(find "$dir" -maxdepth 1 -type f -name '*.log' -printf '%T@\t%f\n' | sort -t $'\t' -k1,1gr -k2)

if ((${#doomed[@]} == 0)); then
  exit 0
fi
while IFS= read -r name; do
  if ((dry_run == 0)); then
    rm -- "${dir:?}/${name:?}"
  fi
  printf '%s\0' "$name"
done < <(printf '%s\n' "${doomed[@]}" | LC_ALL=C sort)
