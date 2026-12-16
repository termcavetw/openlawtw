"""土管要點整編 (data/landuse-units → public/data/landuse-units): offline checks of the consolidated units."""
import importlib.util, json, re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CFG = ROOT / 'data/landuse-units'
OUT = ROOT / 'public/data/landuse-units'
spec = importlib.util.spec_from_file_location('builder', ROOT / 'scripts/build-landuse-units.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
spec = importlib.util.spec_from_file_location('column', ROOT / 'scripts/extract-landuse-column.py')
column = importlib.util.module_from_spec(spec)
spec.loader.exec_module(column)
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


    def test_capital_numerals(self):
        pages = [{'n': 1, 'text': '前言\n壹、甲。\n一、不是第二點。\n貳、乙。\n拾、太遠。\n參、丙。', 'ocr': False}]
        self.assertEqual([(p['no'], p['text'][:1]) for p in builder.split_points(pages, style='da')],
                         [('1', '甲'), ('2', '乙'), ('3', '丙')])
        self.assertIn('不是第二點', builder.split_points(pages, style='da')[0]['text'])


class ComparisonTables(unittest.TestCase):
    def test_kept_cells_take_the_original_and_deleted_rows_drop(self):
        rows = [  # [amended cell, original cell] per table row
            ['增(修)訂條文', '原條文'],
            ['維持原條文。', '二、住宅區之建蔽率不得大於百分之六十。'],
            ['三、商業區之建蔽率不得大於百分之八十。', '三、商業區…'],
            ['刪除。', '四、舊的獎勵。'],
            ['五、新增條文。', ''],
            ['文', '討前原條']]
        text, kept, _ = column.resolve(rows)
        self.assertEqual(kept, 1)
        self.assertEqual(text.split('\n'), ['二、住宅區之建蔽率不得大於百分之六十。', '三、商業區之建蔽率不得大於百分之八十。', '五、新增條文。'])

    def test_kept_point_runs_on_across_rows_and_pages(self):
        # 維持原條文 written once; the point's next row (on the next page) has an empty amended cell
        text, kept, keeping = column.resolve([['維持原條文。', '二、旅館區：\n(1)國際觀光旅館。']])
        self.assertTrue(keeping)
        text, kept, keeping = column.resolve([['', '(2)觀光旅館。'], ['', '三、新的一點。'], ['三、改寫。', '三、舊。']], keeping)
        self.assertEqual(text.split('\n'), ['(2)觀光旅館。', '三、改寫。'])

    def test_header_and_placeholders_are_cleaned(self):
        text = '原條文\n一、甲。\n(增列)\n二、乙。\n-61-'
        self.assertEqual(column.clean(text), '一、甲。\n二、乙。')
        self.assertFalse(column.is_header(['維持原條文。', '二、住宅區']))
        self.assertTrue(column.is_header(['檢討後條文', '檢討前原條文']))

    def test_column_files_belong_to_their_pdf(self):
        archive = {i['id']: i for i in json.loads((ROOT / 'public/data/landuse.json').read_text(encoding='utf-8'))['items']}
        archive |= {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in (CFG / 'books').glob('*.json')}
        used = set()
        for path in CFG.glob('*.json'):
            cfg = json.loads(path.read_text(encoding='utf-8'))
            for spec_ in (cfg['base'], cfg['base'].get('previous') or {}):
                if spec_.get('column'):
                    used.add(spec_['column'] if isinstance(spec_['column'], str) else spec_['id'])
        files = {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in (CFG / 'columns').glob('*.json')}
        self.assertEqual(sorted(files), sorted(used), 'every column file is used by a unit, and every unit has its file')
        for name, col in files.items():
            with self.subTest(file=name):
                self.assertEqual(col['sha256'], archive[col['id']]['sha256'])
                pages = {p['n'] for p in archive[col['id']]['pages']}
                self.assertTrue({p['n'] for p in col['pages']} <= pages)
                self.assertEqual({p['n'] for p in col['pages'] if p['ocr']},
                                 {p['n'] for p in archive[col['id']]['pages'] if p.get('ocr')} & {p['n'] for p in col['pages']})

    def test_shanziding_reads_the_amended_column(self):
        u = unit('pingzhen-shanziding')
        self.assertEqual(len(u['points']), 22)
        self.assertIn('變電所專用區', u['points'][8]['text'])
        self.assertTrue(u['points'][8]['changedInBase'])
        self.assertNotIn('previous', u['points'][8])  # a new point, not 機關用地 that reads alike
        self.assertEqual(u['points'][14]['previous']['no'], '13')
        self.assertIn('基地情形特殊者退縮建築處理原則', re.sub(r'\s', '', u['points'][14]['text']))
        self.assertNotIn('原條文', ''.join(p['text'] for p in u['points']))

    def test_daxi_fills_kept_points_from_the_original(self):
        u = unit('daxi')
        self.assertIn('住宅區之建蔽率不得大於百分之六十', re.sub(r'\s', '', u['points'][1]['text']))
        self.assertNotIn('維持原條文', ''.join(p['text'] for p in u['points']))
        self.assertNotIn('舊市區更新', ''.join(p['text'] for p in u['points']))  # deleted in 107

    def test_amendment_adds_a_point(self):
        u = unit('zhongli-ic-main')
        self.assertEqual(u['points'][18]['source'], 'PF000005000213')
        self.assertIn('農業區', u['points'][18]['text'])
        self.assertEqual(u['points'][19]['text'], '本要點未規定事項，適用其他法令規定。')


class PlanBooks(unittest.TestCase):
    def test_book_pages_are_used_and_dated(self):
        books = {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in (CFG / 'books').glob('*.json')}
        used = set()
        for path in CFG.glob('*.json'):
            cfg = json.loads(path.read_text(encoding='utf-8'))
            used |= {cfg['base']['id'], (cfg['base'].get('previous') or {}).get('id'), *(a['id'] for a in cfg.get('amendments', [])),
                     *(r['id'] for r in cfg.get('related', []))}
        self.assertTrue(set(books) <= used, set(books) - used)
        for name, b in books.items():
            with self.subTest(book=name):
                self.assertEqual(b['id'], name)
                self.assertRegex(name, r'^PF000002\d{6}$')
                self.assertEqual(b['source'], 'plan-book')
                self.assertRegex(b['sha256'], r'^[0-9a-f]{64}$')
                self.assertRegex(b['date'], r'^\d{4}-\d{2}-\d{2}$')
                self.assertEqual([p['n'] for p in b['pages']], list(range(b['pageRange'][0], b['pageRange'][1] + 1)))

    def test_newer_plan_book_replaces_the_base(self):
        u = unit('xiaowulai')
        self.assertEqual(u['base']['id'], 'PF000002001244')
        self.assertTrue(u['base']['planBook'])
        self.assertIn('文教用地', u['points'][18]['text'])
        # 111 第一階段 (OCR of a broken text layer) is the previous version: 第二階段 only added 宗教專用區 as point 12
        self.assertEqual([p['no'] for p in u['points'] if p.get('changedInBase')], ['12'])
        self.assertIn('宗教專用區', u['points'][11]['text'])

    def test_greenline_has_four_points(self):
        # 一、依據 二、捷運用地（(一)～(七) 是第二點的款） 三、增額容積 四、未規定事項
        u = unit('taoyuan-greenline')
        self.assertEqual(len(u['points']), 4)
        self.assertTrue(u['points'][2]['text'].startswith('增額容積相關規定'))
        self.assertIn('(七)為維護都市景觀', u['points'][1]['text'])

    def test_review_items_resolved(self):
        # 113 年石門聯通管案：增訂第十二點、其後順延；維持原條文跨頁的列也取原條文欄
        u = unit('shimen-detail')
        self.assertEqual(len(u['points']), 18)
        self.assertEqual([p['no'] for p in u['points'] if p.get('changedInBase')], ['12'])
        self.assertIn('游泳池', u['points'][1]['text'])
        # 110 年臺鐵地下化案的變更後全文，前一版是同案對照表的原條文欄
        u = unit('zonggwan-west-warehouse')
        self.assertEqual((u['base']['id'], len(u['points'])), ('PF000005000402', 12))
        # 114 年航空城修訂第十四點
        p = unit('taoyuan-airport-area')['points'][13]
        self.assertEqual((p['source'], p['replaces']), ('PF000005000482', 'PF000005000405'))
        # 交流道特定區併入楊梅都市計畫
        self.assertEqual(unit('yangmei-ic')['supersededBy'], 'yangmei-detail')
        index = json.loads((OUT / 'index.json').read_text(encoding='utf-8'))
        units = index['units'] if 'units' in index else index['items']
        self.assertEqual(units['yangmei-ic']['supersededBy'], 'yangmei-detail')
        self.assertIn('yangmei-detail', units)

    def test_table_points_compare_as_bags(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('b', ROOT / 'scripts/build-landuse-units.py')
        b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
        old = '使用分區建蔽率(%)容積率(%)面積(m2)住宅區60%180%200(m2)'
        self.assertEqual(b.table_ratio('住宅區使用分區建蔽率(%)容積率(%)60%180%面積(m2)200', old), 0.98)
        self.assertLess(b.table_ratio('各學校用地40160', '各公私立學校用地40160'), 0.98)  # a dropped word is a change
        self.assertLess(b.table_ratio('住宅區60200', '住宅區60180'), 0.98)

    def test_scanned_figures_are_not_point_text(self):
        # a text-layer point that runs over scanned maps: the map labels are dropped, the pages listed
        p = unit('zhongli-ic-freight')['points'][22]
        self.assertEqual(p['omittedPages'], [8, 9, 10, 11])
        self.assertEqual(p['text'], '本要點未規定事項，適用其他法令之規定。')
        # a scanned page of prose stays: the point goes on to the closing point on page 5
        p = unit('yangmei-telecom-industry')['points'][7]
        self.assertIn('變更建造執照時亦同', p['text'])
        # a cut with pages: the rest of the point's pages are listed as omitted
        p = unit('guishan-ind-commercial')['points'][8]
        self.assertNotIn('都市設計管制準則', p['text'])
        self.assertEqual((p['pages'], p['omittedPages']), ([2], [3, 4, 5, 6]))

    def test_deeper_indented_points(self):
        # 「     (十一)」 indented five spaces in the text layer is still the next point, not part of (十)
        u = unit('zhongli-ic-freight')
        self.assertEqual(len(u['points']), 23)
        self.assertTrue(u['points'][10]['text'].startswith('建築物附屬停車空間設置規定'))

    def test_ocr_numbers_checked(self):
        u = unit('longshou-huilong')
        self.assertTrue(all(p['ocrNumbersChecked'] for p in u['points']))
        self.assertFalse(any(z.get('ocr') for z in u['zones']))
        self.assertIn('每150㎡應增設', unit('zhongli-pingzhen-ind23')['points'][8]['text'].replace(' ', ''))

    def test_comparison_table_in_a_plan_book(self):
        # 111 年社福用地案: the 變更後條文 column of the book's table, a new point 11 and the rest renumbered
        u = unit('daxi-puding')
        self.assertEqual(u['base']['id'], 'PF000002001032')
        self.assertEqual(len(u['points']), 21)
        self.assertIn('社會福利設施用地', u['points'][10]['text'])
        self.assertNotIn('變更後條文', ''.join(p['text'] for p in u['points']).replace(' ', ''))
        self.assertEqual(u['points'][15]['previous']['no'], '15')
        self.assertNotIn('3', [p['no'] for p in u['points'] if p.get('changedInBase')], '帄 for 平 is not a change')
        self.assertIn({'zone': '社會福利設施用地', 'coverage': 60, 'floorArea': 240, 'point': '11', 'publicFacility': True}, u['zones'])
        self.assertIsNone(u['points'][4].get('previous'))  # 保護區 is new in the detailed plan
        n = unit('nangang-air-passenger')
        self.assertNotIn('第三種住宅區', n['points'][2]['text'])
        self.assertIn('社會福利設施用地', n['points'][2]['text'])
        self.assertTrue(unit('hsr-taoyuan')['laterPlans'][0]['sameAsBase'])


class Units(unittest.TestCase):
    def test_every_config_is_built_and_indexed(self):
        index = json.loads((OUT / 'index.json').read_text(encoding='utf-8'))['units']
        ids = sorted(p.stem for p in CFG.glob('*.json'))
        self.assertGreaterEqual(len(ids), 3)
        self.assertEqual(sorted(index), ids)
        archive = {i['id']: i for i in json.loads((ROOT / 'public/data/landuse.json').read_text(encoding='utf-8'))['items']}
        archive |= {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in (CFG / 'books').glob('*.json')}
        for name in ids:
            cfg = json.loads((CFG / f'{name}.json').read_text(encoding='utf-8'))
            u = unit(name)
            with self.subTest(unit=name):
                self.assertEqual(u['id'], name)
                added = {str(c['no']) for a in cfg.get('amendments', []) for c in a['points']} - {str(n) for n in range(1, cfg['base']['points'] + 1)}
                self.assertEqual(len(u['points']), cfg['base']['points'] + len(added))
                self.assertEqual([p['no'] for p in u['points']], [str(n) for n in range(1, len(u['points']) + 1)])
                self.assertEqual(u['base']['sourceSha256'], builder.page_hash(archive[u['base']['id']]),
                                 'archived base text moved: rerun scripts/build-landuse-units.py and recheck')
                for r in u['related']:
                    self.assertEqual(archive[r['id']]['area'], u['area'])
                unchecked = {p['no'] for p in u['points'] if p.get('ocr') and not p.get('ocrNumbersChecked')}
                for z in u['zones']:
                    if z['point'] in unchecked:
                        self.assertTrue(z.get('ocr'), f"{z['zone']}: number read from an unchecked OCR page must say so")
                for p in u['points']:
                    self.assertTrue(not p.get('ocrChecked') or p['ocrNumbersChecked'])
                    self.assertFalse(set(p.get('omittedPages', [])) & set(p['pages']))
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
            text = {p['no']: re.sub(r'\s+', '', p['text']).replace('％', '%').replace('○', '〇') for p in u['points']}
            for z in u['zones']:
                if z['point'] in tables or z.get('sameAs'):
                    continue
                for k in ('coverage', 'floorArea'):
                    if k in z:
                        with self.subTest(unit=name, zone=z['zone'], key=k):
                            v = z[k]
                            digits = ''.join('〇一二三四五六七八九'[int(d)] for d in str(v))  # 百分之二一〇
                            self.assertTrue(any(f in text[z['point']] for f in (f'{v}%', f'百分之{cn(int(v))}', f'百分之{digits}')))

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
