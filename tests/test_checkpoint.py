import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from robo import jlsoft

DAY = '2026-12-28'
ROW = dict(tipo='Projeto', numero='1/2025', data='2025-02-01', autor='A', texto='E')

class TestBlocks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.sleep = patch('robo.jlsoft.time.sleep')
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def test_resume_only_missing_block(self):
        calls = []
        def fetch(year, typ):
            calls.append((year, typ))
            if typ == 2:
                raise jlsoft.TemporarySourceError('timeout')
            return [ROW]
        with self.assertRaisesRegex(RuntimeError, '2025/2'):
            jlsoft.collect_blocks(DAY, [(2025, 1), (2025, 2)], fetch, self.path, passes=1)
        self.assertEqual(calls, [(2025, 1), (2025, 2)])
        calls.clear()
        def resume(year, typ):
            calls.append((year, typ))
            return []
        self.assertEqual(jlsoft.collect_blocks(DAY, [(2025, 1), (2025, 2)], resume, self.path, passes=1), [ROW])
        self.assertEqual(calls, [(2025, 2)])

    def test_empty_completed_block_is_not_refetched(self):
        jlsoft.collect_blocks(DAY, [(2025, 1)], lambda *_: [], self.path)
        self.assertEqual(jlsoft.collect_blocks(DAY, [(2025, 1)], lambda *_: self.fail('refetched empty'), self.path), [])

    def test_corrupt_checkpoint_is_refetched(self):
        jlsoft.collect_blocks(DAY, [(2025, 1)], lambda *_: [ROW], self.path)
        files = list(self.path.rglob('*.json'))
        self.assertEqual(len(files), 1)
        doc = json.loads(files[0].read_text(encoding='utf-8'))
        doc['rows'] = []
        files[0].write_text(json.dumps(doc), encoding='utf-8')
        self.assertEqual(jlsoft.collect_blocks(DAY, [(2025, 1)], lambda *_: [ROW], self.path), [ROW])

    def test_different_collection_date_does_not_reuse(self):
        jlsoft.collect_blocks(DAY, [(2025, 1)], lambda *_: [ROW], self.path)
        self.assertEqual(jlsoft.collect_blocks('2026-12-29', [(2025, 1)], lambda *_: [], self.path), [])

    def test_bad_rows_never_saved(self):
        with self.assertRaises(ValueError):
            jlsoft.collect_blocks(DAY, [(2025, 1)], lambda *_: [dict(ROW, data='2026-01-01')], self.path)
        self.assertEqual(list(self.path.rglob('*.json')), [])

    def test_hard_failure_not_retried(self):
        calls = []
        def fetch(y, t):
            calls.append((y,t))
            raise RuntimeError('HTTP 403')
        with self.assertRaisesRegex(RuntimeError, '403'):
            jlsoft.collect_blocks(DAY, [(2025, 1), (2025, 2)], fetch, self.path)
        self.assertEqual(calls, [(2025, 1)])

    def test_retry_only_failed_blocks(self):
        calls = []
        def fetch(y,t):
            calls.append((y,t))
            if t == 1 and calls.count((y,t)) == 1:
                raise jlsoft.TemporarySourceError('timeout')
            return [ROW] if t == 1 else []
        self.assertEqual(jlsoft.collect_blocks(DAY, [(2025, 1), (2025, 2)], fetch, self.path), [ROW])
        self.assertEqual(calls, [(2025, 1), (2025, 2), (2025, 1)])

if __name__ == '__main__':
    unittest.main()
