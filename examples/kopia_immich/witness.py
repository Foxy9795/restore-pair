"""Compare Kopia integrity with Restore Pair on entirely invented data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(argv, env, cwd, expected=0):
    result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True,
                            text=True, check=False, timeout=60)
    if result.returncode != expected:
        raise RuntimeError(
            f"{argv[1:3]}: expected exit {expected}, got {result.returncode}\n"
            f"{result.stdout}{result.stderr}"
        )
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kopia", type=lambda value: Path(value).resolve(strict=True),
                        help="path to an existing trusted Kopia executable")
    args = parser.parse_args()
    checkout = Path(__file__).resolve().parents[2]
    original = b"synthetic media original"
    asset = "00000000-0000-4000-8000-000000000001"
    row = "\t".join((asset, "library/photo.jpg", "\\\\x" + hashlib.sha1(original).hexdigest(), "sha1", "f"))
    dump = "\n".join((
        "-- PostgreSQL database dump",
        'COPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;',
        row, "\\.", "--", "-- PostgreSQL database dump complete", "--", "",
    )).encode()
    with tempfile.TemporaryDirectory(prefix="restore-pair-kopia-") as work:
        root = Path(work)
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("KOPIA_"):
                env.pop(key)
        env.update(KOPIA_PASSWORD="disposable-witness-fixture",
                   XDG_CONFIG_HOME=str(root / "config"),
                   XDG_CACHE_HOME=str(root / "cache"),
                   PYTHONPATH=str(checkout))
        kopia = [str(args.kopia), f"--config-file={root / 'repository.config'}",
                 f"--log-dir={root / 'logs'}", "--no-persist-credentials"]
        print(run([*kopia, "--version"], env, root).strip())
        run([*kopia, "repository", "create", "filesystem", "--path", str(root / "repo"),
             "--cache-directory", str(root / "cache"), "--no-check-for-updates"], env, root)

        for name, media, expected, count in (
            ("coherent", original, 0, 1),
            ("mismatch", b"different synthetic media", 3, 0),
        ):
            source, export = root / name, root / f"export-{name}"
            for relative, content in (("library/photo.jpg", media), ("database-backup/dump.sql", dump)):
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            snap = json.loads(run([*kopia, "snapshot", "create", str(source), "--json"], env, root))
            if snap["rootEntry"]["summ"]["numFailed"] or snap["rootEntry"]["summ"]["files"] != 2:
                raise RuntimeError("Kopia did not snapshot exactly two files")
            run([*kopia, "snapshot", "verify", snap["id"], "--verify-files-percent=100",
                 "--file-parallelism=1"], env, root)
            run([*kopia, "snapshot", "restore", snap["rootEntry"]["obj"], str(export),
                 "--no-ignore-permission-errors"], env, root)
            if (export / "library/photo.jpg").read_bytes() != media or (
                    export / "database-backup/dump.sql").read_bytes() != dump:
                raise RuntimeError("Kopia export does not match its source bytes")

            report = json.loads(run(
                [sys.executable, "-B", "-m", "restore_pair_cli", "immich",
                 "--db", str(export / "database-backup/dump.sql"), "--media", str(export),
                 "--format", "json"], env, root, expected))
            pair = report["newest_pair"]
            problems = {} if count else {asset: "checksum mismatch"}
            if pair["asset_count"] != 1 or pair["verified"] != count or pair["problems"] != problems:
                raise RuntimeError(f"unexpected Restore Pair result: {pair!r}")
            if (report["recommendation"] is not None) != bool(count):
                raise RuntimeError("unexpected Restore Pair recommendation")
            print(f"{name}: Kopia verify=0, restore=0; Restore Pair={expected}, verified={count}/1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
