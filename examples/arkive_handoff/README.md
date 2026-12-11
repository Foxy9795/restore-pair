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
rules, not a claim that every Arkive 0.7.3 deployment fits them. An untouched
Arkive 0.7.2 manifest is unsupported even if it has schema version 1. Do not
edit the manifest to make it pass. Arkive 0.7.3 can carry earlier dump entries
forward when it rewrites a manifest: `arkive_version` describes the writer of
that manifest, not the origin of each dump. Independently identify the dump
from the intended backup; the header does not establish its provenance.

The producer
can retain older dumps; if multiple candidates match, independently identify
the exact file and pass `--dump FILENAME`. The script never guesses recency
from a timestamp or falls back after a file fails its checks. It refuses
duplicate names, including case-only duplicates, and missing selected inputs.

Exit 0 means `selection_only`, not a compatible pair; output always includes
`snapshot_binding_verified: false`. Exit 2 means no selection. The manifest
does not authenticate or bind an Immich media generation to its dump.
If you choose to run Restore Pair's separate read-only check, keep the
selector's JSON in a local file and independently identify the exact
absolute paths of the disposable dump and media directory. Run this Python
wrapper with a trusted local Python 3.11+ interpreter from the root of the
same pinned checkout. No package install is needed.

```python
import json
from pathlib import Path
import subprocess
import sys

def ask_path(prompt):
    print(prompt, file=sys.stderr)
    return input()

receipt_path = Path(ask_path("Path to your local selector JSON:"))
db = ask_path("Exact absolute path to the selected disposable dump:")
media = ask_path("Exact absolute path to the selected disposable media directory:")
if not all(Path(path).is_absolute() for path in (db, media)):
    raise SystemExit("Use the two absolute paths you independently selected.")
receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
expected = ["restore-pair", "immich", "--db", db, "--media", media, "--format", "json"]
argv = receipt.get("restore_pair_argv") if isinstance(receipt, dict) else None
if argv != expected:
    raise SystemExit("Proposed argv does not match the eight expected arguments.")
if not sys.executable:
    raise SystemExit("Use a trusted local Python interpreter.")
result = subprocess.run(
    [sys.executable, "-B", "-m", "restore_pair_cli", *argv[1:]], shell=False, check=False,
)
raise SystemExit(result.returncode)
```

The wrapper accepts only the eight listed arguments in order. It replaces
only the `restore-pair` command with the local interpreter's
`-B -m restore_pair_cli` entry point and passes the remaining seven items
as separate arguments with the shell disabled. Do not turn the JSON into
shell text or pass it to `eval`. This check reads the dump; it does not
execute its SQL, activate a restore, or stage files.

Both the selector JSON and Restore Pair's subsequent verbose JSON can
expose operator paths, and verbose JSON can include asset IDs and other
identifying details. **Keep both outputs local; do not post them in logs,
pull requests, or support threads.**

## Run the A/B pilot with separate disposable copies

Use trusted CPython 3.11 or later from the root of a pinned Restore Pair
checkout containing this guide. No package install is needed. Put the
stationary, already unpacked A and B copies under one new private disposable
directory (for example, `./pilot/A` and `./pilot/B`). Keep them separate;
do not point the selector at a live or shared parent or write to either copy.
For all three runs, use `--snapshot-root ./pilot`. Each dump and media
directory must be relative to that parent: do not use absolute paths,
`..`, or symlinks to reach a copy.

Choose a controlled B that contains a new **Immich-managed original** whose
record is present in B's database dump and whose original bytes are present
in B's media but absent from A's media. An arbitrary file copied into the
media directory does not exercise this check.

| Check | `--dump-dir` | `--media-root` |
| --- | --- | --- |
| A database and A media | `A/config/dumps` | `A/export/photos` |
| B database and B media | `B/config/dumps` | `B/export/photos` |
| B database and A media | `B/config/dumps` | `A/export/photos` |

Substitute paths and database names independently identified for each copy.
Use the same independently selected B dump for both B rows, passing
`--dump FILENAME` if needed. The selector's exit 0 means only that it
selected inputs. Run the separate read-only wrapper above for each row,
checking the proposed arguments against that row's independently selected
absolute paths. For otherwise consistent matched controls, expect Restore
Pair exit 0 on A/A and B/B and exit 3 (mismatch) on B/A. Exit 2 means
invalid or unsupported input, not a detected mismatch. If the selector exits 2
(for example, on an original Arkive 0.7.2 manifest), stop that check before the
wrapper and mark the row unsupported, not a crossed-pair detection. Keep the receipts
local. The common parent does not prove provenance, and this check does not
execute SQL or restore either copy.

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
