"""Exercise the public user entry point against fresh, synthetic backup copies."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from test_restore_pair import make_dump

CLI = Path(__file__).with_name("restore_pair_cli.py")


class PreviewCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="restore-pair-cli-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, command, dbs, media, *options):
        cmd = [sys.executable, str(CLI), command, *options]
        for db in dbs:
            cmd.extend(("--db", str(db)))
        for root in media:
            cmd.extend(("--media", str(root)))
        return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=15)

    def snapshot(self, name, items):
        root = self.root / name
        for path, data in items.items():
            dest = root / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return root

    def test_summary_keeps_paths_and_ids_private_and_flags_older_db(self):
        name = "library/PERSONAL.jpg"
        previous = make_dump(self.root / "OLD.sql", [(341, name, b"old", "sha1")])
        latest = make_dump(self.root / "NEW.sql", [(341, name, b"new", "sha1")])
        root = self.snapshot("PRIVATE-MEDIA", {name: b"old"})
        p = self.cli("immich", [previous, latest], [root])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Recommended pair: database 1, media 1", p.stdout)
        self.assertIn("changed original checksums: 1", p.stdout)
        for sensitive in (name, str(self.root), "000000000341"):
            self.assertNotIn(sensitive, p.stdout)
        strict = self.cli("immich", [previous, latest], [root], "--require-newest")
        self.assertEqual(strict.returncode, 3, strict.stderr)
        detailed = self.cli("immich", [previous, latest], [root], "--format", "json")
        self.assertEqual(len(json.loads(detailed.stdout)["recommendation"]["newest_ids_with_different_original"]), 1)

    def test_mixed_json_to_stage_end_to_end_and_inputs_unchanged(self):
        db = make_dump(self.root / "db.sql.gz",
                       [(1, "library/A", b"A", "sha1"), (2, "upload/B", b"B", "sha1")])
        first = self.snapshot("first", {"library/A": b"A"})
        last = self.snapshot("last", {"upload/B": b"B"})
        before = {p: p.read_bytes() for p in (db, first/"library/A", last/"upload/B")}
        blocked = self.cli("immich", [db], [first, last])
        self.assertEqual(blocked.returncode, 3, blocked.stderr)
        checked = self.cli("immich", [db], [first, last], "--plan-mixed", "--format", "json", "--require-newest")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        plan = self.root / "plan.json"
        plan.write_text(checked.stdout, encoding="utf-8")
        dest = self.root / "staged"
        staged = self.cli("stage-immich", [db], [first, last], "--plan", str(plan), "--destination", str(dest))
        self.assertEqual(staged.returncode, 0, staged.stderr)
        self.assertTrue((dest/"COMPLETE.json").exists())
        self.assertFalse((dest/"INCOMPLETE.json").exists())
        self.assertEqual((dest/"library/A").read_bytes(), b"A")
        self.assertEqual((dest/"upload/B").read_bytes(), b"B")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        repeated = self.cli("stage-immich", [db], [first, last], "--plan", str(plan), "--destination", str(dest))
        self.assertEqual(repeated.returncode, 2, repeated.stderr)

    def test_complete_split_beats_older_database_fallback(self):
        a, b = "library/old.jpg", "upload/new.jpg"
        old = make_dump(self.root/"older.sql.gz", [(1, a, b"old", "sha1")])
        new = make_dump(self.root/"latest.sql.gz", [(1, a, b"old", "sha1"), (2, b, b"new", "sha1")])
        first = self.snapshot("first", {a: b"old"})
        last = self.snapshot("last", {b: b"new"})
        summary = self.cli("immich", [old, new], [first, last], "--plan-mixed")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("Preferred recovery: keep the newest database", summary.stdout)
        self.assertIn("Older database fallback (not preferred)", summary.stdout)
        self.assertNotIn("Recommended pair:", summary.stdout)
        detailed = self.cli("immich", [old, new], [first, last], "--plan-mixed", "--require-newest", "--format", "json")
        self.assertEqual(detailed.returncode, 0, detailed.stderr)
        result = json.loads(detailed.stdout)
        self.assertEqual(result["preferred_recovery"], {"kind": "stage_newest", "db": 2})
        self.assertEqual(result["recommendation"]["db"], 1)
        strict = self.cli("immich", [old, new], [first, last], "--require-newest")
        self.assertEqual(strict.returncode, 3)
        self.assertIn("No allowed recovery under --require-newest.", strict.stdout)
        self.assertNotIn("Recommended pair:", strict.stdout)

    def test_invalid_input_details_are_private_in_summary_mode(self):
        failed = self.cli("immich", [self.root/"private-database.sql"], [self.root])
        self.assertEqual(failed.returncode, 2)
        self.assertNotIn("private-database", failed.stderr)
        self.assertFalse(failed.stdout)

    def test_corrupt_gzip_has_private_actionable_error_without_traceback(self):
        db = self.root / "private-database.sql.gz"
        # Valid gzip header followed by an invalid DEFLATE block.
        db.write_bytes(bytes.fromhex("1f8b0800000000000000070000000000000000"))
        media = self.root / "private-media"
        media.mkdir()
        for options in ((), ("--format", "json")):
            with self.subTest(options=options):
                result = self.cli("immich", [db], [media], *options)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn(str(self.root), result.stderr)
                if options:
                    self.assertIn("invalid gzip data in database backup", result.stderr)

        plan = self.root / "plan.json"
        safe_db = make_dump(self.root / "good.sql", [(1, "library/A", b"A", "sha1")])
        media = self.snapshot("good-media", {"library/A": b"A"})
        checked = self.cli("immich", [safe_db], [media], "--plan-mixed", "--format", "json")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        plan.write_text(checked.stdout, encoding="utf-8")
        dest = self.root / "staged"
        staged = self.cli("stage-immich", [db], [media], "--plan", str(plan), "--destination", str(dest))
        self.assertEqual(staged.returncode, 2, staged.stderr)
        self.assertNotIn("Traceback", staged.stderr)
        self.assertFalse(dest.exists())

    def test_paperless_fallback_discloses_same_id_new_original_and_archive(self):
        def digest(data):
            return hashlib.sha256(data).hexdigest()
        def db(name, original, data, archive, archive_data):
            target = self.root/name
            with closing(sqlite3.connect(target)) as conn:
                conn.execute("CREATE TABLE documents_document(id INTEGER PRIMARY KEY, filename TEXT, checksum TEXT,"
                             "archive_filename TEXT, archive_checksum TEXT)")
                conn.execute("INSERT INTO documents_document VALUES (310, ?, ?, ?, ?)",
                             (original, digest(data), archive, digest(archive_data) if archive_data else None))
                conn.commit()
            return target
        previous = db("old.sqlite3", "old.pdf", b"old", None, None)
        latest = db("new.sqlite3", "new.pdf", b"new", "new.pdf", b"archive")
        media = self.snapshot("media", {"documents/originals/old.pdf": b"old"})
        checked = self.cli("paperless", [previous, latest], [media], "--format", "json", "--require-newest")
        self.assertEqual(checked.returncode, 3, checked.stderr)
        selected = json.loads(checked.stdout)["recommendation"]
        self.assertEqual(selected["newer_ids_absent"], [])
        for field in ("original", "archive", "path"):
            self.assertEqual(selected[f"newest_ids_with_different_{field}"], [310])
        summary = self.cli("paperless", [previous, latest], [media])
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("changed archive checksums: 1", summary.stdout)
        self.assertNotIn("new.pdf", summary.stdout)

    def test_paperless_relocated_bytes_are_not_treated_as_a_compatible_pair(self):
        db = self.root/"docs.sqlite3"
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("CREATE TABLE documents_document(id INTEGER PRIMARY KEY, filename TEXT, checksum TEXT,"
                         "archive_filename TEXT, archive_checksum TEXT)")
            conn.execute("INSERT INTO documents_document VALUES (1, ?, ?, NULL, NULL)",
                         ("expected.pdf", hashlib.sha256(b"bytes").hexdigest()))
            conn.commit()
        root = self.snapshot("media", {"documents/originals/relocated.pdf": b"bytes"})
        result = self.cli("paperless", [db], [root], "--plan-relocated")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("1/1 verified (advisory only)", result.stdout)
        self.assertIn("No compatible single pair", result.stdout)


if __name__ == "__main__":
    unittest.main()
