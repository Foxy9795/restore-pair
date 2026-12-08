# Recovery runbook

The goal is to find out whether a complete, usable snapshot exists before a failure takes away your choices.

## Before an incident

1. **Create independent exports.** Use your application's supported SQLite backup/export method. Keep more than one generation. Store copies separately from the live service. Only stable, standalone rollback-journal files are supported. Do not remove journal/WAL files to make a copied database pass.
2. **Write down what must come back.** Put a values-safe JSON contract in version control (see [example](../examples/recovery_contract.json)). Include table names and conservative minimum row counts for a realistic backup generation. A threshold of zero asserts that a regular table exists. Use separate contracts per application or schema generation; lower thresholds intentionally, not just to turn a check green.
3. **Order the candidates deliberately.** Pass verified backup paths from the preferred candidate down to the last-resort fallback. The tool does not trust filename dates, modification times, or directory scanning. Quote paths containing spaces. Use no more than 10 candidates per run.
4. **Rehearse outside production.** Run `python recover_series.py CONTRACT PREFERRED PREVIOUS --json` in a trusted recovery environment. Capture its exit status and stdout with your job runner into a **new** receipt file outside the backup directories. Don't redirect to an existing backup path: your shell may truncate it before Python starts.
5. **Treat fallback as a problem to investigate.** Exit 0 means preferred verified; exit 1 means a fallback passed but the preferred candidate did not; exit 2 means nothing was verified or invocation/contract failed. The JSON `status` distinguishes a malformed contract from valid checks that found no candidate. Investigate what failed, even if there is a usable older copy.

## When recovery is urgent

- Use `selected_index` to locate the candidate in your supplied list. An index is 1-based; it is not a filename lookup. Map it back to the exact original path, especially if two candidates have identical basenames.
- Compare that file's current SHA-256 with its `evidence.source.sha256` in the receipt before proceeding. On PowerShell: `Get-FileHash -Algorithm SHA256 -LiteralPath 'PATH'`; on Linux: `sha256sum -- 'PATH'`. If the file changed, rehearse again.
- Restore through your application's documented process **into a separate staging environment first**. Confirm the expected recovery point, application startup, important read/write operations, and any attached files or dependencies not in SQLite.
- Never replace the only surviving copy. Production activation, backup retention, encryption, and incident communications are outside this tool's scope.

## What the receipt means

Each entry records the backup's basename, its single-rehearsal result, available size/hash evidence, and individual checks. A corrupt header or unreadable input can fail before a complete hash is recorded. `contract_sha256` hashes the exact JSON file bytes, so even whitespace updates alter that identifier. A rehearsal is a local observation, not a signed attestation or a promise that production will recover; confirm the receipt itself comes from a trusted run.

The receipt can reveal file names and assertion table names. Store it with incident evidence rather than publishing it unless you have reviewed what it contains. The disposable database is removed during normal cleanup; it is not a prepared production artifact.
