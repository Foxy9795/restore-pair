# Check what a Kopia snapshot can recover

Kopia's [full verification](https://kopia.io/docs/advanced/consistency/) checks
that it can read the bytes in a snapshot. It does not check whether an Immich
database refers to those exact media bytes. This demonstration tests both
layers without needing Immich, PostgreSQL, or an existing Kopia repository.

From the Restore Pair checkout, with Python 3.11+ and a trusted local Kopia CLI
(tested with the official Linux x64 0.22.3 build), run:

```console
python examples/kopia_immich/witness.py /absolute/path/to/kopia
```

Expected results, after the version line:

```text
coherent: Kopia verify=0, restore=0; Restore Pair=0, verified=1/1
mismatch: Kopia verify=0, restore=0; Restore Pair=3, verified=0/1
```

The script makes a temporary local filesystem repository and two separate
all-in-one snapshots. Each contains an identical, synthetic plain COPY dump
and one fake media file at the same path. Kopia fully verifies each snapshot,
then restores its exact root object into a fresh directory. The test compares
the exported bytes with the source before checking the dump's media reference.
The mismatch is present before Kopia takes the snapshot; it is not a Kopia
corruption failure. The temporary directory is removed on exit.

The script accepts an executable path only. It will not use your backup
paths, start a server, or query an existing Kopia repository. The synthetic dump
does not model strict producer trailers, cluster dumps or every Immich schema.

For an actual restore rehearsal, verify the repository with Kopia as usual.
Export an explicit snapshot root object to a new scratch directory using
[Kopia's full restore](https://kopia.io/docs/reference/command-line/common/snapshot-restore/),
not a shallow placeholder tree. Then use the
[operator runbook](../../docs/operators.md) for supported dumps and media
layouts, and rehearse the application restore separately. Neither check
proves that the database is restorable or that the whole library is recovered.
