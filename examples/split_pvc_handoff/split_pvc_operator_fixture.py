"""Private synthetic split-PVC handoff test. Python 3.11+; no cluster required."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

SHARED = "00000000-0000-4000-8000-000000000001"
NEW = "00000000-0000-4000-8000-000000000002"
UPLOAD = "upload/split-pvc/original-shared.jpg"
LIBRARY = "library/split-pvc/original-generation-b.jpg"
ROWS = {
    SHARED: (UPLOAD, b"synthetic managed upload, stable across generations\n"),
    NEW: (LIBRARY, b"synthetic managed library original added in generation B\n"),
}

def need(condition, detail):
    if not condition:
        raise AssertionError(detail)

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

def synthetic_copy(ids, key):
    head = (
        "--\n-- PostgreSQL database dump\n--\n\n"
        f"\\restrict {key}\n\n"
        'COPY public.asset (id, "originalPath", checksum, "isExternal") FROM stdin;\n'
    )
    lines = []
    for asset in ids:
        name, data = ROWS[asset]
        sha1 = hashlib.sha1(data).hexdigest()
        lines.append(f"{asset}\t/data/{name}\t\\\\x{sha1}\tf\n")
    tail = f"\\.\n\n--\n-- PostgreSQL database dump complete\n--\n\n\\unrestrict {key}\n\n"
    return (head + "".join(lines) + tail).encode("ascii")

def fingerprints(root):
    result = {}
    for path in sorted(root.rglob("*")):
        st = path.stat()
        result[path.relative_to(root).as_posix()] = (
            "directory" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest(),
            st.st_size, st.st_mtime_ns,
        )
    return result

def exercise(repo, root):
    catalog = {}
    for gen, ids in (("A", (SHARED,)), ("B", (SHARED, NEW))):
        db_root = root / "database-export" / gen / "pg-output"
        media = root / "k8up-export" / gen / "scratch-target" / "data" / "immich-storagebox"
        dump = db_root / ("immich.sql" if gen == "A" else "immich.sql.gz")
        data = synthetic_copy(ids, f"splitRecovery{gen}")
        write(dump, data if gen == "A" else gzip.compress(data, mtime=0))
        for asset in ids:
            name, media_data = ROWS[asset]
            write(media / name, media_data)
        # A decoy holds the exact B bytes at the wrong role-relative location.
        # The CLI must compare the paths in PostgreSQL, not just hash membership.
        if gen == "A":
            write(media / "upload/split-pvc/original-generation-b.jpg", ROWS[NEW][1])
        local_pvc = root / "k8up-export" / gen / "scratch-target" / "data" / "immich-library"
        write(local_pvc / "profile" / "avatar.jpg", b"unrelated local volume\n")
        catalog[gen] = (dump, media)
    before = fingerprints(root)

    def run(dbs, media):
        cmd = [sys.executable, "-B", "-m", "restore_pair_cli", "immich",
               "--strict-standalone-dump", "--require-newest", "--format", "json"]
        for db in dbs:
            cmd += ["--db", str(db)]
        for directory in media:
            cmd += ["--media", str(directory)]
        completed = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=30)
        try:
            result = json.loads(completed.stdout)
        except ValueError as exc:
            raise AssertionError(f"CLI did not provide JSON: {completed.returncode=} {completed.stderr=}") from exc
        return completed.returncode, result

    a, ma = catalog["A"]
    b, mb = catalog["B"]
    evidence = {}
    for label, db, media, expected, verified, problems in (
        ("A/A", a, ma, 0, 1, {}),
        ("B/B", b, mb, 0, 2, {}),
        ("B/A", b, ma, 3, 1, {NEW: "missing"}),
        ("B/wrapper-root", b, mb.parent, 3, 0, {SHARED: "missing", NEW: "missing"}),
        ("B/local-immich-library-pvc", b, mb.with_name("immich-library"), 3, 0,
         {SHARED: "missing", NEW: "missing"}),
    ):
        code, report = run([db], [media])
        pair = report["newest_pair"]
        need((code, pair["verified"], pair["problems"]) == (expected, verified, problems),
             (label, code, pair))
        evidence[label] = dict(exit=code, verified=verified,
                               problems={ROWS[asset][0]: why for asset, why in problems.items()})
    code, report = run([a, b], [ma, mb])
    recommendation = report["recommendation"]
    need(code == 0 and (recommendation["db"], recommendation["media"]) == (2, 2),
         (code, recommendation))
    need(len(report["pairs"]) == 4, report["pairs"])
    need(fingerprints(root) == before, "input tree contents or metadata changed")
    evidence["matrix"] = dict(exit=code, selected=[2, 2], combinations=4)
    evidence["inputs_unchanged"] = True
    return evidence

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="split-pvc-inputs-") as temp:
        print(json.dumps(exercise(args.repo.resolve(), Path(temp)), indent=2))

if __name__ == "__main__":
    main()
