"""桃園市都委會審議原則 (urdb.tycg.gov.tw PDFs, fetched on a Taiwan connection): records, points, tables, sync."""
import hashlib, json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
read = lambda p: json.loads((ROOT / p).read_text(encoding='utf-8'))


class TycgUrbanRulesTests(unittest.TestCase):
    def setUp(self):
        self.by = {r['id']: r for r in read('data/tycg-urban-rules-laws.json')}

    def test_records(self):
        self.assertEqual(len(self.by), 5)
        counts = {'桃園市-urdb-1057523': 9, '桃園市-urdb-1598013': 7, '桃園市-urdb-1057507': 16, '桃園市-urdb-1057515': 6}
        for law_id, n in counts.items():
            self.assertEqual(len(self.by[law_id]['articles']), n, law_id)
        for r in self.by.values():
            self.assertEqual(r['region'], '桃園市')
            self.assertTrue(r['url'].startswith('https://urdb.tycg.gov.tw/News_Content.aspx?n=10783&s='))

    def test_feedback_principle(self):
        law = self.by['桃園市-urdb-1057523']
        self.assertEqual(law['name'], '桃園市都市計畫土地變更負擔回饋審議原則')
        point3 = law['articles'][2]['text']
        self.assertIn('農業區 → 住宅區：百分之四十', point3)
        self.assertIn('農業區 → 商業區：百分之四十五', point3)
        self.assertIn('並以提高百分之十為限', point3)
        self.assertEqual(sum(' → ' in line for line in point3.splitlines()), 15)  # header + 14 rows
        point5 = law['articles'][4]['text']
        self.assertIn('醫療專用區：衛生局', point5)
        self.assertLess(point5.index('分別推薦之。'), point5.index('目的事業主管機關表'))
        self.assertLess(point5.index('目的事業主管機關表'), point5.index('(六)'))
        self.assertIn('變更後容積率＝變更前容積率×變更前面積／（變更前面積－變更前面積×回饋比例）', law['articles'][3]['text'])

    def test_processing_principles(self):
        law = self.by['桃園市-urdb-1463723']
        self.assertTrue(law['preamble'].startswith('為利本市都市計畫相關事項之審議'))
        self.assertEqual([a['text'][:4] for a in law['articles'][:5]], ['壹、一、', '壹、二、', '壹、三、', '貳、一、', '貳、二、'])
        self.assertEqual(len(law['articles']), 7)
        self.assertTrue(law['articles'][5]['text'].startswith('表1 申請辦理都市計畫個案變更自我檢核表'))

    def test_sources_and_sync(self):
        sources = read('data/provenance.json')['sources']
        for law_id, law in self.by.items():
            src = sources[law_id]
            raw = (ROOT / src['file']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), src['sha256'], law_id)
            self.assertEqual(law['attachments'][0]['url'], src['url'])
        self.assertTrue(set(self.by) <= set(read('public/data/laws.json')))
        self.assertTrue(set(self.by) <= {l['id'] for l in read('data/catalog.json')['laws']})
        self.assertIn('data/tycg-urban-rules-laws.json', (ROOT / 'scripts/sync-laws.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
