#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
# Only the files this test creates, then the empty directory.
cleanup() {
  find "${tmp:?}" -mindepth 1 -maxdepth 1 -type f -delete
  rmdir -- "${tmp:?}"
}
trap cleanup EXIT

run() {
  bash "$here/../bin/prune.sh" "$@" | tr '\0' ';'
}

check() {
  if [[ $1 != "$2" ]]; then
    printf 'got %q, want %q\n' "$1" "$2" >&2
    exit 1
  fi
}

touch -d @100 "$tmp/old log.log"
touch -d @200 "$tmp/new.log"
touch -d @50 "$tmp/.hidden.log"
check "$(run --dry-run "$tmp" 1)" 'old log.log;'
[[ -f "$tmp/old log.log" ]]
check "$(run "$tmp" 1)" 'old log.log;'
[[ ! -e "$tmp/old log.log" && -f "$tmp/new.log" && -f "$tmp/.hidden.log" ]]
check "$(run "$tmp" 08)" ''
