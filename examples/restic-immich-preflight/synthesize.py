"""Generate tiny deterministic COPY dumps and two successive media snapshots."""
import gzip
import hashlib
from pathlib import Path
import sys

mode, root = sys.argv[1], Path(sys.argv[2])
base = root / 'snapshots'
directory = base / 'library'
directory.mkdir(parents=True, exist_ok=True)
shared = (1, 'shared.jpg', b'shared')
new = (2, 'new.jpg', b'new')
if mode == 'initial':
    (directory / shared[1]).write_bytes(shared[2])
    (directory / new[1]).write_bytes(new[2])
    for label, entries in (('older', [shared]), ('current', [shared, new])):
        prefix = '-- PostgreSQL database dump\nCOPY public.asset (id, "originalPath", checksum, "checksumAlgorithm", "isExternal") FROM stdin;\n'
        rows = ''.join(f'00000000-0000-4000-8000-{i:012d}\t/data/library/{name}\t\\\\x{hashlib.sha1(value).hexdigest()}\tsha1\tf\n' for i,name,value in entries)
        text = prefix + rows + '\\.\n-- PostgreSQL database dump complete\n'
        (root / f'{label}.sql.gz').write_bytes(gzip.compress(text.encode(), mtime=0))
elif mode == 'bad':
    (directory / new[1]).write_bytes(b'n\0w')
else:
    raise SystemExit('unknown fixture mode')
