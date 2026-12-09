#!/usr/bin/env python3
"""Read-only prototype for Immich plain pg_dump + unpacked media snapshots."""
import argparse
import gzip
import hashlib
import json
import re
import stat
import sys
import unicodedata
import zlib
from itertools import product
from pathlib import Path, PurePosixPath

COPY = re.compile(r'^COPY (?:"?public"?\.)"?(asset|assets)"? \(([^)]+)\) FROM stdin;$')
HEX = re.compile(r'\\x([0-9a-fA-F]{40})\Z')
ROLES = frozenset(("library", "upload"))
ESCAPES = {b"b":8,b"f":12,b"n":10,b"r":13,b"t":9,b"v":11,b"\\":92}
ESCAPE = re.compile(rb"\\(?:[0-7]{1,3}|x[0-9a-fA-F]{1,2}|.)", re.DOTALL)
UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\Z")
DATABASE_START = b"-- PostgreSQL database dump"
DATABASE_END = b"-- PostgreSQL database dump complete"
CLUSTER_START = b"-- PostgreSQL database cluster dump"
CLUSTER_END = b"-- PostgreSQL database cluster dump complete"
COPY_KEYWORD = re.compile(rb"^[ \t\f\v]*copy(?![A-Za-z_0-9$\x80-\xff])", re.IGNORECASE)
CONNECT = re.compile(rb"^\\connect[ \t]+\S")
INCOMPLETE_DUMP = "unrecognized or incomplete pg_dump"
INCOMPLETE_STANDALONE = "unrecognized or incomplete standalone pg_dump trailer"
RESTRICT = re.compile(rb"^\\restrict ([A-Za-z0-9]+)$")
# Same ASCII whitespace and command-name boundary as the standalone slash
# scanner, limited here to a physical line outside SQL quotes or COPY data.
UNRESTRICT = re.compile(rb"^[ \t\r\f\v]*\\unrestrict(?:[ \t\r\f\v\\]|$)")
SQL_START = re.compile(
    rb"""--|/\*|;|'|"|(?<![A-Za-z_0-9$\x80-\xff])\$(?:[A-Za-z_\x80-\xff][A-Za-z_0-9\x80-\xff]*)?\$"""
)
BLOCK_BOUNDARY = re.compile(rb"/\*|\*/")
SINGLE_END = re.compile(rb"''|'")
ESCAPED_SINGLE_END = re.compile(rb"''|\\.|'")
DOUBLE_END = re.compile(rb'""|"')


class PlainSQLQuotes:
    """Locate control lines outside generated SQL strings and comments."""

    def __init__(self):
        self.delimiter=None
        self.block_depth=0
        self.escaped=False
        self.standard=True
        self.statement_start=True

    @property
    def top_level(self):
        return self.delimiter is None and self.block_depth==0

    def scan(self, line):
        if self.top_level:
            if line.startswith(b"\\"):
                return  # psql directives have different quoting from SQL
            if line in (b"SET standard_conforming_strings = off;",
                        b"SET standard_conforming_strings = on;"):
                self.standard=line.endswith(b"on;")
        pos=0
        while pos<len(line):
            if self.block_depth:
                token=BLOCK_BOUNDARY.search(line,pos)
                if token is None:
                    break
                self.block_depth+=1 if token[0]==b"/*" else -1
                pos=token.end()
            elif self.delimiter==b"'":
                token=(ESCAPED_SINGLE_END if self.escaped else SINGLE_END).search(line,pos)
                if token is None:
                    break
                if token[0]==b"'":
                    self.delimiter=None
                pos=token.end()
            elif self.delimiter==b'"':
                token=DOUBLE_END.search(line,pos)
                if token is None:
                    break
                if token[0]==b'"':
                    self.delimiter=None
                pos=token.end()
            elif self.delimiter is not None:
                end=line.find(self.delimiter,pos)
                if end<0:
                    break
                pos=end+len(self.delimiter)
                self.delimiter=None
            else:
                token=SQL_START.search(line,pos)
                prefix=line[pos:token.start()] if token else line[pos:]
                if prefix.strip():
                    # Canonical COPY is consumed by read_dump before it is
                    # scanned here. Other statement-leading forms cannot safely
                    # be followed as SQL and might conceal COPY data rows.
                    if self.statement_start and COPY_KEYWORD.match(prefix):
                        raise ValueError(INCOMPLETE_DUMP)
                    self.statement_start=False
                if token is None or token[0]==b"--":
                    break
                if token[0]==b"/*":
                    self.block_depth=1
                elif token[0]==b";":
                    self.statement_start=True
                else:
                    self.statement_start=False
                    self.delimiter=token[0]
                    if token[0]==b"'":
                        prefix=token.start()
                        explicit=(prefix>0 and line[prefix-1:prefix] in (b"e",b"E") and
                                  (prefix==1 or not re.fullmatch(rb"[A-Za-z_0-9$\x80-\xff]",line[prefix-2:prefix-1])))
                        self.escaped=explicit or not self.standard
                pos=token.end()


def uncopy(s):
    def dec(match):
        token=match[0][1:]
        if token[:1] == b"x" and len(token)>1: return bytes([int(token[1:],16)])
        if token[:1] in (b"0",b"1",b"2",b"3",b"4",b"5",b"6",b"7"):
            return bytes([int(token,8)%256])
        if token not in ESCAPES: raise ValueError("unsupported COPY escape")
        return bytes([ESCAPES[token]])
    if s==b"\\N": return None
    return ESCAPE.sub(dec,s).decode("utf-8")

def mapped_path(value):
    if not value or "\\" in value or "\0" in value or ".." in value.split("/"):
        return None
    p=PurePosixPath(value)
    parts=p.parts[1:] if p.is_absolute() else p.parts
    if parts and parts[0] in ("data","upload") and len(parts)>=3 and parts[1] in ROLES:
        parts=parts[1:]
    if len(parts)<2 or parts[0] not in ROLES or any(":" in x for x in parts):
        return None
    return Path(*parts)

def read_dump(path, *, strict_standalone=False):
    opener=gzip.open if path.name.endswith(".gz") else open
    rows={}; columns=None; seen=False; closed=False; skip_copy=False
    cluster=False; cluster_end=False; cluster_end_closed=False
    database_count=0; database_open=False
    connected=False; pending_connect=False
    preamble=True; previous=None
    asset_database=None; asset_database_closed=False
    quotes=PlainSQLQuotes()
    standalone_key=None
    standalone_end=None
    with opener(path,"rb") as stream:
        while True:
            try:
                raw=stream.readline(4*1024*1024+1)
            except zlib.error as exc:
                raise ValueError("invalid gzip data in database backup") from exc
            if not raw: break
            if len(raw)>4*1024*1024: raise ValueError("dump line exceeds 4 MiB")
            has_newline=raw.endswith(b"\n")
            raw=raw.rstrip(b"\r\n")
            prior=previous
            previous=raw
            if skip_copy:
                if raw==b"\\.": skip_copy=False
                continue
            if columns is None:
                # Only SQL outside COPY can supply envelope markers. In a
                # cluster it is normal for an earlier database to finish first.
                if cluster_end:
                    if not cluster_end_closed and raw==b"--":
                        cluster_end_closed=True
                    elif raw or not cluster_end_closed:
                        raise ValueError(INCOMPLETE_DUMP)
                    continue
                if standalone_end is not None:
                    if not has_newline or not standalone_end or raw!=standalone_end[0]:
                        raise ValueError(INCOMPLETE_STANDALONE)
                    standalone_end.pop(0)
                    continue
                if (strict_standalone and not cluster and quotes.top_level and
                        UNRESTRICT.match(raw)):
                    raise ValueError(INCOMPLETE_STANDALONE)
                if not quotes.top_level or not quotes.statement_start:
                    quotes.scan(raw)
                    continue
                if raw==CLUSTER_START:
                    if not preamble or cluster:
                        raise ValueError(INCOMPLETE_DUMP)
                    cluster=True
                    continue
                if raw not in (b"", b"--"):
                    preamble=False
                # pg_dumpall connects before the pg_dump header for some
                # existing databases and within it for created databases.
                if cluster and CONNECT.match(raw):
                    if database_open and not connected:
                        connected=True
                    elif not database_open and not pending_connect:
                        pending_connect=True
                    else:
                        raise ValueError(INCOMPLETE_DUMP)
                    continue
                if strict_standalone and not cluster and raw.startswith(b"\\restrict"):
                    key=RESTRICT.fullmatch(raw)
                    if not database_open or standalone_key is not None or not key or not has_newline:
                        raise ValueError(INCOMPLETE_STANDALONE)
                    standalone_key=key[1]
                if raw==DATABASE_START:
                    if database_open or (database_count and not cluster):
                        raise ValueError(INCOMPLETE_DUMP)
                    database_count+=1
                    database_open=True
                    connected=pending_connect
                    pending_connect=False
                    continue
                if raw==DATABASE_END:
                    if not database_open or (cluster and not connected):
                        raise ValueError(INCOMPLETE_DUMP)
                    database_open=False
                    if strict_standalone and not cluster:
                        if not has_newline or prior!=b"--":
                            raise ValueError(INCOMPLETE_STANDALONE)
                        standalone_end=[b"--", b""]
                        if standalone_key is not None:
                            standalone_end.extend([b"\\unrestrict "+standalone_key, b""])
                    if asset_database==database_count and closed:
                        asset_database_closed=True
                    continue
                if raw==CLUSTER_END:
                    if (not cluster or database_open or pending_connect or
                            not asset_database_closed or prior!=b"--"):
                        raise ValueError(INCOMPLETE_DUMP)
                    cluster_end=True
                    continue
                if not COPY_KEYWORD.match(raw):
                    quotes.scan(raw)
                    continue
                if not raw.startswith(b"COPY "):
                    raise ValueError(INCOMPLETE_DUMP)
                if not database_open or (cluster and not connected):
                    raise ValueError(INCOMPLETE_DUMP)
                match=COPY.fullmatch(raw.decode("ascii", errors="replace"))
                if not match:
                    if not raw.endswith(b" FROM stdin;"):
                        # We cannot locate data rows safely when a COPY
                        # instruction differs from the supported producer form.
                        raise ValueError(INCOMPLETE_DUMP)
                    skip_copy=True
                    continue
                if seen: raise ValueError("multiple asset COPY sections")
                seen=True
                asset_database=database_count
                columns=[x.strip().strip('"') for x in match[2].split(",")]
                if len(set(columns))!=len(columns) or not {"id","originalPath","checksum"}<=set(columns):
                    raise ValueError("unknown asset schema")
                continue
            if raw==b"\\.":
                columns=None; closed=True
                continue
            cells=raw.split(b"\t")
            if len(cells)!=len(columns): raise ValueError("invalid COPY field count")
            row=dict(zip(columns,(uncopy(cell) for cell in cells)))
            identity=row["id"]
            if not identity or not UUID.fullmatch(identity) or identity in rows:
                raise ValueError("invalid or repeated asset ID")
            digest=HEX.fullmatch(row["checksum"] or "")
            file_path=mapped_path(row["originalPath"])
            external=row.get("isExternal") in ("t","true")
            mode=row.get("checksumAlgorithm","sha1")
            rows[identity]=(file_path,digest[1].lower()) if (
                file_path and digest and not external and mode=="sha1") else None
    if not (seen and closed and asset_database_closed and not database_open and not skip_copy and quotes.top_level and quotes.statement_start):
        raise ValueError(INCOMPLETE_DUMP)
    if cluster and not cluster_end_closed:
        raise ValueError(INCOMPLETE_DUMP)
    if strict_standalone and not cluster and standalone_end!=[]:
        raise ValueError(INCOMPLETE_STANDALONE)
    if not rows: raise ValueError("asset table is empty, no recovery claim possible")
    return rows

def digest_of(root, rel, cache):
    key=root,rel
    if key not in cache:
        p=root
        try:
            for i,entry in enumerate(rel.parts):
                p=p/entry
                st=p.lstat()
                if stat.S_ISLNK(st.st_mode): cache[key]=(None,"symlink"); break
                if i<len(rel.parts)-1 and not stat.S_ISDIR(st.st_mode):
                    cache[key]=(None,"not-directory"); break
            else:
                if not stat.S_ISREG(st.st_mode): cache[key]=(None,"not-regular")
                else:
                    with p.open("rb") as f: cache[key]=(hashlib.file_digest(f,"sha1").hexdigest(),None)
        except FileNotFoundError: cache[key]=(None,"missing")
        except OSError: cache[key]=(None,"unreadable")
    return cache[key]

def compare(rows, root, cache):
    bad={}
    for identity,row in rows.items():
        if row is None: bad[identity]="not verifiable in supported scope"; continue
        name, expected=row
        value,error=digest_of(root,name,cache)
        if error or value!=expected: bad[identity]=error or "checksum mismatch"
    return {"asset_count":len(rows),"verified":len(rows)-len(bad),"problems":bad}

def stage_path_key(path):
    return tuple(unicodedata.normalize("NFC",part).casefold() for part in path.parts)

def stage_path_problem(path):
    for part in path.parts:
        device=part.split(".",1)[0].casefold()
        if (part.endswith((".", " ")) or any(ord(c)<32 or c in '<>"|?*' for c in part)
                or device in {"con","prn","aux","nul","com1","com2","com3","com4","com5","com6","com7","com8","com9","lpt1","lpt2","lpt3","lpt4","lpt5","lpt6","lpt7","lpt8","lpt9"}):
            return "unsupported portable destination path"
    return None

def stage_path_conflicts(paths):
    keyed={}
    for path in paths:
        keyed.setdefault(stage_path_key(path),[]).append(path)
    bad={path for candidates in keyed.values() if len(candidates)>1 for path in candidates}
    for key, candidates in keyed.items():
        for n in range(1,len(key)):
            prefix=key[:n]
            if prefix in keyed:
                bad.update(candidates)
                bad.update(keyed[prefix])
    return bad

def plan_mixed(rows, roots, cache):
    """Plan recovery from immutable media snapshots; never copies anything."""
    entries={}; unavailable={}; seen={}
    for identity,row in rows.items():
        if row is None:
            unavailable[identity]="not verifiable in supported scope"
            continue
        path,digest=row
        seen.setdefault(path,{}).setdefault(digest,[]).append(identity)
    collisions=stage_path_conflicts(seen)
    for path,versions in seen.items():
        pathname_issue=stage_path_problem(path)
        if path in collisions or pathname_issue:
            for identities in versions.values():
                for identity in identities:
                    unavailable[identity]=pathname_issue or "colliding destination paths"
            continue
        if len(versions)!=1:
            for identities in versions.values():
                for identity in identities:
                    unavailable[identity]="conflicting content for the same destination path"
            continue
        ((digest,identities),)=versions.items()
        source=next((j for j in reversed(range(len(roots)))
                     if digest_of(roots[j],path,cache)==(digest,None)),None)
        if source is None:
            for identity in identities: unavailable[identity]="no matching copy at expected path"
            continue
        entries[path.as_posix()]={"media":source+1,"sha1":digest,"assets":sorted(identities)}
    return {"verified":sum(len(item["assets"]) for item in entries.values()),
            "complete":not unavailable, "entries":entries, "unavailable":unavailable}

def run(dumps,trees,*,include_mixed=False,strict_standalone=False):
    rows=[read_dump(x,strict_standalone=strict_standalone) for x in dumps]
    roots=[]
    for tree in trees:
        if tree.is_symlink() or not tree.is_dir(): raise ValueError("media root must be a real directory")
        roots.append(tree.resolve(strict=True))
    pairs=[]; cache={}
    for i,j in product(range(len(rows)),range(len(roots))):
        pairs.append({"db":i+1,"media":j+1,**compare(rows[i],roots[j],cache)})
    newest=pairs[-1]
    clean=[p for p in pairs if not p["problems"]]
    pick=clean[-1] if clean else None
    if pick:
        selected_rows=rows[pick["db"]-1]
        latest_rows=rows[-1]
        shared=set(selected_rows)&set(latest_rows)
        unknown=[]; updated_content=[]; moved=[]
        for identity in sorted(shared):
            selected,current=selected_rows[identity],latest_rows[identity]
            if selected==current: continue
            if selected is None or current is None:
                unknown.append(identity); continue
            if selected[0]!=current[0]: moved.append(identity)
            if selected[1]!=current[1]: updated_content.append(identity)
        pick={**pick,"newest_database_ids_absent":sorted(set(latest_rows)-set(selected_rows)),
              "newest_ids_with_different_original":updated_content,
              "newest_ids_with_different_path":moved,
              "newest_ids_with_unverifiable_comparison":unknown}
    out={"scope":"referenced managed original files only, not application restore or untracked files",
            "order":"inputs oldest to newest; prefer newest database, then newest compatible media",
            "newest_pair":newest,"recommendation":pick,"pairs":pairs}
    if include_mixed: out["newest_db_mixed_plan"]={"db":len(rows),**plan_mixed(rows[-1],roots,cache)}
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,action="append",required=True,help="plain .sql or .sql.gz, oldest first")
    p.add_argument("--media",type=Path,action="append",required=True,help="unpacked upload storage, oldest first")
    p.add_argument("--plan-mixed",action="store_true",help="show a no-write manifest for combining copies for the newest database")
    args=p.parse_args()
    try:
        output=run(args.db,args.media,include_mixed=args.plan_mixed)
    except (ValueError,OSError,EOFError,UnicodeError) as e:
        print(f"could not verify: {e}",file=sys.stderr); return 2
    print(json.dumps(output,indent=2))
    return 0 if output["recommendation"] or output.get("newest_db_mixed_plan",{}).get("complete") else 3

if __name__=="__main__": sys.exit(main())
