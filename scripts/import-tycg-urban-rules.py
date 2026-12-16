#!/usr/bin/env python3
"""桃園市都市計畫委員會的審議原則（都發局都市計畫科「法規」頁公告的 PDF）-> data/tycg-urban-rules-laws.json,
merged into public/data/laws.json and both catalogs (sync-laws.py keeps them on every sync).

These are not on law.tycg.gov.tw. The PDFs come from urdb.tycg.gov.tw/News.aspx?n=10783&sms=14381 (都市計畫科 → 法規),
which refuses foreign connections; they were downloaded on a Taiwan connection on 2026-12-16 and are preserved byte for
byte in data/formal-sources/tycg-urban/<頁面 s 參數>.pdf.

Text: the PDFs' own text layer (Word exports, no OCR). Points are split at 「一、」…; wrapped lines are joined and
sub-items 「(一)」 start a new line. Tables (回饋比例表、目的事業主管機關表、自我檢核表、專案小組審查項目表) are
transcribed by hand, one numbered row per line (a reader joins wrapped lines unless they start like 「1.」); every cell is checked to occur in the PDF text. Flow charts are not transcribed.
Idempotent: re-running rebuilds the same records.
"""
import hashlib, json, re, subprocess, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = 'data/tycg-urban-rules-laws.json'
DIR = 'data/formal-sources/tycg-urban'
STAMP = '2026-12-16T01:07:00+00:00'
PAGE = 'https://urdb.tycg.gov.tw/News_Content.aspx?n=10783&s={s}'
LIST = 'https://urdb.tycg.gov.tw/News.aspx?n=10783&sms=14381'
DL = {
    '1057523': 'https://ws.tycg.gov.tw/Download.ashx?u=LzAwMS9VcGxvYWQvMTM5L3JlbGZpbGUvMTQzODEvMTA1NzUyMy85OGNjYWVkMy1jMjQyLTRiMGItOTM3NC01NzFlNWU5YWU4OTIucGRm&n=5qGD5ZyS5biC76im5biC6KiI55Wr5Zyf5Zyw6K6K76SB6LKg5pOU5Zue6aWL5a%2bp6K2w5Y6f5YmHLnBkZg%3d%3d',
    '1598013': 'https://ws.tycg.gov.tw/Download.ashx?u=LzAwMS9VcGxvYWQvMTM5L3JlbGZpbGUvMTQzODEvMTU5ODAxMy9lODhlYTU1MC0zMjJjLTQ1MmQtYTJjYS1mZTJmNWFkOTRkYjMucGRm&n=MTE0MTAyMeaxuuitsOS%2fruato%2bahg%2bWckuW4gumDveW4guioiOeVq%2bWul%2baVmeWwiOeUqOWNgOaqouiojuiuiuabtOWvqeitsOWOn%2bWJhy5wZGY%3d',
    '1057507': 'https://ws.tycg.gov.tw/Download.ashx?u=LzAwMS9VcGxvYWQvMTM5L1JlbEZpbGUvMTQzODEvMTA1NzUwNy%2fmoYPlnJLluILpg73luILoqIjnlavlt6Xmpa3ljYDorormm7Topo%2fnr4QucGRm&n=5qGD5ZyS5biC6YO95biC6KiI55Wr5bel5qWt5Y2A6K6K5pu06KaP56%2bELnBkZg%3d%3d',
    '1057515': 'https://ws.tycg.gov.tw/Download.ashx?u=LzAwMS9VcGxvYWQvMTM5L1JlbEZpbGUvMTQzODEvMTA1NzUxNS%2fmoYPlnJLluILpg73luILoqIjnlavlt6Xmpa3ljYDorormm7TngrrphqvnmYLlsIjnlKjljYDlr6norbDljp%2fliYco5a6a56i%2fKS5wZGY%3d&n=5qGD5ZyS5biC6YO95biC6KiI55Wr5bel5qWt5Y2A6K6K5pu054K66Yar55mC5bCI55So5Y2A5a%2bp6K2w5Y6f5YmHKOWumueovykucGRm',
    '1463723': 'https://ws.tycg.gov.tw/Download.ashx?u=LzAwMS9VcGxvYWQvMTM5L3JlbGZpbGUvMTQzODEvMTQ2MzcyMy9hOTBkYTVlOC03MmJlLTQzN2MtYjJiOC1lYTVmMGM1OTc3NWUucGRm&n=MTE0MDMyOOahg%2bWckuW4gumDveW4guioiOeVq%2bahiOS7tuWvqeitsOS6i%2bmgheiZleeQhuWOn%2bWJhy5wZGY%3d',
}
NUMS = '一二三四五六七八九十'
FEEDBACK_TABLE = '''回饋比例表（變更前使用分區或用地 → 變更後使用分區：回饋比例下限；備註）：
1.住宅區 → 商業區：百分之十
2.住宅區 → 工業區：百分之三十
3.住宅區 → 文教區：百分之三十
4.農業區 → 產業專用：百分之三十；應就個案商業使用強度，酌予提高回饋比例。
5.農業區 → 住宅區：百分之四十
6.農業區 → 商業區：百分之四十五
7.公共設施用地 → 工業區：百分之二十五
8.公共設施用地 → 住宅區：百分之三十
9.公共設施用地 → 商業區：百分之四十
10.電信用地（專用區） → 工業區：百分之二十
11.電信用地（專用區） → 產業專用：百分之十五；應就個案商業使用強度，酌予提高回饋比例。
12.電信用地（專用區） → 住宅區：百分之三十
13.電信用地（專用區） → 旅館區：百分之三十五
14.電信用地（專用區） → 商業區：百分之四十'''
AGENCY_TABLE = '''目的事業主管機關表（變更後土地使用分區：目的事業主管機關）：
1.住宅區：住宅發展處
2.商業區：經濟發展局
3.工業區：經濟發展局
4.文教區：教育局、文化局、社會局、體育局、民政局（視個案變更內容而定）
5.產業專用區：經濟發展局
6.旅館區：觀光旅遊局
7.醫療專用區：衛生局'''
CHECKLIST = '''表1 申請辦理都市計畫個案變更自我檢核表（項目；評估結果、說明由申請人填寫）：
1. 檢視法定程序是否完備(座談會、公聽會)
2. 是否依都市計畫書圖製作要點製作並檢送都市計畫書圖文件
3. 是否檢附相關都市計畫檢討變更審議規範、處理原則條文檢核表
4. 是否檢附計畫範圍土地清冊
5. 是否檢具3個月內土地登記謄本及地籍圖謄本
6. 是否檢具3個月內土地使用分區證明書
7. 是否檢具土地權利人之同意書
8. 檢視回饋內容是否符合相關法規
9. 確認應辦理各項評估作業情形。(含環境影響評估、交通影響評估、農業用地變更使用說明、出流管制規劃、區段徵收可行性評估、市地重劃可行性評估)'''
REVIEW = '''表2 都市計畫委員會專案小組審查項目表（項目；評估結果由專案小組填寫）：
1. 檢視法定程序是否完備(公告徵求意見、座談會、公開展覽)
2. 檢視申請辦理都市計畫變更之法令依據正確性
3. 適法性：經主管機關認符都市計畫法第27條個案變更之適法性(公益性、急迫性及必要性)
4. 適法性：檢視是否符合依都市計畫法第27條之1第2項訂定之審議規範或處理原則
5. 檢視計畫範圍合理性
6. 必要性及急迫性：上位及相關計畫與該計畫區之關聯性
7. 必要性及急迫性：基礎分析資料之完整性。(包含：自然環境、天然災害情形、人口、產業發展、土地及建物現況、產權分布、公共設施、交通等)
8. 必要性及急迫性：主要課題及對策合理性
9. 必要性及急迫性：無法納入通盤檢討理由
10. 規劃構想是否符合計畫區上位及相關計畫之定位
11. 計畫內容：變更內容適當性及合理性
12. 計畫內容：檢討後計畫是否回應相關課題
13. 計畫內容：整體開發計畫
14. 計畫內容：土地使用分區管制要點條文內容合理性及執行方式
15. 開發方式：開發方式適法性及合理性
16. 開發方式：計畫財務內容公共設施取得方式、開闢經費、完成期限及管理維護是否合理
17. 人民陳情：人民陳情意見是否已妥善處理，並給予合理回應
18. 回饋：回饋計畫內容是否符合相關法規及提出合理回饋內容
19. 其他：相關市府應辦理各項評估作業完成情形。(含環境影響評估、交通影響評估、農業用地變更使用說明、出流管制規劃、區段徵收可行性評估、市地重劃可行性評估)'''

RULES = [
    dict(s='1057523', name='桃園市都市計畫土地變更負擔回饋審議原則', modified='2023-12-25', posted='113-01-19',
         decided='市都委會112年12月25日第85次會議決議', points=9,
         tables={'三': ('(二)', FEEDBACK_TABLE), '五': ('(六)', AGENCY_TABLE)},
         cut={'三': '回饋比例如下表：', '五': '分別推薦之。'},
         history='市都委會112年12月25日第85次會議決議；都發局113年2月2日桃都計字第1130002895號函檢送修正規定（桃園市建築師公會轉載）；都發局網站113年1月19日上版。',
         keywords=['回饋比例', '變更回饋', '負擔回饋', '回饋代金', '代金', '捐贈公共設施', '可建築土地', '回饋審議原則', '都市計畫變更回饋', '農業區變更住宅區', '住宅區變更商業區', '三家估價師', '一點四倍', '管理維護費用', '二十五年'],
         note='桃園市都市計畫委員會依各級都市計畫委員會組織規程第13條訂定的審議原則（非法規命令），各細部計畫書與土管要點常寫「代金之計算依照本原則辦理」。正文取自都發局網站公告的PDF文字層；第三點、第五點的表格依原檔逐列整理。個案回饋比例、方式以都市計畫書及都委會決議為準。'),
    dict(s='1598013', name='桃園市都市計畫宗教專用區檢討變更審議原則', modified='2025-10-21', posted='114-12-10',
         decided='市都委會114年10月21日決議修正', points=7,
         history='市都委會114年10月21日決議修正後條文；都發局網站114年12月10日上版。',
         keywords=['宗教專用區', '寺廟', '宗教建築', '附屬設施', '百分之三十', '納骨塔', '寺廟登記', '回饋百分之十'],
         note='桃園市都市計畫委員會審議宗教專用區檢討變更的原則（非法規命令）。正文取自都發局網站公告的「114年10月21日市都委會決議修正後條文」PDF文字層。'),
    dict(s='1057507', name='桃園市都市計畫工業區變更規範', modified='', posted='106-04-11', decided='', points=16,
         trailer='附圖：桃園市都市計畫工業區轉型發展地區及產業發展地區示意圖',
         history='都發局網站106年4月11日上版；原檔未載訂定日期或會議次別。',
         keywords=['工業區變更', '工業區轉型', '適宜轉型發展地區', '產業發展地區', '管理維護費用', '55元', '可建築土地捐贈', '工業區檢討變更審議規範'],
         note='桃園市受理都市計畫工業區變更案的政策指導（非法規命令），並應依內政部「都市計畫工業區檢討變更審議規範」辦理。原檔未載訂定日期；附圖（工業區轉型發展地區及產業發展地區示意圖）請看原檔。'),
    dict(s='1057515', name='桃園市都市計畫工業區變更為醫療專用區回饋原則', modified='2017-06-02', posted='107-06-13',
         decided='市都委會106年6月2日第15次會議決議', points=6,
         history='市都委會106年6月2日第15次會議決議；都發局網站107年6月13日上版（頁面標題為「工業區變更為醫療專用區審議原則」）。',
         keywords=['醫療專用區', '工業區變更醫療專用區', '捐贈回饋比例', '百分之三十', '百分之二十', '容積率公式'],
         note='依內政部「都市計畫工業區檢討變更審議規範」第12條第4款訂定的回饋原則（非法規命令）。都發局網頁標題寫「審議原則」，原檔標題為「回饋原則」，本庫用原檔標題。'),
    dict(s='1463723', name='桃園市都市計畫案件審議事項處理原則', modified='2025-03-28', posted='114-05-08',
         decided='市都委會114年3月28日第94次會議決議', points=None,
         history='市都委會114年3月28日第94次會議決議；都發局網站114年5月8日上版。',
         keywords=['都市計畫個案變更', '機關研商會議', '府層級研商會議', '專案小組', '都委會審議流程', '第27條認定函', '自我檢核表', '專案小組審查項目表', '補正6個月'],
         note='桃園市都市計畫委員會審議個案擬定、變更都市計畫的作業流程與分工（非法規命令）。正文取自都發局網站公告的PDF文字層。原文分壹、貳兩部分，本庫依序編為第一點至第五點（內文保留原標號「壹、一」等），表1（自我檢核表）、表2（專案小組審查項目表）為第六、七點，依原檔逐列整理；圖1（個案變更申請流程圖）、圖2（個案變更審議流程圖）請看原檔。'),
]


def read(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))


def write(path, value):
    compact = path in ('public/data/laws.json', 'data/catalog.json', 'public/data/catalog.json')
    (ROOT / path).write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')) if compact else json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def cn(n):
    if n <= 10:
        return NUMS[n - 1]
    tens, ones = divmod(n, 10)
    return (NUMS[tens - 1] if tens > 1 else '') + '十' + (NUMS[ones - 1] if ones else '')


def pdftext(path):
    # The text layers use CJK compatibility ideographs (e.g. U+F9A8 for 令); NFKC maps them to the usual characters.
    # Only those: full NFKC would also turn full-width punctuation into ASCII.
    text = subprocess.run(['pdftotext', '-layout', str(path), '-'], capture_output=True, text=True, check=True).stdout
    return re.sub(r'[\uf900-\ufaff\U0002f800-\U0002fa1f]', lambda m: unicodedata.normalize('NFKC', m.group()), text)


def squash(s):
    return re.sub(r'[\s　]+', '', s)


SUB = re.compile(r'^[ 　]*(\([一二三四五六七八九十]+\)|（[一二三四五六七八九十]+）|\d{1,2}\.(?!\d))')
PARA = ('前項', '但前項', '申請基地符合', '變更後容積率', '工業區變更後容積率', '考量醫療專用區')


def join(lines):
    """Join wrapped lines of one point; sub-items and new paragraphs start a new line."""
    out = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        heading = out and SUB.match(out[-1]) and len(out[-1]) <= 16 and not re.search(r'[，。：；、)）]$', out[-1])
        if out and (SUB.match(raw) or line.startswith(PARA) or heading):
            out.append(line)
        elif out:
            out[-1] += line
        else:
            out.append(line)
    text = '\n'.join(out)
    text = re.sub(r'\n(?=[，。、；）)])', '', text)  # a line that wraps right before punctuation
    text = re.sub(r'(?m)^(\d{1,2})\. ', r'\1.', text)
    # layout spaces around half-width numbers and between CJK characters
    text = re.sub(r'(?<=[一-鿿]) (?=[\d(（])|(?<=[\d)）]) (?=[一-鿿])', '', text)
    return re.sub(r'(?<=[一-鿿）)]) (?=[一-鿿（(])', '', text)


def split_points(text, start_after):
    body = text[text.index(start_after) + len(start_after):]
    marks = list(re.finditer(r'(?m)^[ 　]*([一二三四五六七八九十]{1,3})、', body))
    points = []
    for i, m in enumerate(marks):
        chunk = body[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(body)]
        points.append((m.group(1), chunk.splitlines()))
    return points


def tables_in_pdf(table, pdf):
    plain = squash(pdf)
    # Row-group labels printed vertically (適法性、必要性及急迫性…) and the column headings are not checked.
    for line in table.splitlines()[1:]:
        for cell in re.split(r'：|；| → |（|）|，|、', re.sub(r'^[^：]{2,8}：(?=.)', '', re.sub(r'^\d+\. ?', '', line))):
            cell = squash(cell)
            if len(cell) >= 2 and cell not in plain and not in_order(cell, plain):
                raise AssertionError(f'table cell not in PDF: {cell}')


def in_order(cell, plain, window=60):
    """A cell wrapped across table lines: its characters occur in order within a short stretch of the PDF text."""
    for start in (m.start() for m in re.finditer(re.escape(cell[0]), plain)):
        pos, ok = start, True
        for ch in cell[1:]:
            pos = plain.find(ch, pos + 1)
            if pos < 0 or pos - start > window:
                ok = False
                break
        if ok:
            return True
    return False


def build_rule(rule):
    pdf_path = ROOT / DIR / f"{rule['s']}.pdf"
    raw = pdf_path.read_bytes()
    text = pdftext(pdf_path)
    head = text.split('\n一、', 1)[0]
    assert squash(rule['name']) in squash(head) or rule['s'] == '1057515', rule['name']
    if rule['s'] == '1463723':
        articles, preamble = processing_principles(text)
    else:
        preamble = ''
        body = text.split('附圖：')[0]
        articles = []
        for no, lines in split_points(body, head):
            if no in rule.get('tables', {}):
                anchor, table = rule['tables'][no]
                cut = next(i for i, l in enumerate(lines) if rule['cut'][no] in l)
                resume = next(i for i, l in enumerate(lines) if i > cut and l.strip().startswith(anchor))
                joined = join(lines[:cut + 1]) + '\n' + table + '\n' + join(lines[resume:])
                tables_in_pdf(table, text)
            else:
                joined = join(lines)
            articles.append({'no': f'第{no}點', 'text': joined, 'path': []})
        if rule.get('trailer'):
            assert rule['trailer'] in text and rule['trailer'] not in articles[-1]['text']
            articles[-1]['text'] += '\n' + rule['trailer']
    if rule['points']:
        assert len(articles) == rule['points'], (rule['name'], len(articles))
        assert [a['no'] for a in articles] == [f'第{cn(i + 1)}點' for i in range(rule['points'])]
    check_coverage(articles, text, rule)
    law_id = '桃園市-urdb-' + rule['s']
    source = {'url': DL[rule['s']], 'sourcePage': PAGE.format(s=rule['s']), 'listPage': LIST, 'format': 'pdf', 'file': f"{DIR}/{rule['s']}.pdf",
              'sha256': hashlib.sha256(raw).hexdigest(), 'hashScope': 'downloaded-pdf-file', 'observedAt': STAMP,
              'fetchedBy': 'Taiwan connection (urdb.tycg.gov.tw refuses foreign hosts)',
              'textMethod': 'PDF 文字層（pdftotext -layout）；依「一、」分點，換行接回，款目另起一行；表格依原檔逐列整理並比對每格文字。'}
    effective_note = '；'.join(x for x in (rule['decided'], f"都發局網站{rule['posted']}上版") if x)
    law = dict(id=law_id, name=rule['name'], region='桃園市', category='都市計畫與土地', kind='地方規定', url=PAGE.format(s=rule['s']),
               source='桃園市政府都市發展局（都市計畫科）', coverage='full', modified=rule['modified'], effective='', effectiveNote=effective_note,
               snapshot='', retrieved=STAMP, status='已核對都發局網站公告的原檔（PDF）', articles=articles, history=rule['history'],
               attachments=[{'title': '原檔（PDF，都發局網站）', 'url': DL[rule['s']]}],
               keywords=rule['keywords'], note=rule['note'])
    if preamble:
        law['preamble'] = preamble
    return law, source


def processing_principles(text):
    """壹、貳 sections with numbered items, then tables 1–2 (transcribed). Page anchors need numeric article numbers, so
    the items are numbered 第一點… in order; the original label (壹、一 …) stays at the start of the text and the section
    title in path. The preamble goes to law['preamble']; flow charts 1–2 are only named in the note."""
    pre, rest = text.split('壹、', 1)
    preamble = join(pre.split('第 94 次會議決議 )', 1)[1].splitlines())
    part1, part2 = rest.split('貳、', 1)
    part2 = part2.split('表 1 申請辦理')[0]
    items = []
    for label, part in (('壹', part1), ('貳', part2)):
        title, body = part.split('\n', 1)
        for no, lines in split_points('\n' + body, '\n'):
            items.append((f'{label}、{title.strip()}', f'{label}、{no}、' + join(lines)))
    assert [t[1][:4] for t in items] == ['壹、一、', '壹、二、', '壹、三、', '貳、一、', '貳、二、'], items
    for table in (CHECKLIST, REVIEW):
        tables_in_pdf(table, text)
        items.append(('附表', table))
    assert '圖 1 都市計畫個案變更申請流程圖' in text and '圖 2 都市計畫個案變更審議流程圖' in text
    articles = [{'no': f'第{cn(i + 1)}點', 'text': t, 'path': [p]} for i, (p, t) in enumerate(items)]
    return articles, preamble


def check_coverage(articles, text, rule):
    """Every line of the prose must occur in the PDF text, whitespace aside (transcribed tables are checked cell by cell)."""
    plain = squash(text)
    pos = 0
    tables = squash(FEEDBACK_TABLE + AGENCY_TABLE + CHECKLIST + REVIEW)
    for line in '\n'.join(re.sub(r'^[壹貳]、[一二三四五]、', '', a['text']) for a in articles).split('\n'):
        key = squash(line)
        if not key or key in tables:
            continue
        i = plain.find(key, pos)
        if i < 0:
            i = plain.find(key)
        assert i >= 0, (rule['name'], line[:40])
        pos = i


def build():
    laws, sources = [], {}
    for rule in RULES:
        law, source = build_rule(rule)
        laws.append(law)
        sources[law['id']] = source
    write(OUT, laws)
    provenance = read('data/provenance.json')
    provenance['sources'].update(sources)
    write('data/provenance.json', provenance)
    current = read('public/data/laws.json')
    for law in laws:
        current[law['id']] = law
    write('public/data/laws.json', current)
    ids = {law['id'] for law in laws}
    for path in ('data/catalog.json', 'public/data/catalog.json'):
        catalog = read(path)
        entries = [{**law, 'articleCount': len(law['articles']), 'articles': [{'no': a['no'], 'text': '', 'path': a['path']} for a in law['articles']], 'history': ''} for law in laws]
        catalog['laws'] = [l for l in catalog['laws'] if l['id'] not in ids] + entries
        write(path, catalog)
    for law in laws:
        print(law['id'], law['name'], len(law['articles']))


if __name__ == '__main__':
    build()
