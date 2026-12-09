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
