#!/usr/bin/env bash
# Disposable integration test; no external service or actual Immich media.
set -euo pipefail
umask 077
dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/test-restore-restic.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
export RESTIC_REPOSITORY="$work/restic" RESTIC_PASSWORD='public-disposable-fixture-only'
unset RESTIC_REPOSITORY_FILE RESTIC_PASSWORD_FILE RESTIC_PASSWORD_COMMAND
mkdir "$work/scratch"
export TMPDIR="$work/scratch"
restic version
restore-pair --version
restic init
python3 "$dir/synthesize.py" initial "$work"
snap() {
  restic backup --json --tag "$1" "$work/snapshots" | python3 -c 'import json,sys; rows=[json.loads(l) for l in sys.stdin]; print(next(x["snapshot_id"] for x in rows if x.get("message_type")=="summary"))'
}
run() {
  bash "$dir/restic-immich-preflight.sh" "$work/older.sql.gz" "$work/current.sql.gz" "$1" "$2" "$work/snapshots"
}
good=$(snap complete)
python3 "$dir/synthesize.py" bad "$work"
bad=$(snap mismatch)
sha256sum "$work"/{older,current}.sql.gz "$work"/snapshots/library/* > "$work/original-hashes"
restic check --read-data
run "$good" "$bad" | tee "$work/positive.log"
grep -F 'Newest pair: 1/2 verified' "$work/positive.log"
grep -F 'Recommended pair: database 2, media 1 (2/2 verified).' "$work/positive.log"
# Make a separately stored snapshot with the same mismatch. Both are valid repository snapshots.
another_bad=$(snap still-mismatch)
set +e
run "$bad" "$another_bad" > "$work/no-pair.log"
code=$?
set -e
cat "$work/no-pair.log"
test "$code" = 3
grep -F 'No allowed recovery under --require-newest.' "$work/no-pair.log"
set +e
run "$good" ffffffffffffffff > "$work/invalid.log" 2>&1
code=$?
set -e
cat "$work/invalid.log"
test "$code" = 2
test -z "$(find "$TMPDIR" -mindepth 1 -print -quit)"
test "$(find "$work/snapshots" -type f | wc -l)" -eq 2
sha256sum -c "$work/original-hashes" >/dev/null
echo 'PASS: selected a consistent earlier media snapshot, refused downgrade, and handled an invalid snapshot.'
