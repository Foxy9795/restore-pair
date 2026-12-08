"""Run a synthetic demo without your own backup files."""
import json
import tempfile
from pathlib import Path
from test_restore_pair import TestRecovery

with tempfile.TemporaryDirectory(prefix="restore-pair-demo-") as temp:
    demo=TestRecovery()
    demo.root=Path(temp)
    result=demo.cli(*demo.trio())
    if result.returncode: raise SystemExit(result.stderr)
    report=json.loads(result.stdout)
    summary={key:report[key] for key in ("newest_pair","recommendation")}
    print(json.dumps(summary,indent=2))
