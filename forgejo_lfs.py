"""Audit one pinned Forgejo Git LFS path across trusted stationary snapshots."""
from __future__ import annotations

from contextlib import closing
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import subprocess

OID = re.compile(r"[a-f0-9]{40}")
NAME = re.compile(r"[a-z0-9_.-]+")
POINTER = re.compile(
    rb"version https://git-lfs.github.com/spec/v1\noid sha256:([a-f0-9]{64})\nsize (0|[1-9][0-9]{0,19})\n"
)


def _local(path: Path) -> Path:
    path = path.absolute()
    if ".." in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f"symlinked or non-normal input path: {path}")
    return path


def _repo_name(value: str) -> bool:
    return bool(NAME.fullmatch(value)) and value not in {".", ".."}


def _pinned_pointer(repo: Path, commit: str, member: str) -> tuple[str, int]:
    if not OID.fullmatch(commit):
        raise ValueError("commit must be a full, lowercase SHA-1 commit object ID")
    normalized = str(PurePosixPath(member))
    if (
        normalized != member or not member or member.startswith(("/", "-"))
        or ".." in PurePosixPath(member).parts or member == "."
        or any(c in member for c in ":\\") or any(ord(c) < 32 or ord(c) == 127 for c in member)
    ):
        raise ValueError("member must be a normalized relative Git tree path")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    def git(*args: str) -> bytes:
        try:
            res = subprocess.run(
                ["git", "--no-replace-objects", "--git-dir", str(repo), *args],
                capture_output=True, env=env, timeout=10, check=True,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise ValueError("could not read the requested object from the bare Git snapshot") from exc
        return res.stdout

    if git("rev-parse", "--is-bare-repository").strip() != b"true":
        raise ValueError("Git input must be a bare repository")
    if git("cat-file", "-t", commit).strip() != b"commit":
        raise ValueError("the pinned object must be a commit")
    name = f"{commit}:{member}"
    if git("cat-file", "-t", name).strip() != b"blob" or int(git("cat-file", "-s", name)) > 1024:
        raise ValueError("selected member must be a small regular Git LFS pointer blob")
    # A Git symlink or executable blob is not the supported regular non-executable member.
    entry = git("ls-tree", "-z", commit, "--", ":(literal)" + member)
    if not entry.startswith(b"100644 blob "):
        raise ValueError("selected member must be a regular non-executable Git file")
    match = POINTER.fullmatch(git("cat-file", "blob", name))
    if not match:
        raise ValueError("unsupported Git LFS pointer format")
    size = int(match[2])
    if size > (1 << 63) - 1:
        raise ValueError("pointer size does not fit SQLite INTEGER")
    return match[1].decode("ascii"), size


def _registration(db: Path, owner: str, repo: str, oid: str, size: int) -> str:
    if not db.is_file() or any(
        Path(str(db) + suffix).exists() or Path(str(db) + suffix).is_symlink()
        for suffix in ("-wal", "-shm", "-journal")
    ):
        raise ValueError("database must be a stationary standalone SQLite backup")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as sql:
        # Disable untrusted schema behavior even though only trusted backups are supported.
        sql.execute("PRAGMA trusted_schema=OFF")
        rows = sql.execute(
            'SELECT l.size FROM lfs_meta_object l JOIN repository r ON l.repository_id=r.id '
            'JOIN "user" u ON u.id=r.owner_id WHERE l.oid=? AND r.lower_name=? AND u.lower_name=?',
            (oid, repo, owner),
        ).fetchmany(2)
    if not rows:
        return "missing_registration"
    if rows != [(size,)]:
        return "registration_mismatch"
    return "match"


def _blob(root: Path, oid: str, size: int) -> str:
    item = _local(root / oid[:2] / oid[2:4] / oid[4:])
    try:
        meta = item.stat()
    except FileNotFoundError:
        return "missing_object"
    if not stat.S_ISREG(meta.st_mode):
        raise ValueError("LFS object is not a regular file")
    if meta.st_size != size:
        return "object_mismatch"
    with item.open("rb") as data:
        return "match" if hashlib.file_digest(data, "sha256").hexdigest() == oid else "object_mismatch"


def check_lfs(db: Path, repo: Path, roots: list[Path], commit: str, member: str) -> dict:
    """Return compatible copy indexes for this one target, without writing any input."""
    db, repo = _local(db), _local(repo)
    candidates = [_local(r) for r in roots]
    owner, unit = repo.parent.name, repo.stem
    if not repo.is_dir() or repo.suffix != ".git" or not all(map(_repo_name, (owner, unit))):
        raise ValueError("repository must be an OWNER/REPO.git directory with lower-case storage names")
    if not candidates or not all(p.is_dir() for p in candidates):
        raise ValueError("at least one readable local LFS storage root is required")
    oid, size = _pinned_pointer(repo, commit, member)
    registration = _registration(db, owner, unit, oid, size)
    pairs = []
    for idx, root in enumerate(candidates, start=1):
        blob = _blob(root, oid, size)
        pairs.append({"storage": idx, "registration": registration, "object": blob,
                      "verified": registration == blob == "match"})
    return {"scope": "forgejo single pinned LFS file",
            "snapshots": pairs,
            "recommended_storage": next((r["storage"] for r in reversed(pairs) if r["verified"]), None)}


def summarize_lfs(report: dict) -> str:
    lines = ["Restore Pair | Forgejo LFS (experimental, one pinned file)",
             "Storage indexes refer to the supplied oldest-first input order.",
             "", "Storage  DB registration      Object                Verified"]
    for row in report["snapshots"]:
        lines.append(f"{row['storage']:>7}  {row['registration']:<20} {row['object']:<21} "
                     f"{'yes' if row['verified'] else 'no'}")
    preferred = report["recommended_storage"]
    lines += ["", f"Recommended storage copy for this file: {preferred}." if preferred
              else "No verified storage copy for this file.",
              "This verifies one file, not the complete repository or backup."]
    return "\n".join(lines)
