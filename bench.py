"""Measure the private checker on many tiny synthetic originals. Not a throughput benchmark for photos."""
from pathlib import Path
import json, os, subprocess, sys, tempfile, time
from test_restore_pair import identifier, make_dump
count=int(sys.argv[1]) if len(sys.argv)>1 else 10000
my_dir=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(prefix='restore-pair-scale-') as name:
    root=Path(name)
    sets=[root/f"media-{i}" for i in range(4)]
    for m in sets: (m/'library').mkdir(parents=True)
    items=[]
    for i in range(count):
        data=f'file-{i:06}'.encode()
        file=f'library/{i:06}.png'
        (sets[0]/file).write_bytes(data)
        for j in (1,2,3):
            if j==3 and i % 971==0: continue
            os.link(sets[0]/file, sets[j]/file)
        items.append((i+1, "/data/"+file,data,"sha1"))
    dumps=[make_dump(root/f"db-{i}.sql.gz", items[:n]) for i,n in enumerate((count//2,count,count))]
    t=time.perf_counter()
    p=subprocess.run([sys.executable,str(my_dir/'restore_pair.py'),*[x for d in dumps for x in ('--db',str(d))],
                      *[x for m in sets for x in ('--media',str(m))]],capture_output=True,check=True,text=True)
    s=json.loads(p.stdout)
    assert s['recommendation']['db']==3 and s['recommendation']['media']==3 and s['recommendation']['verified']==count
    assert s['newest_pair']['verified']==count-((count-1)//971+1)
    print(json.dumps({"asset_references_in_newest_database":count,"candidate_pairs":len(s['pairs']),"seconds_cli_wall":round(time.perf_counter()-t,3),"newest_missing":count-s['newest_pair']['verified'],"recommended_verified":count,"fixture":"small fake files on local scratch, hardlinked across media snapshots, warm cache, no network storage"}))
