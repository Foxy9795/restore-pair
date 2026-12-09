"""Restore an isolated SQLite backup and verify recovery assertions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import time


MAGIC = b"SQLite format 3\x00"
SIDECARS = ("-wal", "-shm", "-journal")
MAX_ASSERTIONS = 100


class InputError(Exception):
    """Unsupported or unsafe input."""


class CheckError(Exception):
    """Backup could not be restored or checks failed."""


def check_sidecars(source):
    if any(os.path.lexists(str(source) + suffix) for suffix in SIDECARS):
        raise InputError("SQLite sidecar present; use a standalone backup, not a live database.")


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def snapshot(source, dest, budget, limit):
    info = source.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
        raise InputError("Backup must be a regular file, not a link or reparse point.")
    if not 100 <= info.st_size <= limit:
        raise InputError("Backup is too small or exceeds the size limit.")
    check_sidecars(source)
    digest = hashlib.sha256()
    written = 0
    with source.open("rb") as incoming, dest.open("xb") as outgoing:
        # Windows may use different inode/device fields for a path and an open handle.
        opened = os.fstat(incoming.fileno())
        if (opened.st_size, opened.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
            raise InputError("Backup changed before copying.")
        header = incoming.read(100)
        if not header.startswith(MAGIC):
            raise CheckError("Input does not have a valid SQLite database header.")
        if header[18:20] != b"\x01\x01":
            raise InputError("Backup is not in rollback-journal format; use a standalone export.")
        incoming.seek(0)
        while chunk := incoming.read(1024 * 1024):
            budget()
            written += len(chunk)
            if written > limit or written > info.st_size:
                raise InputError("Backup grew while copying.")
            digest.update(chunk)
            outgoing.write(chunk)
        if written != info.st_size or identity(os.fstat(incoming.fileno())) != identity(opened):
            raise InputError("Backup changed while copying.")
    check_sidecars(source)
    if identity(source.lstat()) != identity(info):
        raise InputError("Backup changed while copying.")
    return {"bytes": written, "sha256": digest.hexdigest()}


def parse_assertion(text):
    table, separator, minimum = text.rpartition("=")
    if not separator or not table or len(table) > 256 or not minimum.isascii() or not minimum.isdecimal() or len(minimum) > 18:
        raise argparse.ArgumentTypeError("use TABLE=MINIMUM_ROWS (a non-negative integer)")
    if any(ord(c) < 32 or ord(c) == 127 for c in table):
        raise argparse.ArgumentTypeError("control characters are not allowed in table names")
    return table, int(minimum)


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def configure(conn, budget):
    conn.execute("PRAGMA trusted_schema=OFF")
    conn.set_progress_handler(lambda: (budget(), 0)[1], 2000)


def check_integer_witnesses(db, witnesses, budget):
    # table_list identifies rowid storage; xinfo identifies the declared
    # column and pk arity; a separate pk index disproves rowid aliasing.
    rowid_tables = {name for schema, name, kind, _, wr, _ in db.execute("PRAGMA table_list")
                    if schema == "main" and kind == "table" and not wr
                    and not name.startswith("sqlite_")}
    for table, column, keys in witnesses:
        budget()
        if table not in rowid_tables:
            return False
        primary = [row for row in db.execute("SELECT * FROM pragma_table_xinfo(?, 'main')", (table,))
                   if row[5]]
        if (len(primary) != 1 or primary[0][1] != column or primary[0][2].upper() != "INTEGER"
                or primary[0][5:] != (1, 0)):
            return False
        if any(index[3] == "pk"
               for index in db.execute("SELECT * FROM pragma_index_list(?, 'main')", (table,))):
            return False
        statement = f"SELECT 1 FROM main.{quote(table)} NOT INDEXED WHERE {quote(column)} = ? LIMIT 1"
        for key in keys:
            budget()
            if db.execute(statement, (key,)).fetchone() != (1,):
                return False
    return True


def run(args, report):
    deadline = time.monotonic() + args.timeout

    def budget():
        if time.monotonic() > deadline:
            raise CheckError("Restore rehearsal timed out.")

    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise InputError("SQLite 3.37 or newer is required to distinguish regular tables.")
    with tempfile.TemporaryDirectory(prefix="restore-rehearsal-") as directory:
        scratch = Path(directory)
        staged, restored = scratch / "staged.sqlite", scratch / "restored.sqlite"
        report["source"] = snapshot(args.backup, staged, budget, args.max_mib * 1024 * 1024)
        db = None
        output = None
        try:
            db = sqlite3.connect(staged.as_uri() + "?mode=ro&immutable=1", uri=True)
            output = sqlite3.connect(restored)
            configure(db, budget)
            configure(output, budget)
            db.backup(output, pages=128, progress=lambda *_: budget())
        finally:
            if db is not None:
                db.close()
            if output is not None:
                output.close()
        report["restored_bytes"] = restored.stat().st_size
        if report["restored_bytes"] < 100:
            raise CheckError("Restore did not create a database.")
        restored_db = sqlite3.connect(restored.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            configure(restored_db, budget)
            restored_db.execute("PRAGMA query_only=ON")
            integrity = restored_db.execute("PRAGMA integrity_check(1)").fetchone()
            report["checks"].append({"check": "integrity", "passed": integrity == ("ok",)})
            if integrity != ("ok",):
                return
            violations = restored_db.execute("PRAGMA foreign_key_check").fetchone()
            report["checks"].append({"check": "foreign_keys", "passed": violations is None})
            tables = {name for schema, name, kind, *_ in restored_db.execute("PRAGMA table_list")
                      if schema == "main" and kind == "table" and not name.startswith("sqlite_")}
            report["checks"].append({"check": "schema", "passed": bool(tables)})
            for name, minimum in args.min_rows:
                budget()
                item = {"check": "minimum_rows", "table": name, "minimum": minimum,
                        "passed": False}
                if name not in tables:
                    item["reason"] = "regular table not found (names match exactly)"
                elif minimum == 0:
                    item["passed"] = True
                else:
                    # COUNT over a limited subquery avoids scanning beyond the requested minimum.
                    observed = restored_db.execute(
                        f"SELECT COUNT(*) FROM (SELECT 1 FROM main.{quote(name)} LIMIT ?)",
                        (minimum,),
                    ).fetchone()[0]
                    item["observed_at_least"] = observed
                    item["passed"] = observed >= minimum
                report["checks"].append(item)
            witnesses = getattr(args, "integer_witnesses", ())
            if witnesses:
                report["checks"].append({
                    "check": "required_integer_keys",
                    "passed": check_integer_witnesses(restored_db, witnesses, budget),
                })
        finally:
            restored_db.close()


def rehearse(args):
    """Run checks on one backup and return an evidence document and exit code."""
    result = {"report_version": 1, "sqlite_version": sqlite3.sqlite_version, "checks": []}
    start = time.monotonic()
    try:
        run(args, result)
        code = 0 if result["checks"] and all(c["passed"] for c in result["checks"]) else 1
    except InputError as exc:
        result["error"] = str(exc)
        code = 2
    except OSError:
        result["error"] = "Could not access the source or disposable workspace."
        code = 2
    except CheckError as exc:
        result["error"] = str(exc)
        code = 1
    except sqlite3.Error as exc:
        # SQLite's diagnostic strings may include private schema text. Emit only a safe code.
        result["error"] = "SQLite could not complete a restore or database check."
        result["sqlite_error"] = getattr(exc, "sqlite_errorname", "unknown")
        code = 1
    result["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    result["status"] = {0: "passed", 1: "failed", 2: "invalid_input"}[code]
    return result, code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="standalone SQLite backup file")
    parser.add_argument("--min-rows", type=parse_assertion, action="append", default=[],
                        metavar="TABLE=N", help="require a regular table and at least N rows; repeatable")
    parser.add_argument("--max-mib", type=int, default=1024, help="maximum backup size (default 1024 MiB)")
    parser.add_argument("--timeout", type=int, default=120, help="cooperative budget in seconds (default 120)")
    parser.add_argument("--json", action="store_true", help="output JSON evidence")
    args = parser.parse_args(argv)
    if not 1 <= args.max_mib <= 1024**2 or not 1 <= args.timeout <= 86400:
        parser.error("size and timeout limits must be positive and within documented bounds")
    tables = [table for table, _ in args.min_rows]
    if len(tables) > MAX_ASSERTIONS or len(set(tables)) != len(tables):
        parser.error("specify at most 100 distinct table assertions")
    result, code = rehearse(args)
    if args.json:
        print(json.dumps(result, ensure_ascii=True))
    else:
        print(f"Restore rehearsal: {result['status'].upper()} ({result['elapsed_ms']} ms)")
        if "source" in result:
            print(f"Backup SHA-256: {result['source']['sha256']}")
        for check in result["checks"]:
            label = check["check"] + (" " + ascii(check["table"]) if "table" in check else "")
            detail = ""
            if "minimum" in check:
                detail = " (needs %d; %s)" % (
                    check["minimum"], check.get("reason", f"found at least {check.get('observed_at_least', 0)}"))
            print(f"{'PASS' if check['passed'] else 'FAIL'} {label}{detail}")
        if "error" in result:
            print(result["error"])
    return code


if __name__ == "__main__":
    sys.exit(main())
