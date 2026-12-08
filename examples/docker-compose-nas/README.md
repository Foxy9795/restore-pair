# Restore Pair: a candidate pilot for Docker Compose NAS

**Community integration example, not an official Docker Compose NAS feature.** Tested on a disposable local Restic repository; not an Immich production restore.

[AdrienPoupa/docker-compose-nas](https://github.com/AdrienPoupa/docker-compose-nas/blob/bfb9c26dca2372fe17088c2ed81e56a28e73cec4/immich/docker-compose.yml#L103-L117) archives /data and uses a gzip-compressed pg_dumpall at /data/db-dump.sql.gz. Its [recovery guide](https://github.com/AdrienPoupa/docker-compose-nas/blob/bfb9c26dca2372fe17088c2ed81e56a28e73cec4/immich/README.md) covers native backup health and restoration. The intended contribution is a check an operator can run before stopping Immich or importing SQL. It supplements the existing workflow, not its backup or recovery tooling.

With Restic 0.20.0 and Restore Pair v0.2.0 on PATH and Restic credentials configured privately, run:

    bash nas/check-nas-snapshot.sh EXPLICIT_RESTIC_SNAPSHOT_ID

It extracts /data into a fresh private scratch directory, requests Restic extraction verification, and compares the co-stored db-dump.sql.gz to managed original file bytes. It does not execute SQL, change the Restic snapshots, modify any live service or try another snapshot automatically. Use private scratch with sufficient capacity. Usual Restic read-side locks and cache may occur. Exit 0 means matching managed-original bytes, not a complete recovery check; exit 3 means a mismatch; exit 2 means the snapshot, dump, configuration or extraction could not be evaluated.

## Test and limits

Run `bash nas/test-nas-snapshot.sh` with both commands installed. The test uses an ephemeral Restic filesystem repository, a handcrafted pg_dumpall-shaped gzip fixture, and a small wrapper that maps the production snapshot path /data to the private fixture directory. It does not run a NAS Docker Compose stack, PostgreSQL or any live backup. The script under test is unchanged under the wrapper. Tested with Restic 0.20.0 and Restore Pair v0.2.0.

Restic's full repository check found no errors. Restore Pair accepted the clean snapshot (1/1), rejected same-length corrupted bytes (0/1, exit 3), rejected an absent dump, and rejected a nonexistent snapshot (both exit 2). The snapshot listing was unchanged and scratch was clean. This does not validate database schemas or metadata, app startup, parser behavior against every version of pg_dumpall, or user demand.

The next signal that matters is a named operator independently running this on a de-identified backup set and reporting whether it changed their restore decision.
