# Check split-volume Immich backup copies

Run this example when reviewing a deployment where the database and media
arrive as separate exports. It demonstrates how to select the media root
from a nested export, before restoring or starting Immich.

## Run the offline example

Download the [pinned fixture source ZIP](https://github.com/Foxy9795/restore-pair/archive/57fcb698367a047a3e1c7ac86cf4f0abde229088.zip).
Extract it and open a terminal in the extracted
`restore-pair-57fcb698367a047a3e1c7ac86cf4f0abde229088` folder.
The Restore Pair 0.3.0rc2 release wheel and release-tag source provide a
separate demo, not this example.

With Python 3.11 or newer, run:

```sh
python -B examples/split_pvc_handoff/split_pvc_operator_fixture.py --repo .
```

After downloading the source, the example runs offline. No pip installation,
running service, credentials, or operator data are needed. The script creates
its own files in a temporary directory, invokes the checkout's existing Restore
Pair CLI, and removes its own fixtures when the run finishes. A failed check
makes the script exit nonzero.

| Comparison | Restore Pair exit | Managed originals verified |
| --- | ---: | ---: |
| A database / A media | 0 | 1 of 1 |
| B database / B media | 0 | 2 of 2 |
| B database / A media | 3 | 1 of 2 |
| B database / parent of B's media root | 3 | 0 of 2 |
| B database / B's unrelated local volume | 3 | 0 of 2 |

The newer database references a second managed original. The older media
contains identical bytes at the wrong role-relative path; that copy does not
satisfy the database reference. The fixture checks the exact missing asset ID
returned by the CLI, then translates that known ID to the fixture filename for
its printed report. The full four-pair matrix must select B/B. Input filenames,
content hashes, sizes, and modification times must still match their
pre-check values.

## Relate the example to your exports

- For the database, use a compatible, unchanged standalone PostgreSQL plain
  COPY dump, uncompressed or gzip. If the database backup is physical (for
  example native Barman base backup plus WAL), use your existing recovery
  procedure on a disposable database and export the recovered Immich
  database first. Do not pass a base backup, WAL files, or a custom dump
  archive as the logical dump.
- For the media, use a stationary, already-unpacked copy. Give Restore Pair
  the directory that contains `upload/` or `library/` directly, not the
  surrounding export wrapper or another volume. Keep sources read-only.

This example uses synthetic managed-original rows and file bytes, not an
Immich database, a native `pg_dump` production run, or a CNPG, K8up, or Restic
restore. It does not verify external libraries, generated files, SQL
restorability, or application startup. It reports compatibility of the
supported references, not a promise that a recovery will succeed. See the
[operator runbook](../../docs/operators.md) for a full scope description.
