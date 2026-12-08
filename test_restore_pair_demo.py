import json
import subprocess
import sys
import unittest
from pathlib import Path


class TestInstalledDemoCommand(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "restore_pair_cli", "demo", *args],
            cwd=Path(__file__).resolve().parent, capture_output=True, text=True,
            timeout=10,
        )

    def test_summary_is_shareable_and_demonstrates_recovery(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Synthetic demo only", result.stdout)
        self.assertIn("Newest pair: 1/3 verified", result.stdout)
        self.assertIn("Recommended pair: database 3, media 2 (3/3 verified)", result.stdout)
        self.assertNotIn("one.jpg", result.stdout)

    def test_json_preserves_checkout_demo_outcome(self):
        result = self.invoke("--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["newest_pair"]["verified"], 1)
        self.assertEqual(payload["recommendation"]["verified"], 3)
        self.assertEqual(payload["recommendation"]["media"], 2)


if __name__ == "__main__":
    unittest.main()
