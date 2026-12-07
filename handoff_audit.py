"""Manifest-based inventory and verification for local file copies."""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath

FORMAT = "handoff-audit/v1"
SHA256 = re.compile(r"[0-9a-f]{64}")
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
BLOCK = 1024 * 1024


class AuditError(ValueError):
    """The audit could not be completed safely."""


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & REPARSE_POINT
    )


def signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def hash_regular(path, before):
    digest = hashlib.sha256()
    options = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    options |= getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, options), "rb") as stream:
        opened = os.fstat(stream.fileno())
        # On Windows, descriptor and path stat can disagree on ctime.
        fields = 4 if os.name == "nt" else 5
        if not stat.S_ISREG(opened.st_mode) or signature(opened)[:fields] != signature(before)[:fields]:
            raise AuditError(f"file changed while opening: {str(path)!r}")
        for block in iter(lambda: stream.read(BLOCK), b""):
            digest.update(block)
        final = os.fstat(stream.fileno())
    after = path.lstat()
    if is_link(after) or signature(final) != signature(opened) or signature(after) != signature(before):
        raise AuditError(f"file changed while reading: {str(path)!r}")
    return {"size": before.st_size, "sha256": digest.hexdigest()}


def safe_path(value):
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        raise AuditError(f"invalid manifest path: {value!r}")
    parsed = PurePosixPath(value)
    if parsed.is_absolute() or parsed.as_posix() != value or any(
        part in {".", ".."} for part in value.split("/")
    ):
        raise AuditError(f"invalid manifest path: {value!r}")
    return value


def scan(root):
    begin = root.lstat()
    if not stat.S_ISDIR(begin.st_mode) or is_link(begin):
        raise AuditError("the root must be a real directory, not a link or junction")
    files = {}
    pending = [root]
    while pending:
        folder = pending.pop()
        before = folder.lstat()
        if not stat.S_ISDIR(before.st_mode) or is_link(before):
            raise AuditError(f"directory changed while scanning: {str(folder)!r}")
        with os.scandir(folder) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                path = Path(entry.path)
                rel = safe_path(path.relative_to(root).as_posix())
                # Unlike DirEntry.stat(), lstat supplies file identity on Windows.
                info = path.lstat()
                if is_link(info):
                    raise AuditError(f"skipping would hide a link or reparse point: {rel!r}")
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    files[rel] = hash_regular(path, info)
                else:
                    raise AuditError(f"unsupported non-regular file: {rel!r}")
        after = folder.lstat()
        if is_link(after) or signature(after) != signature(before):
            raise AuditError(f"directory changed while scanning: {str(folder)!r}")
    return files


def reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AuditError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def load_manifest(path):
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream, object_pairs_hook=reject_duplicates)
    if (
        not isinstance(data, dict)
        or set(data) != {"format", "files"}
        or data["format"] != FORMAT
        or not isinstance(data["files"], dict)
    ):
        raise AuditError("not a valid handoff-audit/v1 manifest")
    files = data["files"]
    for name, record in files.items():
        safe_path(name)
        if (
            not isinstance(record, dict)
            or set(record) != {"size", "sha256"}
            or type(record["size"]) is not int
            or record["size"] < 0
            or not isinstance(record["sha256"], str)
            or not SHA256.fullmatch(record["sha256"])
        ):
            raise AuditError(f"invalid manifest record: {name!r}")
    return files


def compare(expected, actual, allow_extra):
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    changed = []
    for path in sorted(expected.keys() & actual.keys()):
        fields = [field for field in ("size", "sha256") if expected[path][field] != actual[path][field]]
        if fields:
            changed.append({"path": path, "fields": fields})
    return {
        "ok": not (missing or changed or (extra and not allow_extra)),
        "expected_files": len(expected),
        "observed_files": len(actual),
        "missing": missing,
        "changed": changed,
        "extra": extra,
        "extra_allowed": allow_extra,
    }


def print_report(report):
    for path in report["missing"]:
        print(f"MISSING {path!r}")
    for record in report["changed"]:
        print(f"CHANGED {record['path']!r} ({', '.join(record['fields'])})")
    for path in report["extra"]:
        annotation = " (allowed)" if report["extra_allowed"] else ""
        print(f"EXTRA   {path!r}{annotation}")
    label = "PASS" if report["ok"] else "FAIL"
    print(
        f"{label}: {report['expected_files']} expected, {report['observed_files']} observed; "
        f"{len(report['missing'])} missing, {len(report['changed'])} changed, "
        f"{len(report['extra'])} extra."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action, help_text in (
        ("snapshot", "write a new manifest outside the source directory"),
        ("verify", "compare a copy against a manifest without writing anything"),
    ):
        command = actions.add_parser(action, help=help_text)
        command.add_argument("folder", type=Path)
        command.add_argument("manifest", type=Path)
        if action == "verify":
            command.add_argument("--allow-extra", action="store_true")
            command.add_argument("--json", action="store_true", help="emit a machine-readable report")
    import handoff_recovery

    handoff_recovery.add_commands(actions)
    args = parser.parse_args(argv)
    try:
        if args.action in {"plan", "stage"}:
            return handoff_recovery.run(args)
        root = args.folder.absolute()
        manifest = args.manifest.absolute()
        if manifest.resolve().is_relative_to(root.resolve()):
            raise AuditError("keep the manifest outside the audited directory")
        if args.action == "snapshot":
            if os.path.lexists(manifest):
                raise AuditError("manifest already exists; choose a new path")
            files = scan(root)
            content = json.dumps({"format": FORMAT, "files": files}, indent=2, sort_keys=True)
            with manifest.open("x", encoding="utf-8", newline="\n") as target:
                target.write(content + "\n")
            print(f"Saved {len(files)} files to {str(manifest)!r}.")
            return 0
        expected = load_manifest(manifest)
        report = compare(expected, scan(root), args.allow_extra)
        if args.json:
            print(json.dumps(report, sort_keys=True))
        else:
            print_report(report)
        return 0 if report["ok"] else 1
    except (OSError, ValueError, RuntimeError) as error:
        if args.action == "verify" and args.json:
            print(json.dumps({"ok": False, "error": str(error)}))
        else:
            print(f"Audit error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
