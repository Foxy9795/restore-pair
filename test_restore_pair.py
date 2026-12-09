import gzip, hashlib, json, subprocess, sys, tempfile, unittest
from pathlib import Path
import restore_pair as rp

SCRIPT=Path(__file__).with_name("restore_pair.py")
def identifier(n): return f"00000000-0000-4000-8000-{n:012d}"
def make_dump(path, items, *, old=False, truncated=False):
    t="assets" if old else "asset"
    cols='id, "originalPath", checksum' + ('' if old else ', "checksumAlgorithm", "isExternal"')
    lines=[b"-- PostgreSQL database dump",f"COPY public.{t} ({cols}) FROM stdin;".encode()]
    for n,p,data,mode in items:
        sha=hashlib.sha1(data).hexdigest()
        cols=[identifier(n),p,"\\\\x"+sha]+([] if old else [mode,"f"])
        lines.append("\t".join(cols).encode())
    if not truncated: lines.extend([b"\\.",b"-- PostgreSQL database dump complete"])
    content=b"\n".join(lines)+b"\n"
    path.write_bytes(gzip.compress(content) if path.suffix==".gz" else content)
    return path

class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def dump(self,n, items, **opts):
        return make_dump(self.root/f"db-{n}.sql.gz",items,**opts)
    def media(self,n, items):
        root=self.root/f"media-{n}";root.mkdir()
        for p,data in items.items():
            path=root/p;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
        return root
    def cli(self,dumps,media,*flags):
        args=[sys.executable,str(SCRIPT),*flags]
        for d in dumps: args += ["--db",str(d)]
        for m in media: args += ["--media",str(m)]
        return subprocess.run(args,capture_output=True,text=True,timeout=10)
    def trio(self):
        a=(1,"/data/library/one.jpg",b"one","sha1")
        b=(2,"/data/upload/two.jpg",b"two","sha1")
        c=(3,"library/three.jpg",b"three","sha1")
        db=[self.dump(1,[a],old=True),self.dump(2,[a,b]),self.dump(3,[a,b,c])]
        good={"library/one.jpg":b"one","upload/two.jpg":b"two","library/three.jpg":b"three"}
        files=[self.media(1,{"library/one.jpg":b"one"}),self.media(2,good),
                self.media(3,{"library/one.jpg":b"one","upload/two.jpg":b"wrong"})]
        return db,files
    def test_complementary_snapshots_can_recover_newest_database_without_a_pair(self):
        a=(1,"/data/library/a",b"A","sha1"); b=(2,"/data/library/b",b"B","sha1")
        d=self.dump(1,[a,b]); m1=self.media(1,{"library/a":b"A"}); m2=self.media(2,{"library/b":b"B"})
        normal=self.cli([d],[m1,m2]); self.assertEqual(normal.returncode,3,normal.stderr)
        mixed=self.cli([d],[m1,m2],"--plan-mixed"); self.assertEqual(mixed.returncode,0,mixed.stderr)
        out=json.loads(mixed.stdout)
        self.assertIsNone(out["recommendation"])
        plan=out["newest_db_mixed_plan"]
        self.assertTrue(plan["complete"])
        self.assertEqual(plan["verified"],2)
        self.assertEqual({k:v["media"] for k,v in plan["entries"].items()},{"library/a":1,"library/b":2})
        self.assertEqual((m1/"library/a").read_bytes(),b"A")
        self.assertFalse((m1/"library/b").exists())
    def test_mixed_plan_refuses_conflicting_content_at_one_destination(self):
        a=(1,"library/a",b"A","sha1"); b=(2,"library/a",b"B","sha1")
        d=self.dump(1,[a,b]); m1=self.media(1,{"library/a":b"A"}); m2=self.media(2,{"library/a":b"B"})
        mixed=self.cli([d],[m1,m2],"--plan-mixed"); self.assertEqual(mixed.returncode,3,mixed.stderr)
        plan=json.loads(mixed.stdout)["newest_db_mixed_plan"]
        self.assertFalse(plan["complete"]);self.assertFalse(plan["entries"])
        self.assertEqual(set(plan["unavailable"]),{identifier(1),identifier(2)})
    def test_mixed_casefold_collision_cannot_claim_complete(self):
        a=(1,"library/Alpha.jpg",b"A","sha1"); b=(2,"library/alpha.jpg",b"B","sha1")
        d=self.dump(1,[a,b]); m1=self.media(1,{"library/Alpha.jpg":b"A"}); m2=self.media(2,{"library/alpha.jpg":b"B"})
        q=self.cli([d],[m1,m2],"--plan-mixed")
        self.assertEqual(q.returncode,3,q.stderr)
        plan=json.loads(q.stdout)["newest_db_mixed_plan"]
        self.assertFalse(plan["complete"]); self.assertEqual(len(plan["unavailable"]),2)
    def test_mixed_file_directory_collision_cannot_claim_complete(self):
        a=(1,"library/item",b"A","sha1"); b=(2,"library/item/leaf",b"B","sha1")
        d=self.dump(1,[a,b]); m1=self.media(1,{"library/item":b"A"}); m2=self.media(2,{"library/item/leaf":b"B"})
        q=self.cli([d],[m1,m2],"--plan-mixed")
        self.assertEqual(q.returncode,3,q.stderr)
        plan=json.loads(q.stdout)["newest_db_mixed_plan"]
        self.assertFalse(plan["complete"]); self.assertEqual(len(plan["unavailable"]),2)
    def test_fallback_discloses_changed_file_bytes_and_path_on_same_id(self):
        old=self.dump(1,[(1,"library/old.jpg",b"old","sha1")])
        new=self.dump(2,[(1,"library/new.jpg",b"new","sha1")])
        snap=self.media(1,{"library/old.jpg":b"old"})
        q=self.cli([old,new],[snap]);self.assertEqual(q.returncode,0,q.stderr)
        pick=json.loads(q.stdout)["recommendation"]
        self.assertEqual(pick["newest_database_ids_absent"],[])
        self.assertEqual(pick["newest_ids_with_different_original"],[identifier(1)])
        self.assertEqual(pick["newest_ids_with_different_path"],[identifier(1)])
    def test_cli_prefers_latest_database_and_matching_older_media_without_writing(self):
        db,media=self.trio()
        contents={p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        r=self.cli(db,media);self.assertEqual(r.returncode,0,r.stderr)
        obj=json.loads(r.stdout)
        self.assertEqual(len(obj["pairs"]),9)
        self.assertEqual(obj["newest_pair"]["problems"],{identifier(2):"checksum mismatch",identifier(3):"missing"})
        self.assertEqual((obj["recommendation"]["db"],obj["recommendation"]["media"],obj["recommendation"]["verified"]),(3,2,3))
        self.assertEqual(contents,{p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
    def test_no_complete_pair(self):
        d,m=self.trio(); q=self.cli(d[1:],m[2:])
        self.assertEqual(q.returncode,3,q.stderr)
        self.assertIsNone(json.loads(q.stdout)["recommendation"])
    def test_older_database_names_newer_records_that_are_not_restored(self):
        d,m=self.trio(); q=self.cli(d,m[2:]); self.assertEqual(q.returncode,0,q.stderr)
        self.assertEqual(json.loads(q.stdout)["recommendation"]["newest_database_ids_absent"],[identifier(2),identifier(3)])
    def test_symlinks_are_not_followed(self):
        db=[self.dump(1,[(1,"library/one",b"secret","sha1")])]
        m=self.media(1,{})
        p=self.root/"outside";p.write_bytes(b"secret")
        (m/"library").mkdir()
        try: (m/"library"/"one").symlink_to(p)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("creating symlinks requires elevated rights on this Windows host")
            raise
        q=self.cli(db,[m]); self.assertEqual(q.returncode,3,q.stderr)
        self.assertEqual(json.loads(q.stdout)["newest_pair"]["problems"],{identifier(1):"symlink"})
    def test_path_checksum_is_not_content_verification(self):
        p=self.dump(1,[(1,"library/a",b"foo","sha1-path")])
        m=self.media(1,{"library/a":b"foo"})
        q=self.cli([p],[m]); self.assertEqual(q.returncode,3,q.stderr)
    def test_traversal_is_refused(self):
        p=self.dump(1,[(1,"library/../outside",b"foo","sha1")])
        m=self.media(1,{"outside":b"foo"})
        q=self.cli([p],[m]); self.assertEqual(q.returncode,3,q.stderr)
    def test_truncated_copy_errors(self):
        p=self.dump(1,[(1,"library/a",b"foo","sha1")],truncated=True)
        m=self.media(1,{"library/a":b"foo"})
        self.assertEqual(self.cli([p],[m]).returncode,2)
    def test_pg_dumpall_sections_and_terminal_cluster_footer(self):
        p=make_dump(self.root/"database.sql",[(1,"library/a",b"foo","sha1")])
        start=rp.DATABASE_START+b"\n"
        end=rp.DATABASE_END+b"\n"
        asset=p.read_bytes().removeprefix(start).removesuffix(end)
        media=self.media(1,{"library/a":b"foo"})
        head=b"--\n"+rp.CLUSTER_START+b"\n--\n\n"
        # The native wrapper puts connects before the header for databases
        # that already exist, and inside the header for created databases.
        earlier=b"\\connect template1\n"+start+end
        matched=start+b'\\connect "immich library"\n'+asset
        later=b"\\connect postgres\n"+start+end
        tail=b"--\n"+rp.CLUSTER_END+b"\n--\n\n"
        sibling=(b"COPY public.other (txt) FROM stdin;\n"+rp.DATABASE_END+b"\n"+
                 rp.CLUSTER_END+b"\n"+b"\\.\n")
        valid=head+earlier+matched+sibling+end+later+tail
        cases={
            "uncompressed": (valid, 0),
            "earlier_footer_only": (head+earlier+matched, 2),
            "no_cluster_footer": (head+earlier+matched+end+later, 2),
            "foreign_footer": (head+earlier+matched+later+tail, 2),
            "foreign_connect_before_footer": (head+earlier+matched+b"\\connect unrelated\n"+end+tail, 2),
            "copy_text_is_not_a_footer": (head+earlier+matched+sibling+tail, 2),
            "truncated_other_copy": (head+earlier+matched+sibling.removesuffix(b"\\.\n")+end+tail, 2),
            "malformed_terminal_block": (valid.removesuffix(b"--\n\n"), 2),
            "trailing_statement": (valid+b"SELECT 0;\n", 2),
            "asset_without_connect": (head+earlier+start+asset+end+tail, 2),
            "lowercase_copy_keyword": (
                head+earlier+matched+sibling.replace(b"COPY ",b"copy ",1)+end+tail, 2
            ),
            "indented_copy_keyword": (head+earlier+matched+b" \t"+sibling+end+tail, 2),
            "bare_copy_keyword": (head+earlier+matched+b"COPY\n"+sibling+end+tail, 2),
            "copy_after_same_line_statement": (
                head+earlier+matched+b"SELECT 1; "+sibling+end+tail, 2
            ),
            "copy_after_same_line_comment": (
                head+earlier+matched+b"/* harmless */ "+sibling+end+tail, 2
            ),
            "unterminated_statement_at_footer": (
                head+earlier+matched+b"CREATE TABLE incomplete (\n"+end+tail, 2
            ),
            "copy_identifier_in_table_definition": (
                head+earlier+matched+b"CREATE TABLE helper (\n  copy text\n);\n"+end+tail, 0
            ),
            "unsupported_multiline_copy_header": (
                head+earlier+matched+b'COPY public."unusual\nname" (payload) FROM stdin;\n'+end+tail, 2
            ),
            "late_cluster_header": (earlier+head+matched+end+later+tail, 2),
            "single_database_footer_before_asset": (start+end+asset, 2),
            "concatenated_plain": (earlier+matched+end, 2),
        }
        for name,(contents,expected) in cases.items():
            with self.subTest(name=name):
                f=self.root/f"{name}.sql"
                f.write_bytes(contents)
                result=subprocess.run([sys.executable,"-m","restore_pair_cli","immich","--format","json", "--db",str(f),"--media",str(media)], cwd=SCRIPT.parent,capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,expected,result.stderr)
                if expected==2:
                    self.assertIn("unrecognized or incomplete pg_dump",result.stderr)
                    self.assertFalse(result.stdout)
                else:
                    self.assertEqual(json.loads(result.stdout)["recommendation"]["verified"],1)
                self.assertEqual(f.read_bytes(),contents)
        gz=self.root/"cluster.sql.gz"
        gz.write_bytes(gzip.compress(valid))
        self.assertEqual(self.cli([gz],[media]).returncode,0)
    def test_pg_dump_markers_inside_generated_sql_are_not_control_lines(self):
        p=make_dump(self.root/"quotes.sql",[(1,"library/a",b"foo","sha1")])
        media=self.media(1,{"library/a":b"foo"})
        start=rp.DATABASE_START+b"\n"
        end=rp.DATABASE_END+b"\n"
        original=p.read_bytes()
        asset=original.removeprefix(start).removesuffix(end)
        imitation=b"--\n"+end+b"--\n"
        cases=[
            (b"CREATE FUNCTION note() RETURNS text LANGUAGE sql AS $fixture$\n",
             b" SELECT 'fixture' $fixture$;\n"),
            (b"COMMENT ON TABLE example IS 'literal ''text''\n",b"continued';\n"),
            (b"COMMENT ON TABLE example IS E'contains \\'quoted\\' text\n",b"continued';\n"),
            (b'CREATE TABLE "identifier "" split\n',b'continued" (id int);\n'),
            (b"/* outer /* nested */\n",b"*/\n"),
        ]
        for prefix,suffix in cases:
            with self.subTest(prefix=prefix):
                p.write_bytes(start+prefix+imitation+suffix+asset+end)
                self.assertEqual(self.cli([p],[media]).returncode,0)
                p.write_bytes(start+asset+prefix+imitation)
                result=self.cli([p],[media])
                self.assertEqual(result.returncode,2,result.stderr)
                self.assertFalse(result.stdout)
        cluster=b"--\n"+rp.CLUSTER_START+b"\n--\n"+start+b"\\connect immich\n"
        outer=b"--\n"+rp.CLUSTER_END+b"\n--\n"
        p.write_bytes(cluster+asset+b"COMMENT ON TABLE example IS 'continued\n"+imitation+outer)
        result=self.cli([p],[media])
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertFalse(result.stdout)
    def test_plain_database_accepts_native_trailing_unrestrict(self):
        d=make_dump(self.root/"plain.sql",[(1,"library/a",b"foo","sha1")])
        bounds=b"\\unrestrict matchedKey\n"
        d.write_bytes(d.read_bytes()+bounds)
        media=self.media(1,{"library/a":b"foo"})
        self.assertEqual(self.cli([d],[media]).returncode,0)
    def test_opt_in_standalone_trailer_preserves_legacy_and_rejects_early_close(self):
        dump=make_dump(self.root/"fixture.sql",[(1,"library/a",b"foo","sha1")])
        base=dump.read_bytes()
        head=b"--\n"+rp.DATABASE_START+b"\n--\n\n\\restrict fixtureKey\n\n"
        body=base.removeprefix(rp.DATABASE_START+b"\n").removesuffix(rp.DATABASE_END+b"\n")
        marker=b"--\n"+rp.DATABASE_END
        footer=marker+b"\n--\n\n\\unrestrict fixtureKey\n\n"
        valid=head+body+footer
        media=self.media(1,{"library/a":b"foo"})
        literal=b"COMMENT ON TABLE example IS 'quoted data\n\\unrestrict WrongKey\nend';\n"
        copy_field=b"COPY public.notes (raw) FROM stdin;\n\\unrestrict WrongKey\n\\.\n"
        cases=[
            ("valid", valid, 0),
            ("quoted-psql-text", head+literal+body+footer, 0),
            ("nonasset-copy-data", head+copy_field+body+footer, 0),
            ("marker-cut", head+body+marker, 2),
            ("missing-key", head+body+marker+b"\n--\n\n", 2),
            ("wrong-final-key", valid.replace(b"\\unrestrict fixtureKey",b"\\unrestrict WrongKey"), 2),
            ("early-key", head+b"\\unrestrict fixtureKey\n\n"+body+footer, 2),
            ("indented-orphan", head.split(b"\\restrict")[0]+b"\t\\unrestrict WrongKey\nSET statement_timeout = 0;\n"+body+marker+b"\n--\n\n", 2),
            ("form-feed-indent", head+b"\f\\unrestrict WrongKey\nSET statement_timeout = 0;\n"+body+footer, 2),
            ("form-feed-separator", head+b"\\unrestrict\fWrongKey\nSET statement_timeout = 0;\n"+body+footer, 2),
            ("vertical-tab-separator", head+b"\\unrestrict\vWrongKey\nSET statement_timeout = 0;\n"+body+footer, 2),
            ("carriage-return-separator", head+b"\\unrestrict\rWrongKey\nSET statement_timeout = 0;\n"+body+footer, 2),
            ("backslash-boundary", head+b"\\unrestrict\\echo note\nSET statement_timeout = 0;\n"+body+footer, 2),
            ("duplicate-close", valid+b"\\unrestrict fixtureKey\n\n", 2),
        ]
        for name, raw, expected in cases:
            with self.subTest(name=name):
                gz=self.root/f"{name}.sql.gz"
                wire=gzip.compress(raw)
                gz.write_bytes(wire)
                argv=[sys.executable,"-B","-m","restore_pair_cli","immich","--format","json",
                      "--db",str(gz),"--media",str(media)]
                legacy=subprocess.run(argv,cwd=SCRIPT.parent,capture_output=True,text=True,timeout=10)
                strict=subprocess.run(argv+["--strict-standalone-dump"],cwd=SCRIPT.parent,
                                      capture_output=True,text=True,timeout=10)
                self.assertEqual(legacy.returncode,0,legacy.stderr)
                self.assertEqual(strict.returncode,expected,strict.stderr)
                if expected==2:
                    self.assertIn("incomplete standalone pg_dump trailer",strict.stderr)
                    self.assertFalse(strict.stdout)
                else:
                    self.assertEqual(strict.stdout,legacy.stdout)
                self.assertEqual(gz.read_bytes(),wire)
    def test_plain_file_and_copy_escape(self):
        self.assertEqual(rp.uncopy(b"tab\\tname"), "tab\tname")
        p=make_dump(self.root/"a.sql",[(1,"library/portable\\055name",b"foo","sha1")])
        m=self.media(1,{"library/portable-name":b"foo"})
        self.assertEqual(self.cli([p],[m]).returncode,0)
    def test_snapshot_order_is_explicit(self):
        p=self.dump(1,[(1,"library/a",b"foo","sha1")])
        a=self.media(1,{"library/a":b"foo"})
        b=self.media(2,{"library/a":b"foo"})
        q=self.cli([p],[a,b]); self.assertEqual(q.returncode,0,q.stderr)
        self.assertEqual(json.loads(q.stdout)["recommendation"]["media"],2)
    def test_sql_outside_copy_is_never_executed(self):
        p=make_dump(self.root/"a.sql",[(1,"library/a",b"foo","sha1")])
        p.write_bytes(b"DROP TABLE public.asset;\n"+p.read_bytes())
        m=self.media(1,{"library/a":b"foo"})
        self.assertEqual(self.cli([p],[m]).returncode,0)
if __name__=="__main__": unittest.main()
