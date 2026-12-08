// Integration: PostgreSQL in WebAssembly, pg_dump's actual COPY format, and COPY restore.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { gzipSync, gunzipSync } from 'node:zlib';
import { fileURLToPath, pathToFileURL } from 'node:url';

const pkg = (f) => pathToFileURL(path.resolve(process.argv[2],f)).href;
const {PGlite} = await import(pkg('@electric-sql/pglite/dist/index.js'));
const {pgDump} = await import(pkg('@electric-sql/pglite-tools/dist/index.js'));
const cli = fileURLToPath(new URL('./restore_pair.py',import.meta.url));
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'restore-pair-wasm-'));
const db=await PGlite.create(), scratch=await PGlite.create();
const id=n=>'01000000-0000-4000-8000-'+String(n).padStart(12,'0');
const sha=(bytes,algorithm='sha1')=>createHash(algorithm).update(bytes).digest('hex');
const schema='CREATE TABLE public.asset (id uuid primary key, "originalPath" text NOT NULL, checksum bytea NOT NULL, "checksumAlgorithm" text NOT NULL, "isExternal" boolean NOT NULL);';
try {
  await db.exec(schema+'CREATE TABLE public.albums (id integer, title text); INSERT INTO public.albums VALUES (1,\'Family\');');
  await scratch.exec(schema);
  const assets=['photo A original','photo B original','photo C original'];
  const dumps=[];
  for(const [i,bytes] of assets.entries()) {
    await db.query('INSERT INTO public.asset VALUES ($1,$2,decode($3,\'hex\'),\'sha1\',false)',[id(i+1),'/data/library/'+(i+1)+'.jpg',sha(bytes)]);
    const dump=await (await pgDump({pg:db})).text();
    await db.exec("ROLLBACK; SET default_transaction_read_only TO off; SET search_path TO public;");
    assert.match(dump,/^COPY public.asset /m);
    assert.match(dump,/^-- PostgreSQL database dump complete/m);
    const file=path.join(tmp,'db-'+(i+1)+'.sql.gz');
    fs.writeFileSync(file,gzipSync(dump));dumps.push(file);
  }
  const sets=[[assets[0]],assets,[assets[0],'wrong bytes']];
  const roots=sets.map((s,i)=>{
    const root=path.join(tmp,'media-'+(i+1));fs.mkdirSync(path.join(root,'library'),{recursive:true});
    s.forEach((bytes,j)=>fs.writeFileSync(path.join(root,'library',(j+1)+'.jpg'),bytes));
    return root;
  });
  const fingerprint=()=>Object.fromEntries([...dumps,...roots.flatMap(r=>fs.readdirSync(r+'/library').map(p=>r+'/library/'+p))].map(p=>[p,sha(fs.readFileSync(p),'sha256')]));
  const before=fingerprint();
  const args=[cli,...dumps.flatMap(p=>['--db',p]),...roots.flatMap(p=>['--media',p])];
  const test=spawnSync('python3',args,{encoding:'utf8'});
  assert.equal(test.status,0,test.stderr);
  const report=JSON.parse(test.stdout);
  assert.equal(report.pairs.length,9);
  assert.deepEqual(report.newest_pair.problems,{[id(2)]:'checksum mismatch',[id(3)]:'missing'});
  const {db:di,media:mi,verified}=report.recommendation;
  assert.deepEqual([di,mi,verified],[3,2,3]);
  assert.deepEqual(fingerprint(),before);
  const selected=gunzipSync(fs.readFileSync(dumps[di-1])).toString();
  const copy=selected.match(/^COPY public\.asset (\([^\n]+\)) FROM stdin;\n([\s\S]*?)^\\\.\s*$/m);
  assert(copy);
  await scratch.query("COPY public.asset "+copy[1]+" FROM '/dev/blob'", [], {blob:new Blob([copy[2]])});
  const result=await scratch.query('SELECT id, "originalPath", encode(checksum,\'hex\') AS sha FROM public.asset ORDER BY id');
  assert.equal(result.rows.length,3);
  for (const row of result.rows) {
    assert.equal(sha(fs.readFileSync(path.join(roots[mi-1],row.originalPath.slice('/data/'.length)))),row.sha);
  }
  const version=(await db.query("show server_version")).rows[0].server_version;
  console.log('PostgreSQL '+version+' (WASM): 9 native dump pairs; newest 1/3, selected 3/3; COPY restored to fresh database and all checksums match; inputs unchanged.');
} finally {
  await db.close(); await scratch.close(); fs.rmSync(tmp,{recursive:true});
}
