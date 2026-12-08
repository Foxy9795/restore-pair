# Changelog

## 0.3.0rc1 — experimental Forgejo LFS preview

- Add a read-only check for one pinned Forgejo Git LFS member across local
  SQLite, bare Git, and LFS copies. Recommendations apply only to that file.

## 0.2.0 — release candidate

- Ship an isolated synthetic example as `restore-pair demo`; it needs no source
  checkout, running application, or user backups.
- Report the installed package version with `restore-pair --version`.
- Document how to retry a suspect extraction before accepting an older
  database. Test the incomplete copy and clean retry through the installed CLI.

## 0.1.0 — public preview

- Provide one installable command for Immich scans, Paperless scans, and
  Immich staging.
- Print a count-only pairing matrix by default and support private JSON.
- Provide strict newest-database validation for automation.
- Report changed or absent records, originals and archives when Paperless
  recommends an older database, rather than reporting only missing IDs.
- Verify the command end to end, including JSON plan creation, staging to a
  new folder, and unchanged inputs. Keep the prior official-image evidence
  separate from the release's synthetic command tests.
