import hashlib, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import json
from stage_recovery import stage
from test_restore_pair import make_dump, identifier
class StagingTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.src=root/"src"
        self.dst=root/"dst"
        (self.src/"library").mkdir(parents=True)
        self.file=self.src/"library/a"
        self.file.write_bytes(b"original A")
        self.dump=make_dump(root/"source.sql.gz",[(1,"library/a",b"original A","sha1")])
        self.plan={"newest_db_mixed_plan":{"db":2,"complete":True,"unavailable":{},
          "entries":{"library/a":{"sha1":hashlib.sha1(b"original A").hexdigest(),"media":1,"assets":[identifier(1)]}}}}
    def test_stages_only_to_new_directory_and_keeps_original(self):
        log=stage(self.plan,[self.src],self.dst,self.dump)
        self.assertTrue(log["complete"])
        self.assertEqual((self.dst/"library/a").read_bytes(),b"original A")
        self.assertFalse((self.dst/"INCOMPLETE.json").exists())
        self.assertTrue((self.dst/"COMPLETE.json").is_file())
        self.assertEqual(self.file.read_bytes(),b"original A")
    def test_existing_destination_refused(self):
        self.dst.mkdir()
        with self.assertRaises(FileExistsError): stage(self.plan,[self.src],self.dst,self.dump)
        self.assertFalse(list(self.dst.iterdir()))
    def test_changed_source_is_never_marked_complete(self):
        self.file.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"source failed"):
            stage(self.plan,[self.src],self.dst,self.dump)
        self.assertTrue((self.dst/"INCOMPLETE.json").is_file())
        self.assertFalse((self.dst/"COMPLETE.json").exists())
        self.assertFalse((self.dst/"library/a").exists())
    def test_destination_cannot_overlap_source(self):
        with self.assertRaisesRegex(ValueError,"overlaps"):
            stage(self.plan,[self.src],self.src/"new",self.dump)
    def test_modified_manifest_cannot_escape_destination(self):
        p=self.plan["newest_db_mixed_plan"]["entries"];p["library/../../out"]=p.pop("library/a")
        with self.assertRaisesRegex(ValueError,"unsupported"):
            stage(self.plan,[self.src],self.dst,self.dump)
        self.assertFalse(self.dst.exists())
    def test_valid_looking_manifest_from_a_different_database_is_refused(self):
        self.plan["newest_db_mixed_plan"]["entries"]["library/a"]["assets"]=[identifier(9)]
        with self.assertRaisesRegex(ValueError,"does not match"):
            stage(self.plan,[self.src],self.dst,self.dump)
        self.assertFalse(self.dst.exists())
    def test_completion_marker_remains_false_if_final_rename_fails(self):
        with patch.object(Path,"rename",side_effect=OSError("marker publication failed")):
            with self.assertRaisesRegex(OSError,"publication failed"):
                stage(self.plan,[self.src],self.dst,self.dump)
        self.assertIs(json.loads((self.dst/"INCOMPLETE.json").read_text())["complete"],False)
        self.assertFalse((self.dst/"COMPLETE.json").exists())
    def test_source_symlink_refused(self):
        self.file.unlink()
        try: self.file.symlink_to(self.src/"outside")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("creating symlinks requires elevated rights on this Windows host")
            raise
        with self.assertRaisesRegex(ValueError,"unsupported source"):
            stage(self.plan,[self.src],self.dst,self.dump)
        self.assertFalse(self.dst.exists())
if __name__=="__main__": unittest.main()
