import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from forcevault import Store, peak_to_peak


class NormalStore(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_batches_flush_and_reopen(self):
        db = Store(self.root)
        self.assertEqual(db.write({'k': b'ab', 'empty': b''}), 1)
        db.flush()
        self.assertEqual(db.write({'k': b'cd', 'other': b'ef'}), 2)
        db = Store(self.root)
        with db.snapshot() as view:
            self.assertEqual(list(view), [('empty', b''), ('k', b'cd'), ('other', b'ef')])
        db.compact()
        self.assertEqual(Store(self.root).get('k'), b'cd')

    def test_cursor_across_normal_compaction_and_measured_unlink(self):
        db = Store(self.root)
        db.write({'a': b'ab', 'b': b'cd'})
        db.flush()
        with db.snapshot() as old:
            self.assertEqual(next(old), ('a', b'ab'))
            db.write({'b': b'ef'})
            db.compact()
            self.assertEqual(db.disk_bytes(), 8)
            self.assertEqual(list(old), [('b', b'cd')])
        self.assertEqual(db.disk_bytes(), 4)
        self.assertEqual(db.get('b'), b'ef')

    def test_partial_compaction_and_repeat_copy(self):
        db = Store(self.root)
        db.write({'a': b'ab', 'z': b'cd'})
        db.flush()
        db.write({'b': b'ef'})
        copy = db.compact('a', 'c')
        self.assertEqual(db.disk_bytes(), 8)
        db.repair(copy)
        with Store(self.root).snapshot() as view:
            self.assertEqual(list(view), [('a', b'ab'), ('b', b'ef'), ('z', b'cd')])

    def test_v1_directory_and_short_uncommitted_tail(self):
        raw = struct.pack('<hh', -9, 12)
        folder = self.root / 'data'
        folder.mkdir()
        (folder / 'seg-legacy.raw').write_bytes(raw)
        record = {'drop': [], 'version': 7,
                  'add': ['seg-legacy', [['old', 7, 0, len(raw), hashlib.sha256(raw).hexdigest()]]]}
        body = json.dumps(record).encode('ascii')
        frame = struct.pack('<II', len(body), zlib.crc32(body)) + body
        (self.root / 'catalog.fv1').write_bytes(frame + b'\x07\x00\x00\x00\xff')
        db = Store(self.root)
        self.assertEqual(db.get('old'), raw)
        self.assertEqual(db.write({'new': b''}), 8)
        self.assertEqual(Store(self.root).get('new'), b'')
        self.assertEqual(peak_to_peak(raw), 21)
        self.assertIsNone(peak_to_peak(b''))

    def test_bad_batch_is_atomic(self):
        db = Store(self.root)
        with self.assertRaises(ValueError):
            db.write({'good': b'ab', 'bad': b'x'})
        self.assertIsNone(db.get('good'))
        self.assertEqual(db.write({'good': b'ab'}), 1)
