# Select Restore Pair inputs from an Arkive copy

This example selects one Immich PostgreSQL dump and an explicitly supplied media
directory from a stationary, already unpacked **disposable** snapshot copy. It
prints a proposed Restore Pair command as a JSON argument list. It does not run
the command, touch a live service, or verify a restore.

## Try the synthetic demo first

From the Restore Pair checkout, with Python 3.11 or later:

```sh
python -B examples/arkive_handoff/demo.py
```

No install, network, database, or existing snapshots are needed. The demo
creates synthetic read-only files in a temporary directory, runs the selector
twice, and hands each proposed argument list to the actual Restore Pair CLI.
The same dump verifies 1/1 assets against the matching copy (CLI exit 0) and
0/1 against different bytes at the same media path (CLI exit 3). The demo
checks that every input file's bytes are unchanged, removes the temporary
inputs, and exits 0 only if both outcomes match expectations.

This exercises the handoff, not native Arkive or Immich backup or restoration,
an authenticated link between the two copies, or independent adoption.

## Select inputs from a disposable copy

From the Restore Pair checkout, with Python 3.11 or later:

```sh
python examples/arkive_handoff/arkive_handoff.py \
  --snapshot-root ./disposable-copy \
  --dump-dir config/dumps \
  --media-root export/photos \
  --container db \
  --database immich
```

The relative directories above are examples, not default Arkive paths.
Use the independently identified extraction root and the exact **database**
container and database names, not the Immich app container's name. The media
directory must directly contain `library` or `upload`. The example does
not derive a media location from the manifest's `host_path` or from Arkive's
container mount selector.

The supported manifest has numeric `version: 1`, `arkive_version: "0.7.3"`,
and a `dumps` list, within 4 MiB. A selected entry has exact `db_type:
"postgres"` and `kind: "database"`, with consistent `compression:
"none"` or `"gzip"` and terminal `.sql` or `.sql.gz`, a positive observed
size equal to `size_bytes`, and `integrity: "ok"`, `"skipped"` or
`"unverifiable"`. These are the example's deliberately narrow acceptance
rules, not a claim that every Arkive 0.7.3 deployment fits them. The producer
can retain older dumps; if multiple candidates match, independently identify
the exact file and pass `--dump FILENAME`. The script never guesses recency
from a timestamp or falls back after a file fails its checks. It refuses
duplicate names, including case-only duplicates, and missing selected inputs.

Exit 0 means `selection_only`, not a compatible pair; output always includes
`snapshot_binding_verified: false`. Exit 2 means no selection. The manifest
does not authenticate or bind an Immich media generation to its dump.
Inspect the proposed argument list locally. If you choose to execute it
against those disposable copies, Restore Pair's report is a separate
read-only check. Neither selection nor this example should activate or
stage a restore. Both the printed argv and Restore Pair's subsequent
verbose JSON can expose operator paths, and verbose JSON can include asset
IDs and other identifying details. **Keep both outputs local; do not post
them in logs, pull requests, or support threads.**

## Test

```sh
python -B -m unittest discover -s examples/arkive_handoff -v
```

The tests create original small synthetic files and require no package install,
network, database, Arkive, or Immich. This is not a native Arkive/Immich/Restic
restore test, authenticated source binding, or evidence of independent adoption.

The field mapping was checked against the pinned Arkive [manifest writer](https://github.com/islamdiaa/Arkive/blob/3d8325802d77cf2bc56eef384e9c93680e645ac1/backend/app/services/db_dumper.py#L421-L575)
and [restore-drill parser](https://github.com/islamdiaa/Arkive/blob/3d8325802d77cf2bc56eef384e9c93680e645ac1/backend/app/services/restore_drill.py#L453-L481).
See also Arkive's [Immich profile](https://github.com/islamdiaa/Arkive/blob/3d8325802d77cf2bc56eef384e9c93680e645ac1/profiles/immich.yaml).
