"""土管要點整編 (data/landuse-units → public/data/landuse-units): offline checks of the consolidated units."""
import importlib.util, json, re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CFG = ROOT / 'data/landuse-units'
OUT = ROOT / 'public/data/landuse-units'
spec = importlib.util.spec_from_file_location('builder', ROOT / 'scripts/build-landuse-units.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
DIGITS = '零一二三四五六七八九'


def cn(n):
    # 240 → 二百四十, 15 → 十五, as the announcements write 百分之二百四十
    h, t, u = n // 100, n // 10 % 10, n % 10
    s = (DIGITS[h] + '百' if h else '') + ((DIGITS[t] if t > 1 or h else '') + '十' if t else ('零' if h and u else ''))
    return s + (DIGITS[u] if u else '')


def unit(name):
    return json.loads((OUT / f'{name}.json').read_text(encoding='utf-8'))


class Splitter(unittest.TestCase):
    def test_cn(self):
        self.assertEqual([cn(n) for n in (10, 15, 50, 200, 240, 105, 360)],
                         ['十', '十五', '五十', '二百', '二百四十', '一百零五', '三百六十'])

    def test_compatibility_ideographs_and_order(self):
        pages = [{'n': 1, 'text': '一、甲。\n六、不是第六點。\n二、乙\n  （一）細項。\n', 'ocr': False},
                 {'n': 2, 'text': '第二章 其他\n三、丙。\n12\n', 'ocr': True}]
        pts = builder.split_points(pages)
        self.assertEqual([p['no'] for p in pts], ['1', '2', '3'])
        self.assertIn('不是第六點', pts[0]['text'])
        self.assertEqual(pts[2]['chapter'], '第二章 其他')
        self.assertEqual(pts[2]['pages'], [2])
        self.assertNotIn('12', pts[2]['text'])


class Units(unittest.TestCase):
    def test_every_config_is_built_and_indexed(self):
        index = json.loads((OUT / 'index.json').read_text(encoding='utf-8'))['units']
        ids = sorted(p.stem for p in CFG.glob('*.json'))
        self.assertGreaterEqual(len(ids), 3)
        self.assertEqual(sorted(index), ids)
        archive = {i['id']: i for i in json.loads((ROOT / 'public/data/landuse.json').read_text(encoding='utf-8'))['items']}
        for name in ids:
            cfg = json.loads((CFG / f'{name}.json').read_text(encoding='utf-8'))
            u = unit(name)
            with self.subTest(unit=name):
                self.assertEqual(u['id'], name)
                self.assertEqual(len(u['points']), cfg['base']['points'])
                self.assertEqual([p['no'] for p in u['points']], [str(n) for n in range(1, len(u['points']) + 1)])
                self.assertEqual(u['base']['sourceSha256'], builder.page_hash(archive[u['base']['id']]),
                                 'archived base text moved: rerun scripts/build-landuse-units.py and recheck')
                for r in u['related']:
                    self.assertEqual(archive[r['id']]['area'], u['area'])
                unchecked = {p['no'] for p in u['points'] if p.get('ocr') and not p.get('ocrChecked')}
                for z in u['zones']:
                    if z['point'] in unchecked:
                        self.assertTrue(z.get('ocr'), f"{z['zone']}: number read from an unchecked OCR page must say so")
                for z in u['zones']:
                    self.assertTrue(z.get('coverage') is not None or z.get('floorArea') is not None or z.get('rule')
                                    or z.get('coverageByUse'), z['zone'])
                    for k in ('coverage', 'floorArea'):
                        if k in z:
                            self.assertRegex(str(z[k]), r'^\d+(\.\d+)?$')
                    self.assertIn(z['point'], {p['no'] for p in u['points']})

    def test_zone_numbers_appear_in_their_point(self):
        # Every BCR/FAR in the zone table must be readable in the point it cites (table points excepted: their
        # numbers are checked against the page images instead).
        for name in sorted(p.stem for p in CFG.glob('*.json')):
            u = unit(name)
            tables = set(json.loads((CFG / f'{name}.json').read_text(encoding='utf-8')).get('tables', {}))
            text = {p['no']: re.sub(r'\s+', '', p['text']).replace('％', '%') for p in u['points']}
            for z in u['zones']:
                if z['point'] in tables or z.get('sameAs'):
                    continue
                for k in ('coverage', 'floorArea'):
                    if k in z:
                        with self.subTest(unit=name, zone=z['zone'], key=k):
                            v = z[k]
                            self.assertTrue(f'{v}%' in text[z['point']] or f'百分之{cn(int(v))}' in text[z['point']])

    def test_areas_account_for_every_announcement(self):
        areas = json.loads((OUT / 'areas.json').read_text(encoding='utf-8'))['areas']
        archive = json.loads((ROOT / 'public/data/landuse.json').read_text(encoding='utf-8'))['items']
        self.assertEqual(sum(a['documents'] for a in areas.values()), len(archive))
        for name, a in areas.items():
            with self.subTest(area=name):
                self.assertEqual(a['claimed'] + len(a['pending']), a['documents'])
                self.assertTrue(all(p['reason'] for p in a['pending']))

    def test_hsr(self):
        u = unit('hsr-taoyuan')
        z = {x['zone']: x for x in u['zones']}
        self.assertEqual((z['住宅區']['coverage'], z['住宅區']['floorArea']), (50, 200))
        self.assertEqual(z['第二種產業專用區']['floorArea'], 360)
        self.assertEqual(z['第一種產業專用區']['coverageByUse']['倉儲購物中心'], 60)
        self.assertEqual(u['points'][-1]['text'], '本要點未規定事項，適用其他法令之規定。')
        self.assertTrue(any('機9' in r['issue'] for r in u['needsReview']))

    def test_zhongli_marks_what_the_base_changed(self):
        u = unit('zhongli-pingzhen-detail')
        changed = {p['no'] for p in u['points'] if p.get('changedInBase')}
        self.assertTrue({'23', '24'} <= changed)  # new 地下開挖率 and 停車 points
        self.assertNotIn('previous', u['points'][22])
        self.assertEqual(u['points'][26]['previous']['no'], '25')
        self.assertNotIn('changedInBase', u['points'][4])


if __name__ == '__main__':
    unittest.main()
