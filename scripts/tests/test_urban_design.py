"""都市設計準則 (data/urban-design → public/data/urban-design): offline checks of the archived chapters."""
import json, re, unicodedata, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CFG = ROOT / 'data/urban-design'
OUT = ROOT / 'public/data/urban-design'
UNITS = ROOT / 'data/landuse-units'


class UrbanDesign(unittest.TestCase):
    def test_every_config_is_archived_and_indexed(self):
        index = json.loads((OUT / 'index.json').read_text(encoding='utf-8'))['items']
        ids = sorted(p.stem for p in CFG.glob('*.json'))
        self.assertGreaterEqual(len(ids), 20)
        self.assertEqual(sorted(index), ids)
        units = {p.stem for p in UNITS.glob('*.json')}
        for name in ids:
            cfg = json.loads((CFG / f'{name}.json').read_text(encoding='utf-8'))
            u = json.loads((OUT / f'{name}.json').read_text(encoding='utf-8'))
            with self.subTest(item=name):
                self.assertRegex(cfg['book'], r'^PF000002\d{6}$')
                self.assertRegex(cfg.get('sha256', ''), r'^[0-9a-f]{64}$', 'run sync-urban-design.py --record-sha')
                self.assertEqual(u['plan']['sha256'], cfg['sha256'])
                self.assertEqual(u['plan']['book'], cfg['book'])
                first, last = cfg['pages']
                ns = [p['n'] for p in u['pages']]
                self.assertEqual(ns, sorted(ns))
                self.assertTrue(all(first <= n <= last for n in ns))
                self.assertEqual(ns[0], first, 'the first page holds the heading')
                self.assertTrue(all(p['text'].strip() for p in u['pages']))
                self.assertTrue(set(u['units']) <= units, u['units'])
                self.assertTrue(set(u['supersedes']) <= set(ids))
                self.assertTrue(u['plan']['date'] and u['plan']['docNo'])
                prose = [p for p in u['pages'] if not p.get('figure')]
                self.assertTrue(prose, 'at least one page of text')

    def test_tra_zhongli_2022_supersedes_2021(self):
        index = json.loads((OUT / 'index.json').read_text(encoding='utf-8'))['items']
        self.assertEqual(index['zhongli-pingzhen-tra']['supersedes'], ['zhongli-pingzhen-tra-2021'])

    def test_heading_is_on_the_first_page(self):
        for path in CFG.glob('*.json'):
            cfg = json.loads(path.read_text(encoding='utf-8'))
            u = json.loads((OUT / path.name).read_text(encoding='utf-8'))
            first = re.sub(r'\s', '', unicodedata.normalize('NFKC', u['pages'][0]['text']))
            with self.subTest(item=cfg['id']):
                self.assertRegex(first, r'都市設計(?:管制)?(?:準則|要點|原則)')


if __name__ == '__main__':
    unittest.main()


class FoundByOcr(unittest.TestCase):
    def test_newer_books_supersede(self):
        index = json.loads((ROOT / 'public/data/urban-design/index.json').read_text(encoding='utf-8'))['items']
        for new, old in [('bade-bade-2025', 'bade-bade'), ('nankan-a10-2025', 'nankan-a10'), ('zhongli-ic-a20-2026', 'zhongli-ic-a20'),
                         ('yangmei-fugang-2025', 'yangmei-fugang')]:
            self.assertIn(old, index[new]['supersedes'])
        self.assertEqual(len(index), 42)

    def test_end_before(self):
        d = json.loads((OUT / 'linkou-ind5.json').read_text(encoding='utf-8'))
        self.assertNotIn('回饋計畫', d['pages'][-1]['text'])
        self.assertTrue(d['pages'][-1]['text'].endswith('三項指標不得低於銅級之標準。'))
