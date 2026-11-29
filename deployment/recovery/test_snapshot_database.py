import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from deployment.recovery.snapshot_database import snapshot, MINIMUM_FREE_BYTES


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.source = self.root / 'live.sqlite3'
        self.target = self.root / 'backup.sqlite3'
        with closing(sqlite3.connect(self.source)) as db:
            db.execute('CREATE TABLE example(value TEXT)')
            db.execute("INSERT INTO example VALUES ('preserved')")
            db.commit()

    def tearDown(self):
        self.directory.cleanup()

    def test_backup_retains_data_and_verifies_integrity(self):
        with patch('deployment.recovery.snapshot_database.shutil.disk_usage', return_value=SimpleNamespace(free=10*MINIMUM_FREE_BYTES)):
            snapshot(self.source, self.target)
        with closing(sqlite3.connect(self.target)) as db:
            self.assertEqual(db.execute('SELECT value FROM example').fetchone(), ('preserved',))
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
        self.assertFalse(self.target.with_suffix('.partial').exists())

    def test_low_space_prevents_backup_and_preserves_existing_files(self):
        self.target.write_bytes(b'existing backup')
        with patch('deployment.recovery.snapshot_database.shutil.disk_usage', return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(OSError, 'no backup started'):
                snapshot(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b'existing backup')
        self.assertFalse(self.target.with_suffix('.partial').exists())

    def test_disk_filling_during_copy_removes_partial_backup(self):
        with patch('deployment.recovery.snapshot_database.shutil.disk_usage', side_effect=[SimpleNamespace(free=10*MINIMUM_FREE_BYTES), SimpleNamespace(free=0)]):
            with self.assertRaisesRegex(OSError, 'preserve 1 GiB'):
                snapshot(self.source, self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.target.with_suffix('.partial').exists())
        with closing(sqlite3.connect(self.source)) as db:
            self.assertEqual(db.execute('SELECT value FROM example').fetchone(), ('preserved',))
