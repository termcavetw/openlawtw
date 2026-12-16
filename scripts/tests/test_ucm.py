"""桃園市（縣）都市計畫委員會會議紀錄: title parsing, the three minute formats, and the built archive."""
import importlib.util, json, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('sync_ucm', ROOT / 'scripts/sync-ucm.py')
ucm = importlib.util.module_from_spec(spec); spec.loader.exec_module(ucm)
OUT = ROOT / 'public/data/ucm'


class Parsing(unittest.TestCase):
    def test_titles(self):
        self.assertEqual(ucm.parse_title('本市都市計畫委員會1151130第113次會議紀錄'),
                         {'era': '桃園市', 'term': None, 'no': 113, 'date': '115-11-30'})
        self.assertEqual(ucm.parse_title('桃園縣都市計畫委員會第15屆第32次會議紀錄'),
                         {'era': '桃園縣', 'term': 15, 'no': 32, 'date': ''})
        self.assertEqual(ucm.cn_number('１２'), 12)
        self.assertEqual(ucm.cn_number('十一'), 11)

    def test_running_headers(self):
        pages = [
            {'n': 1, 'text': '桃園市都市計畫委員會第 1 次會議紀錄\n捌、 討論事項\n第 1 案：審議「變更甲案」\n玖、 散會'},
            {'n': 2, 'text': '討論事項第 1 案\n第 1 案：審議「變更甲都市計畫\n(部分農業區為住宅區)案」\n說 明：\n一、緣起\n'},
            {'n': 3, 'text': '討論事項第 1 案\n十一、 決議：照專案小組建議意見通過。\n附件一變更內容綜理表\n表格'},
            {'n': 4, 'text': '臨時動議第 1 案\n第 1 案：「乙案」\n決 議：洽悉。\n3'},
        ]
        cases = ucm.split_cases(pages)
        self.assertEqual([(c['kind'], c['no'], c['pages']) for c in cases], [('討論', 1, [2, 3]), ('臨時動議', 1, [4, 4])])
        self.assertEqual(cases[0]['title'], '審議「變更甲都市計畫(部分農業區為住宅區)案」')
        self.assertEqual(cases[0]['decision'], '照專案小組建議意見通過。')  # the annex is cut off
        self.assertEqual(cases[1]['decision'], '洽悉。')  # a page number is not part of it

    def test_openings_without_headers(self):
        pages = [
            {'n': 1, 'text': '七、 報告事項：\n第１案：撤銷「甲案」。\n八、 討論事項：\n第１案：審議「乙案」。'},
            {'n': 2, 'text': '七、報告事項\n第１案：撤銷「甲案」\n說明：\n一、提案單位。\n決議：洽悉。\n八、討論事項'},
            {'n': 3, 'text': '第１案：審議「乙案」\n說明：略\n決議：照案通過。\n九、 散會'},
        ]
        cases = ucm.split_cases(pages)
        self.assertEqual([(c['kind'], c['no'], c['title'], c['decision']) for c in cases],
                         [('報告', 1, '撤銷「甲案」', '洽悉。'), ('討論', 1, '審議「乙案」', '照案通過。')])

    def test_summary_decisions(self):
        pages = [{'n': 2, 'text': '七、 報告事項：\n報告「甲案」\n說明：如附件一。\n決議：照案通過。\n八、 討論事項：\n'
                                  '(一)、 審議「乙案」\n說明：如附件二。\n決議：修正通過。\n(二)、 審議「丙\n2\n案」\n'
                                  '決議：再提會。\n九、 散會:12 時。'}]
        cases = ucm.split_cases(pages)
        self.assertEqual([(c['kind'], c['no'], c['title'], c['decision']) for c in cases],
                         [('報告', 1, '報告「甲案」', '照案通過。'), ('討論', 1, '審議「乙案」', '修正通過。'),
                          ('討論', 2, '審議「丙案」', '再提會。')])


class Archive(unittest.TestCase):
    def setUp(self):
        self.index = json.loads((OUT / 'index.json').read_text(encoding='utf-8'))

    def test_meetings(self):
        meetings = self.index['meetings']
        self.assertGreaterEqual(len(meetings), 289)
        self.assertEqual(len({m['id'] for m in meetings}), len(meetings))
        city = [m for m in meetings if m['era'] == '桃園市']
        self.assertGreaterEqual(len(city), 113)
        self.assertTrue(all(m['cases'] and m['date'] for m in city))  # every city meeting is split and dated
        for m in meetings:
            self.assertEqual([c['seq'] for c in m['cases']], list(range(1, len(m['cases']) + 1)))
            self.assertTrue((OUT / f"{m['id']}.json").exists(), m['id'])
            self.assertTrue(m['url'].startswith('https://urdb.tycg.gov.tw/News_Content.aspx?n=10720&s='))
            self.assertRegex(m['sha256'], '^[0-9a-f]{64}$')
        self.assertEqual(self.index['stats']['cases'], sum(len(m['cases']) for m in meetings))

    def test_meeting_113(self):
        m = next(m for m in self.index['meetings'] if m['no'] == 113 and m['era'] == '桃園市')
        self.assertEqual(m['date'], '115-11-30')
        self.assertEqual(m['docNo'], '府都計字第1150344162號')
        self.assertEqual([(c['kind'], c['no'], c['decision']) for c in m['cases']],
                         [('報告', 1, '洽悉。'), ('討論', 1, '照專案小組建議意見通過。')])
        pages = json.loads((OUT / f"{m['id']}.json").read_text(encoding='utf-8'))['pages']
        self.assertEqual(len(pages), m['pages'])

    def test_landuse_links(self):
        links = self.index['landuse']
        self.assertGreaterEqual(len(links), 200)
        self.assertEqual(self.index['stats']['landuseLinked'], len(links))
        cases = {(m['id'], c['seq']): c for m in self.index['meetings'] for c in m['cases']}
        for item, found in links.items():
            self.assertTrue(found[0].get('latest'))
            self.assertEqual(sorted((f['date'] for f in found), key=lambda d: [int(x) for x in d.split('-')], reverse=True),
                             [f['date'] for f in found])
            for f in found:
                case = cases[(f['meeting'], f['seq'])]
                self.assertIn({'id': item, 'match': f['match']}, case['landuse'])
                self.assertNotRegex(case['title'], r'^\s*(撤銷|撤回)')
        # renamed between review and promulgation: 「…土地使用分區管制要點(修正開挖率規定)」 → 「…(修訂土地使用分區管制要點)」
        landuse = json.loads((ROOT / 'public/data/landuse.json').read_text(encoding='utf-8'))['items']
        longtan = next(x for x in landuse if x['title'].startswith('變更龍潭都市計畫細部計畫(修訂土地使用分區管制要點)'))
        self.assertEqual([(f['no'], f['match']) for f in links[longtan['id']]], [(96, 'likely')])

    def test_plan_keys(self):
        self.assertEqual(ucm.plan_key('變更楊梅鎮(富岡、豐野地區)細部計畫(修訂土地使用分區管制要點)案'), '楊梅|富岡豐野')
        self.assertEqual(ucm.plan_key('審議「變更楊梅(富岡、豐野地區)都市計畫細部計畫土地使用分區管制要點」'), '楊梅|富岡豐野')
        self.assertNotEqual(ucm.plan_key('變更八德(八德地區)細部計畫'), ucm.plan_key('變更八德(大湳地區)細部計畫'))


if __name__ == '__main__':
    unittest.main()
