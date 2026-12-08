# Paperless-ngx snapshot pairing: private format proof

Read-only experiment for separately acquired Paperless-ngx v3.5.1-compatible
standalone SQLite and media snapshots. It does not restore anything in place.

    python3 -B -m unittest -v
    python3 paperless_probe.py --db old.sqlite3 --db new.sqlite3 --media old-media --media new-media

Supply lists oldest to newest. A complete pair requires all named, referenced
original/archived files to match the SQLite data's SHA-256. A fallback also
reports IDs absent relative to the most recent database. The adapter will
not claim success with a SQLite sidecar, an unsupported schema/hash, a
symlinked storage path, or an incomplete file pair.

This tests real SQLite backups of a synthetic schema subset and synthetic
data. It does not support Postgres/MariaDB, encrypted databases/media, official
document_exporter manifest ZIPs, custom original path fallback (unnamed legacy
rows), thumbnails, lost database metadata, or application restore. Unexpected
or orphaned media is not counted. Use only stationary unpacked media copies
and standalone completed SQLite backups; rejecting visible sidecars cannot
detect prior copy omissions or certify that a snapshot was taken correctly.

## Evidence

- [v3.5.1 settings](https://github.com/paperless-ngx/paperless-ngx/blob/v3.5.1/src/paperless/settings/__init__.py#L68-L71): media original and archive paths.
- [v3.5.1 models](https://github.com/paperless-ngx/paperless-ngx/blob/v3.5.1/src/documents/models.py#L520-L541): stored filename resolution.
- [v3.5.1 checksums](https://github.com/paperless-ngx/paperless-ngx/blob/v3.5.1/src/documents/utils.py#L218-L242): SHA-256.
- [v3.5.1 sanity checker](https://github.com/paperless-ngx/paperless-ngx/blob/v3.5.1/src/documents/sanity_checker.py): confirms the records and files in the active instance; it does not select among independently collected snapshots.
- [v3.5.1 backups](https://github.com/paperless-ngx/paperless-ngx/blob/v3.5.1/docs/administration.md): the exporter creates a coordinated export; this adapter answers a different, retrospective question.
- [Community out-of-sync restoration report](https://github.com/paperless-ngx/paperless-ngx/discussions/13148): cases include a file renamed since the latest database backup.

Five tests passed: newest/newest verified one of three documents, and the
newest database with older media verified all three and contained three
readable restored SQLite rows. Missing originals, a checksum-mismatched
archive, altered-file checks, older-ID reporting, WAL refusal and symlink
refusal all have fixtures. No live Paperless test has run.
