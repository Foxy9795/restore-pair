# Immich + Restic recovery preflight
Experimental example for Restore Pair. It is not an official Immich or Restic integration.

## Reproduce the public Restore Pair smoke check

Start in a new directory on Linux with Python 3.11+, curl and sha256sum, no clone or account required. These commands download from the [v0.2.0 prerelease](https://github.com/Foxy9795/restore-pair/releases/tag/v0.2.0), tag commit `5af986704a47b9d8d701007e9263269796350144`. Run the wheel only if you trust the publisher; the checksums detect mismatched downloads but are not independent publisher signatures.

```bash
set -e
base=https://github.com/Foxy9795/restore-pair/releases/download/v0.2.0
for f in restore_pair-0.2.0-py3-none-any.whl restore_pair-0.2.0.tar.gz SHA256SUMS; do
  curl --fail --location "$base/$f" -o "$f"
done
sha256sum -c SHA256SUMS
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --no-deps restore_pair-0.2.0-py3-none-any.whl
export PATH="$PWD/.venv/bin:$PATH"
mkdir empty
(cd empty && restore-pair --version && restore-pair demo)
```

Expect version `0.2.0`, `Newest pair: 1/3 verified`, then `Recommended pair: database 3, media 2 (3/3 verified)`. This verifies the demo runs from a public asset without developer fixtures, an Immich server or your own files. This is a smoke check, not a report from a separate operator.

## Where the integration fits

[Immich's official guide](https://docs.immich.app/administration/backup-and-restore/) warns that database and file backups can go out of sync. Its [backup template](https://github.com/immich-app/immich/blob/main/docs/docs/guides/template-backup-script.md) mentions Restic as a deduplicating backup option. Restic can validate that it stored the bytes it was given; that does not verify whether those bytes match separately captured database references. This script adds a preflight **after backup and before application restore** without replacing either tool. It uses [Restic's documented snapshot-subfolder restore](https://restic.readthedocs.io/en/stable/050_restore.html#restoring-from-a-snapshot).

Prerequisites: Bash, the published Restore Pair wheel in PATH, Restic (tested locally with official 0.20.0 Linux/amd64), private scratch disk for both extracted copies, two distinct ordered Restic snapshots, and two ordered Immich plain SQL dumps (raw or gzip). Use the regular Restic credential configuration, such as `RESTIC_REPOSITORY` + `RESTIC_PASSWORD_FILE`. Don't paste or log passwords. Restic may use temporary normal repository locks/cache; no backup, retention or source-modification command runs in the preflight. The synthetic test separately creates and modifies only an isolated disposable repo.

```bash
restic snapshots
restic ls <older_media_id>
restic ls <newer_media_id>
# Replace snapshot IDs and the path as listed inside both snapshots:
bash restic-immich-preflight.sh ./older.sql.gz ./newest.sql.gz \
  abcdef01 abcdef02 /mnt/immich/upload
```

- Pass snapshot IDs **older first**, independently of the database dump list (also older first). Use explicit IDs, preferably full; never assume shell order. The path is the backed-up Immich `UPLOAD_LOCATION` inside each snapshot, not a live target. It must contain `library` and/or `upload` directly within the subfolder. This example assumes the same path in both snapshots.
- The script extracts each media subfolder into its own private scratch directory and invokes count-only `restore-pair immich --require-newest`. It removes scratch copies on exit. It does not output paths or UUIDs from the tool and no application or live storage is contacted. Set `TMPDIR` to a private disk with sufficient free space if needed. Normal Linux temporary-file cleanup protections still apply; the scratch filesystem is not an encrypted vault or secure erase.
- Exit **0**: compatible pair for the newest database, with a referenced-file verification result only; the selected media can be older. Exit **3**: newest database cannot be kept with either media snapshot; no automatic downgrade. Exit **2**: invalid inputs or extraction failure. Unscheduled interruption or tool crash is not a passing run. If unsure, re-extract the same snapshot to a different private scratch directory and rerun. If still incomplete, investigate other stationary copies and consult the [operator runbook](https://github.com/Foxy9795/restore-pair/blob/v0.2.0/docs/operators.md).
- This example does not write a mixed plan, start Immich, change PostgreSQL, or verify all metadata (albums, permissions, external libraries, generated assets). A real recovery still needs Immich's native restore procedure and validation in an isolated instance.

## Test the example

With checksum-verified Restic available and the public wheel installed, run `bash test-restic-integration.sh` from this folder or pass its path from elsewhere. The script creates a fresh local Restic repository with generated files, then tests the real binaries. It needs no network after install.

The repository's `restic check --read-data` passed; each selected snapshot also passed Restic's extraction verification. In the positive case the latest media contained an intentionally wrong file of the correct length. Restore Pair verified only 1/2 originals against that copy and found a 2/2 earlier media match for the newest database. Completely removing the valid media option gave strict exit 3 and no downgrade. A deliberately nonexistent snapshot gave exit 2. The fixture database/media hashes and empty scratch assertion passed. This is a controlled Debian Linux local-filesystem workflow, not field usage, real library restoration, remote backend testing or a count of independent adoption.
