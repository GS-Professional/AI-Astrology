import unittest
from tools.snapshot_browser import browse, resolve, wire_size


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.doc = {'weird/key~.[]': {'': [False, 0, None, {'__error__': 'failure'}]}, 'large': list(range(100)), 'empty': {}, 'नक्षत्र': 'चन्द्र'}
        self.identity = {'sha256': 'abc', 'authoritative': False}

    def test_pointers(self):
        path = '/weird~1key~0.[]//'
        for i, expected in enumerate([False, 0, None]):
            result = browse(self.doc, self.identity, pointer=path+str(i), mode='value')
            self.assertIs(result['value'], expected)
        for invalid in ['/weird~2key', '/large/01', '/large/-', '/missing', 'not-a-pointer']:
            with self.assertRaises(ValueError):
                resolve(self.doc, invalid)

    def test_pagination_and_budget(self):
        cursor, values = None, []
        while True:
            result = browse(self.doc, self.identity, pointer='/large', max_bytes=1024, limit=7, cursor=cursor)
            self.assertLessEqual(wire_size(result), 1024)
            values.extend(resolve(self.doc, row['pointer']) for row in result['entries'])
            cursor = result['continuation']
            if result['complete']:
                break
        self.assertEqual(values, list(range(100)))

    def test_cursor_bound_to_request(self):
        cursor = browse(self.doc, self.identity, pointer='/large', limit=3)['continuation']
        for kw in ({'pointer':'/empty', 'limit':3}, {'pointer':'/large','limit':4}):
            with self.assertRaisesRegex(ValueError, 'stale_cursor'):
                browse(self.doc,self.identity,cursor=cursor,**kw)
        with self.assertRaisesRegex(ValueError, 'stale_cursor'):
            browse(self.doc, {'sha256':'changed'}, pointer='/large', limit=3,cursor=cursor)

    def test_null_error_empty_and_oversize(self):
        rows = browse(self.doc,self.identity,pointer='/weird~1key~0.[]/')['entries']
        self.assertEqual([row['kind'] for row in rows], ['boolean','number','null','object'])
        self.assertEqual(rows[3]['state'], 'computation_error')
        self.assertTrue(browse(self.doc,self.identity,pointer='/empty')['complete'])
        with self.assertRaisesRegex(ValueError,'response_budget_exceeded'):
            browse({'huge':'x'*2000},self.identity,pointer='/huge',mode='value',max_bytes=1024)

    def test_full_traversal(self):
        def reconstruct(pointer):
            result = browse(self.doc,self.identity,pointer=pointer)
            kind=result['node']['kind']
            if kind == 'array':
                return [reconstruct(row['pointer']) for row in result['entries']]
            if kind == 'object':
                return {row['pointer'].split('/')[-1].replace('~1','/').replace('~0','~'): reconstruct(row['pointer']) for row in result['entries']}
            return browse(self.doc,self.identity,pointer=pointer,mode='value')['value']
        # Use a small object here; the large array uses the independent page test.
        del self.doc['large']
        self.assertEqual(reconstruct(''),self.doc)


if __name__ == '__main__':
    unittest.main()
