# Check an already-exported K8up Immich backup pair

If you already have separate K8up exports of an Immich PostgreSQL dump and its **managed** upload/library PVC, check that the database references match the file bytes before picking a recovery candidate. Skip this if you already have a consistent pair validated by an application-level rehearsal.

[Restic `restore --verify`](https://github.com/restic/restic/blob/v0.20.0/cmd/restic/cmd_restore.go) checks whether one restored copy matches **its own** snapshot. Restore Pair checks whether the selected Immich dump and media export match **each other**. It does not restore Immich or replace either check.

## Point at the exported PVC root

Work on owner-approved stationary scratch copies only. Use complete plain PostgreSQL COPY dumps (`.sql` or `.sql.gz`) supported by your Restore Pair version. Do not use physical PostgreSQL/WAL backups, raw data directories, custom-format dumps, or external libraries. Keep the original copies untouched.

The [K8up restore guide](https://docs.k8up.io/k8up/2.16/how-tos/restore.html) shows PVC data under `/data/<claim>`. In an existing export, locate that PVC payload and select the Immich storage root that directly contains `library/` or `upload/`. The exporter may preserve extra prefix directories. Do not pass the outer export directory merely because it contains `data/`, and do not strip directories or move media to make the check pass. Keep database and media export IDs and chronological ordering from the owner’s handoff; do not infer a match from path names or timestamps alone.

For example, set these paths to your existing exports, ordered oldest to newest (tested Restore Pair release: [v0.2.0](https://github.com/Foxy9795/restore-pair/releases/tag/v0.2.0)):

```sh
restore-pair immich --require-newest \
  --db ./database-A.sql.gz --db ./database-B.sql.gz \
  --media ./export-A/data/immich-library \
  --media ./export-B/data/immich-library
```

If only older media remains, omit the missing media argument rather than pointing at an empty directory. With `--require-newest`, exit 3 means no verified pairing meets the newest-database requirement. The report can still show an older consistent pair as a diagnostic; that is not acceptance. Without the flag, an older matching database can be recommended and exit 0. Review what the newer database contains before considering a fallback; a retained pair can still omit newer assets or database-only changes. Exit 2 indicates unusable inputs. Exit 0 covers only supported managed original references and does not certify a usable deployment.

## What the offline checks showed

With four synthetic Restic snapshots, all four native restore-verification checks passed, but Restore Pair accepted only the two matching database/media pairs. The nested-root and asymmetric-retention checks used synthetic exports. In the nested-root control, pointing at the outer directory reported a missing original even though the file was present beneath it. No K8up operator, live cluster, real backup, or application recovery was tested. This guide does not access a cluster, repository backend, or credentials. Keep reports private.
