# Backup triage runbook

1. Stop and protect the only copies. Work from stable snapshots or scratch copies,
   preferably mounted read-only. Keep at least one existing backup untouched.
2. Name and order snapshots explicitly, oldest first in each list. Do not assume
   the order of a shell glob is chronological. The labels in the report are
   one-based positions in those two lists.
3. Compare. The first report is intentionally concise; it can be shared without
   exposing paths or record IDs, but it still reveals counts and backup order.
4. Check whether the newest database can be kept. If an older database is
   recommended, review missing records and changed originals/archives before
   accepting it. Database-only changes (albums, tags, edits, etc.) are not
   measured by Restore Pair and may also be lost.
5. If no single pair works, choose the adapter's optional content search.
   Immich can stage a complete mixed plan into a new scratch folder. Paperless
   can locate relocated bytes but cannot stage or restore them.
6. Rehearse using the application's normal restore steps in a separate test
   deployment. Validate records and downloaded bytes yourself. Do not replace
   a live installation based solely on a Restore Pair report.

## Forgejo LFS (experimental)

Use a trusted, stationary bare repository named `OWNER/REPO.git`, a clean
standalone SQLite Forgejo database copy, and unpacked local LFS storage roots
ordered oldest first. Git must be available. Supply the full SHA-1 commit
from an independent record and a known non-executable regular pointer path
inside that commit:

    KNOWN_COMMIT=REPLACE_WITH_INDEPENDENTLY_RECORDED_SHA1
    restore-pair forgejo-lfs --db ./forgejo.db --repo ./OWNER/REPO.git --commit "$KNOWN_COMMIT" --member path/to/file --lfs ./old-copy --lfs ./new-copy

Exit 0 means one supported registration and object agree; exit 3 means no
verified storage copy for that file; exit 2 means unusable inputs. This does
not restore Forgejo, validate a whole Git repository, or support every
database backend, LFS layout, or Gitea version. Summary output omits private
paths and identifiers; keep detailed JSON local.

## Exit codes

* **0**: the chosen pairing verified all files in scope, or an explicitly
  requested Immich mixed plan verified all originals. With `--require-newest`,
  a successful candidate must use the newest database, but the media can be
  older.
* **2**: invalid input, unsupported schema or layout, or a staging failure.
* **3**: no compatible solution under the requested checks. A Paperless
  relocation report may identify all contents while still returning 3: the
  expected restore paths have not been verified as a usable pair.

Never share a full JSON report publicly. It can include storage paths,
identifiers and file checksums. The CLI does not upload anything, connect to a
database server, execute SQL from a dump, or touch a running application's data.
Keep input and destination roots trusted and stationary. Treat staging without
a sole valid `COMPLETE.json` (and no `INCOMPLETE.json`) as incomplete.
