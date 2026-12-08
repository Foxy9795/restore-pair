import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "handoff_audit.py"


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.copy, self.donor, self.output = [self.root / name for name in ("copy", "donor", "output")]
        self.copy.mkdir()
        self.donor.mkdir()
        (self.donor / "nested").mkdir()
        (self.donor / "keep.txt").write_bytes(b"retained")
        (self.donor / "changed.txt").write_bytes(b"correct")
        (self.donor / "nested" / "missing.txt").write_bytes(b"recovered")
        (self.copy / "keep.txt").write_bytes(b"retained")
        (self.copy / "changed.txt").write_bytes(b"CORRUPT")
        (self.copy / "extra.txt").write_bytes(b"still here")
        self.manifest, self.plan = self.root / "manifest.json", self.root / "plan.json"
        self.cli(0, "snapshot", self.donor, self.manifest)

    def cli(self, code, *args):
        p = subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)],
                           capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p

    def make_plan(self, code=0):
        return self.cli(code, "plan", self.copy, self.donor, self.manifest, self.plan)

    def stage(self, code=0, out=None):
        return self.cli(code, "stage", self.copy, self.donor, self.manifest, self.plan,
                        out if out is not None else self.output)

    def test_reconstructs_from_both_sources_and_verifies(self):
        counts = json.loads(self.make_plan().stdout)["counts"]
        self.assertEqual(counts, dict(keep=1, recover_changed=1, recover_missing=1, unavailable=0))
        plan = json.loads(self.plan.read_text(encoding="utf-8"))
        self.assertEqual(plan["omitted_copy_extras"], ["extra.txt"])
        report = json.loads(self.stage().stdout)
        self.assertEqual(report["plan_id"], plan["plan_id"])
        self.cli(0, "verify", self.output, self.manifest)
        self.assertEqual((self.copy / "changed.txt").read_bytes(), b"CORRUPT")
        self.assertEqual((self.copy / "extra.txt").read_bytes(), b"still here")
        self.assertEqual((self.donor / "changed.txt").read_bytes(), b"correct")
        self.assertFalse((self.root / ".output.handoff-incomplete").exists())

    def test_unavailable_action_blocks_staging(self):
        (self.donor / "nested" / "missing.txt").write_bytes(b"wrong")
        result = json.loads(self.make_plan(1).stdout)
        self.assertFalse(result["can_stage"])
        self.stage(2)
        self.assertFalse(self.output.exists())

    def test_approved_plan_is_stale_after_same_size_edit(self):
        self.make_plan()
        (self.donor / "changed.txt").write_bytes(b"ALTERED")
        self.assertIn("stale", self.stage(2).stderr)
        self.assertFalse(self.output.exists())

    def test_tampered_action_blocks_staging(self):
        self.make_plan()
        report = json.loads(self.plan.read_text(encoding="utf-8"))
        report["actions"][0]["path"] = "../stray"
        self.plan.write_text(json.dumps(report), encoding="utf-8")
        self.assertIn("stale", self.stage(2).stderr)
        self.assertFalse(self.output.exists())

    def test_no_overwrite_and_no_nested_destination(self):
        self.make_plan()
        snapshot = self.plan.read_bytes()
        self.make_plan(2)
        self.assertEqual(self.plan.read_bytes(), snapshot)
        self.output.mkdir()
        (self.output / "untouched.txt").write_bytes(b"untouched")
        self.stage(2)
        self.assertEqual((self.output / "untouched.txt").read_bytes(), b"untouched")
        self.stage(2, self.copy / "new")
        self.assertFalse((self.copy / "new").exists())

    def test_rejects_windows_device_and_filesystem_aliases(self):
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        for names in (("a:ads",), ("con.txt",), ("letter.",), ("same", "SAME/file"),
                      ("letter", "letter/sub"), ("../outside",)):
            with self.subTest(names=names):
                record = next(iter(data["files"].values()))
                self.manifest.write_text(json.dumps({**data, "files": dict.fromkeys(names, record)}),
                                         encoding="utf-8")
                self.make_plan(2)
                self.assertFalse(self.plan.exists())

    def test_plan_rejects_unicode_equivalent_file_and_directory_paths(self):
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        one = next(iter(data["files"].values()))
        pairs = (("caf\u00e9.txt", "cafe\u0301.txt"),
                 ("caf\u00e9/one.txt", "cafe\u0301/two.txt"),
                 ("CAF\u00c9.txt", "cafe\u0301.TXT"))
        for index, names in enumerate(pairs):
            with self.subTest(names=names):
                self.plan = self.root / f"unicode-plan-{index}.json"
                self.manifest.write_text(json.dumps({**data, "files": dict.fromkeys(names, one)}),
                                         encoding="utf-8")
                rejected = self.make_plan(2)
                self.assertIn("collision", rejected.stderr)
                self.assertFalse(self.plan.exists())
                self.assertFalse(self.output.exists())

    def test_rejects_linked_output_parent(self):
        self.make_plan()
        link = self.root / "link"
        try:
            os.symlink(self.donor, link, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks not available")
        self.stage(2, link / "out")
        self.assertFalse((self.donor / "out").exists())


if __name__ == "__main__":
    unittest.main()
