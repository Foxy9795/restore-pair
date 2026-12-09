# Restore Rehearsal

A backup job can finish successfully and still leave an unusable database. Restore Rehearsal turns a standalone SQLite backup into a throwaway database, reopens the restored file, and checks both SQLite integrity and assumptions such as "orders still has at least 30 rows."

## Try the safe demo

Use Python 3.10+ with SQLite 3.37+ (check with `python -c "import sqlite3; print(sqlite3.sqlite_version)"`). No additional packages or network access are needed.

```sh
python examples/make_demo.py demo.sqlite
python restore_rehearsal.py demo.sqlite --min-rows orders=2 --json
python restore_rehearsal.py demo.sqlite --min-rows orders=3 --json
```

The first rehearsal passes. The second restores the same file but exits 1 because the restored order count is below the declared minimum. An assertion with `=0` only checks table presence. Add one assertion per essential table using repeated `--min-rows`.


## Find the newest usable recovery candidate

A sound database can still be the wrong recovery point. Rehearse candidates in your chosen order using a shared recovery contract:

```sh
python examples/make_series_demo.py demo-backups
python recover_series.py examples/recovery_contract.json demo-backups/latest.sqlite demo-backups/previous.sqlite --json
```

The demo creates a **new** directory with two structurally valid backups. The latest has only one order; the contract requires two. The receipt selects the previous backup (candidate 2) and the command exits **1**, so automation cannot mistake fallback recovery for a healthy newest backup. Reverse the candidate order to see exit **0**. Run with only the latest file to see exit **2**.

The tool rehearses **all** supplied candidates one at a time and chooses the first that passes. It does not write to any candidate, infer order, or perform a production restore. The JSON receipt links each result to the contract digest and, when available, the backup digest. Use the [recovery runbook](docs/recovery-runbook.md) to set thresholds, capture a receipt, and act on the result.


## Rehearse a real backup

1. Obtain a **closed, standalone, rollback-journal SQLite backup**, not a database currently used by an application. Use the app's supported backup/export feature; don't copy a live database or strip its WAL/journal files. Restore Rehearsal rejects visible SQLite sidecars and WAL-format headers.
2. Use a trusted backup file and a local temporary filesystem with space for at least twice the size of the source (one staging copy and one restored database). Set `TMPDIR` or `TEMP` before starting if your system needs a different temporary directory.
3. Run with known recovery thresholds. The source is only read as bytes, checks run against the disposable restored file, and the disposable files are removed after the run. Keep the optional JSON report separately from the source as rehearsal evidence.

A successful report includes the source SHA-256 and size, restored size, engine version, elapsed time, integrity and foreign-key results, a nonempty regular-table schema check, and your requested table checks. Minimum counts stop once the threshold is reached; results are lower bounds, not business data exports. The report contains the assertion table names, so review it before sharing.

| Exit | Meaning |
| --- | --- |
| 0 | Restore and checks passed |
| 1 | Restore failed, backup was corrupt, or a check did not pass |
| 2 | Invalid invocation, unsupported input, or workspace error |

Defaults: 1,024 MiB file limit and 120-second cooperative budget. Override with `--max-mib` (1–1,048,576 MiB) and `--timeout` (1–86,400 seconds). These aren't OS-enforced budgets; blocked I/O and cleanup can run longer. The input should be kept stable for the duration of the run.

## What a pass does not prove

This does not certify a production recovery: it does not decrypt archives, test your application, check that the backup is recent, or reconstruct files missing from an export. Choose thresholds based on what the application must recover. Only ordinary SQLite tables in the main database are eligible for row assertions. Views, virtual/shadow tables, SQL dumps, non-SQLite formats, and run commands from the backup are not supported. Temporary copies are cleaned up on normal exits, but may remain after a forced stop; ordinary deletion is not secure erasure. Use a trusted encrypted scratch disk for sensitive backups. This tool is not a security sandbox for untrusted database files.

## Tests

```sh
python -m unittest discover -s tests -v
```

MIT licensed.

#### Optional version 2 integer-key witnesses

A row count alone can pass on a stale backup when rows were replaced.
A version 2 series contract keeps the same minimum-row checks and adds
exact existence checks for independently known integer keys:

```json
{"version": 2, "min_rows": {"orders": 1},
 "required_integer_keys": {"orders": {"column": "id", "values": [42]}}}
```

Record the canary ID independently from the backup under test. Use an
ordinary table in the main database with the exact named INTEGER PRIMARY
KEY alias of SQLite's rowid. Composite or separately indexed primary keys,
views, virtual tables, and WITHOUT ROWID tables do not qualify. There are
at most 100 distinct values across all table checks, with signed 64-bit
integers only. Unsupported schemas or missing keys fail the candidate.
No witness values or row contents are emitted. Keep the contract private:
the receipt's contract SHA-256 is a binding, not protection against guessing
a low-entropy key. A match proves only existence of these selected keys,
not row contents, snapshot freshness, or a complete application restore.
