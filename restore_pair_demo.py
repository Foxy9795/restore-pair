"""Small disposable Immich fixture used by the installed quickstart."""
from __future__ import annotations

import gzip
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from restore_pair import run


def scenario() -> dict:
    """Verify synthetic database and media copies, then remove the temp directory."""
    paths = ["library/one.jpg", "upload/two.jpg", "library/three.jpg"]
    contents = [b"one", b"two", b"three"]
    records = []
    for i, (path, data) in enumerate(zip(paths, contents), 1):
        asset = f"00000000-0000-4000-8000-{i:012d}"
        checksum = hashlib.sha1(data).hexdigest()
        records.append(f"{asset}\t{path}\t\\\\x{checksum}\tsha1\tf")
    with TemporaryDirectory(prefix="restore-pair-demo-") as temp:
        root = Path(temp)
        dbs, snapshots = [], []
        for i in range(1, 4):
            db = root / f"db-{i}.sql.gz"
            lines = [
                "-- PostgreSQL database dump",
                'COPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;',
                *records[:i],
                "\\.",
                "-- PostgreSQL database dump complete",
            ]
            db.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode()))
            dbs.append(db)
        for i, data in enumerate([contents[:1], contents, [contents[0], b"wrong"]], 1):
            snap = root / f"media-{i}"
            for path, value in zip(paths, data):
                file = snap / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(value)
            snapshots.append(snap)
        return run(dbs, snapshots)
