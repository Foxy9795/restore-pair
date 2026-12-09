import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from restore_rehearsal import check_integer_witnesses
from recover_series import parse_witnesses

SERIES = Path(__file__).resolve().parents[1] / "recover_series.py"
LOW, HIGH = -(2**63), 2**63 - 1


class Witness(unittest.TestCase):
    def test_equal_count_selection_and_private_receipts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            stale, fresh = root / "stale.db", root / "fresh.db"
            canary = 911338721990
            for path, key in ((stale, canary - 1), (fresh, canary)):
                with closing(sqlite3.connect(path)) as db:
                    db.execute('CREATE TABLE "docs" ("id" INTEGER PRIMARY KEY, note TEXT)')
                    db.execute('INSERT INTO docs VALUES (?, ?)', (key, "never leak note"))
                    db.commit()
            contract = root / "contract.json"
            def run(version, *backups):
                payload = {"version": version, "min_rows": {"docs": 1}}
                if version == 2:
                    payload["required_integer_keys"] = {"docs": {"column": "id", "values": [canary]}}
                contract.write_text(json.dumps(payload))
                proc = subprocess.run([sys.executable, str(SERIES), str(contract),
                                       *map(str, backups), "--json"], text=True, capture_output=True)
                self.assertFalse(proc.stderr)
                self.assertNotIn(str(canary), proc.stdout)
                self.assertNotIn("never leak note", proc.stdout)
                receipt = json.loads(proc.stdout)
                self.assertEqual(receipt["receipt_version"], 1)
                return proc.returncode, receipt["selected_index"], receipt
            self.assertEqual(run(1, stale, fresh)[:2], (0, 1))
            code, selected, receipt = run(2, stale, fresh)
            self.assertEqual((code, selected), (1, 2))
            self.assertEqual(receipt["candidates"][0]["evidence"]["checks"][-1],
                             {"check": "required_integer_keys", "passed": False})
            self.assertEqual(run(2, fresh, stale)[:2], (0, 1))
            self.assertEqual(run(2, stale)[:2], (2, None))

    def test_schema_and_query_plan(self):
        samples = [
            ('CREATE TABLE docs (id INTEGER PRIMARY KEY)', True),
            ('CREATE TABLE docs (id "integer", PRIMARY KEY(id DESC))', True),
            ('CREATE TABLE docs (id INTEGER PRIMARY KEY DESC)', False),
            ('CREATE TABLE docs (id INT PRIMARY KEY)', False),
            ('CREATE TABLE docs (id INTEGER PRIMARY KEY) WITHOUT ROWID', False),
            ('CREATE TABLE docs (id INTEGER, x INTEGER, PRIMARY KEY(id,x))', False),
            ('CREATE VIEW docs AS SELECT 1 AS id', False),
        ]
        for schema, valid in samples:
            with self.subTest(schema=schema), closing(sqlite3.connect(":memory:")) as db:
                db.execute(schema)
                if valid:
                    db.executemany("INSERT INTO docs(id) VALUES (?)", [(LOW,), (HIGH,)])
                    plan = db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM main.docs NOT INDEXED WHERE id = ? LIMIT 1",
                                      (HIGH,)).fetchone()[3]
                    self.assertIn("INTEGER PRIMARY KEY", plan.upper())
                self.assertEqual(check_integer_witnesses(db, [("docs", "id", (LOW, HIGH))], lambda: None), valid)
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute('CREATE TABLE "tab""le" ("i""d" INTEGER PRIMARY KEY)')
            db.execute('INSERT INTO "tab""le" VALUES (0)')
            self.assertTrue(check_integer_witnesses(db, [('tab"le', 'i"d', (0,))], lambda: None))
            self.assertFalse(check_integer_witnesses(db, [('tab"le', 'I"D', (0,))], lambda: None))

    def test_reject_values_and_global_count(self):
        for bad in ([True], [False], [1.0], ["9"], [HIGH + 1], [LOW - 1], [4, 4], []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_witnesses({"docs": {"column": "id", "values": bad}})
        with self.assertRaises(ValueError):
            parse_witnesses({"one": {"column": "id", "values": list(range(100))},
                             "two": {"column": "id", "values": [0]}})
        self.assertEqual(len(parse_witnesses({"docs": {"column": "id", "values": list(range(100))}})), 1)

    def test_invalid_v2_received_before_any_candidate(self):
        with TemporaryDirectory() as directory:
            contract = Path(directory) / "contract.json"
            bad_contracts = [
                {"version": 2, "min_rows": {"docs": 1}},
                {"version": 2, "min_rows": {"docs": 1}, "required_integer_keys": {}},
                {"version": 2, "min_rows": {"docs": 1},
                 "required_integer_keys": {"docs": {"column": "id", "values": [True]}}},
                {"version": 2, "min_rows": {"docs": 1},
                 "required_integer_keys": {"docs": {"column": "i\x00d", "values": [5]}}},
                {"version": 2, "min_rows": {"docs": 1},
                 "required_integer_keys": {"docs": {"column": "id", "values": [5], "query": "SELECT 1"}}},
            ]
            for payload in bad_contracts:
                with self.subTest(payload=payload):
                    contract.write_text(json.dumps(payload))
                    proc = subprocess.run([sys.executable, str(SERIES), str(contract),
                                           str(contract), "--json"], text=True, capture_output=True)
                    self.assertEqual(proc.returncode, 2)
                    receipt = json.loads(proc.stdout)
                    self.assertEqual(receipt["status"], "invalid_contract")
                    self.assertNotIn("candidates", receipt)
                    self.assertNotIn("SELECT", proc.stdout)
