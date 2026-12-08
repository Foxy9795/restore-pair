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

## Retry a suspect copy before selecting an older database

If the newest pair reads as missing or mismatched, first determine whether the
backup itself or your local extraction or transfer is incomplete. Equal byte
counts alone do not verify a file's content. Do not modify the suspect copy or
the original backup.

1. Run a strict check that cannot silently fall back to an older database:

       restore-pair immich --db early.sql.gz --db current.sql.gz --media ./early-copy --media ./suspect-copy --plan-mixed --require-newest

2. If the newest data is still unverified and the source backup is accessible,
   retry fetching or extracting the **same** newest backup into a new scratch
   directory. Do not overwrite the first copy; check free disk space and
   wait for the extraction to finish. Rerun the same command, replacing
   `./suspect-copy` with the fresh copy. Keep the database inputs and oldest-first
   order the same so the comparison is meaningful.
3. If the retry works, verify the selected pair using the application's native
   restore in a separate deployment. If it does not work, compare other
   snapshots, review any mixed plan, and consider older data only after
   recording what may be lost. Keep strict mode enabled until you explicitly
   accept a downgrade.

The controlled Immich test uses a same-length bad copy: strict mode exits 3
with 1 of 2 originals verified; a clean retry of the same newest backup exits 0
with 2 of 2. This is a test fixture, not evidence that a real missing backup can
always be repaired. Paperless users can use the same comparison with the
`paperless` adapter, without `--plan-mixed`.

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
