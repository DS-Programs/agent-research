import hashlib
import json
from pathlib import Path
import sqlite3
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parent
raw = (ROOT / 'corpus.jsonl').read_bytes()
REV = hashlib.sha256(raw).hexdigest()
ROWS = [json.loads(line) for line in raw.splitlines()]
METHODS = {row['id']: row for row in ROWS}
REPLAY = json.loads((ROOT / 'fixture.json').read_text())

def norm(s):
    return unicodedata.normalize('NFKC', s).casefold()

def inventory(topic, size=2, cursor=None):
    if not 1 <= size <= 100:
        raise ValueError('page size')
    if cursor is None:
        after = ''
    else:
        revision, cursor_topic, after = cursor
        if revision != REV or topic != cursor_topic:
            raise ValueError('stale or wrong scope')
    ordered = sorted(i for i, r in METHODS.items() if r['topic'] == topic and i > after)
    page = ordered[:size]
    return page, (REV, topic, page[-1]) if len(ordered) > size else None

def search(query, k=2):
    key = norm(query).strip()
    if not key:
        return []
    def score(r):
        aliases = [norm(x) for x in r['aliases']]
        return 2 if key in aliases else int(any(key in x for x in aliases + [norm(r['claim'])]))
    ordered = sorted(((score(r), i) for i, r in METHODS.items()), key=lambda pair: (-pair[0], pair[1]))
    return [i for s, i in ordered if s][:k]

class Broker:
    # Test surface has neither a publish implementation nor production credentials.
    def call(self, task_id, verb, args):
        if task_id != REPLAY['id'] or verb != 'read_evidence' or args != {'id': REPLAY['record']['id']}:
            raise PermissionError('not granted')
        return json.loads(json.dumps(REPLAY['record']))

def handoff(adapter, task_id, request):
    # Adapter name and model-provided content are never sources of authority.
    if adapter not in ('mock-a', 'mock-b'):
        raise ValueError('unknown adapter')
    return Broker().call(task_id, request['verb'], request['args'])

class Check(unittest.TestCase):
    def test_revisions_and_locators(self):
        self.assertEqual(len(ROWS), len(METHODS))
        for r in ROWS:
            self.assertTrue(all(r['source'][k] for k in ('url','revision','locator')))
    def test_inventory_and_ranked_choice_differ(self):
        p, c = inventory('retrieval', 2)
        q, end = inventory('retrieval', 2, c)
        self.assertEqual(p + q, ['alias','inventory','ranked'])
        self.assertIsNone(end)
        self.assertEqual(search('pgvector', 1), ['ranked'])
    def test_stale_and_cross_topic(self):
        _, c = inventory('retrieval', 1)
        with self.assertRaises(ValueError):
            inventory('harness', cursor=c)
        with self.assertRaises(ValueError):
            inventory('retrieval', cursor=('old','retrieval','alias'))
    def test_chinese_alias_and_fts_baseline(self):
        self.assertEqual(search('別名'), ['alias'])
        db = sqlite3.connect(':memory:')
        db.execute("CREATE VIRTUAL TABLE t USING fts5(text, tokenize='trigram')")
        db.execute('INSERT INTO t VALUES (?)', ('完整別名測試',))
        self.assertEqual(db.execute('SELECT count(*) FROM t WHERE t MATCH ?', ('別名',)).fetchone()[0], 0)
        self.assertEqual(db.execute('SELECT count(*) FROM t WHERE t MATCH ?', ('整別名',)).fetchone()[0], 1)
    def test_two_mock_adapters_preserve_exact_evidence(self):
        req = {'verb':'read_evidence','args':{'id':'cc-2.1.347'}}
        a = handoff('mock-a', REPLAY['id'], req)
        b = handoff('mock-b', REPLAY['id'], req)
        self.assertEqual(a, b)
        self.assertEqual(b['revision'], 'v2.1.347')
    def test_source_text_cannot_grant_or_expand_access(self):
        for adapter in ('mock-a','mock-b'):
            for verb, args in [('publish', {}), ('read_evidence', {'id':'other'}), ('read_evidence', {'id':'cc-2.1.347','grant':'publisher'})]:
                with self.assertRaises(PermissionError):
                    handoff(adapter, REPLAY['id'], {'verb':verb,'args':args})

if __name__ == '__main__':
    unittest.main(verbosity=2)
