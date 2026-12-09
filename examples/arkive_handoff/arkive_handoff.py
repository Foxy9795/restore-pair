"""Private Arkive 0.7.3 → Restore Pair handoff. Does not run either tool."""
import argparse
import json
import re
import stat
from pathlib import Path

M = "arkive-dumps-manifest.json"
MAX_MANIFEST = 4 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.sql(?:\.gz)?\Z")


def no_duplicate_keys(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON key in manifest")
        obj[key] = value
    return obj


def checked_under(root, relative, kind):
    path = Path(relative)
    if path.is_absolute() or path.drive or ".." in path.parts:
        raise ValueError("supply a relative path within the extracted snapshot")
    candidate = root
    for part in path.parts:
        candidate = candidate / part
        if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            raise ValueError("use stationary unpacked files and ordinary directories")
    mode = candidate.stat().st_mode
    if not kind(mode):
        raise ValueError("unexpected file or directory type")
    return candidate


def select(root, *, dump_dir, media_root, container, database, dump=None):
    if not container or not database:
        raise ValueError("explicit database container and name are required")
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("snapshot root is not a directory")
    base = checked_under(root, dump_dir, stat.S_ISDIR)
    manifest = checked_under(base, M, stat.S_ISREG)
    with manifest.open("rb") as f:
        data = f.read(MAX_MANIFEST + 1)
    if len(data) > MAX_MANIFEST:
        raise ValueError("manifest exceeds handoff size limit")
    doc = json.loads(data.decode("utf-8"), object_pairs_hook=no_duplicate_keys)
    if (not isinstance(doc, dict) or type(doc.get("version")) is not int or doc["version"] != 1
            or doc.get("arkive_version") != "0.7.3" or not isinstance(doc.get("dumps"), list)):
        raise ValueError("only Arkive 0.7.3 manifest version 1 is supported")
    by_name, choices = set(), []
    for e in doc["dumps"]:
        if not isinstance(e, dict) or not isinstance(e.get("file"), str) or not e["file"]:
            raise ValueError("malformed Arkive manifest entry")
        name = e["file"]
        if name.casefold() in by_name:
            raise ValueError("duplicate filename in manifest")
        by_name.add(name.casefold())
        if (e.get("container_name"), e.get("db_name")) != (container, database):
            continue
        if e.get("kind") == "globals":
            continue
        if e.get("kind") != "database" or not isinstance(e.get("db_type"), str):
            raise ValueError("ambiguous database entry in manifest")
        if e["db_type"] == "postgres":
            choices.append(e)
    if dump is not None:
        choices = [e for e in choices if e["file"] == dump]
    if len(choices) != 1:
        raise ValueError("no unique PostgreSQL database dump; verify identity or name an exact dump from this snapshot")
    item = choices[0]
    filename = item["file"]
    if not NAME.fullmatch(filename):
        raise ValueError("expected a plain PostgreSQL .sql or .sql.gz dump filename")
    compression = "gzip" if filename.endswith(".gz") else "none"
    if item.get("compression") != compression or item.get("integrity") not in ("ok", "skipped", "unverifiable"):
        raise ValueError("inconsistent compression metadata or failed Arkive integrity")
    size = item.get("size_bytes")
    dump_path = checked_under(base, filename, stat.S_ISREG)
    if type(size) is not int or size <= 0 or dump_path.stat().st_size != size:
        raise ValueError("dump size is absent or differs from the manifest")
    media = checked_under(root, media_root, stat.S_ISDIR)
    roles = []
    for name in ("library", "upload"):
        try:
            roles.append(checked_under(media, name, stat.S_ISDIR).name)
        except FileNotFoundError:
            continue
    if not roles:
        raise ValueError("media root must directly contain library or upload")
    return {"status": "selection_only", "snapshot_binding_verified": False,
            "arkive_integrity": item.get("integrity"), "media_role_directories": roles,
            "restore_pair_argv": ["restore-pair", "immich", "--db", str(dump_path),
                                  "--media", str(media), "--format", "json"]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot-root", required=True)
    for name in ("dump-dir", "media-root", "container", "database"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--dump")
    a = vars(p.parse_args(argv))
    root = a.pop("snapshot_root")
    try:
        result = select(root, **a)
    except (ValueError, OSError) as exc:
        # File exceptions can expose original paths; keep operator output generic.
        message = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else "unreadable or missing snapshot input"
        print(json.dumps({"status": "no_selection", "reason": message}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
