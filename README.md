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