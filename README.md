# Restore Pair

Find a consistent combination of database and media snapshots **before** you overwrite a running application. Restore Pair supports Immich plain PostgreSQL dumps and Paperless-ngx standalone SQLite copies, alongside unpacked, stationary media snapshots. The reported gap is documented in [Immich's backup guide](https://docs.immich.app/administration/backup-and-restore/). Immich can recommend a coordinated backup workflow and identify broken assets; this prototype instead ranks combinations of **already-existing** backups.

## Related tools maintained here

Each tool keeps its own interface and setup. Start in its README; it does not need the other tools installed. File issues in this repository and include the tool name.

| Tool | What it does |
| --- | --- |
| [restore-rehearsal](tools/restore-rehearsal/README.md) | Rehearse SQLite backup restores and check the result. |
| [handoff-audit](tools/handoff-audit/README.md) | Verify recovered or copied folders against SHA-256 manifests. |

## Install or run from a checkout

Python 3.11+, no runtime dependencies. From the checkout:

    python -m pip install .
    restore-pair demo

Run without installing using `python -m restore_pair_cli` instead of `restore-pair`.
The default report shows the full verification matrix, recommendation and
fallback warnings without paths or record IDs. Add `--format json` for a private
machine-readable report. Add `--require-newest` to reject a recommendation that
would require an older database. The [operator runbook](docs/operators.md)
describes the decision process, exit codes and safety limitations.

## Try it without touching your files

After installing, `restore-pair demo` shows the summary using only synthetic backups in a temporary directory. A checkout is not required. To run without installing:

    python -m restore_pair_cli demo
    python -B -m unittest -v

The demo passes actual gzip-compressed COPY-format fixtures and file trees through the CLI. The newest pair verifies one of three original files; database 3 plus media snapshot 2 verifies all three. Labels are 1-based indexes in the order supplied to the tool.

## Immich

Use copies or already-mounted, read-only backup snapshots. Pass both lists in chronological order, oldest first:

    restore-pair immich --db early.sql.gz --db current.sql.gz --media ./early-copy --media ./current-copy

Each media directory is the backup of the storage root that has the library and/or upload directory under it. The tool evaluates all combinations; it prefers the newest database with fully verified references, then the newest compatible media. It prints results only. Private JSON adds missing and mismatched asset IDs and identifies absent or changed originals when recommending an older database. Exit codes: 0 has a compatible pair for the supported references, 2 unusable input, 3 no compatible pair. The report can contain private asset IDs. No SQL is executed by the product and it does not restore or overwrite anything.

If the newest media copy may be incomplete, [retry it into new scratch storage before downgrading the database](docs/operators.md#retry-a-suspect-copy-before-selecting-an-older-database).

## When the only good copies are in different snapshots

Add `--plan-mixed --format json` to emit a separate, read-only recovery manifest for the newest database. It identifies which input snapshot has the expected bytes at each path and explicitly lists any original that could not be recovered. The planner does not copy files or activate a restore. A complete mixed plan also exits 0. The `preferred_recovery` field favors a complete pair for the newest database, then a complete mixed plan, then the older-database fallback when allowed. The original `recommendation` field still represents only the best single pair.

Optionally stage the original files in a **new** scratch directory. The staging command checks the manifest against the dump again, checks each copied file's content, and creates COMPLETE.json only after all originals verify. An existing directory is refused. It does not copy the database, application metadata, or generated folders into place, and it is not a ready-to-run restoration.

    restore-pair immich --db current.sql.gz --media ./early-copy --media ./later-copy --plan-mixed --format json > plan.json
    restore-pair stage-immich --plan plan.json --db current.sql.gz --media ./early-copy --media ./later-copy --destination ./recovered-originals

If a source changes while staging, the output stays marked incomplete. Keep plans private: they include paths and identifiers. Do not place the destination in any source snapshot or point it at a running application's storage.

## Limits and release gate

This prototype verifies existing content for referenced **managed original assets** only. It does not validate albums, permissions, face data, generated assets, cloud objects, unsupported path layouts, PostgreSQL extensions, or app runtime behavior. It does not count or salvage files omitted from a database. An older database can also contain older metadata for assets that still have the same IDs. It must not be used as a guarantee of complete recovery. Only use stationary snapshots; concurrent changes to input directories are unsupported. Keep the existing copy untouched and rehearse any selected pair in a separate environment.

The parser covers PostgreSQL plain COPY text dumps (raw or gzip), not .dump custom archives, INSERT-mode dumps, or all past and future Immich schemas. External libraries, path-only checksums and symlinks are not verified and prevent a complete recommendation. The current fixture case starts with three originals; the production-scale cost and user value are not yet measured.

See TEST-RESULTS.md for evidence from a disposable official Immich v3.4.2 install, with three photos and induced backup faults. The findings are limited to managed originals on the tested version, not all library semantics and not an independent production incident. The app-backed proofs are limited to two specific applications, not general recovery tooling. The next gate is an independent recovery operator or field-like supplied fixture and a larger storage benchmark.

## Paperless-ngx (SQLite preview)

For standalone Paperless SQLite backups and copies of the media directory, use:

    restore-pair paperless --db old.sqlite3 --db new.sqlite3 --media ./old-media --media ./new-media

It examines the original and any referenced archive using the app's recorded SHA-256. Add --plan-relocated to look for renamed content anywhere within the corresponding trusted original/archive snapshot subtrees; output is advisory and read-only. It does not handle hot database files with WAL sidecars, Paperless's own exporter ZIP, PostgreSQL-backed Paperless, or automatically stage/restore a Paperless library. A live Paperless-ngx v3.5.1 management-CLI test ingested all three synthetic documents; Paperless itself then reported two errors with the newest pair and none with the selected pair.


## Evidence and status

This is an early preview, not replacement backup software. In deliberately
faulted test backups, the newest combination recovered 1 of 3 originals
correctly in each application, and the suggested combination recovered 3 of 3.
A separate Immich test recovered all three originals using two incomplete media
snapshots. See [the pilot results](TEST-RESULTS.md) for app versions, exact
outputs, tested cases, and what was not verified. No independent production
incident or other application/version is claimed.


## Experimental Forgejo Git LFS check

Inspect one pinned file in trusted, stationary local backup copies before a
restore rehearsal. The inputs are a standalone Forgejo SQLite database, a
local bare Git repository named `owner/repo.git`, a full SHA-1 commit, and
local Forgejo LFS storage roots. List storage copies from oldest to newest.

```sh
restore-pair forgejo-lfs --db ./app.db --repo ./repos/owner/repo.git \
  --commit FULL_COMMIT --member path/to/file.bin --lfs ./older --lfs ./newer
```

The check compares the Git LFS pointer, repository-scoped database
registration, object size, and SHA-256. Exit 0 means one or more supplied
LFS copies match this file; exit 3 means none matched; exit 2 means input
was unsupported or could not be checked. No full-instance, remote object
store, live database, Git SHA-256, or noncanonical pointer support. JSON
errors may contain local paths; do not share unreviewed output.
