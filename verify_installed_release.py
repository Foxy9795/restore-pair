"""Test a wheel-installed Restore Pair CLI from a directory outside the source."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def dump(path, records):
    header = ('-- PostgreSQL database dump\n'
              'COPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;\n')
    rows = ''.join(f'00000000-0000-4000-8000-{record_id:012d}\tlibrary/{name}\t\\\\x'
                   f'{hashlib.sha1(data).hexdigest()}\tsha1\tf\n'
                   for record_id, name, data in records)
    path.write_bytes(gzip.compress((header + rows + '\\.\n-- PostgreSQL database dump complete\n').encode(), mtime=0))
    return path


def media(path, originals):
    library = path / "library"
    library.mkdir(parents=True)
    for name, data in originals.items():
        (library / name).write_bytes(data)
    return path


def verify(cli, expected_version):
    assert importlib.metadata.version("restore-pair") == expected_version
    with TemporaryDirectory(prefix="restore-pair-release-") as temp:
        root = Path(temp)
        run_dir = root / "empty"
        run_dir.mkdir()

        def run(args, expected=0):
            child = subprocess.run([str(cli), *args], cwd=run_dir, text=True, capture_output=True, timeout=30)
            assert child.returncode == expected, (args, child.returncode, child.stdout, child.stderr)
            assert not child.stderr, child.stderr
            return child.stdout

        assert run(["--version"]).strip() == f"restore-pair {expected_version}"
        demo = json.loads(run(["demo", "--format", "json"]))
        assert demo["newest_pair"]["verified"] == 1
        choice = demo["recommendation"]
        assert (choice["db"], choice["media"], choice["verified"]) == (3, 2, 3), choice
        assert "Synthetic demo only" in run(["demo"])
        print(f"Installed {expected_version}: demo detects 1/3 and selects 3/3")

        old_db = dump(root / "early.sql.gz", [(1, "shared.jpg", b"shared"), (3, "deleted.jpg", b"removed")])
        latest_db = dump(root / "current.sql.gz", [(1, "shared.jpg", b"shared"), (2, "recent.jpg", b"recent")])
        old = media(root / "early", {"shared.jpg": b"shared", "deleted.jpg": b"removed"})
        bad = media(root / "incomplete-copy", {"shared.jpg": b"shared", "recent.jpg": b"r\0\0\0\0t"})
        clean = media(root / "clean-retry", {"shared.jpg": b"shared", "recent.jpg": b"recent"})

        assert (bad / "library/recent.jpg").stat().st_size == (clean / "library/recent.jpg").stat().st_size

        def contents():
            return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

        original = contents()
        options = ["immich", "--format", "json", "--plan-mixed", "--db", str(old_db), "--db",
                   str(latest_db), "--media", str(old), "--media"]
        for label, newest, extra, code, pick, count in (
            ("incomplete copy", bad, [], 0, {"kind": "older_database", "db": 1, "media": 1}, 1),
            ("incomplete copy, require newest", bad, ["--require-newest"], 3, {"kind": "none"}, 1),
            ("clean retry of same newest backup", clean, ["--require-newest"], 0,
             {"kind": "single_pair", "db": 2, "media": 2}, 2),
        ):
            result = json.loads(run([*options, str(newest), *extra], code))
            assert result["preferred_recovery"] == pick, result["preferred_recovery"]
            assert result["newest_pair"]["verified"] == count
            print(f"{label}: exit {code}, {pick['kind']}, {count}/2 verified")
        assert contents() == original
        assert not list(run_dir.iterdir())
        print("Inputs stayed byte-identical; no restore was staged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version", required=True)
    args = parser.parse_args()
    scripts = Path(sys.executable).parent
    executable = scripts / ("restore-pair.exe" if sys.platform == "win32" else "restore-pair")
    verify(executable.resolve(), args.expected_version)
