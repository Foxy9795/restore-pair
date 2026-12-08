#!/usr/bin/env bash
set -euo pipefail
umask 077
w=$(mktemp -d)
trap 'rm -rf -- "$w"' EXIT
mkdir -p "$w/data/library" "$w/scratch"
export RESTIC_REPOSITORY="$w/repo" RESTIC_PASSWORD='disposable-lab-fixture' TMPDIR="$w/scratch"
unset RESTIC_REPOSITORY_FILE RESTIC_PASSWORD_FILE RESTIC_PASSWORD_COMMAND
restic init
python3 - "$w" <<'PY'
from pathlib import Path
import gzip, hashlib, sys
directory=Path(sys.argv[1])/"data"
payload=b"synthetic-original"
(directory/"library"/"photo.jpg").write_bytes(payload)
sql=f"""-- PostgreSQL database cluster dump
CREATE DATABASE immich;
\\connect immich
-- PostgreSQL database dump
COPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;
00000000-0000-4000-8000-000000000001\t/data/library/photo.jpg\t\\\\x{hashlib.sha1(payload).hexdigest()}\tsha1\tf
\\.
-- PostgreSQL database dump complete
-- PostgreSQL database cluster dump complete
"""
(directory/"db-dump.sql.gz").write_bytes(gzip.compress(sql.encode(),mtime=0))
PY
snap() {
  restic backup --json --tag "$1" "$w/data" | python3 -c 'import json,sys; print(next(x["snapshot_id"] for x in map(json.loads, sys.stdin) if x["message_type"]=="summary"))'
}
# The exact logic uses /data (as mounted in the NAS workflow). Override only the
# Restic path namespace in this disposable test, without altering the checker.
mkdir "$w/bin"
real_restic=$(command -v restic); export REAL_RESTIC="$real_restic" FIXTURE_DATA="$w/data"
cat > "$w/bin/restic" <<'WRAP'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == restore && "${2:-}" == *:/data ]]; then
  snap=${2%:/data}
  shift 2
  exec "$REAL_RESTIC" restore "$snap:$FIXTURE_DATA" "$@"
fi
exec "$REAL_RESTIC" "$@"
WRAP
chmod +x "$w/bin/restic"
export PATH="$w/bin:$PATH"
good=$(snap good)
printf 'same-length-bad!!!' > "$w/data/library/photo.jpg"
test "$(wc -c < "$w/data/library/photo.jpg")" -eq 18
bad=$(snap wrong-checksum)
mv "$w/data/db-dump.sql.gz" "$w/no-dump"
nodump=$(snap no-dump)
before=$(restic snapshots --json)
restic check --read-data
check() {
  status=$1; shift
  set +e; bash "$(dirname -- "$0")/check-nas-snapshot.sh" "$1" >"$w/latest.log" 2>&1; code=$?; set -e
  cat "$w/latest.log"
  test "$code" = "$status"
  test -z "$(find "$TMPDIR" -mindepth 1 -print -quit)"
}
check 0 "$good"
grep -q 'Newest pair: 1/1 verified' "$w/latest.log"
check 3 "$bad"
grep -q 'Newest pair: 0/1 verified' "$w/latest.log"
check 2 "$nodump"
grep -q 'no regular db-dump.sql.gz' "$w/latest.log"
check 2 ffffffffffffffffffff
test "$before" = "$(restic snapshots --json)"
echo 'PASS: clean snapshot accepted; same-length corrupt media, absent dump, and absent snapshot rejected.'
