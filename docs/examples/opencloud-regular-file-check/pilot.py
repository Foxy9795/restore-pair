#!/usr/bin/env python3
"""Synthetic regular-file comparison; no user paths or production backups accepted."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BINARY_SHA256 = "b481d520b383e8fe2c1cac2cd0e2b08c65a1dddd1be857f89d33b75c70c7897c"
HANDOFF = Path(__file__).resolve().parents[3] / "tools/handoff-audit/handoff_audit.py"
SPACE = "aabbccdd-1111-2222-3333-123456789abc"
COUNT = 128


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def partitioned(ident, depth):
    return Path(*(ident[i * 2:i * 2 + 2] for i in range(depth)), ident[2 * depth:])


BLOBS = Path("spaces") / partitioned(SPACE, 1) / "blobs"


def blob_rel(index, generation):
    return BLOBS / partitioned(f"f{generation}123456-1111-2222-3333-{index:012x}", 4)


def generate(root, generation):
    for index in range(COUNT):
        revision = f"abcd{index:04x}-aaaa-bbbb-cccc-dededededede"
        node = root / "spaces" / partitioned(SPACE, 1) / "nodes" / partitioned(revision, 4)
        node = node.with_name(node.name + ".REV.2026-12-09T12:34:56Z")
        node.parent.mkdir(parents=True, exist_ok=True)
        node.touch()
        gen = generation if index == 0 else 1
        blob = root / blob_rel(index, gen)
        # Fixed-schema MessagePack: one short UTF-8 string key and one bin8 value.
        # OpenCloud's native scanner reads this revision attribute as map[string][]byte.
        key = b"user.oc.blobid"
        identifier = "".join(blob.relative_to(root / BLOBS).parts).encode("ascii")
        node.with_name(node.name + ".mpk").write_bytes(
            bytes((0x81, 0xa0 + len(key))) + key + bytes((0xc4, len(identifier))) + identifier
        )
        blob.parent.mkdir(parents=True, exist_ok=True)
        blob.write_bytes(f"synthetic revision {index:03d} generation {gen}\n".encode())


def permissions(root, writable):
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            path.chmod((0o700 if writable else 0o500) if path.is_dir() else
                       (0o600 if writable else 0o400))


def fingerprint(root):
    return {path.relative_to(root).as_posix(): sha256(path)
            for path in root.rglob("*") if not path.is_symlink() and path.is_file()}


def run(binary):
    require(sys.platform.startswith("linux") and os.uname().machine == "x86_64",
            "The pinned OpenCloud asset is for Linux x86_64.")
    require(sha256(binary) == BINARY_SHA256, "OpenCloud binary SHA-256 does not match v9.3.0.")
    require(HANDOFF.is_file(), "Run the example in the Restore Pair checkout.")

    with tempfile.TemporaryDirectory(prefix="restore-pair-opencloud-synthetic-") as temp:
        work = Path(temp)
        home = work / "home"
        home.mkdir()
        scratch_tmp = work / "subprocess-tmp"
        scratch_tmp.mkdir()
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home), "XDG_CACHE_HOME": str(home),
               "TMPDIR": str(scratch_tmp), "TMP": str(scratch_tmp), "TEMP": str(scratch_tmp),
               "GOMEMLIMIT": "128MiB", "PATH": os.defpath, "LANG": "C.UTF-8"}

        def invoke(args, expected):
            result = subprocess.run(args, cwd=work, env=env, capture_output=True,
                                    text=True, encoding="utf-8", timeout=20)
            require(result.returncode == expected,
                    (tuple(map(str, args[:3])), result.returncode, result.stdout, result.stderr))
            return result.stdout

        def handoff(expected, *args):
            return invoke([sys.executable, "-B", HANDOFF, *args], expected)

        a, b = work / "source-A", work / "source-B"
        cross, altered, linked = work / "crossed", work / "altered", work / "unsupported-links"
        known = work / "reference-captured-first"
        man_a, man_b = known / "a.json", known / "b.json"
        known.mkdir()
        try:
            for root, generation, reference in ((a, 1, man_a), (b, 2, man_b)):
                generate(root, generation)
                permissions(root, writable=False)
                handoff(0, "snapshot", root, reference)
                reference.chmod(0o400)
            known.chmod(0o500)
            trust = {p: sha256(p) for p in (man_a, man_b)}

            for dest in (cross, altered, linked):
                shutil.copytree(b, dest)
                permissions(dest, writable=True)
            shutil.rmtree(cross / BLOBS)  # Disposable synthetic tree only.
            shutil.copytree(a / BLOBS, cross / BLOBS)
            path_a, path_b = blob_rel(0, 1), blob_rel(0, 2)
            changed = altered / path_b
            before = changed.stat()
            changed.write_bytes(b"x" * before.st_size)
            os.utime(changed, ns=(before.st_atime_ns, before.st_mtime_ns))
            require((changed.stat().st_size, changed.stat().st_mtime_ns) ==
                    (before.st_size, before.st_mtime_ns), "Content-only control was not preserved.")
            require(sha256(changed) != sha256(b / path_b), "Content-only bytes did not change.")
            (linked / "unsupported-synthetic-link").symlink_to(path_b)
            for dest in (cross, altered, linked):
                permissions(dest, writable=False)

            results = {}
            inputs = [
                ("matched-A", a, man_a, 0, 0, [], [], []),
                ("matched-B", b, man_b, 0, 0, [], [], []),
                ("crossed", cross, man_b, 1, 1, [path_b.as_posix()], [path_a.as_posix()], []),
                ("same-size-same-mtime", altered, man_b, 0, 1, [], [],
                 [{"path": path_b.as_posix(), "fields": ["sha256"]}]),
            ]
            for case, root, reference, native_code, audit_code, missing, extra, changes in inputs:
                initial = fingerprint(root)
                argv = [binary, "backup", "consistency", "--basepath", root,
                        "--blobstore", "decomposed", "--fail"]
                native = invoke(argv, native_code)
                require(("No inconsistency found" in native) == (native_code == 0), native)
                if native_code:
                    require(native.count("[blob missing]") == native.count("[blob orphaned]") == 1,
                            native)
                report = json.loads(handoff(audit_code, "verify", root, reference, "--json"))
                require(report["expected_files"] == report["observed_files"] == COUNT * 3, report)
                require((report["missing"], report["extra"], report["changed"]) ==
                        (missing, extra, changes), report)
                require(fingerprint(root) == initial, "Verifier changed fixture bytes.")
                results[case] = {"opencloud_exit_with_fail": native_code, "handoff_exit": audit_code,
                                 "handoff_missing": len(missing), "handoff_extra": len(extra),
                                 "handoff_changed": len(changes)}
            before_links = fingerprint(linked)
            link_to_check = linked / "unsupported-synthetic-link"
            before_target = os.readlink(link_to_check)
            rejection = json.loads(handoff(2, "verify", linked, man_b, "--json"))["error"]
            require("link" in rejection.lower(), rejection)
            require(os.readlink(link_to_check) == before_target and fingerprint(linked) == before_links,
                    "Verifier changed the link or bytes in the link scope control.")
            require(trust == {p: sha256(p) for p in (man_a, man_b)}, "Reference manifest changed.")
            print(json.dumps({"synthetic_records_per_generation": COUNT, "cases": results,
                              "link_control": "unsupported by Handoff Audit (exit 2)",
                              "input_and_reference_bytes_unchanged": True}, indent=2))
        finally:
            permissions(work, writable=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("opencloud", type=Path, help="Official v9.3.0 Linux x86_64 binary")
    run(parser.parse_args().opencloud.resolve())
