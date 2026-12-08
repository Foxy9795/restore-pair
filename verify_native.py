"""Integration test: native PostgreSQL stores fixture data, dumps it, and restores the selected dump."""
import gzip, hashlib, json, os, secrets, socket, subprocess, sys, tempfile
from pathlib import Path
from restore_pair import run
from test_restore_pair import identifier
pgbin=Path(sys.argv[1]).resolve()
def call(binary,*args,input=None):
    p=subprocess.run([str(pgbin/binary),*map(str,args)],input=input,capture_output=True,timeout=30)
    if p.returncode: raise RuntimeError(f"{binary} failed: {p.stderr.decode(errors='replace')}")
    return p.stdout
def marker(v): return hashlib.sha256(v).hexdigest()
with tempfile.TemporaryDirectory(prefix="rp-pg-") as home:
    root=Path(home)
    with socket.socket() as sock: sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
    passwd=secrets.token_hex(24); pw=root/"pw"; pw.write_text(passwd); pw.chmod(0o600); os.environ["PGPASSWORD"]=passwd
    data=root/"data"
    call("initdb","-D",data,"-U","postgres","--encoding=UTF8","--locale=C","--auth-local=trust","--auth-host=scram-sha-256","--pwfile",pw)
    pgopts=["-h","127.0.0.1","-p",port,"-U","postgres","-X","-v","ON_ERROR_STOP=1"]
    pgconn=["-h","127.0.0.1","-p",port,"-U","postgres"]
    try:
        call("pg_ctl","-D",data,"-o",f"-c listen_addresses=127.0.0.1 -p {port} -c unix_socket_directories=''","-l",root/"postgres.log","-w","start")
    except RuntimeError:
        log=root/"postgres.log"
        if log.exists(): print(log.read_text(),file=sys.stderr)
        raise
    try:
        def sql(code,db="postgres"): return call("psql",*pgopts,"-d",db,"-At",input=code.encode()).decode().strip()
        print("native PostgreSQL:",sql("SHOW server_version;"))
        sql("CREATE DATABASE sandbox;")
        sql("CREATE DATABASE restored;")
        sql('CREATE TABLE public.asset (id UUID PRIMARY KEY, "originalPath" TEXT NOT NULL, checksum BYTEA NOT NULL, "checksumAlgorithm" TEXT NOT NULL, "isExternal" BOOLEAN NOT NULL); CREATE TABLE public.albums (id INTEGER, name TEXT); INSERT INTO public.albums VALUES (1,\'Family\');',"sandbox")
        values=[b"photo A original",b"photo B original",b"photo C original"]
        dbs=[];media=[]
        for i,value in enumerate(values,1):
            digest=hashlib.sha1(value).hexdigest()
            sql(f"""INSERT INTO public.asset VALUES ('{identifier(i)}','/data/library/{i}.jpg',decode('{digest}','hex'),'sha1',false);""","sandbox")
            raw=call("pg_dump",*pgconn,"--clean","--if-exists","sandbox")
            assert b"COPY public.asset " in raw and b"-- PostgreSQL database dump complete" in raw
            db=root/f"db-{i}.sql.gz";db.write_bytes(gzip.compress(raw));dbs.append(db)
        sets=[{1:values[0]},dict(enumerate(values,1)),{1:values[0],2:b"changed bytes"}]
        for i,files in enumerate(sets,1):
            m=root/f"media-{i}";(m/"library").mkdir(parents=True);media.append(m)
            for k,b in files.items(): (m/"library"/f"{k}.jpg").write_bytes(b)
        inputs=dbs+[p for m in media for p in m.rglob("*.jpg")]
        before={p:marker(p.read_bytes()) for p in inputs}
        cli=subprocess.run([sys.executable,str(Path(__file__).with_name("restore_pair.py")),
            *sum((["--db",str(p)] for p in dbs),[]),
            *sum((["--media",str(p)] for p in media),[])],capture_output=True,text=True,check=True)
        report=json.loads(cli.stdout)
        a,b=report["newest_pair"],report["recommendation"]
        assert a["verified"]==1 and set(a["problems"].values())=={"checksum mismatch","missing"}
        assert (b["db"],b["media"],b["verified"])==(3,2,3)
        call("psql",*pgopts,"-d","restored",input=gzip.decompress(dbs[b["db"]-1].read_bytes()))
        rows=sql('select id,"originalPath",encode(checksum,\'hex\') from public.asset order by id;',"restored").splitlines()
        assert len(rows)==3
        for row in rows:
            i,path,digest=row.split("|")
            selected=media[b["media"]-1]/Path(path).relative_to("/data")
            assert hashlib.sha1(selected.read_bytes()).hexdigest()==digest
        assert before=={p:marker(p.read_bytes()) for p in inputs}
        assert run(dbs[1:],media[2:])["recommendation"] is None
        print("native dump integration: 9 pairs, newest 1/3, selected 3/3, SQL restore verified, no input changes")
    finally:
        call("pg_ctl","-D",data,"-m","fast","-w","stop")
