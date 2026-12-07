import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "restore_rehearsal.py"


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.scratch = self.folder / "scratch"
        self.scratch.mkdir()
        self.backup = self.folder / "backup.sqlite"
        self.make("""
            CREATE TABLE customers(id INTEGER PRIMARY KEY);
            CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id));
            INSERT INTO customers VALUES (1);
            INSERT INTO orders VALUES (100,1), (101,1);
            CREATE VIEW order_view AS SELECT id FROM orders;
            CREATE TABLE "Odd""Name; test" (id INTEGER);
            INSERT INTO "Odd""Name; test" VALUES (1);
        """)

    def make(self, sql, path=None):
        conn = sqlite3.connect(path or self.backup)
        try:
            conn.executescript(sql)
        finally:
            conn.close()

    def cli(self, *args, file=None, mode="--json"):
        return subprocess.run(
            [sys.executable, "-B", str(CLI), str(file or self.backup), mode, *args],
            capture_output=True, text=True, timeout=15,
            env={**os.environ, "TMP": str(self.scratch), "TEMP": str(self.scratch),
                 "TMPDIR": str(self.scratch)},
        )

    def run_report(self, *args, file=None, code=0):
        result = self.cli(*args, file=file)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertEqual(list(self.scratch.iterdir()), [], "temporary work was not cleaned")
        return json.loads(result.stdout)

    def test_evidence_and_source_untouched(self):
        before = self.backup.read_bytes()
        report = self.run_report("--min-rows", "orders=2", "--min-rows", "customers=1")
        self.assertEqual(before, self.backup.read_bytes())
        self.assertEqual(report["source"], {"bytes": len(before), "sha256": hashlib.sha256(before).hexdigest()})
        self.assertGreaterEqual(report["restored_bytes"], 100)
        self.assertEqual([r["check"] for r in report["checks"]],
                         ["integrity", "foreign_keys", "schema", "minimum_rows", "minimum_rows"])

    def test_business_check_fails_on_missing_case_and_too_few_rows(self):
        r = self.run_report("--min-rows", "orders=3", "--min-rows", "Orders=0", code=1)
        self.assertEqual(r["checks"][-2]["observed_at_least"], 2)
        self.assertIn("not found", r["checks"][-1]["reason"])

    def test_quoted_name_and_table_presence(self):
        self.run_report("--min-rows", 'Odd"Name; test=1', "--min-rows", "orders=0")

    def test_view_not_a_table(self):
        r = self.run_report("--min-rows", "order_view=0", code=1)
        self.assertIn("not found", r["checks"][-1]["reason"])

    def test_foreign_key_failure(self):
        self.make("INSERT INTO orders VALUES (102,999);")
        r = self.run_report(code=1)
        self.assertFalse(r["checks"][1]["passed"])
        self.assertNotIn("999", json.dumps(r["checks"]))

    def test_corrupt_header_and_corrupt_database_body(self):
        raw = self.backup.read_bytes()
        for candidate in [b"X" * len(raw), raw[:100] + bytes(len(raw) - 100)]:
            with self.subTest(size=len(candidate)):
                self.backup.write_bytes(candidate)
                self.assertEqual(self.run_report(code=1)["status"], "failed")

    def test_zero_and_empty_schema_are_not_passed(self):
        empty = self.folder / "zero.sqlite"
        empty.touch()
        self.run_report(file=empty, code=2)
        self.make("PRAGMA user_version=7;", empty)
        r = self.run_report(file=empty, code=1)
        self.assertFalse(r["checks"][-1]["passed"])

    def test_sidecars_refused_without_touching_them(self):
        for suffix in ["-wal", "-shm", "-journal"]:
            with self.subTest(suffix=suffix):
                sidecar = Path(str(self.backup) + suffix)
                sidecar.write_bytes(b"synthetic")
                report = self.run_report(code=2)
                self.assertIn("sidecar", report["error"])
                self.assertEqual(sidecar.read_bytes(), b"synthetic")
                sidecar.unlink()

    def test_wal_header_without_sidecar_is_refused(self):
        self.make("PRAGMA journal_mode=WAL;")
        self.assertEqual(self.backup.read_bytes()[18:20], b"\x02\x02")
        self.assertIn("rollback-journal", self.run_report(code=2)["error"])

    def test_oversize_and_missing_input(self):
        with self.backup.open("ab") as f:
            f.truncate(1_048_577)
        self.run_report("--max-mib", "1", code=2)
        self.run_report(file=self.folder / "missing.sqlite", code=2)

    def test_invalid_assertions(self):
        for flags in [("--min-rows", "orders=-1"),
                      ("--min-rows", "orders=1", "--min-rows", "orders=2"),
                      ("--timeout", "0")]:
            with self.subTest(flags=flags):
                self.assertEqual(self.cli(*flags).returncode, 2)

    def test_text_mode_shows_actionable_row_failure(self):
        result = self.cli("--min-rows", "orders=3", mode="--no-such-option")
        self.assertEqual(result.returncode, 2)
        result = subprocess.run([sys.executable, "-B", str(CLI), str(self.backup),
                                 "--min-rows", "orders=3"], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL minimum_rows 'orders' (needs 3; found at least 2)", result.stdout)

    def test_demo_generator_does_not_overwrite(self):
        demo = self.folder / "demo.sqlite"
        cmd = [sys.executable, "-B", str(ROOT / "examples/make_demo.py"), str(demo)]
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.run_report("--min-rows", "orders=2", file=demo)
        before = demo.read_bytes()
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.assertEqual(demo.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
