"""Plan and stage verified handoffs without changing either input."""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path
import stat
import unicodedata

from handoff_audit import (AuditError, BLOCK, is_link, load_manifest, reject_duplicates,
                           safe_path, scan, signature)

FORMAT = "handoff-recovery/v1"


def fingerprint(obj):
    serialized = json.dumps(obj, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("ascii")).hexdigest()


def checked_location(value, directory=False, must_exist=True):
    path = Path(os.path.abspath(value))
    for part in (*reversed(path.parents), path):
        if part == path and not must_exist and not os.path.lexists(part):
            continue
        info = part.lstat()
        if is_link(info) or (part != path and not stat.S_ISDIR(info.st_mode)):
            raise AuditError("input and output must use real, non-linked paths")
        if part == path and not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
            raise AuditError("expected a real directory" if directory else "expected a regular file")
    return path


def overlap(left, right):
    return left.is_relative_to(right) or right.is_relative_to(left)


def validate_names(expected):
    reserved = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
        prefix + digit for prefix in ("com", "lpt") for digit in "123456789¹²³"}
    seen = {}
    for file in expected:
        parts = safe_path(file).split("/")
        for p in parts:
            if (p.endswith((".", " ")) or p.split(".")[0].casefold().rstrip(" ") in reserved
                    or any(c in '<>:"|?*' or ord(c) < 32 for c in p) or ntpath.splitdrive(p)[0]):
                raise AuditError(f"not a portable file path: {file!r}")
        for i in range(1, len(parts) + 1):
            exact = "/".join(parts[:i])
            # Conservatively reserve canonically equivalent names on portable targets.
            portable = unicodedata.normalize("NFC", unicodedata.normalize("NFC", exact).casefold())
            is_file = i == len(parts)
            previous = seen.setdefault(portable, (exact, is_file))
            if previous != (exact, is_file):
                raise AuditError(f"case or Unicode normalization collision, or file/directory conflict: {file!r}")


def generate(expected, copy_files, donor_files):
    validate_names(expected)
    counts = dict(keep=0, recover_missing=0, recover_changed=0, unavailable=0)
    actions = []
    for file, record in sorted(expected.items()):
        if copy_files.get(file) == record:
            origin, reason = "copy", "keep"
        elif donor_files.get(file) == record:
            origin, reason = "donor", "recover_changed" if file in copy_files else "recover_missing"
        else:
            origin, reason = None, "unavailable"
        counts[reason] += 1
        actions.append({"path": file, "origin": origin, "reason": reason})
    return {"format": FORMAT, "inputs": {"manifest": fingerprint(expected),
            "copy": fingerprint(copy_files), "donor": fingerprint(donor_files)},
            "counts": counts, "omitted_copy_extras": sorted(copy_files.keys() - expected.keys()),
            "can_stage": counts["unavailable"] == 0, "actions": actions}


def read_inputs(args):
    copy = checked_location(args.copy, directory=True)
    donor = checked_location(args.donor, directory=True)
    if overlap(copy, donor):
        raise AuditError("copy and donor must be separate, non-nested directories")
    manifest = checked_location(args.manifest)
    if overlap(copy, manifest) or overlap(donor, manifest):
        raise AuditError("keep the manifest outside the copy and donor")
    expected = load_manifest(manifest)
    return copy, donor, expected, generate(expected, scan(copy), scan(donor))


def write_verified(origin, target, record):
    source = checked_location(origin)
    digest = hashlib.sha256()
    size = 0
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    before = source.lstat()
    with os.fdopen(os.open(source, flags), "rb") as incoming, target.open("xb") as outgoing:
        opened = os.fstat(incoming.fileno())
        fields = 4 if os.name == "nt" else 5
        if not stat.S_ISREG(opened.st_mode) or signature(opened)[:fields] != signature(before)[:fields]:
            raise AuditError("an input changed before staging")
        for block in iter(lambda: incoming.read(BLOCK), b""):
            size += len(block)
            if size > record["size"]:
                raise AuditError("an input grew during staging")
            digest.update(block)
            outgoing.write(block)
        after = source.lstat()
        if is_link(after) or signature(after) != signature(before) or signature(os.fstat(incoming.fileno())) != signature(opened):
            raise AuditError("an input changed during staging")
    if {"size": size, "sha256": digest.hexdigest()} != record:
        raise AuditError("an input no longer matches its approved hash")


def run(args):
    copy, donor, expected, report = read_inputs(args)
    if args.action == "plan":
        plan = checked_location(args.plan, must_exist=False)
        if overlap(copy, plan) or overlap(donor, plan):
            raise AuditError("keep the plan outside the copy and donor")
        report["plan_id"] = fingerprint(report)
        serialized = json.dumps(report, sort_keys=True, indent=2) + "\n"
        if serialized.isascii() and len(serialized) > 32 * 1024 * 1024:
            raise AuditError("plan exceeds 32 MiB")
        with plan.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(serialized)
        print(json.dumps({"plan_id": report["plan_id"], "can_stage": report["can_stage"],
                          "counts": report["counts"]}, sort_keys=True))
        return 0 if report["can_stage"] else 1
    plan = checked_location(args.plan)
    if overlap(copy, plan) or overlap(donor, plan):
        raise AuditError("keep the plan outside both input folders")
    with plan.open("r", encoding="utf-8") as stream:
        approved = json.loads(stream.read(32 * 1024 * 1024 + 1), object_pairs_hook=reject_duplicates)
    report["plan_id"] = fingerprint(report)
    if approved != report:
        raise AuditError("plan is stale or modified; generate and review a new plan")
    if not report["can_stage"]:
        raise AuditError("plan contains unavailable files; nothing was staged")
    dest = checked_location(args.destination, directory=True, must_exist=False)
    if any(overlap(dest, item) for item in (copy, donor, plan, checked_location(args.manifest))):
        raise AuditError("use a new output folder separate from both inputs and evidence")
    dest.mkdir()  # never reuse, move into, or overwrite an existing folder
    pending = dest.parent / ("." + dest.name + ".handoff-incomplete")
    try:
        with pending.open("x", encoding="ascii") as stream:
            stream.write(report["plan_id"] + "\n")
        for action in report["actions"]:
            path = action["path"]
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            checked_location(target.parent, directory=True)
            origin = copy if action["origin"] == "copy" else donor
            write_verified(origin / path, target, expected[path])
        if scan(dest) != expected:
            raise AuditError("final staged copy did not match the manifest")
        pending.unlink()
    except (OSError, ValueError, RuntimeError) as error:
        raise AuditError(f"staging did not complete; do not use this output: {str(error)}") from error
    print(json.dumps({"ok": True, "staged_files": len(expected), "plan_id": report["plan_id"]}, sort_keys=True))
    return 0


def add_commands(actions):
    for action in ("plan", "stage"):
        command = actions.add_parser(action, help=("write a reviewed reconstruction plan"
                                      if action == "plan" else "reconstruct into a new verified folder"))
        for name in ("copy", "donor", "manifest", "plan"):
            command.add_argument(name, type=Path)
        if action == "stage":
            command.add_argument("destination", type=Path)
