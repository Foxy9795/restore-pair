from __future__ import annotations

from contextlib import closing
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from forgejo_lfs import check_lfs


@unittest.skipUnless(shutil.which("git"), "Git executable not available")
class ForgejoLfsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.tree = self.root / "working"
        self.repo = self.root / "tester" / "blobs.git"
        self.repo.parent.mkdir()
        self.db = self.root / "with blanks.db"
        self.raw = b"synthetic lfs bytes"
        self.oid = hashlib.sha256(self.raw).hexdigest()
        empty_config = self.root / "fixture.gitconfig"
        empty_config.write_bytes(b"")
        self.git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(empty_config))
        self.git("init", "-q", "--template=", str(self.tree), cwd=self.root)
        self.git("config", "core.autocrlf", "false")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        (self.tree / "folder").mkdir()
        self.member = "folder/my file.bin"
        (self.tree / self.member).write_bytes(
            ("version https://git-lfs.github.com/spec/v1\n"
             f"oid sha256:{self.oid}\nsize {len(self.raw)}\n").encode("ascii")
        )
        (self.tree / "plain.txt").write_text("Not LFS.\n")
        (self.tree / "large.txt").write_text("x" * 1025)
        self.git("add", ".")
        self.git("-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        self.commit = self.git("rev-parse", "HEAD")
        self.git("clone", "-q", "--bare", str(self.tree), str(self.repo))
        with closing(sqlite3.connect(self.db)) as cursor, cursor:
            cursor.executescript(
                'CREATE TABLE "user"(id INTEGER, lower_name TEXT);'
                'CREATE TABLE repository(id INTEGER, owner_id INTEGER, lower_name TEXT);'
                'CREATE TABLE lfs_meta_object(repository_id INTEGER, oid TEXT, size INTEGER);'
                "INSERT INTO user VALUES (1, 'tester');"
                "INSERT INTO repository VALUES (3, 1, 'blobs'), (4, 1, 'another');"
            )
            cursor.execute("INSERT INTO lfs_meta_object VALUES (3,?,?);", (self.oid,len(self.raw)))
        self.a = self.root / "older"
        self.b = self.root / "newer"
        self.a.mkdir()
        self.b.mkdir()

    def git(self, *args, cwd=None):
        return subprocess.check_output(
            ["git", *args], cwd=cwd or self.tree, env=self.git_env, text=True
        ).strip()

    def put(self, root, content=None):
        path = root / self.oid[:2] / self.oid[2:4] / self.oid[4:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.raw if content is None else content)
        return path

    def check(self, *, commit=None, member=None):
        return check_lfs(self.db, self.repo, [self.a, self.b], commit or self.commit, member or self.member)

    def cli(self, *extra):
        return subprocess.run(
            [sys.executable, "-m", "restore_pair_cli", "forgejo-lfs",
             "--db", str(self.db), "--repo", str(self.repo),
             "--commit", self.commit, "--member", self.member,
             "--lfs", str(self.a), "--lfs", str(self.b), *extra],
            capture_output=True, text=True,
        )

    def test_digests_and_pick_latest_compatible(self):
        self.put(self.a)
        self.put(self.b, b"x" * len(self.raw))
        rows = self.check()
        self.assertEqual(rows["recommended_storage"], 1)
        self.assertEqual([r["object"] for r in rows["snapshots"]], ["match", "object_mismatch"])
        self.put(self.b)
        self.assertEqual(self.check()["recommended_storage"], 2)
        self.put(self.b, b"x")
        self.assertEqual(self.check()["snapshots"][1]["object"], "object_mismatch")

    def test_registration_must_belong_to_repo(self):
        self.put(self.a)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE lfs_meta_object SET repository_id=4")
        rows = self.check()
        self.assertIsNone(rows["recommended_storage"])
        self.assertEqual(rows["snapshots"][0]["registration"], "missing_registration")
        self.assertEqual(rows["snapshots"][0]["object"], "match")

    def test_conflicting_or_duplicate_registration_is_not_verified(self):
        self.put(self.a)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO lfs_meta_object VALUES (3,?,?);", (self.oid,len(self.raw)))
        self.assertEqual(self.check()["snapshots"][0]["registration"], "registration_mismatch")

    def test_cli_exit_codes_and_redaction(self):
        result = self.cli()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("missing_object", result.stdout)
        self.put(self.b)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Recommended storage copy for this file: 2.", result.stdout)
        for value in [self.commit, self.oid, self.member, str(self.db), str(self.root)]:
            self.assertNotIn(value, result.stdout + result.stderr)
        Path(str(self.db) + "-wal").touch()
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(str(self.db), result.stdout + result.stderr)

    def test_unusable_or_unsupported_inputs(self):
        for member in ["../file", "plain.txt", "large.txt", "./folder/my file.bin"]:
            with self.subTest(member=member), self.assertRaises(ValueError):
                self.check(member=member)
        with self.assertRaises(ValueError):
            self.check(commit="HEAD")

    def test_symlinked_blob_is_not_consumed(self):
        path = self.put(self.a)
        external = self.root / "external"
        external.write_bytes(self.raw)
        path.unlink()
        try:
            path.symlink_to(external)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("creating symlinks requires elevated rights on this Windows host")
            raise
        with self.assertRaises(ValueError):
            self.check()
