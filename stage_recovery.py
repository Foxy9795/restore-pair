#!/usr/bin/env python3
"""Stage only hash-verified managed originals into a newly created folder."""
from __future__ import annotations
import argparse, hashlib, hmac, json, stat, sys
from pathlib import Path
from restore_pair import mapped_path, read_dump, stage_path_conflicts, stage_path_problem

def validate_plan(plan, sources, rows):
    if not isinstance(plan,dict) or plan.get("complete") is not True or plan.get("unavailable")!={} or type(plan.get("db")) is not int or plan["db"]<1: 
        raise ValueError("plan is incomplete")
    entries=plan.get("entries")
    if not isinstance(entries,dict) or not entries: raise ValueError("no entries")
    normalized={}
    expected={}
    for identity,row in rows.items():
        if row is None: raise ValueError("database contains unverifiable originals")
        rel,digest=row
        if rel in expected and expected[rel][0]!=digest: raise ValueError("database has conflicting content for the same path")
        expected.setdefault(rel,(digest,set()))[1].add(identity)
    for filename,item in entries.items():
        rel=mapped_path(filename)
        if rel is None or rel.as_posix()!=filename or stage_path_problem(rel):
            raise ValueError("plan has an unsupported media path")
        if type(item.get("media")) is not int or not 1<=item["media"]<=len(sources):
            raise ValueError("snapshot index out of range")
        digest=item.get("sha1")
        if not isinstance(digest,str) or len(digest)!=40 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("invalid SHA-1 digest")
        identities=item.get("assets")
        if not isinstance(identities,list) or any(not isinstance(x,str) for x in identities):
            raise ValueError("plan has invalid asset IDs")
        if expected.get(rel)!=(digest,set(identities)):
            raise ValueError("plan does not match the selected database")
        normalized[rel]=(sources[item["media"]-1],digest)
    if stage_path_conflicts(normalized): raise ValueError("colliding destination paths")
    if set(normalized)!=set(expected): raise ValueError("plan does not cover the selected database")
    return normalized

def resolve_source(root, rel):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("source must be a stationary non-symlink directory")
    p=root
    for i,part in enumerate(rel.parts):
        p=p/part; mode=p.lstat().st_mode
        ok=stat.S_ISDIR(mode) if i<len(rel.parts)-1 else stat.S_ISREG(mode)
        if not ok: raise ValueError(f"unsupported source object: {rel}")
    return p

def stage(report, sources, destination, dump):
    manifest=report.get("newest_db_mixed_plan")
    entries=validate_plan(manifest,sources,read_dump(dump))
    dest=destination.resolve(strict=False)
    canon=[r.resolve(strict=True) for r in sources]
    if any(dest.is_relative_to(base) or base.is_relative_to(dest) for base in canon):
        raise ValueError("destination overlaps a media snapshot")
    checked={rel:(resolve_source(root,rel),digest) for rel,(root,digest) in entries.items()}
    if destination.is_symlink(): raise ValueError("destination is a symlink")
    destination.mkdir(mode=0o700,parents=False,exist_ok=False)
    state=destination/"INCOMPLETE.json"
    with state.open("x",encoding="utf-8") as handle:
        handle.write('{"complete":false,"reason":"staging not completed"}\n')
    total=0
    for rel,(source,wanted) in sorted(checked.items()):
        to=destination/rel
        to.parent.mkdir(parents=True,exist_ok=True)
        content=hashlib.sha1()
        with source.open("rb") as r, to.open("xb") as w:
            for buf in iter(lambda:r.read(1024*1024),b""):
                content.update(buf); w.write(buf)
        if not hmac.compare_digest(content.hexdigest(),wanted):
            to.unlink()
            raise ValueError(f"source failed verification while copying: {rel}; destination remains marked incomplete")
        total+=1
    finish={"complete":True,"db":manifest["db"],"staged_originals":total,"scope":"managed originals only"}
    pending=destination/".verified-manifest.tmp"
    with pending.open("x",encoding="utf-8") as handle: handle.write(json.dumps(finish)+"\n")
    pending.rename(destination/"COMPLETE.json")
    state.unlink()
    return finish

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True,help="same latest database dump used to make the mixed plan")
    p.add_argument("--media",type=Path,action="append",required=True,help="same oldest-first order used to create the plan; read-only")
    p.add_argument("--destination",type=Path,required=True,help="must not exist")
    a=p.parse_args()
    try: result=stage(json.loads(a.plan.read_text(encoding="utf-8")),a.media,a.destination,a.db)
    except (OSError,ValueError,TypeError,AttributeError,KeyError) as exc:
        print(f"staging not complete: {exc}",file=sys.stderr); return 2
    print(json.dumps(result)); return 0

if __name__=="__main__": sys.exit(main())
