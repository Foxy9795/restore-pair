"""Offline contributor tests for the read-only Arkive handoff example."""

import contextlib
import copy
import gzip
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import arkive_handoff as handoff


class HandoffTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="arkive-handoff-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve(strict=True)
        self.dumps = self.root / "config/dumps"
        self.dumps.mkdir(parents=True)
        self.media = self.root / "export/photos"
        (self.media / "library").mkdir(parents=True)
        (self.media / "library/example.jpg").write_bytes(b"synthetic bytes")
        self.filename = "db_immich-12345678_20261209_060000.sql"
        self.dump_file = self.dumps / self.filename
        # This selector tests size and metadata, not the contents of the SQL.
        self.sql = b"-- PostgreSQL database dump\n-- fixture, never executed\n"
        self.dump_file.write_bytes(self.sql)
        self.manifest = self.dumps / handoff.M
        self.doc = {"version": 1, "generated_at": "2026-12-09T06:01:00Z",
                    "arkive_version": "0.7.3", "dumps": [self.entry(self.dump_file)]}
        self.save()
        self.args = {"dump_dir": "config/dumps", "media_root": "export/photos",
                     "container": "db", "database": "immich"}

    def entry(self, path, **overrides):
        result = {"file": path.name, "container_name": "db", "image": "postgres:16",
                  "db_type": "postgres", "db_name": "immich", "host_path": "/not-used",
                  "kind": "database", "compression": "gzip" if path.name.endswith(".gz") else "none",
                  "size_bytes": path.stat().st_size, "created_at": "2026-12-09T06:00:00Z",
                  "integrity": "ok"}
        return {**result, **overrides}

    def save(self):
        self.manifest.write_text(json.dumps(self.doc), encoding="utf-8")

    def select(self, **overrides):
        return handoff.select(self.root, **(self.args | overrides))

    def hashes(self):
        return {p.relative_to(self.root): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob("*") if p.is_file()}

    def test_unique_plain_is_local_selection_not_verification(self):
        before = self.hashes()
        result = self.select()
        self.assertEqual(result["status"], "selection_only")
        self.assertIs(result["snapshot_binding_verified"], False)
        self.assertEqual(result["media_role_directories"], ["library"])
        self.assertEqual(result["restore_pair_argv"], [
            "restore-pair", "immich", "--db", str(self.dump_file),
            "--media", str(self.media), "--format", "json",
        ])
        self.assertEqual(before, self.hashes())

    def test_history_is_ambiguous_unless_exact_dump_named(self):
        older = self.dumps / "db_immich-12345678_20261209_040000.sql.gz"
        older.write_bytes(gzip.compress(self.sql, mtime=0))
        self.doc["dumps"].append(self.entry(older))
        self.save()
        with self.assertRaisesRegex(ValueError, "no unique"):
            self.select()
        self.assertEqual(self.select(dump=older.name)["restore_pair_argv"][3], str(older))
        self.assertEqual(self.select(dump=self.filename)["restore_pair_argv"][3], str(self.dump_file))

    def test_globals_alone_not_a_database(self):
        self.doc["dumps"][0]["kind"] = "globals"
        self.save()
        with self.assertRaisesRegex(ValueError, "no unique"):
            self.select()

    def test_wrong_database_container_refused(self):
        with self.assertRaisesRegex(ValueError, "no unique"):
            self.select(container="immich-server")

    def test_duplicate_refused_even_with_explicit_filename(self):
        self.doc["dumps"].append(copy.deepcopy(self.doc["dumps"][0]))
        self.save()
        with self.assertRaisesRegex(ValueError, "duplicate filename"):
            self.select(dump=self.filename)

    def test_selected_dump_missing(self):
        self.dump_file.unlink()
        with self.assertRaises(FileNotFoundError):
            self.select()

    def test_selected_dump_size_mismatch(self):
        self.dump_file.write_bytes(self.sql + b"\n")
        with self.assertRaisesRegex(ValueError, "size"):
            self.select()

    def test_invalid_compression_or_integrity(self):
        e = self.doc["dumps"][0]
        for field, value in (("compression", "gzip"), ("integrity", "failed")):
            with self.subTest(field=field):
                old = e[field]
                e[field] = value
                self.save()
                with self.assertRaisesRegex(ValueError, "compression metadata or failed"):
                    self.select()
                e[field] = old

    def test_media_wrapper_is_not_a_role_root(self):
        with self.assertRaisesRegex(ValueError, "directly contain"):
            self.select(media_root="export")

    def test_manifest_version_and_writer_version_exact(self):
        for field, value in (("version", True), ("arkive_version", "0.7.4")):
            with self.subTest(field=field):
                old = self.doc[field]
                self.doc[field] = value
                self.save()
                with self.assertRaisesRegex(ValueError, "manifest version"):
                    self.select()
                self.doc[field] = old

    def test_cli_reports_status_and_exit_code(self):
        args = ["--snapshot-root", str(self.root), "--dump-dir", "config/dumps",
                "--media-root", "export/photos", "--container", "db", "--database", "immich"]
        success = io.StringIO()
        with contextlib.redirect_stdout(success):
            self.assertEqual(handoff.main(args), 0)
        self.assertEqual(json.loads(success.getvalue())["status"], "selection_only")
        self.manifest.unlink()
        refusal = io.StringIO()
        with contextlib.redirect_stdout(refusal):
            self.assertEqual(handoff.main(args), 2)
        self.assertEqual(json.loads(refusal.getvalue())["status"], "no_selection")
        self.assertNotIn(str(self.root), refusal.getvalue())


if __name__ == "__main__":
    unittest.main()
