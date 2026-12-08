#!/usr/bin/env bash
# Read-only database/media comparison using two explicitly selected Restic snapshots.
set -euo pipefail
umask 077
if [[ $# != 5 ]]; then
  printf 'Usage: %s OLDER_SQL NEWEST_SQL OLDER_SNAPSHOT NEWEST_SNAPSHOT /UPLOAD_PATH_IN_RESTIC\n' "$0" >&2
  exit 2
fi
db_old=$1 db_new=$2 media_old=$3 media_new=$4 media_root=$5
if [[ ! -f "$db_old" || ! -f "$db_new" || ! "$media_old" =~ ^[0-9a-f]{8,64}$ || ! "$media_new" =~ ^[0-9a-f]{8,64}$ || "$media_old" == "$media_new" || "$media_root" != /* || "$media_root" == / ]]; then
  echo 'Give two readable SQL files, distinct explicit Restic IDs, and an absolute non-root media path.' >&2
  exit 2
fi
if [[ ${RESTIC_REPOSITORY:-} == "" && ${RESTIC_REPOSITORY_FILE:-} == "" ]]; then
  echo 'Configure Restic repository access through its environment before running.' >&2
  exit 2
fi
if [[ ${RESTIC_PASSWORD:-} == "" && ${RESTIC_PASSWORD_FILE:-} == "" && ${RESTIC_PASSWORD_COMMAND:-} == "" ]]; then
  echo 'Configure noninteractive Restic authentication before running.' >&2
  exit 2
fi
if ! command -v restic >/dev/null || ! command -v restore-pair >/dev/null; then
  echo 'Install restic and Restore Pair v0.2.0 before running.' >&2
  exit 2
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/restore-restic-preflight.XXXXXXXX") || exit 2
trap 'rm -rf -- "$work"' EXIT
trap 'exit 2' HUP INT TERM
# Treat Restic extraction errors as invalid input, never as a verified pairing.
if ! restic restore "$media_old:$media_root" --target "$work/older" --verify >"$work/restic-older.log" 2>&1; then
  echo 'Restic could not verify materialization of the older snapshot. Diagnose separately with restic ls/restore.' >&2
  exit 2
fi
if ! restic restore "$media_new:$media_root" --target "$work/newest" --verify >"$work/restic-newest.log" 2>&1; then
  echo 'Restic could not verify materialization of the newest snapshot. Diagnose separately with restic ls/restore.' >&2
  exit 2
fi
if [[ ! -d "$work/older" || ! -d "$work/newest" ]]; then
  echo 'Restic target was not materialized as an unpacked directory.' >&2
  exit 2
fi
# Do not permit any fallback to an older database and do not stage a mixed restore.
restore-pair immich --db "$db_old" --db "$db_new" \
  --media "$work/older" --media "$work/newest" --require-newest
