#!/usr/bin/env python3
"""土管要點整編（現行版）: one file per plan unit (一個細部計畫或主要計畫的土地使用分區管制要點).

Input  data/landuse-units/<id>.json   hand-checked config: which announcement is the latest full text (base),
                                       later partial amendments, how every other announcement of the area relates
                                       to it, OCR corrections, the zone table and open questions.
       public/data/landuse.json        the archive of every announced 土管要點 (scripts/sync-landuse.py).
Output public/data/landuse-units/<id>.json and index.json: the points in force, each with the announcement it
       comes from, plus the zone table and the review list.

The point text is cut from the archived page text, never retyped: only the corrections listed in the config
(each one checked against the page image) are applied, so a rerun after the archive changes shows at once whether
the base text moved (sourceSha256 differs) and the unit needs another look.
"""
from collections import Counter
import argparse, difflib, hashlib, json, re, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNITS = ROOT / 'data/landuse-units'
ARCHIVE = ROOT / 'public/data/landuse.json'
OUT = ROOT / 'public/data/landuse-units'
COLUMNS = ROOT / 'data/landuse-units/columns'
BOOKS = ROOT / 'data/landuse-units/books'

CN = '零一二三四五六七八九十百'


def fixcjk(s):
    return ''.join(unicodedata.normalize('NFKC', c) if 0xF900 <= ord(c) <= 0xFAFF or 0x2E80 <= ord(c) <= 0x2FDF else c
                   for c in s)


def cn2int(s):
    s = s.replace('〇', '零')
    if not s or any(c not in CN for c in s):
        return None
    if len(s) > 1 and '十' not in s and '百' not in s:
        return int(''.join(str(CN.index(c)) for c in s))  # 「二一、」 written digit by digit for 21
    n = cur = 0
    for c in s:
        if c == '百':
            n += (cur or 1) * 100; cur = 0
        elif c == '十':
            n += (cur or 1) * 10; cur = 0
        else:
            cur = CN.index(c)
    return n + cur


POINT = re.compile(r'^\s{0,2}(?:第\s*([一二三四五六七八九十百零〇]+)\s*(?:點|條(?=\s*[：:]))\s*|([一二三四五六七八九十百零〇]+)\s*(?:之\s*([一二三四五六七八九十]+)\s*)?、)\s*(.*)$')
CHAPTER = re.compile(r'^\s*第\s*([一二三四五六七八九十]+)\s*章\s*(.*)$')
PAREN = re.compile(r'^\s{0,6}[\(（]\s*([一二三四五六七八九十百零〇]+)\s*[\)）]\s*(.*)$')
ARABIC = re.compile(r'^\s{0,3}(\d{1,2})\s*[、.．]\s*(?!\d)(.*)$')
DI = re.compile(r'^\s{0,6}第\s*([一二三四五六七八九十百零〇]+)\s*(?:點|條)\s*[|｜：:]?\s*(.*)$')  # style 'di': only 「第N點」
POINT_WIDE = re.compile(POINT.pattern.replace(r'^\s{0,2}', r'^\s{0,6}', 1))  # style 'cn-wide': points indented deeper
CLOSING = re.compile(r'(?:本(?:要點|計畫)?)?未(?:規定|載明|列)?(?:之)?事項')  # the closing point: nothing after it is a point
DA = re.compile(r'^\s{0,3}([壹貳參肆伍陸柒捌玖拾]+)\s*、\s*(.*)$')  # style 'da': 「壹、貳、」
DA_DIGITS = '零壹貳參肆伍陸柒捌玖'
PAGENO = re.compile(r'^\s*[-－]?\s*\d+\s*[-－]?\s*$')


def is_figure(text):
    """A scanned page that is a map or figure: little of its OCR is lines of prose (labels, legends, table cells)."""
    lines = [l for l in text.split('\n') if l.strip()]
    total = sum(len(re.sub(r'\s', '', l)) for l in lines) or 1
    prose = sum(len(re.sub(r'\s', '', l)) for l in lines if len(re.findall(r'[\u4e00-\u9fff]', l)) >= 14 and ' | ' not in l)
    return prose / total < 0.5


def split_points(pages, first_page=None, last_page=None, start_no=1, style='cn'):
    """Cut the pages into points 「一、」「二、」… (or 「第一點」; style 'paren' for 「(一)」, 'arabic' for 「1.」, 'cn-wide' for 「一、」 indented up to six spaces, 'di' for 「第N點」 only, 'da' for 「壹、貳、」),
    accepting a number only when it is the next one, so numbered sub-items inside a point do not cut it.
    Returns [{no, chapter, text, pages}]."""
    points, cur, chapter, expect = [], None, None, start_no
    for p in pages:
        if first_page and p['n'] < first_page or last_page and p['n'] > last_page:
            continue
        for line in fixcjk(p['text']).split('\n'):
            if PAGENO.match(line):
                continue
            m = CHAPTER.match(line)
            if m and len(m.group(2).strip()) < 40:
                chapter = f"第{m.group(1)}章 {m.group(2).strip()}".strip()
                continue
            if style == 'paren':
                m = PAREN.match(line)
                n, rest = (cn2int(m.group(1)), m.group(2)) if m else (None, None)
            elif style == 'arabic':
                m = ARABIC.match(line)
                n, rest = (int(m.group(1)), m.group(2)) if m else (None, None)
            elif style == 'da':
                m = DA.match(line)
                n, rest = (cn2int(''.join(CN[DA_DIGITS.index(c)] if c in DA_DIGITS else '十' for c in m.group(1))), m.group(2)) if m else (None, None)
            elif style == 'di':
                m = DI.match(line)
                n, rest = (cn2int(m.group(1)), m.group(2)) if m else (None, None)
            else:
                m = (POINT_WIDE if style == 'cn-wide' else POINT).match(line)
                n, rest = (cn2int(m.group(1) or m.group(2)), m.group(4)) if m and not m.group(3) else (None, None)
            if n is not None:
                if n == expect and not (points and CLOSING.match(re.sub(r'\s+', '', points[-1]['lines'][0]))):
                    cur = {'no': str(n), 'chapter': chapter, 'lines': [rest.lstrip('：:|｜ ')], 'pages': [p['n']],
                           'scanned': [bool(p.get('ocr'))], 'linepages': [p['n']]}
                    points.append(cur); expect = n + 1
                    continue
            if cur is not None:
                cur['lines'].append(line)
                cur['scanned'].append(bool(p.get('ocr')))
                cur['linepages'].append(p['n'])
                if p['n'] not in cur['pages']:
                    cur['pages'].append(p['n'])
    figures = {p['n'] for p in pages if p.get('ocr') and is_figure(p['text'])}
    for x in points:
        scanned = x.pop('scanned')
        if not scanned[0] and any(n in figures for n in x['pages']):
            # a point that starts on the text layer and runs into scanned map or figure pages: their OCR is
            # labels and noise, not text (scanned pages of prose stay)
            x['lines'] = [l for l, n in zip(x['lines'], x.pop('linepages')) if n not in figures]
            x['omittedPages'] = [n for n in x['pages'] if n in figures]
            x['pages'] = [n for n in x['pages'] if n not in figures]
        x.pop('linepages', None)
        x['text'] = '\n'.join(l.rstrip() for l in x.pop('lines')).strip()
    if points:
        # The closing point (「本要點未規定事項，適用其他法令規定。」) is followed by figures and appendices.
        last = points[-1]
        m = re.match(CLOSING.pattern + r'[^。]*。', re.sub(r'\s+', '', last['text']))
        if m:
            last['text'], last['pages'] = m.group(0), last['pages'][:1]
    return points


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def page_hash(doc):
    # The same hash scripts/landuse-units.mjs recomputes at build time to see whether the archived text moved.
    return sha('\n\f\n'.join(p['text'] for p in doc['pages']))


def table_ratio(a, b):
    """Likeness of two versions of a point holding a table: the text layer scatters a table in a different order
    each time and may repeat header cells, so compare the characters as a bag. The same numbers, with one
    version's characters all found in the other, and the extra ones only repeats of characters already there
    (header cells repeated), count as unchanged; a word dropped or added is a change."""
    ratio = difflib.SequenceMatcher(None, sorted(a), sorted(b)).ratio()
    digits = lambda t: sorted(re.findall(r'\d+(?:\.\d+)?', re.sub(r'm[2²]', 'm', t)))
    bag = lambda t: Counter(re.sub(r'\d', '', t))
    small, large = sorted((bag(a), bag(b)), key=lambda c: sum(c.values()))
    if digits(a) == digits(b) and small <= large and set(large - small) <= set(small):
        return max(ratio, 0.98)
    return ratio


def doc_pages(spec, doc, items):
    """The pages a unit is split from: the archived text, or one column of a comparison table.

    "column": true reads the document's own column file; a string names another file, e.g. the
    原條文 column of a later table standing in for the earlier version it quotes."""
    if not spec.get('column'):
        return doc['pages']
    name = spec['column'] if isinstance(spec['column'], str) else doc['id']
    col = json.loads((COLUMNS / f"{name}.json").read_text(encoding='utf-8'))
    if col['sha256'] != items[col['id']]['sha256']:
        raise SystemExit(f"{name}: column file was read from another PDF; rerun scripts/extract-landuse-column.py")
    return col['pages']


def build(cfg, items):
    base = items[cfg['base']['id']]
    pages = doc_pages(cfg['base'], base, items)
    ocr_pages = {p['n'] for p in pages if p.get('ocr')}
    pts = split_points(pages, cfg['base'].get('firstPage'), cfg['base'].get('lastPage'), style=cfg['base'].get('style', 'cn'))
    expected = cfg['base'].get('points')
    if expected and len(pts) != expected:
        raise SystemExit(f"{cfg['id']}: expected {expected} points in {cfg['base']['id']}, found {len(pts)}")
    by_no = {p['no']: p for p in pts}
    for fix in cfg.get('corrections', []):
        p = by_no[str(fix['point'])]
        if fix['from'] not in p['text']:
            raise SystemExit(f"{cfg['id']}: correction for point {fix['point']} does not match: {fix['from']!r}")
        p['text'] = p['text'].replace(fix['from'], fix['to'])
        p.setdefault('corrections', []).append(fix.get('note', '對照原檔圖面修正 OCR'))
    for cut in cfg.get('cuts', []):
        p = by_no[str(cut['point'])]
        i = p['text'].find(cut['before'])
        if i < 0:
            raise SystemExit(f"{cfg['id']}: cut marker for point {cut['point']} not found")
        p['text'] = p['text'][:i].rstrip()
        if cut.get('pages'):  # the pages the remaining text is on; the rest are listed as omitted
            dropped = [n for n in p['pages'] if n not in cut['pages']]
            p['pages'] = list(cut['pages'])
            p['omittedPages'] = sorted(set(p.get('omittedPages', [])) | set(dropped))
    for no, note in cfg.get('tables', {}).items():
        by_no[str(no)]['table'] = note
    src = {'id': base['id'], 'date': base['date'], 'docNo': base['docNo'], 'title': base['title'], 'url': base['url']}
    if base.get('source') == 'plan-book':
        src |= {'planBook': True, 'pageRange': base['pageRange']}  # the city site has no 土管 extract for this announcement
    for p in pts:
        p['source'] = base['id']
        p['ocr'] = any(n in ocr_pages for n in p['pages'])
        if p['ocr']:
            p['ocrChecked'] = p['no'] in {str(x) for x in cfg['base'].get('ocrChecked', [])}
            # the numbers (rates, distances, areas, counts) compared with the page image, the wording not
            p['ocrNumbersChecked'] = p['ocrChecked'] or p['no'] in {str(x) for x in cfg['base'].get('ocrNumbersChecked', [])}
    # what the base changed: compare each point with the previous full text of the same unit
    prev_cfg = cfg['base'].get('previous')
    if prev_cfg:
        prev_doc = items[prev_cfg['id']]
        prev_pts = split_points(doc_pages(prev_cfg, prev_doc, items), prev_cfg.get('firstPage'), prev_cfg.get('lastPage'),
                                style=prev_cfg.get('style', 'cn'))
        # 帄 is how some city PDFs' fonts map 平 in the text layer; it is not a change of wording
        norm = lambda t: re.sub(r'\s+', '', unicodedata.normalize('NFKC', t)).replace('帄', '平')
        matches = []
        for p in pts:
            best, ratio = None, 0.0
            for q in prev_pts:
                r = difflib.SequenceMatcher(None, norm(p['text']), norm(q['text'])).ratio()
                if r > ratio:
                    best, ratio = q, r
            if p['no'] in cfg.get('tables', {}) and best is not None:
                # table layouts come out of the text layer in a different order each time
                ratio = max(ratio, table_ratio(norm(p['text']), norm(best['text'])))
            matches.append((p, best, ratio))
        # a comparison table states which old point each new one comes from; text similarity cannot
        # tell a renumbered point from a new one that reads alike ("map": {"new no": "old no" or null})
        pinned = {str(k): v for k, v in prev_cfg.get('map', {}).items()}
        prev_by_no = {q['no']: q for q in prev_pts}
        for i, (p, best, ratio) in enumerate(matches):
            if p['no'] in pinned:
                q = prev_by_no.get(str(pinned[p['no']])) if pinned[p['no']] is not None else None
                r = difflib.SequenceMatcher(None, norm(p['text']), norm(q['text'])).ratio() if q else 0.0
                if q and p['no'] in cfg.get('tables', {}):
                    r = max(r, table_ratio(norm(p['text']), norm(q['text'])))
                matches[i] = (p, q, (r if r >= 0.98 else max(r, 0.5)) if q else -1.0)
        taken = {best['no'] for _, best, ratio in matches if best is not None and ratio >= 0.5}
        for p, best, ratio in matches:
            if ratio == -1.0:
                p['changedInBase'] = True
                continue
            if ratio >= 0.98:
                continue
            p['changedInBase'] = True
            if ratio < 0.5:
                # a rewritten point keeps its number; a new point has no counterpart
                best = next((q for q in prev_pts if q['no'] == p['no'] and q['no'] not in taken), None)
            if best is not None:
                p['previous'] = {'source': prev_doc['id'], 'no': best['no'], 'text': best['text']}
    # later partial amendments replace or add points
    for am in cfg.get('amendments', []):
        doc = items[am['id']]
        for change in am['points']:
            no = str(change['no'])
            new = {'no': no, 'chapter': change.get('chapter') or (by_no[no]['chapter'] if no in by_no else None),
                   'text': change['text'], 'pages': change.get('pages', []), 'source': doc['id'],
                   'replaces': by_no[no]['source'] if no in by_no else None}
            if no in by_no:
                pts[pts.index(by_no[no])] = new
            else:
                pts.append(new)
            by_no[no] = new
    docs = {base['id']: src}
    if prev_cfg:
        d = items[prev_cfg['id']]
        docs[d['id']] = {'id': d['id'], 'date': d['date'], 'docNo': d['docNo'], 'title': d['title'], 'url': d['url']}
    for am in cfg.get('amendments', []):
        d = items[am['id']]
        docs[d['id']] = {'id': d['id'], 'date': d['date'], 'docNo': d['docNo'], 'title': d['title'], 'url': d['url']}
    accounted = {cfg['base']['id'], *(a['id'] for a in cfg.get('amendments', [])), *(r['id'] for r in cfg.get('related', []))}
    prev = cfg['base'].get('previous')
    known = sorted(accounted | set(cfg.get('areaDocs', [])) | ({prev['id']} if prev else set()))
    related = []
    for r in cfg.get('related', []):
        d = items[r['id']]
        related.append({'id': d['id'], 'date': d['date'], 'docNo': d['docNo'], 'title': d['title'], 'url': d['url'],
                        'relation': r['relation'], 'note': r.get('note', '')})
    related.sort(key=lambda r: r['date'])
    return {
        'schemaVersion': 1, 'id': cfg['id'], 'area': cfg['area'], 'unit': cfg['unit'], 'scope': cfg['scope'],
        'method': cfg['method'], 'checked': cfg['checked'],
        'note': '整編是方便閱讀的現行版本：以最新一次完整公告為底，套用之後的部分修訂；條文文字取自原檔文字層，'
                'OCR 頁經對照原檔圖面修正。數字表是依條文整理，個案仍以原公告書圖與主管機關認定為準。',
        'base': src | {'sourceSha256': page_hash(base)},
        'documents': docs,
        'points': [{k: v for k, v in p.items() if v not in (None, [], '')} for p in pts],
        'zones': cfg.get('zones', []),
        'setbacks': cfg.get('setbacks', []),
        'overlays': cfg.get('overlays', []),
        'related': related,
        'needsReview': cfg.get('needsReview', []),
        # the unit whose points now govern this one's whole area (a plan merged into another); kept for history
        **({'supersededBy': cfg['supersededBy']} if cfg.get('supersededBy') else {}),
        # later plan books with no 土管 extract on the city site, read and compared with this unit by hand
        'laterPlans': cfg.get('laterPlans', []),
        'known': known,
    }


def doc_reason(doc):
    """Why an announcement has no consolidated unit, judged from its archived text alone."""
    if re.search(r'桃園市捷運場站周邊地區|捷運及鐵路場站周邊地區', doc['title']):
        return '全市捷運及鐵路場站周邊增額容積規定（各計畫區共用一份），內容多已併入各細部計畫要點的增額容積條文。'
    text = ''.join(p['text'] for p in doc['pages'])
    body = re.sub(r'\s', '', text)
    if body and sum(1 for c in body if '\u4e00' <= c <= '\u9fff' or c.isascii() or c in '，。、；：「」（）％') / len(body) < 0.6:
        return '原檔文字層亂碼，需重新 OCR'
    if re.search(r'原(?:計畫)?條文|現行條文', text) and re.search(r'(?:修正|修訂|增[(（]修[)）]訂|變更後|檢討後|新)條文', text):
        return '對照表格式（原條文／修正條文），未整編'
    if len(split_points(doc['pages'])) < 3:
        return '沒有可切分的土管條文（多為主要計畫變更、計畫書摘錄或 OCR 品質不足）'
    return '尚未整編'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*')
    a = ap.parse_args()
    archive = json.loads(ARCHIVE.read_text(encoding='utf-8'))
    items = {i['id']: i for i in archive['items']}
    # plan books with no 土管 extract on the city site (scripts/extract-plan-book-pages.py), usable like announcements
    books = {b['id']: b for b in (json.loads(p.read_text(encoding='utf-8')) for p in sorted(BOOKS.glob('*.json')))}
    OUT.mkdir(parents=True, exist_ok=True)
    index = {}
    for path in sorted(UNITS.glob('*.json')):
        cfg = json.loads(path.read_text(encoding='utf-8'))
        if a.only and cfg['id'] not in a.only:
            continue
        unit = build(cfg, items | books)
        (OUT / f"{cfg['id']}.json").write_text(json.dumps(unit, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        index[cfg['id']] = {'area': unit['area'], 'unit': unit['unit'], 'file': f"{cfg['id']}.json",
                            'base': {k: unit['base'][k] for k in ('id', 'date', 'docNo')},
                            'points': len(unit['points']), 'zones': len(unit['zones']),
                            'needsReview': len(unit['needsReview']), 'checked': unit['checked'],
                            'laterPlans': [{k: x[k] for k in ('book', 'date', 'docNo', 'sameAsBase')} for x in unit['laterPlans']],
                            'sourceSha256': unit['base']['sourceSha256'], 'known': unit['known'],
                            'ocrUnchecked': sum(1 for p in unit['points'] if p.get('ocr') and not p.get('ocrChecked')),
                            'ocrNumbersUnchecked': sum(1 for p in unit['points'] if p.get('ocr') and not p.get('ocrNumbersChecked')),
                            **({'supersededBy': unit['supersededBy']} if unit.get('supersededBy') else {})}
        print(cfg['id'], len(unit['points']), 'points', len(unit['zones']), 'zones')
    if not a.only:
        for stale in OUT.glob('*.json'):
            if stale.stem not in index and stale.name not in ('index.json', 'areas.json'):
                stale.unlink()  # a unit whose config was removed
        # Coverage per plan area: which units exist and which announcements no unit accounts for yet, and why.
        manual = json.loads((ROOT / 'data/landuse-units-pending.json').read_text(encoding='utf-8')) \
            if (ROOT / 'data/landuse-units-pending.json').exists() else {}
        areas = {}
        for doc in sorted(items.values(), key=lambda d: (d['date'], d['id'])):
            areas.setdefault(doc['area'], {'units': [], 'claimed': set(), 'pending': []})
        for uid, u in index.items():
            areas[u['area']]['units'].append(uid)
            areas[u['area']]['claimed'].update(k for k in u['known'] if k in items)  # plan books are not archive announcements
        for doc in sorted(items.values(), key=lambda d: (d['date'], d['id'])):
            ar = areas[doc['area']]
            if doc['id'] not in ar['claimed']:
                ar['pending'].append({'id': doc['id'], 'date': doc['date'], 'title': doc['title'],
                                      'reason': manual.get(doc['id']) or doc_reason(doc)})
        out = {name: {'units': ar['units'], 'documents': sum(1 for d in items.values() if d['area'] == name),
                      'claimed': len(ar['claimed']), 'pending': ar['pending'],
                      'seen': sorted(d['id'] for d in items.values() if d['area'] == name)}
               for name, ar in sorted(areas.items())}
        (OUT / 'areas.json').write_text(json.dumps({'schemaVersion': 1, 'areas': out}, ensure_ascii=False, indent=1) + '\n',
                                        encoding='utf-8')
        (OUT / 'index.json').write_text(json.dumps({'schemaVersion': 1, 'units': index}, ensure_ascii=False, indent=1) + '\n',
                                        encoding='utf-8')


if __name__ == '__main__':
    main()
