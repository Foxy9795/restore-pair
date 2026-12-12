# Check one Paperless SQLite backup against a pinned checkpoint (preview)

This verifies **one deliberately selected generation**. It is not a way to
find the newest recovery or to repair a failed one.

1. Quiesce every Paperless writer, including workers and import/API activity,
   or use a verified equivalent that coordinates the database and media. From
   the live source, record the catalog count and SHA-256 of sorted unique
   positive integer document IDs (canonical base-10 ASCII, each followed by a
   single LF) and produce a detached database with SQLite's Online Backup API.
   Record the IDs and create the backup from the same pinned read snapshot.
   Stage the matching media while writes are still quiesced. Do not take a
   main-file-only copy of a WAL database. A live DB or database with visible
   SQLite sidecars is not supported by the verifier.
2. Compute the SHA-256 of the **source-produced detached** DB before backup
   and archive that immutable stage with Restic. Record the **full** Restic
   snapshot ID of that successful backup. Create a JSON receipt with exactly
   these keys: `schema` (integer 1), `restic_snapshot_id` (full 64 hex chars),
   `database_sha256` (64 hex chars), `document_count` (positive integer),
   `document_ids_sha256` (64 hex chars). Empty catalogs are not supported.
   Put the exact receipt bytes (maximum 4096 bytes) in your operator records.
   Hash the receipt bytes and preserve the resulting SHA-256 independently of
   the backup repository (for example an access-controlled, append-only
   operations log associated with this checkpoint). The pin is your trust
   root: copying it from the restore or hashing the just-recovered receipt
   now defeats the check. A SHA-256 hash by itself is not a signature.
3. Retrieve the receipt and its authentic pin through that independent
   record. Use native Restic to restore the full ID from the intended
   repository to a fresh target, with `--verify`; not `latest`, a partial ID,
   another snapshot's directory, a DB-only include, or a mixture of snapshots.
   Keep the extracted DB and media stationary and read-only to all other
   processes during checks. The verifier checks the database file identity,
   size, modification/change timestamps, and sidecar absence before hashing,
   after hashing, and after the media check. It also rehashes the database
   after the media check, which costs a second full read of the database but
   can detect changed bytes on filesystems where the stat fields stay the same.
   These checks can detect ordinary changes
   and replacements; it does not lock inputs, pin a filesystem snapshot, or
   protect against hostile concurrent writers. Media inputs must also remain
   stationary; their provenance is the operator's responsibility.

       restic restore "$full_snapshot_id" --target "$empty_target" --verify
       restore-pair paperless --checkpoint-receipt "$trusted_receipt" \
         --checkpoint-sha256 "$independent_pin" --restic-snapshot-id "$full_snapshot_id" \
         --db "$restored_db" --media "$restored_media"

A mismatch exits 3 with no recommendation or fallback. A malformed receipt or
a visible SQLite sidecar exits 2. A matched checkpoint still requires every
original and referenced archive file to pass the usual content checks; a
missing or bad file exits 3. There is no automatic recovery. If a different
generation is needed, obtain its own **pre-existing** trusted receipt/pin
and explicitly restore that ID. Never change expected IDs, hash, or snapshot
ID to get a candidate to pass. Without an independent contemporaneous
checkpoint, run the legacy compatibility check and label the result unproven
as a generation.

Restore Pair compares the supplied ID; it does not speak to Restic or derive
snapshot provenance from a directory. It verifies the exact SQLite bytes
bound by your receipt, not the completeness or meaning of all application
metadata (nor database-to-media capture coordination). Matching file bytes
does not attest the completeness of the media tree, capture wall-clock time,
host identity, or configuration/secrets. Rehearse the native Paperless
restore. No chronology is inferred and repeated IDs do not imply freshness.
