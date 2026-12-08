"""Exercise the installed-style CLI on independently written synthetic media copies."""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
import os

try:
    import resource
except ImportError:
    resource = None
from pathlib import Path
import subprocess
import sys
import tempfile
import time

CLI = Path(__file__).with_name("restore_pair_cli.py")
N = 4096

def checksum(path, alg="sha256"):
    with path.open("rb") as f:
        return hashlib.file_digest(f, alg).hexdigest()

def fingerprints(roots):
    return {(i, p.relative_to(root).as_posix()): checksum(p)
            for i, root in enumerate(roots) for p in root.rglob("*") if p.is_file()}

def run_cli(expected, mode, dbs, media, *flags):
    cmd = [sys.executable, str(CLI), mode, *flags]
    for p in dbs: cmd.extend(("--db", str(p)))
    for p in media: cmd.extend(("--media", str(p)))
    old_blocks = resource.getrusage(resource.RUSAGE_CHILDREN).ru_inblock if resource else None
    start = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    elapsed = round(time.perf_counter()-start, 3)
    assert proc.returncode == expected, (proc.returncode, proc.stderr, proc.stdout[:200])
    blocks = resource.getrusage(resource.RUSAGE_CHILDREN).ru_inblock - old_blocks if resource else None
    return proc, {"wall_seconds":elapsed, "filesystem_input_operations":blocks}

def maybe_advise_cold(inputs, enabled):
    if enabled:
        for file in sorted(inputs.rglob("*")):
            if file.is_file():
                with file.open("rb") as handle:
                    os.fsync(handle.fileno())
                    os.posix_fadvise(handle.fileno(),0,0,os.POSIX_FADV_DONTNEED)


def exercise(root, size_divisor=1, advise_cold=False):
    inputs = root/"inputs"
    inputs.mkdir()
    media = [inputs/f"media-{i}" for i in range(3)]
    portable, db_rows, immutable, latest_defects = [], [], {}, 0
    for i in range(N):
        data = hashlib.shake_256(f"fixture-original-{i}".encode()).digest(((16+i%113)*1024)//size_divisor)
        name = f"library/{i%81:02}/{i:05}.jpg"
        portable.append(name)
        immutable[name] = hashlib.sha256(data).hexdigest()
        sha1 = hashlib.sha1(data).hexdigest()
        db_rows.append(f"00000000-0000-4000-8000-{i+1:012d}\t/data/{name}\t\\\\x{sha1}\tsha1\tf\n")
        for j, directory in enumerate(media):
            if (j==0 and i==4001) or (j==2 and i%97==0):
                latest_defects += j==2
                continue
            f = directory/name
            f.parent.mkdir(parents=True, exist_ok=True)
            bad = j==2 and i%113==0
            latest_defects += bad
            f.write_bytes(data[1:]+bytes([data[0]^1]) if bad else data)
    dbs = [inputs/f"backup-{i}.sql.gz" for i in range(3)]
    for p, n in zip(dbs,(2000,3900,N)):
        with gzip.open(p,"wt",encoding="utf-8",newline="\n") as f:
            f.write('-- PostgreSQL database dump\nCOPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;\n')
            f.writelines(db_rows[:n])
            f.write('\\.\n-- PostgreSQL database dump complete\n')

    snapshot_bytes = sum(p.stat().st_size for base in media for p in base.rglob("*.jpg"))
    baseline_fingerprints = fingerprints([inputs])
    maybe_advise_cold(inputs, advise_cold)
    p, rank_secs = run_cli(0, "immich", dbs, media, "--format", "json", "--require-newest")
    single = json.loads(p.stdout)
    assert len(single["pairs"]) == 9
    assert single["newest_pair"]["verified"] == N-latest_defects
    assert single["preferred_recovery"] == {"kind": "single_pair", "db":3, "media":2}
    assert single["recommendation"]["verified"] == N
    assert fingerprints([inputs]) == baseline_fingerprints

    # Each snapshot is now incomplete. A fallback to DB2 would drop 196 IDs.
    (media[1]/portable[4017]).unlink()
    pre_staging = fingerprints([inputs])
    maybe_advise_cold(inputs, advise_cold)
    p, mixed_secs = run_cli(0, "immich", dbs, media, "--format", "json", "--plan-mixed", "--require-newest")
    mixed = json.loads(p.stdout)
    assert len(mixed["recommendation"]["newest_database_ids_absent"]) == N-3900
    assert mixed["preferred_recovery"] == {"kind": "stage_newest", "db":3}
    plan = mixed["newest_db_mixed_plan"]
    assert plan["complete"] and plan["verified"] == N
    chosen_sources = sorted({r["media"] for r in plan["entries"].values()})
    assert len(chosen_sources) >= 2
    report = root/"plan.json"
    report.write_text(p.stdout, encoding="utf-8")
    staged = root/"staged"
    maybe_advise_cold(inputs, advise_cold)
    _, staging_secs = run_cli(0, "stage-immich", dbs[-1:], media, "--plan", str(report), "--destination", str(staged))
    assert (staged/"COMPLETE.json").is_file() and not (staged/"INCOMPLETE.json").exists()
    staged_hashes = {p.relative_to(staged).as_posix(): checksum(p) for p in staged.rglob("*.jpg")}
    assert staged_hashes == immutable
    assert fingerprints([inputs]) == pre_staging

    # Remove the same complete original from all sources. Strict must stop.
    for directory in media: (directory/portable[-1]).unlink()
    maybe_advise_cold(inputs, advise_cold)
    p, refusal_secs = run_cli(3, "immich", dbs, media, "--format", "json", "--plan-mixed", "--require-newest")
    refused = json.loads(p.stdout)
    assert refused["preferred_recovery"] == {"kind": "none"}
    assert refused["newest_db_mixed_plan"]["verified"] == N-1
    failed_dir = root/"must-not-create"
    report.write_text(p.stdout,encoding="utf-8")
    run_cli(2, "stage-immich", dbs[-1:], media, "--plan", str(report), "--destination", str(failed_dir))
    assert not failed_dir.exists()
    return {"fixture":"deterministic synthetic payloads; independent ordinary files; no network storage",
            "latest_originals":N, "candidate_pairs":9, "scanned_snapshot_bytes":snapshot_bytes,
            "newest_pair_verified":single["newest_pair"]["verified"],
            "chosen_pair_verified":single["recommendation"]["verified"],
            "older_fallback_missing_newest_ids":N-3900, "staged_exact_sha256_matches":len(staged_hashes),
            "mixed_source_indexes":chosen_sources, "absent_from_all":1, "strict_refusal_exit":3,
            "staging_incomplete_exit":2, "read_only_and_stage_inputs_unchanged":True,
            "fixture_size_divisor":size_divisor, "cold_cache_advice":advise_cold,
            "measurements":{"single_pair_scan":rank_secs,"mixed_scan":mixed_secs,"stage":staging_secs,
                       "strict_missing_scan":refusal_secs}}

if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch-parent", type=Path, help="existing scratch directory with at least 1.5 GiB free")
    parser.add_argument("--size-divisor", type=int, choices=(1,2,4), default=1)
    parser.add_argument("--advise-cold", action="store_true", help="flush fixture files and advise the OS to discard cached pages")
    args = parser.parse_args()
    if args.advise_cold and not hasattr(os, "posix_fadvise"):
        parser.error("--advise-cold requires POSIX fadvise")
    with tempfile.TemporaryDirectory(dir=args.scratch_parent) as path:
        print(json.dumps(exercise(Path(path), args.size_divisor, args.advise_cold), indent=2))
