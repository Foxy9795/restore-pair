"""Offline contributor tests for the read-only Arkive handoff example."""

import contextlib
import copy
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

import arkive_handoff as handoff
from examples.arkive_handoff import demo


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

    def test_cli_distinguishes_old_manifest_from_retained_dump(self):
        # Model two already unpacked manifests around one unchanged dump.
        # Arkive 0.7.3 carries entries from the previous manifest forward.
        self.doc["arkive_version"] = "0.7.2"
        self.save()
        args = ["--snapshot-root", str(self.root), "--dump-dir", "config/dumps",
                "--media-root", "export/photos", "--container", "db", "--database", "immich",
                "--dump", self.filename]

        def run_selector():
            before = self.hashes()
            result = subprocess.run(
                [sys.executable, "-B", str(Path(handoff.__file__).resolve()), *args],
                capture_output=True, encoding="utf-8", check=False, timeout=30,
            )
            self.assertEqual(before, self.hashes())
            return result.returncode, json.loads(result.stdout)

        old_code, old_receipt = run_selector()
        self.assertEqual(old_code, 2)
        self.assertEqual(old_receipt["status"], "no_selection")
        self.assertIn("only Arkive 0.7.3 manifest version 1", old_receipt["reason"])
        self.assertNotIn("restore_pair_argv", old_receipt)

        old_entry = copy.deepcopy(self.doc["dumps"][0])
        old_dump_hash = self.hashes()[self.dump_file.relative_to(self.root)]
        self.doc = {**self.doc, "arkive_version": "0.7.3",
                    "generated_at": "2026-12-11T08:00:00Z"}
        self.save()
        new_code, new_receipt = run_selector()
        self.assertEqual(new_code, 0)
        self.assertEqual(new_receipt["status"], "selection_only")
        self.assertIs(new_receipt["snapshot_binding_verified"], False)
        self.assertEqual(new_receipt["restore_pair_argv"][3], str(self.dump_file))
        self.assertEqual(self.doc["dumps"][0], old_entry)
        self.assertEqual(self.hashes()[self.dump_file.relative_to(self.root)], old_dump_hash)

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


class ReadmeHandoffTests(unittest.TestCase):
    def test_pinned_checkout_recipe_verifies_only_selected_disposable_pair(self):
        here = Path(__file__).resolve().parent
        checkout = here.parents[1]
        blocks = re.findall(
            r"^```python[ \t]*\n(.*?)^```[ \t]*$",
            (here / "README.md").read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL,
        )
        self.assertEqual(len(blocks), 1, "Expected one Arkive handoff Python recipe")
        with tempfile.TemporaryDirectory(prefix="arkive readme test ") as folder:
            scratch = Path(folder).resolve()
            copies = scratch / "backup copies"
            dump = demo.make_copies(copies)
            before = demo.fingerprints(copies)
            snippet = scratch / "documented recipe.py"
            snippet.write_text(blocks[0], encoding="utf-8")
            receipt_file = scratch / "selector receipt.json"
            empty_path = scratch / "empty path"
            empty_path.mkdir()
            env = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith("PYTHON") and key.upper() != "PATH"}
            env.update(PATH=str(empty_path), PYTHONUTF8="1")
            self.assertIsNone(shutil.which("restore-pair", path=env["PATH"]))

            class CaptureVenv(venv.EnvBuilder):
                def post_setup(self, context):
                    self.interpreter = context.env_exec_cmd

            builder = CaptureVenv(with_pip=False, system_site_packages=False)
            builder.create(scratch / "checkout only venv")

            def run_python(script, *args, stdin="", cwd=checkout):
                return subprocess.run(
                    [builder.interpreter, "-B", str(script), *args], cwd=cwd,
                    env=env, input=stdin, capture_output=True, encoding="utf-8",
                    shell=False, timeout=30, check=False,
                )

            # This would find a globally/CI-installed package if the environment leaked it.
            uninstalled = run_python(
                "-c", "from importlib.util import find_spec; "
                "raise SystemExit(find_spec('restore_pair_cli') is not None)",
                cwd=scratch,
            )
            self.assertEqual(uninstalled.returncode, 0, uninstalled.stderr)

            for media_name, status, verified in (("matching", 0, 1), ("mismatched", 3, 0)):
                with self.subTest(media=media_name):
                    media_relative = "export/" + media_name
                    selection = run_python(
                        here / "arkive_handoff.py", "--snapshot-root", str(copies),
                        "--dump-dir", "config/dumps", "--media-root", media_relative,
                        "--container", "db", "--database", "immich",
                    )
                    self.assertEqual(selection.returncode, 0, selection.stderr)
                    receipt = json.loads(selection.stdout)
                    self.assertEqual(receipt["status"], "selection_only")
                    receipt_file.write_text(selection.stdout, encoding="utf-8")
                    stdin = "\n".join(map(str, (receipt_file, dump, copies / media_relative))) + "\n"
                    result = run_python(snippet, stdin=stdin)
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["newest_pair"]["verified"], verified)

                    receipt["restore_pair_argv"].append("--unexpected")
                    receipt_file.write_text(json.dumps(receipt), encoding="utf-8")
                    refused = run_python(snippet, stdin=stdin)
                    self.assertEqual(refused.returncode, 1, refused.stderr)
                    self.assertEqual(refused.stdout, "")
                    self.assertIn("Proposed argv does not match", refused.stderr)
                    self.assertNotIn(str(copies), refused.stderr)

            self.assertEqual(demo.fingerprints(copies), before)


if __name__ == "__main__":
    unittest.main()
