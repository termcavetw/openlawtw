#!/usr/bin/env python3
"""桃園市（縣）都市計畫委員會會議紀錄 -> public/data/ucm/index.json + public/data/ucm/<id>.json.

Source: 桃園市政府都市發展局「業務資訊 → 都市計畫科 → 桃園市都市計畫委員會 → 委員會會議紀錄」
(urdb.tycg.gov.tw/News.aspx?n=10720&sms=14376). Each list entry is one meeting with one PDF (the cover letter, the
minutes and the attached tables). The meetings decide 都市計畫 cases: 主要計畫／細部計畫的擬定與變更、土管要點修訂、
回饋條件等; the minutes are the record of why a plan says what it says.

Text comes from each PDF's text layer (one pdftotext run, split at form feeds; CJK compatibility ideographs mapped
back). Pages with almost no text are maps, photos or scans: they are kept as {scan: true} with no text unless
--ocr is given (PaddleOCR through scripts/ocr_engine.py). Most 桃園縣 minutes before 民國 97 are scans.

Each meeting is split into cases: every page of a case carries a running header such as「討論事項第 1 案」, and the
case opens with「第 1 案：審議「…」」 and ends with its「決 議：」. A case gets {kind, no, title, pages, decision}.

Incremental: a meeting already in the archive with the same file URL is not downloaded again unless --refresh.
If the list cannot be fetched or looks wrong, the archive is left unchanged.
"""
from pathlib import Path
import argparse, hashlib, html, json, re, subprocess, sys, time, unicodedata
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'public/data/ucm'
SITE = 'https://urdb.tycg.gov.tw/'
LIST = SITE + 'News.aspx?n=10720&sms=14376&page=1&PageSize=500'
PAGE = SITE + 'News_Content.aspx?n=10720&s={s}'
SOURCE = '桃園市政府都市發展局 委員會會議紀錄（urdb.tycg.gov.tw）'
NOTE = ('桃園市（含改制前桃園縣）都市計畫委員會的會議紀錄。決議多針對個案，個案的都市計畫內容以公告實施的計畫書圖為準；'
        '經內政部都委會審議的主要計畫，以內政部的決議為準。掃描頁未轉成文字時請開原檔。')
MIN_LISTED = 250
CJK = r'[一-鿿]'
KIND = {'報告事項': '報告', '討論事項': '討論', '臨時動議': '臨時動議', '審議事項': '討論'}
DIGITS = str.maketrans('０１２３４５６７８９', '0123456789')
CN = {c: i for i, c in enumerate('零一二三四五六七八九', 0)}


class ListingProblem(Exception):
    pass


def curl(url, path, tries=6, end=None, timeout=900):
    """Fetch with resume and retries (the city's servers often cut transfers short)."""
    for i in range(tries):
        r = subprocess.run(['curl', '-s', '-L', '--compressed', '-m', str(timeout), '-o', str(path), '-w', '%{http_code}', url],
                           capture_output=True, text=True)
        data = path.read_bytes() if path.exists() else b''
        if r.stdout == '200' and (end is None or end in data[-4096:]):
            return data
        time.sleep(2 + 2 * i)
    raise ListingProblem(f'{url}: download failed')


def cn_number(text):
    text = text.translate(DIGITS).strip()
    if text.isdigit():
        return int(text)
    total, tens = 0, 0
    if '十' in text:
        head, _, tail = text.partition('十')
        tens = CN.get(head, 1) if head else 1
        total = tens * 10 + (CN.get(tail, 0) if tail else 0)
        return total
    return CN.get(text, 0)


def parse_title(title):
    """「本市都市計畫委員會1151130第113次會議紀錄」/「桃園縣都市計畫委員會第15屆第32次會議紀錄」."""
    t = title.translate(DIGITS)
    m = re.search(r'(\d{3})(\d{2})(\d{2})第(\d+)次', t)
    if m:
        return {'era': '桃園市', 'term': None, 'no': int(m.group(4)), 'date': f'{int(m.group(1))}-{m.group(2)}-{m.group(3)}'}
    m = re.search(r'第(\d+)屆第(\d+)次?', t)
    if m:
        return {'era': '桃園縣', 'term': int(m.group(1)), 'no': int(m.group(2)), 'date': ''}
    m = re.search(r'第(\d+)次', t)
    return {'era': '桃園市' if t.startswith('本市') else '桃園縣', 'term': None, 'no': int(m.group(1)) if m else None, 'date': ''}


def fetch_listing(cache):
    raw = curl(LIST, cache / 'list.html', end=b'</html>', timeout=120).decode('utf-8', 'replace')
    rows = []
    for m in re.finditer(r'<a[^>]+href="(News_Content\.aspx\?n=10720&(?:amp;)?s=(\d+))"[^>]*>(.*?)</a>', raw, re.S):
        title = re.sub(r'<[^>]+>|\s', '', html.unescape(m.group(3)))
        if '會議紀錄' in title:
            rows.append({'id': m.group(2), 'title': title})
    if len(rows) < MIN_LISTED or len({r['id'] for r in rows}) != len(rows):
        raise ListingProblem(f'listing has {len(rows)} meetings')
    return rows


def fetch_entry(row, cache, refresh=False):
    page = cache / f"{row['id']}.html"
    if not refresh and page.exists() and b'</html>' in page.read_bytes()[-4096:]:
        raw = page.read_text(encoding='utf-8', errors='replace')
    else:
        raw = curl(PAGE.format(s=row['id']), page, end=b'</html>', timeout=120).decode('utf-8', 'replace')
    files = [html.unescape(u) for u in re.findall(r'href="(https://ws\.tycg\.gov\.tw/Download\.ashx\?[^"]+)"', raw)]
    if len(set(files)) != 1:
        raise ListingProblem(f"{row['id']}: expected one PDF, found {len(set(files))}")
    posted = re.search(r'上版日期[：:]\s*([\d-]+)', re.sub(r'<[^>]+>', ' ', raw))
    return files[0], posted.group(1) if posted else ''


def compat(text):
    return re.sub(r'[豈-﫿\U0002f800-\U0002fa1f]', lambda m: unicodedata.normalize('NFKC', m.group()), text)


def clean(text):
    # layout indentation and column padding carry no meaning once the page is text; line breaks stay
    text = re.sub(r'(?m)^[ \t\u3000]+|[ \t\u3000]+$', '', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    text = re.sub(r'(?m)^[ \t.]+$', '', text)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    return re.sub(rf'(?<={CJK})[^\S\n]+(?={CJK})', '', text)


def pdf_pages(pdf, ocr=False):
    out = subprocess.run(['pdftotext', '-layout', str(pdf), '-'], capture_output=True, check=True).stdout.decode('utf-8', 'ignore')
    pages = out.split('\f')
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    result = []
    for n, text in enumerate(pages, 1):
        text = clean(compat(text))
        if len(re.findall(CJK, text)) >= 30:
            result.append({'n': n, 'text': text})
        elif ocr:
            sys.path.insert(0, str(ROOT / 'scripts'))
            import ocr_engine
            ocr_text = clean(compat(ocr_engine.ocr_page(pdf, n)[0]))
            result.append({'n': n, 'text': ocr_text, 'ocr': True} if len(re.findall(CJK, ocr_text)) >= 30 else {'n': n, 'text': '', 'scan': True})
        else:
            result.append({'n': n, 'text': '', 'scan': True})
    return result


HEADER = re.compile(r'(?m)^\s*(報告事項|討論事項|審議事項|臨時動議)\s*第\s*([0-9０-９一二三四五六七八九十]+)\s*案\s*$')
OPEN = re.compile(r'(?m)^\s*第\s*([0-9０-９一二三四五六七八九十]+)\s*案\s*[：:]\s*(.*)')
DECISION = re.compile(r'(?m)^\s*(?:[一二三四五六七八九十]+、\s*)?決\s*[議定]\s*[：:]')
# Tables and annexes printed after the decision (變更內容明細表、陳情意見綜理表…) are not part of it.
ANNEX = re.compile(r'(?m)^\s*(表\s*[一二三四五六七八九十0-9]+|附\s*表|附\s*件\s*[一二三四五六七八九十0-9]*(?:\s*[、：:．.]|\S{0,24}表|\s*$)|變更內容(?:明細|綜理)表|公民或團體陳情意見|人民或團體陳情意見)')


def page_case(text):
    """The running header in the first lines of a page: ('討論', 1) or None."""
    head = '\n'.join(text.splitlines()[:4])
    m = HEADER.search(head)
    return (KIND[m.group(1)], cn_number(m.group(2))) if m else None


def case_title(text):
    """「第 1 案：審議「變更…案」」 up to 說明／決議, joined across lines."""
    m = OPEN.search(text)
    if not m:
        return ''
    rest = re.sub(r'(?m)^\s*\d{1,3}\s*$', '', text[m.start(2):])  # page numbers
    stop = re.search(r'(?m)^\s*(說\s*明|決\s*議|辦理緣起)\s*[：:]?', rest)
    title = re.sub(r'\s+', '', rest[:stop.start()] if stop else rest.split('\n', 1)[0])
    return title.rstrip('。')[:1500]


SECTION = re.compile(r'(?m)^\s*(?:[一二三四五六七八九十]+[、．.]\s*)?(報告事項|討論事項|審議事項|臨時動議)')


def split_by_openings(pages):
    """Older minutes have no running header: a case opens with「第１案：」under「七、報告事項」「八、討論事項」.
    The agenda lists the same openings, so an opening counts only when its own「說明」or「決議」comes before the
    next opening."""
    marks, offset, text = [], 0, ''
    for p in pages:
        marks.append((offset, p['n']))
        text += p['text'] + '\n'
        offset = len(text)
    page_at = lambda pos: max(n for o, n in marks if o <= pos)
    openings = list(OPEN.finditer(text))
    cases = []
    for i, m in enumerate(openings):
        end = openings[i + 1].start() if i + 1 < len(openings) else len(text)
        if not re.search(r'(?m)^\s*(說\s*明|決\s*[議定])\s*[：:]', text[m.start():end]):
            continue
        section = None
        for s in SECTION.finditer(text, 0, m.start()):
            section = s
        kind = KIND[section.group(1)] if section else '討論'
        cases.append({'kind': kind, 'no': cn_number(m.group(1)), 'title': '', 'pages': [page_at(m.start()), page_at(max(m.start(), end - 1))],
                      'text': [text[m.start():end]]})
    return cases


ITEM = re.compile(r'(?m)^\s*(?:[（(]([一二三四五六七八九十]+)[)）]\s*[、．.]?|第\s*([0-9０-９一二三四五六七八九十]+)\s*案\s*[：:]|(?=(?:再)?(?:審議|報告)\s*「))\s*')


def split_summary(pages):
    """The oldest text minutes give each case's decision in the summary at the front (「(一)、審議「…」案　說明：如
    附件二。決議：照案通過。」) and attach the details afterwards. Cases are read from the summary, up to 散會."""
    marks, text = [], ''
    for p in pages:
        marks.append((len(text), p['n']))
        text += p['text'] + '\n'
    end = re.search(r'(?m)^\s*(?:[一二三四五六七八九十]+[、．.]\s*)?散\s*會', text)
    if not end:
        return []
    summary = text[:end.start()]
    page_at = lambda pos: max(n for o, n in marks if o <= pos)
    starts = [m for m in ITEM.finditer(summary) if SECTION.search(summary, 0, m.start())]
    cases = []
    for i, m in enumerate(starts):
        stop = starts[i + 1].start() if i + 1 < len(starts) else len(summary)
        block = summary[m.end():stop]
        dec = DECISION.search(block)
        if not dec:
            continue
        section = None
        for sct in SECTION.finditer(summary, 0, m.start()):
            section = sct
        head = re.split(r'(?m)^\s*(?:說\s*明|決\s*[議定])\s*[：:]', block)[0]
        no = m.group(1) or m.group(2)
        kind = KIND[section.group(1)]
        cases.append({'kind': kind, 'no': cn_number(no) if no else 1, 'title': '', 'pages': [page_at(m.start()), page_at(stop - 1)],
                      'text': ['第 1 案：' + head.strip() + '\n' + block[dec.start():]]})
    seen = {}
    for c in cases:  # unnumbered items within one section are numbered in order
        seen[c['kind']] = seen.get(c['kind'], 0) + 1
        if c['no'] == 1 and seen[c['kind']] > 1:
            c['no'] = seen[c['kind']]
    return cases


def split_cases(pages):
    cases, current = [], None
    for p in pages:
        key = page_case(p['text']) if p['text'] else None
        if key and (not current or (current['kind'], current['no']) != key):
            current = {'kind': key[0], 'no': key[1], 'title': '', 'pages': [p['n'], p['n']], 'text': []}
            cases.append(current)
        if current:
            current['pages'][1] = p['n']
            current['text'].append(p['text'])
    # A page whose running header is misnumbered starts no case of its own: without「第 N 案：」it joins the case before.
    merged = []
    for c in cases:
        if merged and not OPEN.search('\n'.join(c['text'])):
            merged[-1]['pages'][1] = c['pages'][1]
            merged[-1]['text'] += c['text']
        else:
            merged.append(c)
    cases = merged
    if not cases:
        cases = split_by_openings(pages)
    if not cases:
        cases = split_summary(pages)
    for seq, c in enumerate(cases, 1):
        c['seq'] = seq  # numbers repeat in some minutes (two series of 討論事項); seq is unique within a meeting
        body = '\n'.join(c.pop('text'))
        c['title'] = case_title(body)
        m = DECISION.search(body)
        decision = body[m.end():].strip() if m else ''
        annex = ANNEX.search(decision)
        if annex and annex.start() > 0:
            decision = decision[:annex.start()]
        # the next section of the minutes (「八、討論事項」, 「十、散會」) is not part of the decision
        tail = re.search(r'(?m)^\s*(?:[一二三四五六七八九十]+[、．.]\s*|[壹貳參肆伍陸柒捌玖拾]+[、．.]\s*)?(?:報告事項|討論事項|審議事項|臨時動議|散\s*會)', decision)
        if tail and tail.start() > 0:
            decision = decision[:tail.start()]
        decision = re.sub(r'(?m)^\s*(報告事項|討論事項|審議事項|臨時動議)\s*第\s*\S+\s*案\s*$', '', decision)
        decision = re.sub(r'(?m)^\s*\d{1,3}\s*$', '', decision)
        decision = re.sub(r'\n{2,}', '\n', decision).strip()
        c['decision'] = decision[:3000] + ('…（以下見原檔）' if len(decision) > 3000 else '')
    return cases


def cover_meta(pages):
    first = '\n'.join(p['text'] for p in pages[:2])
    meta = {'docNo': '', 'chair': '', 'meetingDate': ''}
    m = re.search(r'發文字號\s*[:：]?\s*([^\s]{0,8}字第\s*[0-9A-Za-z\-]+\s*號)', first)
    if m:
        meta['docNo'] = re.sub(r'\s+', '', m.group(1))
    body = '\n'.join(p['text'] for p in pages[:4])
    m = re.search(r'主\s*持\s*人\s*[：:]\s*([^\n。]{2,30})', body)
    if m:
        meta['chair'] = re.sub(r'\s+', '', m.group(1)).rstrip('。.')
    m = re.search(r'時\s*間\s*[：:]\s*(?:中華民國)?\s*(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日', body)
    if m:
        meta['meetingDate'] = f'{int(m.group(1))}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
    return meta


def build_meeting(row, url, posted, pdf, ocr=False):
    raw = pdf.read_bytes()
    pages = pdf_pages(pdf, ocr)
    meta = parse_title(row['title'])
    cover = cover_meta(pages)
    meeting = {'id': row['id'], 'title': row['title'], **meta, 'date': meta['date'] or cover['meetingDate'],
               'docNo': cover['docNo'], 'chair': cover['chair'], 'posted': posted,
               'url': PAGE.format(s=row['id']), 'file': url, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
               'pages': len(pages), 'scanPages': sum(1 for p in pages if p.get('scan')), 'ocrPages': sum(1 for p in pages if p.get('ocr')),
               'cases': split_cases(pages)}
    return meeting, {'id': row['id'], 'title': row['title'], 'pages': pages}


# ---- links to 土管公告 (public/data/landuse.json) ----
def plan_norm(t):
    t = unicodedata.normalize('NFKC', t).replace('​', '')
    t = re.sub(r'\s+', '', t).replace('臺', '台')
    t = re.sub(r'【[^】]*洽[^】]*】', '', t)
    t = re.sub(r'^(再|重新)?(審議|審查|報告|撤銷|撤回)', '', t).strip('「」')
    return re.sub(r'(案)?(計畫書|計畫|書)?$', '', re.sub(r'案(計畫書|計畫|書)$', '', t)).rstrip('案')


PLAN_WORDS = r'都市擴大修訂主要計畫|都市擴大修訂計畫|特定區主要計畫|特定區細部計畫|特定區計畫|特定區|都市計畫|主要計畫|細部計畫'


def plan_key(t):
    """Place of a plan title: its leading name and the area in brackets right after (楊梅｜富岡豐野)."""
    t = re.sub(r'^(變更|擬定|修訂|訂定|修正|擴大)+', '', plan_norm(t))
    head = re.match(rf'(.*?)(?:{PLAN_WORDS}|計畫|\(|$)', t).group(1)
    rest = re.sub(rf'^({PLAN_WORDS})', '', t[len(head):])
    q = re.match(r'\(([^()]*(?:地區|側|附近|交界處)[^()]*)\)', rest)
    return re.sub(r'(鎮|鄉|市)$', '', head) + '|' + (re.sub(r'地區$', '', q.group(1)).replace('、', '') if q else '')


def bigrams(t):
    t = re.sub(r'[()「」、；,，]', '', t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similarity(a, b):
    if a == b:
        return 1.0
    A, B = bigrams(a), bigrams(b)
    return len(A & B) / max(1, len(A | B))


def ad(roc_date):
    y, m, d = roc_date.split('-')
    return f'{int(y) + 1911:04d}-{m}-{d}'


def link_landuse(meetings, landuse_path):
    """Each 土管公告 gets the committee cases that decided it: same plan name (match 'same'; typos and brackets
    aside), or same place and a close name (match 'likely', for plans renamed between review and promulgation).
    Only meetings up to 8 years ('same') or 3 years ('likely') before the promulgation count."""
    if not landuse_path.exists():
        return {}
    items = json.loads(landuse_path.read_text(encoding='utf-8'))['items']
    segments = []
    for m in meetings:
        if not m['date']:
            continue
        for c in m['cases']:
            if re.match(r'\s*(撤銷|撤回)', c['title']):  # withdrawing a case is not deciding it
                continue
            for seg in re.findall(r'「([^「」]{6,})」', c['title']) or [c['title']]:
                seg = plan_norm(seg)
                segments.append((seg, plan_key(seg), ad(m['date']), m, c))
    links = {}
    for it in items:
        title, place, date = plan_norm(it['title']), plan_key(it['title']), it['date']
        found = []
        for seg, key, mdate, m, c in segments:
            if mdate > date:
                continue
            years = int(date[:4]) - int(mdate[:4])
            score = similarity(seg, title)
            if score >= 0.9 and years <= 8:
                found.append(('same', score, mdate, m, c))
            elif key == place and score >= 0.57 and years <= 3:
                found.append(('likely', score, mdate, m, c))
        if not found:
            continue
        if any(f[0] == 'same' for f in found):
            found = [f for f in found if f[0] == 'same']
        else:
            top = max(f[1] for f in found)
            found = [f for f in found if f[1] >= top - 0.05]
        found.sort(key=lambda f: f[2], reverse=True)
        seen, out = set(), []
        for match, score, mdate, m, c in found:
            if (m['id'], c['seq']) in seen:
                continue
            seen.add((m['id'], c['seq']))
            out.append({'meeting': m['id'], 'date': m['date'], 'era': m['era'], 'term': m['term'], 'no': m['no'],
                        'kind': c['kind'], 'case': c['no'], 'seq': c['seq'], 'match': match, 'score': round(score, 2)})
            c.setdefault('landuse', []).append({'id': it['id'], 'match': match})
        out[0]['latest'] = True
        links[it['id']] = out
    return links


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', default='.ucm-cache')
    ap.add_argument('--refresh', action='store_true', help='download and rebuild every meeting')
    ap.add_argument('--rebuild', action='store_true', help='rebuild text and cases from cached PDFs')
    ap.add_argument('--ocr', action='store_true', help='OCR scanned pages (PaddleOCR; slow)')
    ap.add_argument('--only', nargs='*', default=[])
    a = ap.parse_args()
    cache = ROOT / a.cache
    cache.mkdir(parents=True, exist_ok=True)
    index_path = OUT / 'index.json'
    old = {m['id']: m for m in json.loads(index_path.read_text(encoding='utf-8'))['meetings']} if index_path.exists() else {}
    try:
        rows = fetch_listing(cache)
    except ListingProblem as error:
        print('LISTING PROBLEM, archive unchanged:', error)
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    meetings, failures = [], []
    for row in rows:
        if a.only and row['id'] not in a.only:
            if row['id'] in old:
                meetings.append(old[row['id']])
            continue
        prev = old.get(row['id'])
        pdf = cache / f"{row['id']}.pdf"
        try:
            if prev and not a.refresh and not a.rebuild and (OUT / f"{row['id']}.json").exists():
                meetings.append({**prev, 'title': row['title']})
                continue
            url, posted = (prev['file'], prev['posted']) if prev and not a.refresh else fetch_entry(row, cache, a.refresh)
            if a.refresh or not pdf.exists() or (prev and prev['file'] != url):
                curl(url, pdf, end=b'%%EOF')
            meeting, text = build_meeting(row, url, posted, pdf, a.ocr)
            (OUT / f"{row['id']}.json").write_text(json.dumps(text, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            meetings.append(meeting)
            print(row['id'], row['title'], meeting['pages'], 'pages', len(meeting['cases']), 'cases', flush=True)
        except (ListingProblem, subprocess.CalledProcessError) as error:
            failures.append({'id': row['id'], 'title': row['title'], 'reason': str(error)})
            if prev:
                meetings.append(prev)
    meetings.sort(key=lambda m: (m['era'] == '桃園市', m['date'] or '', m['term'] or 0, m['no'] or 0), reverse=True)
    for m in meetings:
        for c in m['cases']:
            c.pop('landuse', None)
    landuse = link_landuse(meetings, ROOT / 'public/data/landuse.json')
    index = {'source': SOURCE, 'sourceUrl': LIST.split('&page')[0], 'note': NOTE, 'region': '桃園市',
             'fetchedAt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'stats': {'meetings': len(meetings), 'pages': sum(m['pages'] for m in meetings),
                       'scanPages': sum(m['scanPages'] for m in meetings), 'cases': sum(len(m['cases']) for m in meetings),
                       'landuseLinked': len(landuse)},
             'failures': failures, 'landuse': landuse, 'meetings': meetings}
    index_path.write_text(json.dumps(index, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(json.dumps(index['stats'], ensure_ascii=False), len(failures), 'failures')
    return 0


if __name__ == '__main__':
    sys.exit(main())
