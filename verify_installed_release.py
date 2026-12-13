"""Test a wheel-installed Restore Pair CLI from a directory outside the source."""
from __future__ import annotations

import argparse
from contextlib import closing
import gzip
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import sqlite3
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


def verify_forgejo(root, run):
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git is required to verify the installed Forgejo command")

    empty_config = root / "fixture.gitconfig"
    empty_config.write_bytes(b"")
    git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(empty_config))

    def git_run(*args, cwd=root):
        child = subprocess.run(
            [git, *args], cwd=cwd, env=git_env, capture_output=True, text=True, timeout=30
        )
        assert child.returncode == 0, child.stderr
        return child.stdout.strip()

    work = root / "forgejo-work"
    bare = root / "fixture-owner" / "fixture-repo.git"
    bare.parent.mkdir()
    git_run("init", "-q", "--template=", str(work))
    git_run("config", "core.autocrlf", "false", cwd=work)
    content = b"release gate LFS object"
    oid = hashlib.sha256(content).hexdigest()
    member = "example.dat"
    (work / member).write_bytes(
        ("version https://git-lfs.github.com/spec/v1\n"
         f"oid sha256:{oid}\nsize {len(content)}\n").encode("ascii")
    )
    git_run("add", member, cwd=work)
    git_run("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "fixture", cwd=work)
    commit = git_run("rev-parse", "HEAD", cwd=work)
    git_run("clone", "-q", "--bare", str(work), str(bare))
    database = root / "forgejo.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.executescript(
            'CREATE TABLE "user"(id INTEGER, lower_name TEXT);'
            'CREATE TABLE repository(id INTEGER, owner_id INTEGER, lower_name TEXT);'
            'CREATE TABLE lfs_meta_object(repository_id INTEGER, oid TEXT, size INTEGER);'
            "INSERT INTO user VALUES (1, 'fixture-owner');"
            "INSERT INTO repository VALUES (3, 1, 'fixture-repo');"
        )
        connection.execute("INSERT INTO lfs_meta_object VALUES (3, ?, ?)", (oid, len(content)))
    good = root / "blob-good"
    crossed = root / "blob-crossed"
    for store, payload in ((good, content), (crossed, b"x" * len(content))):
        target = store / oid[:2] / oid[2:4] / oid[4:]
        target.parent.mkdir(parents=True)
        target.write_bytes(payload)

    def snapshot():
        return {p: p.read_bytes() for directory in (bare, good, crossed)
                for p in directory.rglob("*") if p.is_file()} | {database: database.read_bytes()}

    before = snapshot()
    args = ["forgejo-lfs", "--db", str(database), "--repo", str(bare),
            "--member", member, "--commit", commit, "--format", "json"]
    report = json.loads(run([*args, "--lfs", str(good), "--lfs", str(crossed)]))
    assert report["recommended_storage"] == 1, report
    assert [entry["object"] for entry in report["snapshots"]] == ["match", "object_mismatch"]
    report = json.loads(run([*args, "--lfs", str(crossed)], 3))
    assert report["recommended_storage"] is None, report
    assert snapshot() == before
    print("Installed Forgejo LFS: matched and same-size crossed copies distinguished; inputs unchanged")


def verify_paperless_checkpoint(root, run):
    fixture = root / "paperless-checkpoint"
    media_dir = fixture / "media"
    original = media_dir / "documents" / "originals" / "example.pdf"
    original.parent.mkdir(parents=True)
    content = b"release gate Paperless original"
    original.write_bytes(content)

    def digest(raw):
        return hashlib.sha256(raw).hexdigest()

    database = fixture / "checkpoint.sqlite"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("CREATE TABLE documents_document(id INTEGER PRIMARY KEY, filename TEXT, "
                   "checksum TEXT, archive_filename TEXT, archive_checksum TEXT, title TEXT)")
        db.execute("INSERT INTO documents_document VALUES (1, ?, ?, NULL, NULL, ?)",
                   (original.name, digest(content), "captured"))
    crossed = fixture / "crossed.sqlite"
    shutil.copyfile(database, crossed)
    with closing(sqlite3.connect(crossed)) as db, db:
        db.execute("UPDATE documents_document SET title = 'later' WHERE id = 1")

    snapshot = "3" * 64
    receipt = fixture / "checkpoint.json"
    raw = json.dumps({
        "schema": 1,
        "restic_snapshot_id": snapshot,
        "database_sha256": digest(database.read_bytes()),
        "document_count": 1,
        "document_ids_sha256": digest(b"1\n"),
    }).encode("ascii")
    receipt.write_bytes(raw)
    args = ["paperless", "--format", "json", "--media", str(media_dir)]
    pinned = ["--checkpoint-receipt", str(receipt), "--checkpoint-sha256", digest(raw),
              "--restic-snapshot-id", snapshot]
    inputs = (database, crossed, receipt, original)
    before = tuple(p.read_bytes() for p in inputs)

    def check(db, status=0):
        return json.loads(run([*args, "--db", str(db), *pinned], status))

    good = check(database)
    assert good["checkpoint"]["status"] == "match", good
    assert good["recommendation"] is not None, good
    legacy = json.loads(run([*args, "--db", str(crossed)]))
    assert legacy["recommendation"] is not None, legacy
    mismatch = check(crossed, 3)
    assert "database bytes differ" in mismatch["checkpoint"]["reason"], mismatch
    assert mismatch["recommendation"] is None, mismatch
    assert tuple(p.read_bytes() for p in inputs) == before
    original.unlink()
    missing = check(database, 3)
    assert missing["checkpoint"]["status"] == "match", missing
    assert missing["recommendation"] is None, missing
    assert tuple(p.read_bytes() for p in inputs[:-1]) == before[:-1]
    print("Installed Paperless: checkpoint matched, crossed database and missing media rejected")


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
        verify_forgejo(root, run)
        verify_paperless_checkpoint(root, run)
        assert not list(run_dir.iterdir())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version", required=True)
    args = parser.parse_args()
    scripts = Path(sys.executable).parent
    executable = scripts / ("restore-pair.exe" if sys.platform == "win32" else "restore-pair")
    verify(executable.resolve(), args.expected_version)
