"""Exercise the Arkive selector and Restore Pair CLI on synthetic copies."""

import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[1]
ASSET = "00000000-0000-4000-8000-000000000001"
MEDIA_FILE = "library/example.jpg"
ORIGINAL = b"synthetic original image bytes\n"
OLDER = b"synthetic previous image bytes\n"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def json_command(script, args, expected_exit):
    result = subprocess.run(
        [sys.executable, "-B", str(script), *args],
        capture_output=True, text=True, timeout=30, check=False,
    )
    require(
        result.returncode == expected_exit,
        f"{script.name}: expected exit {expected_exit}, got {result.returncode}",
    )
    return json.loads(result.stdout)


def make_copies(root):
    directory = root / "config/dumps"
    directory.mkdir(parents=True)
    dump = directory / "db_immich-fixture_20261209_060000.sql"
    digest = hashlib.sha1(ORIGINAL, usedforsecurity=False).hexdigest()
    dump.write_text(
        "-- PostgreSQL database dump\n"
        'COPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;\n'
        f"{ASSET}\t/data/{MEDIA_FILE}\t\\\\x{digest}\tsha1\tf\n"
        "\\.\n"
        "-- PostgreSQL database dump complete\n",
        encoding="ascii",
        newline="\n",
    )
    manifest = {
        "version": 1,
        "arkive_version": "0.7.3",
        "dumps": [{
            "file": dump.name, "container_name": "db", "db_name": "immich",
            "db_type": "postgres", "kind": "database", "compression": "none",
            "size_bytes": dump.stat().st_size, "integrity": "ok",
        }],
    }
    (directory / "arkive-dumps-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name, data in (("matching", ORIGINAL), ("mismatched", OLDER)):
        image = root / "export" / name / MEDIA_FILE
        image.parent.mkdir(parents=True)
        image.write_bytes(data)
    return dump


def fingerprints(root):
    return {
        path.relative_to(root): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*") if path.is_file()
    }


def verify_pair(root, dump, name, expected_exit):
    media = root / "export" / name
    selection = json_command(HERE / "arkive_handoff.py", [
        "--snapshot-root", str(root), "--dump-dir", "config/dumps",
        "--media-root", f"export/{name}", "--container", "db",
        "--database", "immich",
    ], expected_exit=0)
    require(selection["status"] == "selection_only", "selector did not report selection_only")
    require(selection["snapshot_binding_verified"] is False, "selector unexpectedly claimed binding")
    argv = selection["restore_pair_argv"]
    require(argv == ["restore-pair", "immich", "--db", str(dump), "--media", str(media),
                     "--format", "json"], "selector returned unexpected arguments")
    # Use the proposed arguments verbatim, substituting only the checkout's
    # equivalent Python entry point for the installed console script name.
    report = json_command(CHECKOUT / "restore_pair_cli.py", argv[1:], expected_exit)
    return report["newest_pair"], report["preferred_recovery"]["kind"]


def main():
    with TemporaryDirectory(prefix="restore-pair-arkive-demo-") as directory:
        root = Path(directory).resolve()
        dump = make_copies(root)
        before = fingerprints(root)
        try:
            for path in before:
                (root / path).chmod(stat.S_IREAD)
            matching, success = verify_pair(root, dump, "matching", 0)
            mismatched, failure = verify_pair(root, dump, "mismatched", 3)
            require((matching["verified"], matching["asset_count"], success)
                    == (1, 1, "single_pair"), "matching media did not verify")
            require((mismatched["verified"], mismatched["asset_count"], failure)
                    == (0, 1, "none"), "mismatched media was not rejected")
            require(mismatched["problems"].get(ASSET) == "checksum mismatch",
                    "expected a checksum mismatch for the same media path")
        finally:
            # Windows needs the read-only attribute cleared before cleanup.
            for path in before:
                if (root / path).is_file():
                    (root / path).chmod(stat.S_IREAD | stat.S_IWRITE)
            require(fingerprints(root) == before, "input file bytes or file set changed")
    print("Selector: selection only; no snapshot binding verified.")
    print("Same dump, matching media: 1/1 verified (Restore Pair exit 0).")
    print("Same dump, mismatched bytes at the same path: 0/1 verified (exit 3).")
    print("All synthetic input bytes unchanged; temporary inputs removed.")
    print("Synthetic demo only; no native restore or independent adoption demonstrated.")


if __name__ == "__main__":
    main()
