# Handoff Audit

Know whether a folder arrived intact before you delete the original.

Handoff Audit creates a compact SHA-256 manifest of a folder and checks its copy. It lists missing files, extra files, and changed content, even when the file size is unchanged. Use it for USB transfers, client deliverables, backups, and build artifacts. No account, dependencies, telemetry, or upload.

## Quick start

Requires Python 3.10 or later. Download this repository and open a terminal in it. On Windows, use `py -3` in place of `python` if needed.

```sh
python handoff_audit.py snapshot "Original" "handoff.json"
# Copy the folder with your usual file manager, then check it:
python handoff_audit.py verify "Copied Folder" "handoff.json"
```

Keep the manifest **outside** both audited folders. Store it separately from the copy if you want independent evidence. A snapshot never overwrites an existing manifest.

Example mismatch:

```text
MISSING 'photos/001.jpg'
CHANGED 'notes.txt' (sha256)
EXTRA   'scratch.txt'
FAIL: 2 expected, 2 observed; 1 missing, 1 changed, 1 extra.
```

Use `--allow-extra` if the receiving folder is expected to contain other files; they are still listed. Use `--json` for automation:

```sh
python handoff_audit.py verify "Copied Folder" "handoff.json" --json
```

Exit codes: **0** match, **1** differences, **2** invalid input or audit error. For JSON output an audit error has an `error` field; an ordinary mismatch has `missing`, `changed`, and `extra` arrays.

## Reconstruct a damaged delivery without overwriting it

**Run a two-minute synthetic demo** (creates a new folder, and refuses to overwrite one):

```sh
python examples/recovery_demo.py handoff-demo
```

The example keeps a verified file from the delivery, replaces a changed file and retrieves a missing file from a backup, leaves an extra draft untouched in the original delivery, and verifies a new output folder.

For a real handoff, use a manifest you already trust and a separate, known-good donor directory:

```sh
python handoff_audit.py plan "Damaged Delivery" "Backup" handoff.json recovery-plan.json
# Open recovery-plan.json to review every expected file, source, and excluded extra.
python handoff_audit.py stage "Damaged Delivery" "Backup" handoff.json recovery-plan.json "Recovered Delivery"
python handoff_audit.py verify "Recovered Delivery" handoff.json
```

The plan gives each file one action: keep the matching delivery copy, get a matching donor file to repair a missing or changed entry, or mark it unavailable. No unavailable file is guessed. A plan can be saved for investigation even if incomplete (exit 1). Stage refuses incomplete, modified, or stale plans (exit 2), checks the approved hashes as each file is copied, and re-verifies the resulting folder before reporting success (exit 0, JSON receipt). Exact manifest paths are required; the tool does not search donors by content at other paths. Donor files outside the manifest are ignored. Delivery extras are recorded in the plan and left in the original folder, not included in the recovered delivery.

The donor, delivery, and new output cannot overlap. The output must not already exist. The plan reports filenames, not contents, and should be treated as potentially private. It is a reproducible record, not a cryptographic signature or authentication. Case and Unicode normalization collisions, reserved Windows names, non-portable target paths, symlinks, and junctions are rejected. Use stable folders you control: this tool is not an isolation boundary against concurrent filesystem modification by an untrusted process. During staging an incomplete-output marker lives beside the destination; if the tool fails or is interrupted, do not use the output even if there is no marker. No cleanup deletes your existing files. Run again with a different destination after resolving the error.

## What is and isn't checked

- Checks regular file contents and exact case-sensitive relative paths, including hidden files. Reads files in chunks rather than loading each file into memory.
- Does not check empty directories, timestamps, platform permissions, extended attributes, or file ordering. Hard-linked files are compared by content, not by link relationships.
- Rejects symbolic links, Windows junctions and other reparse points, special files, and read failures rather than silently giving a partial pass. Filesystem snapshots are not atomic: do not change files while auditing. Do not run on paths another person or process is actively modifying.
- This does not authenticate the origin of a manifest, prove a database backup is restorable, or replace a test restore. The manifest contains **file names, sizes, and hashes**, so share it only with the intended recipient.
- Output comes from the files in the scope you chose; no scans of unrelated folders and no changes during verification.

## Tests

```sh
python -m unittest discover -s tests -v
```

[MIT license](LICENSE)
