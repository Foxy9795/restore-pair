# Verification results

## Official Immich v3.4.2, end to end

The actual release image at digest `sha256:17eee2e51be12fe7c2d0bc0b5a851c5ffbdf62fca97b975373df7c5d62a13b4b` ran privately with its recommended PostgreSQL 14.19 and Valkey on loopback. A synthetic account uploaded three distinct PNGs. Immich's real database backup job created three compressed dumps. Three media snapshots were taken separately. One copied snapshot was deliberately damaged: one valid PNG was replaced with a different valid PNG, and one was removed. The source instance was unchanged.

- Restore Pair ranked nine candidate pairs and chose database 3 with media 2.
- The fresh restore of database 3 with **newest media 3** served one true original, served one different image with HTTP 200, and returned HTTP 404 for the missing image. A controller success code did not establish content integrity.
- A separate fresh restore of **database 3 and selected media 2** returned HTTP 200 and exact original bytes for all three photos.
- Both restores followed the same documented fresh PostgreSQL restore workflow and ran the same Immich version. Comparing the newest pair with the ranked pair is not a benchmark of Immich's recommended coordinated backup setup or its separate integrity report.
- Hashes of the input database dumps and original candidates were unchanged. No real user data was used.

See IMMICH-LIVE-PROOF.json for observed application outcomes, and LIVE-TEST.md for the experiment.

## Split copies, no complete pair

A follow-up derived two complementary media snapshots from the Immich experiment. No single input contained all three originals (2 of 3 and 1 of 3). The opt-in mixed planner chose known good copies for all three, using both source snapshots. The planner performed no writes; a separate test harness staged and independently verified the resulting three files in a fresh directory. A separate live test ran the actual staging command against those complementary inputs and used the result with the original database dump in a newly restored Immich instance. All three originals downloaded correctly and every input hash stayed unchanged. The harness supplied Immich's normal storage marker files separately; the planner and stager do not produce the metadata or those markers. See IMMICH-MIXED-PROOF.json and IMMICH-LIVE-STAGING.json.

## Independent format, units, and size check

- Python: 23 checks pass, including refusal when there is no complete single pair, mixed-path collisions, traversal, symlinks, staging against the wrong database, refusing to overwrite existing destinations, unsupported checksum algorithms, corrupt/missing files, and unchanged inputs.
- Native PostgreSQL 17.12 (Debian): generated three plain dump files, picked the correct pair, restored the selected dump to a fresh database, and verified all three referenced files. The integration used randomized loopback TCP with password authentication and no Unix socket.
- PostgreSQL WebAssembly: independently generated normal COPY output and loaded the selected asset rows into a new database. This is not the Immich application proof above.
- Size fixture: 25,000 asset references, 12 pairs, approximately 4.2 seconds CLI wall time on local scratch with small hardlinked files and a warm cache. The latest pair lacked 26 originals; the chosen pair verified all 25,000. This is a metadata/overhead check, not a speed claim for a photo library on a network drive.

Before a release, test an independently reported case or volunteer backup in a controlled local setting, characterize network/media throughput, and check second-app demand. The tool cannot reconstruct bytes that are absent from all backups or certify album/library metadata.

## Independent review fixes

A separate review found three false-confidence edges in the private pilot. Mixed-snapshot results now share one portable path policy with the stager (including case and file/folder collisions). A fallback reports a changed original checksum or path even when the asset UUID still exists. If publishing the stages' final marker fails, the incomplete marker stays explicitly false. The regression suite includes each case. Both live Immich scenarios were rerun successfully after the review fixes.

## Second application: official Paperless-ngx v3.5.1

Using the official release image and actual Django management code, the app ingested three generated plaintext documents with its normal consumption task. Three SQLite backups were copied via SQLite's backup API, forced to standalone journal mode, and passed SQLite integrity checks. A copied media snapshot then lost document 2 and contained incorrect bytes for document 3. The unchanged selector tested all nine combinations and recommended database 3 plus media 2.

In separate disposable copies of the application database and media folders, the actual Paperless sanity-check command reported two errors for newest/newest (one missing, one mismatched) and printed **No issues detected** for the recommended pair. The Django model verified all three original hashes from the chosen media; preflight left the backup inputs unchanged. This was an application management-CLI test, not a browser deployment, and intentionally injected faults are not a third-party field trial. Built-in checking successfully identified the failures on the restored copy; the new behavior is ranking pre-existing backups before restoring production.

See paperless-evidence/ for the exact tool outputs. Six adapter unit tests extend the 23 Immich/planning/staging tests.

A follow-up took an actual app-ingested original, renamed it in a copied media tree, and reran the detector. Two of three originals verified at their old names; the optional SHA-256 relocation plan found the exact bytes for all three. No source changed. This additional test validated the plan, not an automatically applied Paperless repair.
