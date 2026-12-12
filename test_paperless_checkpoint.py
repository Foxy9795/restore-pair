import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import restore_pair_cli
from restore_pair_cli import main


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class PaperlessCheckpoint(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = self.root / 'backup.sqlite'
        self.media = self.root / 'media'
        original = self.media / 'documents/originals'
        original.mkdir(parents=True)
        self.original = original / 'safe.pdf'
        self.original.write_bytes(b'document')
        self.snapshot = '3' * 64
        self.receipt = self.root / 'receipt.json'
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.execute('CREATE TABLE documents_document(id INTEGER PRIMARY KEY, filename TEXT,'
                       ' checksum TEXT, archive_filename TEXT, archive_checksum TEXT, title TEXT)')
            db.executemany('INSERT INTO documents_document VALUES (?, ?, ?, NULL, NULL, ?)',
                           ((i, 'safe.pdf', sha(b'document'), 'committed') for i in (1, 2)))
        self.evidence = {'schema': 1, 'restic_snapshot_id': self.snapshot,
                         'database_sha256': sha(self.db.read_bytes()), 'document_count': 2,
                         'document_ids_sha256': sha(b'1\n2\n')}
        self.pin()

    def pin(self, raw=None):
        if raw is None:
            raw = json.dumps(self.evidence).encode()
        self.receipt.write_bytes(raw)
        self.pinned = sha(raw)

    def run_cli(self, *, snapshot=None, exact=True, extra=()):
        args = ['paperless', '--db', str(self.db), '--media', str(self.media), '--format', 'json']
        if exact:
            args += ['--checkpoint-receipt', str(self.receipt), '--checkpoint-sha256',
                     self.pinned, '--restic-snapshot-id', snapshot or self.snapshot]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(args + list(extra))
            except SystemExit as e:
                code = e.code
        return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()

    def mutate(self, sql):
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.execute(sql)

    def test_valid_is_read_only_and_requires_media(self):
        before = self.db.read_bytes()
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(out['checkpoint']['status'], 'match')
        self.assertEqual(before, self.db.read_bytes())
        self.original.unlink()
        code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertEqual(out['checkpoint']['status'], 'match')
        self.assertIsNone(out['recommendation'])

    def test_wrong_snapshot_with_same_db_bytes(self):
        code, out, _ = self.run_cli(snapshot='4' * 64)
        self.assertEqual(code, 3)
        self.assertIn('snapshot ID differs', out['checkpoint']['reason'])
        self.assertIsNone(out['recommendation'])

    def test_same_ids_but_updated_metadata(self):
        self.mutate("UPDATE documents_document SET title='wrong generation' WHERE id=2")
        self.assertEqual(self.run_cli(exact=False)[0], 0)
        code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertIn('database bytes differ', out['checkpoint']['reason'])

    def test_same_ids_changed_after_digest_with_mtime_restored(self):
        original = restore_pair_cli.read_checkpoint

        def changed_after_digest(*args):
            receipt = original(*args)
            before = self.db.stat()
            self.mutate("UPDATE documents_document SET title='changed' WHERE id=2")
            os.utime(self.db, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertEqual(before.st_size, self.db.stat().st_size)
            return receipt

        with patch.object(restore_pair_cli, 'read_checkpoint', changed_after_digest):
            code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertIn(out['checkpoint']['reason'], ('database changed while verifying the checkpoint',
                                                  'database bytes differ from the pinned checkpoint'))
        self.assertIsNone(out['recommendation'])

    def test_replaced_by_identical_db_and_sidecar_during_media_scan(self):
        original = restore_pair_cli.choose

        def replaced_during_scan(*args, **kwargs):
            result = original(*args, **kwargs)
            twin = self.root / 'replacement.sqlite'
            twin.write_bytes(self.db.read_bytes())
            twin.replace(self.db)
            return result

        with patch.object(restore_pair_cli, 'choose', replaced_during_scan):
            code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertIsNone(out['recommendation'])

        def sidecar_during_scan(*args, **kwargs):
            result = original(*args, **kwargs)
            self.db.with_name(self.db.name + '-wal').touch()
            return result

        with patch.object(restore_pair_cli, 'choose', sidecar_during_scan):
            code, out, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIsNone(out)
        self.assertIn('SQLite sidecar', err)

    def test_final_digest_rejects_changed_bytes_when_stat_appears_unchanged(self):
        import paperless_probe
        original = restore_pair_cli.choose

        def mutate_after_scan(*args, **kwargs):
            result = original(*args, **kwargs)
            self.mutate("UPDATE documents_document SET title='changed' WHERE id=2")
            return result

        with patch.object(paperless_probe, "checkpoint_identity", return_value=(1, 2, 3, 4, 5)), \
             patch.object(restore_pair_cli, "checkpoint_identity", return_value=(1, 2, 3, 4, 5)), \
             patch.object(restore_pair_cli, "choose", mutate_after_scan):
            code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertIn('database bytes differ', out['checkpoint']['reason'])
        self.assertIsNone(out['recommendation'])

    def test_subset_and_edited_receipt_do_not_pass(self):
        self.mutate('DELETE FROM documents_document WHERE id=2')
        self.assertEqual(self.run_cli(exact=False)[0], 0)
        self.assertEqual(self.run_cli()[0], 3)
        # Re-pin only the DB hash to model a bad capture that bound the wrong DB
        # to its independent source IDs; the second check must still reject.
        self.evidence['database_sha256'] = sha(self.db.read_bytes())
        self.pin()
        code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertIn('catalog IDs differ', out['checkpoint']['reason'])
        self.evidence.update(document_count=1, document_ids_sha256=sha(b'1\n'))
        self.receipt.write_text(json.dumps(self.evidence))
        code, out, _ = self.run_cli()
        self.assertEqual(code, 3)
        self.assertIn('independent pin', out['checkpoint']['reason'])

    def test_pinned_malformed_receipt_and_partial_id_fail(self):
        self.pin(b'{"schema": 1, "schema": 1}')
        self.assertEqual(self.run_cli()[0], 2)
        self.pin(b'[' * 4000)
        self.assertEqual(self.run_cli()[0], 2)
        self.pin()
        self.assertEqual(self.run_cli(snapshot='3' * 8)[0], 2)

    def test_live_committed_wal_sidecar_is_not_ignored(self):
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode=wal').fetchone(), ('wal',))
            db.execute('INSERT INTO documents_document VALUES (3, NULL, NULL, NULL, NULL, NULL)')
            db.commit()
            self.assertTrue(self.db.with_name(self.db.name + '-wal').exists())
            code, out, err = self.run_cli()
            self.assertEqual(code, 2)
            self.assertIsNone(out)
            self.assertIn('SQLite sidecar', err)

    def test_cannot_offer_fallback_or_mix_media(self):
        self.assertEqual(self.run_cli(extra=('--db', str(self.db)))[0], 2)
        self.assertEqual(self.run_cli(extra=('--media', str(self.media)))[0], 2)
        self.assertEqual(self.run_cli(extra=('--plan-relocated',))[0], 2)
