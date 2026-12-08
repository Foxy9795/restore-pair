#!/usr/bin/env bash
# Compare the attached database dump and managed original files before a NAS restore.
set -euo pipefail
umask 077
if [[ $# != 1 || ! "${1:-}" =~ ^[0-9a-f]{8,64}$ ]]; then
  printf 'Usage: bash %s EXPLICIT_RESTIC_SNAPSHOT_ID\n' "$0" >&2
  exit 2
fi
if [[ -z "${RESTIC_REPOSITORY:-}${RESTIC_REPOSITORY_FILE:-}" || -z "${RESTIC_PASSWORD:-}${RESTIC_PASSWORD_FILE:-}${RESTIC_PASSWORD_COMMAND:-}" ]]; then
  echo 'Configure Restic access and noninteractive authentication.' >&2
  exit 2
fi
if ! command -v restic >/dev/null || ! command -v restore-pair >/dev/null; then
  echo 'Install Restic and Restore Pair first.' >&2
  exit 2
fi
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nas-recovery-check.XXXXXXXX") || exit 2
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 2' HUP INT TERM
if ! restic restore "$1:/data" --target "$tmp/media" --verify >"$tmp/extraction.log" 2>&1; then
  echo 'Restic could not verify extraction of this snapshot. Diagnose it separately.' >&2
  exit 2
fi
dump="$tmp/media/db-dump.sql.gz"
if [[ ! -f "$dump" || -L "$dump" ]]; then
  echo 'This snapshot has no regular db-dump.sql.gz at the root of /data.' >&2
  exit 2
fi
# No SQL execution, no mixed plan or staging, and no fallback to any other snapshot.
restore-pair immich --db "$dump" --media "$tmp/media" --require-newest
