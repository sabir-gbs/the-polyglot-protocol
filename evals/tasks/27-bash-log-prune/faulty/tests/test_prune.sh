#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
cleanup() {
  find "${tmp:?}" -mindepth 1 -maxdepth 1 -type f -delete
  rmdir -- "${tmp:?}"
}
trap cleanup EXIT

touch -d @100 "$tmp/old.log"
touch -d @200 "$tmp/new.log"
out=$(bash "$here/../bin/prune.sh" "$tmp" 1 | tr '\0' ';')
[[ $out == 'old.log;' ]]
[[ -f $tmp/new.log && ! -e $tmp/old.log ]]
