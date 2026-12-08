import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SeriesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.backups = self.folder / "fixtures"
        subprocess.run([sys.executable, "-B", str(ROOT / "examples/make_series_demo.py"),
                        str(self.backups)], check=True, timeout=10)
        self.latest = self.backups / "latest.sqlite"
        self.previous = self.backups / "previous.sqlite"
        self.contract = self.folder / "contract.json"
        self.contract.write_bytes((ROOT / "examples/recovery_contract.json").read_bytes())

    def call(self, *options):
        return subprocess.run([sys.executable, "-B", str(ROOT / "recover_series.py"),
                               str(self.contract), *map(str, options)],
                              capture_output=True, text=True, timeout=15)

    def receipt(self, code, *options):
        result = self.call("--json", *options)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return json.loads(result.stdout)

    def test_fallback_when_preferred_backup_loses_data(self):
        receipt = self.receipt(1, self.latest, self.previous)
        self.assertEqual(receipt["status"], "fallback_verified")
        self.assertEqual(receipt["selected_index"], 2)
        self.assertEqual([x["check_exit_code"] for x in receipt["candidates"]], [1, 0])
        self.assertEqual(receipt["contract_sha256"], hashlib.sha256(self.contract.read_bytes()).hexdigest())
        self.assertNotIn(str(self.folder), json.dumps(receipt))

    def test_order_is_explicit_and_reports_all(self):
        receipt = self.receipt(0, self.previous, self.latest)
        self.assertEqual(receipt["selected_index"], 1)
        self.assertEqual(len(receipt["candidates"]), 2)
        self.assertEqual(receipt["candidates"][1]["evidence"]["status"], "failed")

    def test_corrupt_and_missing_inputs_do_not_mask_verified_fallback(self):
        bad = self.folder / "broken.sqlite"
        bad.write_bytes(b"X" * 4096)
        receipt = self.receipt(1, bad, self.folder / "gone.sqlite", self.previous)
        self.assertEqual(receipt["selected_index"], 3)
        self.assertEqual([x["check_exit_code"] for x in receipt["candidates"]], [1, 2, 0])

    def test_no_verified_backup(self):
        receipt = self.receipt(2, self.latest)
        self.assertIsNone(receipt["selected_index"])
        self.assertEqual(receipt["status"], "none_verified")

    def test_contract_fails_closed(self):
        for data in [b'{"version":1,"min_rows":{"orders":1,"orders":2}}',
                     b'{"version":1,"min_rows":{"orders": true}}',
                     b'{"version":true,"min_rows":{"orders": 1}}',
                     b'{"version":1,"min_rows":{},"query":"SELECT 1"}',
                     b'{"version":1,"min_rows":{}}',
                     b'{"version":1,"min_rows":{"orders":-1}}',
                     b"[" * 5000, b" " * 65537, b"\xff"]:
            with self.subTest(prefix=data[:100]):
                self.contract.write_bytes(data)
                self.assertEqual(self.receipt(2, self.latest)["status"], "invalid_contract")

    def test_receipt_hashes_both_sources_without_modification(self):
        before = [file.read_bytes() for file in [self.latest, self.previous]]
        report = self.receipt(1, self.latest, self.previous)
        for file, raw, candidate in zip([self.latest, self.previous], before, report["candidates"]):
            self.assertEqual(file.read_bytes(), raw)
            self.assertEqual(candidate["evidence"]["source"]["sha256"], hashlib.sha256(raw).hexdigest())

    def test_text_summary(self):
        result = self.call(self.latest, self.previous)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Candidate #2 passed", result.stdout)
        self.assertIn("minimum_rows:'orders'", result.stdout)


if __name__ == "__main__":
    unittest.main()
