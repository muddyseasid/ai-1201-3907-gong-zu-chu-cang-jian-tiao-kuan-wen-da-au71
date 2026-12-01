from dataclasses import replace

from cellarnote.clause_passages.service import compile_index, retrieve
from cellarnote.model import ContractError, Request
from tests.fixture import Base, QUERY, REGISTRY, SAMPLE


class TestRetrieval(Base):
    def test_query_hits_curated_seed(self):
        self.publish()
        view = self.desk.catalog.read()
        hits = retrieve(view, Request.parse(QUERY))
        self.assertIn('first', {entry.key for entry in hits})
        self.assertTrue(all(hit.relevance > 0 for hit in hits))

    def test_empty_request_distinct_from_dirty_row(self):  # TRAP-43
        self.publish()
        self.assertEqual(retrieve(self.desk.catalog.read(), Request('', 12000)), [])

    def test_index_never_scores_unavailable_keys(self):
        self.publish()
        state = self.desk.catalog.read()
        hidden = replace(state, rows={'first':state.rows['first']})
        hits = retrieve(hidden, Request.parse(QUERY))
        self.assertEqual([hit.key for hit in hits], ['first'])

    def test_dictionary_cycle_keeps_active_generation(self):
        self.publish()
        with self.assertRaisesRegex(ContractError, 'ALIAS_CYCLE'):
            self.desk.catalog.promote({'expected_epoch':1,'policy':{'aliases':{'x':'y','y':'x'}}})
        self.assertEqual(self.desk.catalog.read().version, 1)

    def test_order_of_index_input_preserves_scores(self):
        self.publish()
        baseline = self.desk.catalog.read()
        shuffled = dict(reversed(list(baseline.rows.items())))
        rebuilt = compile_index(shuffled, baseline.policy, {}, set(shuffled))
        query = Request.parse(QUERY)
        define = lambda entries: {hit.key: round(hit.relevance, 12) for hit in entries}
        self.assertEqual(define(retrieve(baseline, query)), define(retrieve(replace(baseline, index=rebuilt), query)))

    def test_upstream_dictionary_replacement(self):  # TRAP-54
        self.publish()
        before = self.desk.catalog.read()
        query = Request.parse(QUERY)
        self.assertTrue(retrieve(before, query))
        self.desk.catalog.promote({'expected_epoch': 1, 'policy': {'aliases': {QUERY['query']:'unmatched query'}}})
        after = self.desk.catalog.read()
        self.assertEqual(after.version, 2)
        self.assertEqual(retrieve(after, replace(query, facets={})), [])

    def test_excerpt_has_original_offsets(self):  # TRAP-45

        from cellarnote.clause_passages.extract import sections
        original = '中文。  ＡＢ设备校验。\n  第三句！'
        spans = list(sections(original))
        self.assertEqual([original[a:b] for a,b,_ in spans], ['中文。','ＡＢ设备校验。','第三句！'])
        self.assertIn('ab设备', str(spans[1][2]))

    def test_partial_revision_reuses_only_unchanged_spans(self):
        from cellarnote.clause_passages import extract
        self.publish()
        before = self.desk.catalog.read()
        rebuilt = []
        original = extract.rebuild
        extract.rebuild = lambda document: (rebuilt.append(document['key']), original(document))[1]
        self.addCleanup(setattr, extract, 'rebuild', original)
        revised = dict(REGISTRY['records'][2], revision=2,
                       body='换锁例外与交接条款（更新）。换锁需提交钥匙交接单，生效后通知共同承租人。')
        self.desk.catalog.promote({'expected_epoch': 1, 'records': [revised]})
        after = self.desk.catalog.read()
        self.assertEqual(rebuilt, ['backup'])
        self.assertEqual(after.index['paragraphs']['first'], before.index['paragraphs']['first'])
        self.assertNotEqual(after.index['paragraphs']['backup'], before.index['paragraphs']['backup'])
        for hit in retrieve(after, Request.parse(QUERY)):
            for cut in hit.evidence:
                self.assertEqual(hit.row['body'][cut['begin']:cut['end']],
                                 after.rows[hit.key]['body'][cut['begin']:cut['end']])

    def test_dictionary_change_invalidates_every_stored_span(self):  # TRAP-54
        from cellarnote.clause_passages import extract
        self.publish()
        before = self.desk.catalog.read()
        rebuilt = []
        original = extract.rebuild
        extract.rebuild = lambda document: (rebuilt.append(document['key']), original(document))[1]
        self.addCleanup(setattr, extract, 'rebuild', original)
        self.desk.catalog.promote({'expected_epoch': 1, 'policy': {'aliases': {QUERY['query']: '换锁', '钥匙': '换锁'}}})
        after = self.desk.catalog.read()
        self.assertCountEqual(rebuilt, list(before.index['paragraphs']))
        self.assertCountEqual(after.index['paragraphs'], before.index['paragraphs'])
