"""Private Paperless-ngx v3.5.1 data/media snapshot compatibility experiment."""
from contextlib import closing
from itertools import product
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys

TABLE = "documents_document"
COLUMNS = {"id", "filename", "checksum", "archive_filename", "archive_checksum"}
SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")

class CheckpointMismatch(ValueError):
    """A validly framed checkpoint does not match the supplied inputs."""


def read_checkpoint(path, pinned_sha256, snapshot_id, database):
    """Compare against an externally pinned Restic checkpoint receipt."""
    if not SHA256.fullmatch(pinned_sha256) or not SHA256.fullmatch(snapshot_id):
        raise ValueError("checkpoint pin and Restic snapshot ID must be full SHA-256 hex")
    if path.is_symlink() or not path.is_file():
        raise ValueError("checkpoint receipt must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError("checkpoint receipt exceeds 4096 bytes")
    if hashlib.sha256(raw).hexdigest() != pinned_sha256.lower():
        raise CheckpointMismatch("checkpoint receipt does not match its independent pin")

    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("duplicate checkpoint receipt fields")
        return obj

    try:
        r = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("checkpoint JSON is too deeply nested") from exc
    if (not isinstance(r, dict)
            or set(r) != {"schema", "restic_snapshot_id", "database_sha256",
                          "document_count", "document_ids_sha256"}
            or type(r["schema"]) is not int or r["schema"] != 1
            or type(r["document_count"]) is not int or r["document_count"] < 1
            or any(not isinstance(r[k], str) or not SHA256.fullmatch(r[k])
                   for k in ("restic_snapshot_id", "database_sha256", "document_ids_sha256"))):
        raise ValueError("invalid checkpoint receipt")
    if snapshot_id.lower() != r["restic_snapshot_id"].lower():
        raise CheckpointMismatch("Restic snapshot ID differs from the pinned checkpoint")
    verify_checkpoint_database(database, r)
    return r


def verify_checkpoint_database(database, receipt):
    require_standalone(database)
    with database.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != receipt["database_sha256"].lower():
            raise CheckpointMismatch("database bytes differ from the pinned checkpoint")


def present(x):
    return x.exists() or x.is_symlink()

def require_standalone(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("database snapshot must be a regular file, not a symlink")
    if any(present(path.with_name(path.name + suffix)) for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("SQLite sidecar found; provide a complete standalone copy from the backup API or a stopped application")


def checkpoint_identity(path):
    """Detect ordinary filesystem changes; this does not lock or snapshot the input."""
    require_standalone(path)
    state = path.lstat()
    if not stat.S_ISREG(state.st_mode):
        raise ValueError("database snapshot must remain a regular file")
    return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns, state.st_ctime_ns


def ensure_checkpoint_identity(path, identity):
    if checkpoint_identity(path) != identity:
        raise CheckpointMismatch("database changed while verifying the checkpoint")


def clean_database(path):
    require_standalone(path)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if db.execute("SELECT type FROM sqlite_master WHERE name=?", (TABLE,)).fetchone() != ("table",):
            raise ValueError("not a supported Paperless SQLite schema")
        if not COLUMNS <= {r[1] for r in db.execute("PRAGMA table_info(documents_document)")}:
            raise ValueError("not a supported Paperless SQLite schema")
        if db.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        rows = db.execute("SELECT id, filename, checksum, archive_filename, archive_checksum FROM documents_document ORDER BY id").fetchall()
    if not rows:
        raise ValueError("no documents; cannot claim compatibility")
    if any(type(row[0]) is not int or row[0] <= 0 for row in rows) or len({row[0] for row in rows}) != len(rows):
        raise ValueError("invalid document identifiers")
    return rows

def digest(root, category, stored_name, cache):
    if not isinstance(stored_name, str) or any(x in stored_name for x in ("\\", "\0", ":")):
        return None, "missing or unsupported path"
    path = PurePosixPath(stored_name)
    if path.is_absolute() or not path.parts or any(part==".." for part in path.parts):
        return None, "unsafe path"
    parts = ("documents", category) + path.parts
    key = (root, parts)
    if key in cache:
        return cache[key]
    f = root
    try:
        for i, part in enumerate(parts):
            f = f/part
            mode=f.lstat().st_mode
            if stat.S_ISLNK(mode): return None, "symlink refused"
            if i < len(parts)-1 and not stat.S_ISDIR(mode):
                return None, "invalid parent directory"
        if not stat.S_ISREG(mode):
            return None, "not a regular file"
        with f.open("rb") as h:
            cache[key]=(hashlib.file_digest(h, "sha256").hexdigest(),None)
    except FileNotFoundError:
        cache[key]=(None,"missing")
    except OSError:
        cache[key]=(None,"unreadable")
    return cache[key]

def unset_original_name(category, name):
    return category == "originals" and (name is None or name == "")

UNSET_ORIGINAL = "original filename is unset; Restore Pair does not resolve Paperless-generated names"

def inspect(rows, root, cache):
    failures = {}
    for identity, original, checksum, archive, archive_checksum in rows:
        targets = [("originals", original, checksum)]
        if archive is not None or archive_checksum is not None:
            targets += [("archive", archive, archive_checksum)]
        for category, name, wanted in targets:
            if not isinstance(wanted, str) or not SHA256.fullmatch(wanted):
                got, issue = None, "unsupported or missing SHA-256 checksum"
            elif unset_original_name(category, name):
                got, issue = None, UNSET_ORIGINAL
            else:
                got, issue = digest(root, category, name, cache)
            if issue or got != wanted.lower():
                failures.setdefault(identity,{})[category]=issue or "checksum mismatch"
    return {"total":len(rows),"verified":len(rows)-len(failures),"failures":failures}

def file_candidates(root, category):
    """Yield regular files only and do not enter symlink directories."""
    start=root/"documents"/category
    if start.is_symlink() or start.parent.is_symlink() or not start.is_dir():
        return
    for parent, dirs, names in os.walk(start,followlinks=False):
        base=Path(parent)
        dirs[:]=[d for d in sorted(dirs) if not (base/d).is_symlink()]
        for name in sorted(names):
            p=base/name
            if p.is_symlink() or not p.is_file(): continue
            yield p.relative_to(start).as_posix(),p

def find_relocated(rows, snapshots, cache):
    """Read-only, hash-based recovery routes for newest DB; do not infer missing bytes."""
    wanted={}
    unverified={}
    plan={}
    for identity,original,checksum,archive,archive_checksum in rows:
        pairs=[("originals",original,checksum)]
        if archive is not None or archive_checksum is not None: pairs.append(("archive",archive,archive_checksum))
        for category,name,digest_hex in pairs:
            if (unset_original_name(category, name) and isinstance(digest_hex, str)
                    and SHA256.fullmatch(digest_hex)):
                unverified.setdefault(identity,{})[category]=UNSET_ORIGINAL
                continue
            if not isinstance(name,str) or not name or len(PurePosixPath(name).parts)==0 or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts or any(x in name for x in ("\\","\0",":")) or not isinstance(digest_hex,str) or not SHA256.fullmatch(digest_hex):
                unverified.setdefault(identity,{})[category]="unverifiable database reference"
                continue
            digest_hex=digest_hex.lower()
            valid_at_name=next((i for i,root in reversed(list(enumerate(snapshots,1)))
                                 if digest(root,category,name,cache)==(digest_hex,None)),None)
            expected=(category,name,digest_hex)
            if valid_at_name is not None:
                plan.setdefault(identity,{})[category]={"snapshot":valid_at_name,"sha256":digest_hex,
                                                          "original_path":name,"source_path":name,"relocated":False}
                continue
            wanted.setdefault((category,digest_hex),[]).append((identity,expected))
    initial_count=len(wanted)
    scanned=0
    for i, root in reversed(list(enumerate(snapshots,1))):
        for category in ("originals","archive"):
            if not any(k[0]==category for k in wanted): continue
            for name,p in file_candidates(root,category):
                scanned+=1
                digest_hex,error=digest(root,category,name,cache)
                if error or (category,digest_hex) not in wanted: continue
                for identity,(_,expected,_) in wanted.pop((category,digest_hex)):
                    plan.setdefault(identity,{})[category]={"snapshot":i,"sha256":digest_hex,
                                                              "original_path":expected,"source_path":name,
                                                              "relocated":name!=expected}
                if not any(k[0]==category for k in wanted): break
    for (kind,_), items in wanted.items():
        for identity,_ in items:
            unverified.setdefault(identity,{})[kind]="no content match in supplied media snapshots"
    return {"documents":len(rows),"documents_fully_verified":len(rows)-len(unverified),
            "all_required_bytes_found":not unverified,"unresolved":unverified,"sources":plan,
            "missing_hashes_to_search":initial_count,"candidate_files_scanned":scanned}

def choose(databases, media, *, plan_relocated=False, checkpoint=None):
    docs=[clean_database(p) for p in databases]
    if checkpoint is not None:
        ids = hashlib.sha256()
        for row in docs[0]:
            ids.update(f"{row[0]}\n".encode("ascii"))
        if (len(docs[0]) != checkpoint["document_count"]
                or ids.hexdigest() != checkpoint["document_ids_sha256"].lower()):
            raise CheckpointMismatch("catalog IDs differ from the independently recorded checkpoint")
    if any(p.is_symlink() or not p.is_dir() for p in media):
        raise ValueError("media root must be a directory, not a symlink")
    cache={}
    pairs=[{"db":i, "media":j, **inspect(rows,root,cache)}
           for (i,rows),(j,root) in product(enumerate(docs,1),enumerate(media,1))]
    pick=next((x for x in reversed(pairs) if not x["failures"]),None)
    if pick:
        latest={r[0]:r[1:] for r in docs[-1]}
        selected={r[0]:r[1:] for r in docs[pick["db"]-1]}
        paths, originals, archives, uncertain = [], [], [], []
        for identity in sorted(latest.keys() & selected.keys()):
            current, backup = latest[identity], selected[identity]
            if current == backup: continue
            if (current[0], current[2]) != (backup[0], backup[2]): paths.append(identity)
            checksum_pairs = [(current[1], backup[1], originals, False),
                     (current[3], backup[3], archives, True)]
            for new, old, changed, optional in checksum_pairs:
                if optional and (new is None or old is None):
                    if new != old:
                        if isinstance(new or old, str) and SHA256.fullmatch(new or old):
                            changed.append(identity)
                        else:
                            uncertain.append(identity)
                elif not all(isinstance(x, str) and SHA256.fullmatch(x) for x in (new, old)):
                    uncertain.append(identity)
                elif new.lower() != old.lower():
                    changed.append(identity)
        pick={**pick, "newer_ids_absent":sorted(latest.keys()-selected.keys()),
              "newest_ids_with_different_original":originals,
              "newest_ids_with_different_archive":archives,
              "newest_ids_with_different_path":paths,
              "newest_ids_with_unverifiable_comparison":sorted(set(uncertain))}
    out={"scope":"named original and referenced archive bytes, not full application restore","newest_pair":pairs[-1],"recommendation":pick,"pairs":pairs}
    if plan_relocated: out["newest_database_content_plan"]=find_relocated(docs[-1],media,cache)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",action="append",required=True,type=Path,help="Standalone SQLite copy; oldest first")
    p.add_argument("--media",action="append",required=True,type=Path,help="Unpacked media root; oldest first")
    p.add_argument("--plan-relocated",action="store_true",help="search original/archive folders for renamed matching content; no writes")
    args=p.parse_args()
    try:
        result=choose(args.db,args.media,plan_relocated=args.plan_relocated)
    except (ValueError,sqlite3.Error,OSError) as e:
        print(f"Cannot verify: {e}",file=sys.stderr)
        return 2
    print(json.dumps(result,indent=2))
    return 0 if result["recommendation"] else 3
if __name__ == "__main__": sys.exit(main())
