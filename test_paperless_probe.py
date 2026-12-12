import hashlib, json, sqlite3, subprocess, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
from paperless_probe import choose

class Recovery(unittest.TestCase):
    def setUp(self):
        store=tempfile.TemporaryDirectory();self.addCleanup(store.cleanup);self.root=Path(store.name)
        self.databases=[]; self.media=[]
        self.a=b"original A";self.b=b"original B";self.c=b"original C";self.arc=b"PDF-A archive C"
        self.sha=lambda b:hashlib.sha256(b).hexdigest()
        with closing(sqlite3.connect(self.root/'source.db')) as db:
            db.execute("CREATE TABLE documents_document(id INTEGER PRIMARY KEY, filename TEXT, checksum VARCHAR(64) NOT NULL, archive_filename TEXT, archive_checksum VARCHAR(64))")
            records=[(1,'A.pdf',self.sha(self.a),None,None),
                     (2,'renamed/B.pdf',self.sha(self.b),None,None),
                     (3,'C.pdf',self.sha(self.c),'C.pdf',self.sha(self.arc))]
            for n,row in enumerate(records,1):
                db.execute("INSERT INTO documents_document VALUES (?,?,?,?,?)",row);db.commit()
                dest=self.root/f"{n}.sqlite3"
                with closing(sqlite3.connect(dest)) as out:db.backup(out)
                self.databases.append(dest)
        for n, pairs in enumerate([
            {"originals/A.pdf":self.a},
            {"originals/A.pdf":self.a,"originals/renamed/B.pdf":self.b,"originals/C.pdf":self.c,"archive/C.pdf":self.arc},
            {"originals/A.pdf":self.a,"originals/legacy/B.pdf":self.b,"originals/C.pdf":self.c,"archive/C.pdf":b"wrong archive bytes"},
        ],1):
            m=self.root/f"media-{n}";self.media.append(m)
            for name, data in pairs.items():
                f=m/"documents"/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(data)

    def fingerprint(self):
        return {str(f.relative_to(self.root)):self.sha(f.read_bytes()) for f in self.root.rglob("*") if f.is_file()}
    def cli(self,db,media):
        args=[sys.executable,str(Path(__file__).with_name("paperless_probe.py"))]
        for p in db: args += ["--db",str(p)]
        for p in media: args += ["--media",str(p)]
        return subprocess.run(args,capture_output=True,text=True,check=False)
    def test_exact_device_paths_and_archive(self):
        before=self.fingerprint()
        p=self.cli(self.databases,self.media); self.assertEqual(p.returncode,0,p.stderr)
        output=json.loads(p.stdout);self.assertEqual(len(output["pairs"]),9)
        self.assertEqual(output["newest_pair"]["verified"],1)
        self.assertEqual(output["newest_pair"]["failures"],{"2":{"originals":"missing"},"3":{"archive":"checksum mismatch"}})
        chosen=output["recommendation"]
        self.assertEqual((chosen["db"],chosen["media"],chosen["verified"],chosen["newer_ids_absent"]),(3,2,3,[]))
        with closing(sqlite3.connect(self.databases[chosen["db"]-1].as_uri()+"?mode=ro",uri=True)) as source:
            with closing(sqlite3.connect(":memory:")) as dest:
                source.backup(dest)
                self.assertEqual(dest.execute("SELECT COUNT(*) FROM documents_document").fetchone(),(3,))
        self.assertEqual(before,self.fingerprint())
    def test_relocated_original_matches_content_but_missing_archive_stays_unresolved(self):
        before=self.fingerprint()
        result=choose(self.databases[-1:],self.media[-1:],plan_relocated=True)
        self.assertIsNone(result["recommendation"])
        plan=result["newest_database_content_plan"]
        self.assertFalse(plan["all_required_bytes_found"])
        self.assertEqual(plan["documents_fully_verified"],2)
        self.assertEqual(plan["sources"][2]["originals"]["source_path"],"legacy/B.pdf")
        self.assertEqual(plan["sources"][2]["originals"]["original_path"],"renamed/B.pdf")
        self.assertTrue(plan["sources"][2]["originals"]["relocated"])
        self.assertEqual(plan["unresolved"],{3:{"archive":"no content match in supplied media snapshots"}})
        self.assertEqual(before,self.fingerprint())
    def test_unset_original_name_stays_unresolved_without_guessing(self):
        db_path = self.root / "unset-original.sqlite3"
        media = self.root / "single-media"
        origins = media / "documents" / "originals"
        nested = origins / "nested" / "named.txt"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(self.a)
        # Even a stock-looking basename with the exact content is not evidence
        # of the filename selected by the backed-up Paperless parser registry.
        (origins / "0000007.txt").write_bytes(self.a)
        with closing(sqlite3.connect(db_path)) as db:
            db.execute(
                "CREATE TABLE documents_document("
                "id INTEGER PRIMARY KEY, filename TEXT, checksum TEXT, "
                "archive_filename TEXT, archive_checksum TEXT, mime_type TEXT)"
            )
            db.execute(
                "INSERT INTO documents_document VALUES (?, ?, ?, ?, ?, ?)",
                (7, None, self.sha(self.a), None, None, "text/plain"),
            )
            db.commit()
        app_reason = "original filename is unset; Restore Pair does not resolve Paperless-generated names"
        args = [
            sys.executable, "-B", "-m", "restore_pair_cli", "paperless",
            "--db", str(db_path), "--media", str(media), "--format", "json",
            "--plan-relocated",
        ]
        for name, checksum, archive_name, archive_checksum, mime, kind, pair_reason, plan_reason in (
            (None, self.sha(self.a), None, None, "text/plain", "originals", app_reason, app_reason),
            ("", self.sha(self.a), None, None, "text/plain", "originals", app_reason, app_reason),
            (None, self.sha(self.a), None, None, "application/x-custom", "originals", app_reason, app_reason),
            (None, "not a hash", None, None, "text/plain", "originals",
             "unsupported or missing SHA-256 checksum", "unverifiable database reference"),
            (b"", self.sha(self.a), None, None, "text/plain", "originals",
             "missing or unsupported path", "unverifiable database reference"),
            (" ", self.sha(self.b), None, None, "text/plain", "originals",
             "missing", "no content match in supplied media snapshots"),
            ("nested/named.txt", self.sha(self.a), None, self.sha(self.b), "text/plain", "archive",
             "missing or unsupported path", "unverifiable database reference"),
            ("nested/named.txt", self.sha(self.a), None, None, "text/plain", None, None, None),
        ):
            with self.subTest(name=name, mime=mime, kind=kind, checksum=checksum):
                with closing(sqlite3.connect(db_path)) as db:
                    db.execute(
                        "UPDATE documents_document SET filename=?, checksum=?, archive_filename=?, "
                        "archive_checksum=?, mime_type=?",
                        (name, checksum, archive_name, archive_checksum, mime),
                    )
                    db.commit()
                before = self.fingerprint()
                cli = subprocess.run(args, cwd=Path(__file__).resolve().parent,
                                     capture_output=True, text=True, check=False)
                self.assertEqual(cli.stderr, "")
                self.assertEqual(cli.returncode, 3 if kind else 0)
                result = json.loads(cli.stdout)
                pair = result["newest_pair"]
                plan = result["newest_database_content_plan"]
                self.assertEqual(pair["verified"], 0 if kind else 1)
                if name == " ":
                    # A whitespace-only component can resolve to a directory
                    # on Windows, rather than to a missing file as on Linux.
                    self.assertIn(pair["failures"], (
                        {"7": {kind: pair_reason}},
                        {"7": {kind: "not a regular file"}},
                    ))
                else:
                    self.assertEqual(pair["failures"], {"7": {kind: pair_reason}} if kind else {})
                self.assertEqual(plan["unresolved"], {"7": {kind: plan_reason}} if kind else {})
                self.assertEqual(plan["all_required_bytes_found"], not kind)
                if kind == "originals":
                    self.assertEqual(plan["sources"], {})
                    self.assertEqual(plan["candidate_files_scanned"], 2 if name == " " else 0)
                    self.assertIsNone(result["recommendation"])
                    self.assertEqual(result["preferred_recovery"], {"kind": "none"})
                self.assertEqual(before, self.fingerprint())

    def test_refuse_no_match(self):
        p=self.cli(self.databases[1:],self.media[-1:])
        self.assertEqual(p.returncode,3,p.stderr);self.assertIsNone(json.loads(p.stdout)["recommendation"])
    def test_fallback_explicit_record_loss(self):
        p=self.cli(self.databases,self.media[-1:])
        self.assertEqual(json.loads(p.stdout)["recommendation"]["newer_ids_absent"],[2,3])
    def test_refuse_wal_snapshot(self):
        Path(str(self.databases[0])+"-wal").write_bytes(b"fixture")
        p=self.cli(self.databases,self.media);self.assertEqual(p.returncode,2);self.assertIn("sidecar",p.stderr)
    def test_refuse_symlink(self):
        f=self.media[1]/"documents"/"originals"/"renamed"/"B.pdf"
        f.unlink()
        try: f.symlink_to(self.media[2]/"documents"/"originals"/"legacy"/"B.pdf")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("creating symlinks requires elevated rights on this Windows host")
            raise
        result=choose(self.databases[1:],self.media[1:]);self.assertIsNone(result["recommendation"])

if __name__=="__main__": unittest.main()
