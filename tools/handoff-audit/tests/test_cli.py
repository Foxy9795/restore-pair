import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "handoff_audit.py"


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "original"
        self.copy = self.base / "received files"
        for folder in (self.source, self.copy):
            folder.mkdir()
        self.manifest = self.base / "handoff.json"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(APP), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1"}, timeout=20,
        )

    def populate(self, name, data, *folders):
        for folder in folders:
            file = folder / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

    def snapshot(self, root=None, out=None):
        result = self.cli("snapshot", root or self.source, out or self.manifest)
        self.assertEqual(result.returncode, 0, result.stderr)

    def verify(self, *args):
        return self.cli("verify", self.copy, self.manifest, *args)

    def test_snapshot_and_verify_nested_unicode_binary_hidden_and_empty_files(self):
        payload = bytes(range(256)) * 5013
        self.populate("photos/café.jpg", payload, self.source, self.copy)
        self.populate(".hidden", b"", self.source, self.copy)
        self.snapshot()
        records = json.loads(self.manifest.read_text(encoding="utf-8"))["files"]
        self.assertEqual(records["photos/café.jpg"]["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(records[".hidden"]["size"], 0)
        self.assertEqual(self.verify().returncode, 0)
        self.assertTrue(json.loads(self.verify("--json").stdout)["ok"])

    def test_missing_extra_and_same_size_corruption(self):
        self.populate("lost.txt", b"wait", self.source)
        self.populate("modified.txt", b"abcd", self.source)
        self.populate("modified.txt", b"zxyz", self.copy)
        self.populate("unexpected.txt", b"x", self.copy)
        self.snapshot()
        result = self.verify("--json")
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertEqual(report["missing"], ["lost.txt"])
        self.assertEqual(report["extra"], ["unexpected.txt"])
        self.assertEqual(report["changed"], [{"path": "modified.txt", "fields": ["sha256"]}])
        self.assertFalse(report["ok"])
        self.assertIn("FAIL", self.verify().stdout)

    def test_allow_extra_does_not_hide_extras_or_changes(self):
        self.populate("kept.txt", b"ok", self.source, self.copy)
        self.populate("other.txt", b"ok", self.copy)
        self.snapshot()
        result = self.verify("--json", "--allow-extra")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["extra"], ["other.txt"])
        self.assertEqual(self.verify("--json").returncode, 1)
        self.populate("kept.txt", b"different size", self.copy)
        result = self.verify("--json", "--allow-extra")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["changed"][0]["fields"], ["size", "sha256"])

    def test_empty_folders_are_not_checked(self):
        (self.source / "empty").mkdir()
        self.snapshot()
        self.assertEqual(self.verify().returncode, 0)

    def test_output_is_deterministic(self):
        self.populate("z.txt", b"z", self.source, self.copy)
        self.populate("a.txt", b"a", self.source, self.copy)
        self.snapshot()
        second = self.base / "second.json"
        self.snapshot(root=self.copy, out=second)
        self.assertEqual(self.manifest.read_bytes(), second.read_bytes())

    def test_cannot_overwrite_manifest_or_write_inside_input(self):
        self.snapshot()
        original = self.manifest.read_bytes()
        self.assertEqual(self.cli("snapshot", self.source, self.manifest).returncode, 2)
        self.assertEqual(self.manifest.read_bytes(), original)
        nested = self.source / "manifest.json"
        self.assertEqual(self.cli("snapshot", self.source, nested).returncode, 2)
        self.assertFalse(nested.exists())

    def test_verify_leaves_content_and_manifest_untouched(self):
        self.populate("kept.txt", b"ok", self.source, self.copy)
        self.snapshot()
        before = ((self.copy / "kept.txt").stat().st_mtime_ns, self.manifest.read_bytes())
        self.assertEqual(self.verify().returncode, 0)
        after = ((self.copy / "kept.txt").stat().st_mtime_ns, self.manifest.read_bytes())
        self.assertEqual(after, before)

    def test_malformed_and_traversal_manifests_never_pass(self):
        for raw in (
            r'{"format":"handoff-audit/v1","files":{"../outside":{"size":0,"sha256":"malformed"}}}',
            r'{"format":"handoff-audit/v1","files":{},"files":{}}',
            r'{"format":"handoff-audit/v1","files":{"bad":{"size":true,"sha256":"'
            + ("0" * 64) + '"}}}',
            "[",
        ):
            with self.subTest(raw=raw):
                self.manifest.write_text(raw, encoding="utf-8")
                result = self.verify("--json")
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", json.loads(result.stdout))

    def test_missing_source_or_manifest_is_error_not_clean(self):
        self.assertEqual(self.verify().returncode, 2)
        self.assertEqual(self.cli("snapshot", self.base / "not-there", self.manifest).returncode, 2)
        self.assertFalse(self.manifest.exists())

    def test_link_rejected_when_platform_allows_creation(self):
        self.populate("external.txt", b"hello", self.base)
        try:
            (self.source / "link.txt").symlink_to(self.base / "external.txt")
        except OSError as error:
            self.skipTest(f"Symlink creation is unavailable: {error}")
        result = self.cli("snapshot", self.source, self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertIn("link", result.stderr)
        self.assertFalse(self.manifest.exists())

    @unittest.skipUnless(os.name == "nt", "Windows junction integration")
    def test_windows_junction_rejected(self):
        link = self.source / "external-folder"
        try:
            junction = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/j", str(link), str(self.copy)],
                capture_output=True, timeout=10,
            )
        except OSError as error:
            self.skipTest(f"Junction creation is unavailable: {error}")
        if junction.returncode != 0:
            self.skipTest("Junction creation is unavailable")
        self.addCleanup(link.rmdir)
        result = self.cli("snapshot", self.source, self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertIn("reparse", result.stderr)
        self.assertFalse(self.manifest.exists())


if __name__ == "__main__":
    unittest.main()