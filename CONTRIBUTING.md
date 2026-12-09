# Contributing to Restore Pair

Start with the synthetic demo. You do not need a running backup service, credentials, or your own files. From a checkout with Python 3.11 or later:

```sh
python demo.py
python -B -m unittest discover -v
python -B -m unittest discover -s examples/arkive_handoff -v
```

The demo should verify 1 of 3 originals in the newest combination and 3 of 3 in the recommended combination. These are fixture results, not a complete restore.

## Give independent feedback without writing code

If you already have disposable Arkive and Immich copies, the [read-only pilot](https://github.com/Foxy9795/restore-pair/issues/1) asks for versions and two yes/no outcomes. Keep backup dumps, paths, IDs, hashes of private files, and JSON reports to yourself. Please do not test on a running application or on your only backup.

## Contribute a test or fix

- For a pairing problem, build the smallest synthetic case with a known-good pair and a crossed or missing-file pair. Say which outcome you expect and why. Include an assertion that the inputs did not change.
- For support for another backup format, start with a minimal artificial sample and a link to the format documentation. Note what the parser should reject; don't broaden a format claim based on a single successful sample.
- For a false positive, prefer a regression test alongside the fix. Report the command and exit code, the Restore Pair commit or release, your app and backup-tool versions, and what you didn't test.

The [operator runbook](docs/operators.md) explains supported inputs and exit codes. Keep results narrow: file verification, app startup, and a successful recovery are separate checks.

## Add evidence for a PostgreSQL dump producer version

Use an **unmodified plain standalone `pg_dump`** from a disposable fixture
with at least one known managed original and its matching media copy. Never
use an operator's actual backup. The unit tests use deliberately small derived
SQL; a native producer sample answers a different question. Record the full
`pg_dump --version`, server version, producer options and OS when creating the
sample, not just the major version. Keep the fixtures and logs local.

From this checkout, set `RP_PLAIN_DUMP` and `RP_MEDIA_COPY` to those local inputs.
The following replays the candidate CLI without executing SQL or touching a
server. It accepts only a small, raw standalone fixture (at most 1 MiB):

```sh
python -B - <<'PY'
import gzip
import os
from pathlib import Path
import subprocess
import sys
import tempfile

dump = Path(os.environ["RP_PLAIN_DUMP"]).absolute()
media = Path(os.environ["RP_MEDIA_COPY"]).absolute()
if dump.suffix != ".sql":
    raise SystemExit("Use a small raw standalone .sql fixture")
with dump.open("rb") as handle:
    original = handle.read(1024 * 1024 + 1)
marker = b"-- PostgreSQL database dump complete"
end = original.rfind(b"\n" + marker)
if not original or len(original) > 1024 * 1024 or end < 0:
    raise SystemExit("Expected a small native standalone fixture")
with tempfile.TemporaryDirectory(prefix="restore-pair-producer-") as work:
    copies = Path(work)
    full = copies / "full.sql.gz"
    cut = copies / "marker-only.sql"
    full.write_bytes(gzip.compress(original, mtime=0))
    cut.write_bytes(original[:end + 1 + len(marker)])
    for name, source, strict, expected in (
        ("raw", dump, True, 0), ("gzip copy", full, True, 0),
        ("marker-only legacy", cut, False, 0), ("marker-only strict", cut, True, 2),
    ):
        args = [sys.executable, "-B", "-m", "restore_pair_cli", "immich",
                "--db", str(source), "--media", str(media), "--format", "json"]
        if strict:
            args.append("--strict-standalone-dump")
        result = subprocess.run(args, capture_output=True, timeout=30)
        print(f"{name}: exit {result.returncode} (expected {expected})")
        if result.returncode != expected or (
            strict and expected == 2 and b"standalone pg_dump trailer" not in result.stderr
        ):
            raise SystemExit("Unexpected result; inspect diagnostics privately")
with dump.open("rb") as handle:
    if handle.read(1024 * 1024 + 1) != original:
        raise SystemExit("Input dump changed during the check")
PY
```

Share only the producer and tool versions, exact commit, and the four exit
codes. The strict rejection tests the standalone trailer, not SQL restorability,
cluster dumps, or compatibility with other PostgreSQL versions.
