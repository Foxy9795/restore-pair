"""Create and run a synthetic broken-copy recovery in a new directory."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

CLI = Path(__file__).resolve().parents[1] / "handoff_audit.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory for synthetic inputs and evidence")
    args = parser.parse_args()
    root = args.directory.absolute()
    root.mkdir()  # never reuse inputs or write into an existing folder
    copy, donor, output = [root / name for name in ("delivery", "backups", "restored")]
    copy.mkdir()
    donor.mkdir()
    (donor / "payload.txt").write_text("approved invoice export\n", encoding="utf-8")
    (donor / "index.txt").write_text("inventory\n", encoding="utf-8")
    (donor / "notes.txt").write_text("delivery notes\n", encoding="utf-8")
    (copy / "payload.txt").write_text("damaged invoice export\n", encoding="utf-8")
    (copy / "notes.txt").write_text("delivery notes\n", encoding="utf-8")
    (copy / "draft.txt").write_text("unapproved extra; retained in the original\n", encoding="utf-8")
    manifest, plan = root / "evidence.json", root / "plan.json"

    def run(*items):
        return subprocess.run([sys.executable, "-B", str(CLI), *map(str, items)], check=True)

    run("snapshot", donor, manifest)
    run("plan", copy, donor, manifest, plan)
    approved = json.loads(plan.read_text(encoding="utf-8"))
    print("Synthetic demo: reviewed plan:", json.dumps(approved["counts"], sort_keys=True), flush=True)
    run("stage", copy, donor, manifest, plan, output)
    run("verify", output, manifest)
    print("Demo files (not deleted):", root)


if __name__ == "__main__":
    main()
