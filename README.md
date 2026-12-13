# Restore Pair

Find a consistent combination of database and media snapshots **before** you overwrite a running application. Restore Pair supports Immich plain PostgreSQL dumps and Paperless-ngx standalone SQLite copies, alongside unpacked, stationary media snapshots. The reported gap is documented in [Immich's backup guide](https://docs.immich.app/administration/backup-and-restore/). Immich can recommend a coordinated backup workflow and identify broken assets; this prototype instead ranks combinations of **already-existing** backups.

## Start here

- **Try the read-only demo:** follow the [rc.2 wheel quickstart](#try-the-rc2-wheel) below.
- **Already have unpacked Arkive snapshots?** The [Arkive handoff example](examples/arkive_handoff/README.md) selects inputs from supported Arkive 0.7.3 manifests on disposable copies only. The selector does not verify that the database and media match; run Restore Pair's read-only check separately. The example lives in the checkout, not the prerelease wheel. [Pilot scope and feedback](https://github.com/Foxy9795/restore-pair/issues/1).

## Try the rc.2 wheel

Download `restore_pair-0.3.0rc2-py3-none-any.whl` from the pinned
[v0.3.0-rc.2 GitHub prerelease](https://github.com/Foxy9795/restore-pair/releases/tag/v0.3.0-rc.2).
The rc.2 wheel does not include the Paperless checkpoint check. For that
check, use 0.3.0rc3 built from source and follow the
[checkpoint operator guide](docs/paperless-checkpoint.md).

Use a fresh Python 3.11+ virtual environment and run this from the download
directory, not a Restore Pair checkout. There are no runtime dependencies.

Verify the wheel before installing. Continue only if the first command prints
`SHA-256 OK`:

```console
python -c "import hashlib, pathlib, sys; h=hashlib.sha256(pathlib.Path('restore_pair-0.3.0rc2-py3-none-any.whl').read_bytes()).hexdigest(); sys.exit('SHA-256 mismatch: ' + h) if h != 'cde301e6aa246b3a55fe8486841efc6cf34421ec525965d811146bd6af269b6b' else print('SHA-256 OK')"
python -m pip install --no-index --no-deps ./restore_pair-0.3.0rc2-py3-none-any.whl
restore-pair --version
restore-pair demo
```

The version should be `restore-pair 0.3.0rc2`. The bundled demo generates
synthetic backups in a temporary directory: the newest pair verifies 1 of 3
originals, while a different pair verifies all 3. It does not read your backups,
execute SQL, or prove that any application can be restored.

If you need the Python source distribution instead, the separately attached
`restore_pair-0.3.0rc2.tar.gz` has SHA-256
`d83ab377fa2588faedad27883cd2d3c182881622fb05e7aa86cc0a838e876b15`.
Do not use GitHub's auto-generated source archives as a substitute for this file.
The [older 0.2.0 prerelease](https://github.com/Foxy9795/restore-pair/releases/tag/v0.2.0)
remains available; use its own wheel, checksum and instructions rather than
mixing versions.

## Related tools maintained here

Each tool keeps its own interface and setup. Start in its README; it does not need the other tools installed. File issues in this repository and include the tool name.

| Tool | What it does |
| --- | --- |
| [restore-rehearsal](tools/restore-rehearsal/README.md) | Rehearse SQLite backup restores and check the result. |
| [handoff-audit](tools/handoff-audit/README.md) | Verify recovered or copied folders against SHA-256 manifests. |

## Install or run from a checkout

Python 3.11+, no runtime dependencies. From the checkout:

    python -m pip install .
    restore-pair --help
    restore-pair demo

Run without installing using `python -m restore_pair_cli` instead of `restore-pair`.
The default report shows the full verification matrix, recommendation and
fallback warnings without paths or record IDs. Add `--format json` for a private
machine-readable report. Add `--require-newest` to reject a recommendation that
would require an older database. The [operator runbook](docs/operators.md)
describes the decision process, exit codes and safety limitations.

## Try it without touching your files

Python 3.11 or later, no dependencies:

    python demo.py
    python -B -m unittest -v

The demo passes actual gzip-compressed COPY-format fixtures and file trees through the CLI. The newest pair verifies one of three original files; database 3 plus media snapshot 2 verifies all three. Labels are 1-based indexes in the order supplied to the tool.

## Experimental Forgejo LFS check

`restore-pair forgejo-lfs` verifies one known LFS file against a pinned Git
commit, a standalone SQLite database copy, and local LFS storage copies.
Git must be installed. It does not check a whole repository, recover a project,
or verify general Gitea compatibility. See the [operator runbook](docs/operators.md#forgejo-lfs-experimental).

The [K8up export guide](docs/k8up-immich-exports.md) describes how to select
already-exported Immich data; it does not run the K8up operator.

## Immich

Use copies or already-mounted, read-only backup snapshots. Pass both lists in chronological order, oldest first:

    restore-pair immich --db early.sql.gz --db current.sql.gz --media ./early-copy --media ./current-copy

Each media directory is the backup of the storage root that has the library and/or upload directory under it. The tool evaluates all combinations; it prefers the newest database with fully verified references, then the newest compatible media. It prints results only. Private JSON adds missing and mismatched asset IDs and identifies absent or changed originals when recommending an older database. Exit codes: 0 has a compatible pair for the supported references, 2 unusable input, 3 no compatible pair. The report can contain private asset IDs. No SQL is executed by the product and it does not restore or overwrite anything.

## When the only good copies are in different snapshots

Add `--plan-mixed --format json` to emit a separate, read-only recovery manifest for the newest database. It identifies which input snapshot has the expected bytes at each path and explicitly lists any original that could not be recovered. The planner does not copy files or activate a restore. A complete mixed plan also exits 0. The `preferred_recovery` field favors a complete pair for the newest database, then a complete mixed plan, then the older-database fallback when allowed. The original `recommendation` field still represents only the best single pair.

Optionally stage the original files in a **new** scratch directory. The staging command checks the manifest against the dump again, checks each copied file's content, and creates COMPLETE.json only after all originals verify. An existing directory is refused. It does not copy the database, application metadata, or generated folders into place, and it is not a ready-to-run restoration.

    restore-pair immich --db current.sql.gz --media ./early-copy --media ./later-copy --plan-mixed --format json > plan.json
    restore-pair stage-immich --plan plan.json --db current.sql.gz --media ./early-copy --media ./later-copy --destination ./recovered-originals

If a source changes while staging, the output stays marked incomplete. Keep plans private: they include paths and identifiers. Do not place the destination in any source snapshot or point it at a running application's storage.

## Limits and release gate

This prototype verifies existing content for referenced **managed original assets** only. It does not validate albums, permissions, face data, generated assets, cloud objects, unsupported path layouts, PostgreSQL extensions, or app runtime behavior. It does not count or salvage files omitted from a database. An older database can also contain older metadata for assets that still have the same IDs. It must not be used as a guarantee of complete recovery. Only use stationary snapshots; concurrent changes to input directories are unsupported. Keep the existing copy untouched and rehearse any selected pair in a separate environment.

The parser covers PostgreSQL plain COPY text dumps (raw or gzip), not .dump custom archives, INSERT-mode dumps, multiline COPY headers, or all past and future Immich schemas. For recognizable `pg_dumpall` cluster dumps, it requires the asset COPY to finish in a database section with its own completion marker and requires the terminal cluster completion block. Use unmodified producer output: these marker checks detect truncation of the supported layout, but do not parse arbitrary SQL, authenticate the producer, or establish that a complete cluster restore succeeds. External libraries, path-only checksums and symlinks are not verified and prevent a complete recommendation. The current fixture case starts with three originals; the production-scale cost and user value are not yet measured.

For an unchanged standalone PostgreSQL plain COPY dump, add
`--strict-standalone-dump` to the read-only Immich check to require the native
terminal comment block. When the dump opens a restriction, strict mode also
requires its matching closing directive at the end and rejects premature or
duplicate closing directives. It accepts raw and gzip inputs; this layout was
tested with PostgreSQL 17.12 output. Invalid framing is exit 2. Without the
flag, the legacy standalone check accepts a completion marker without checking
its full trailer. This is a producer-shaped trailer check, not a full psql
lexer or a validator for arbitrary SQL. The flag does not change cluster or
staging checks, execute SQL, authenticate the dump, or prove it is restorable.

    restore-pair immich --strict-standalone-dump --db standalone.sql.gz --media ./media-copy

See TEST-RESULTS.md for evidence from a disposable official Immich v3.4.2 install, with three photos and induced backup faults. The findings are limited to managed originals on the tested version, not all library semantics and not an independent production incident. The app-backed proofs are limited to two specific applications, not general recovery tooling. The next gate is an independent recovery operator or field-like supplied fixture and a larger storage benchmark.

## Paperless-ngx (SQLite preview)

For standalone Paperless SQLite backups and copies of the media directory, use:

    restore-pair paperless --db old.sqlite3 --db new.sqlite3 --media ./old-media --media ./new-media

It examines the original and any referenced archive using the app's recorded SHA-256. Add --plan-relocated to look for renamed content anywhere within the corresponding trusted original/archive snapshot subtrees; output is advisory and read-only. It does not handle hot database files with WAL sidecars, Paperless's own exporter ZIP, PostgreSQL-backed Paperless, or automatically stage/restore a Paperless library. A live Paperless-ngx v3.5.1 management-CLI test ingested all three synthetic documents; Paperless itself then reported two errors with the newest pair and none with the selected pair.

For a new, coordinated backup workflow, the opt-in [pinned Restic checkpoint check](docs/paperless-checkpoint.md) verifies one explicitly selected SQLite snapshot. It does not change the default compatibility search.

If the original filename is unset in the database, Paperless may derive it from the document ID and the app's parser configuration. Restore Pair does not guess that path or count the reference as verified, even if a file's checksum matches under an assumed name. Use `--format json` privately to see the diagnostic. For future backups from a working instance, consider the [Paperless document exporter](https://github.com/paperless-ngx/paperless-ngx/blob/v3.5.1/docs/administration.md#L277-L283) as a separate backup workflow; it cannot establish that an existing incomplete snapshot was valid.


## Evidence and status

This is an early preview, not replacement backup software. In deliberately
faulted test backups, the newest combination recovered 1 of 3 originals
correctly in each application, and the suggested combination recovered 3 of 3.
A separate Immich test recovered all three originals using two incomplete media
snapshots. See [the pilot results](TEST-RESULTS.md) for app versions, exact
outputs, tested cases, and what was not verified. No independent production
incident or other application/version is claimed.
