#!/usr/bin/env python3
"""桃園市都市設計準則 (urban design guidelines) from the Taoyuan plan books.

Design guidelines are chapters or appendices of the 都市計畫書 (PF000002*.pdf on urplanning.tycg.gov.tw),
not of the 土管要點 extracts in public/data/landuse.json. Each guideline is set up by hand in
data/urban-design/<id>.json: which plan book, which pages, what it is called and how it relates to the
consolidated 土管 units. This script downloads that book, checks it is the one the config was written
against (sha256), and archives the text of those pages:

* pages with a text layer: pdftotext, one page at a time;
* pages without one: PaddleOCR (scripts/ocr_engine.py); pages that are only a figure keep the OCR'd
  caption and are marked figure: true (config figures / textPages override the guess).

Output: public/data/urban-design/<id>.json and index.json. A config whose book changed on the city site
fails the run (its sha256 no longer matches): read the new book, fix the page range, update the sha.

    python scripts/sync-urban-design.py                 # every config
    python scripts/sync-urban-design.py --only daxi-oldtown
    python scripts/sync-urban-design.py --record-sha    # fill in sha256 for new configs
"""
import argparse, hashlib, importlib.util, json, re, subprocess, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / 'data/urban-design'
OUT = ROOT / 'public/data/urban-design'
CACHE = ROOT / '.plan-book-cache'
OCR_CACHE = CACHE / 'ocr.json'  # {sha256:page: text}, so a rerun does not OCR the same page twice
sys.path.insert(0, str(ROOT / 'scripts'))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


books = load('scan_plan_books', 'scan-plan-books.py')
sync = books.sync


def page_text(pdf, n):
    result = subprocess.run(['pdftotext', '-enc', 'UTF-8', '-f', str(n), '-l', str(n), '-layout', str(pdf), '-'],
                            capture_output=True, check=True, timeout=300)
    return result.stdout.decode('utf-8', 'ignore').replace('\f', '').rstrip()


def ocr_page(pdf, n, ocr):
    """PaddleOCR one page, rendered so its longer side is at most 2,400 px (A3 maps at 200 dpi exhaust memory)."""
    import tempfile
    info = subprocess.run(['pdfinfo', '-f', str(n), '-l', str(n), str(pdf)], capture_output=True, text=True).stdout
    m = re.search(rf'Page\s+{n} size:\s+([\d.]+) x ([\d.]+)', info)
    longer = max(float(m.group(1)), float(m.group(2))) if m else 842
    dpi = max(72, min(200, int(2400 / (longer / 72))))
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / 'p'
        subprocess.run(['pdftoppm', '-r', str(dpi), '-f', str(n), '-l', str(n), '-png', '-singlefile', str(pdf), str(out)],
                       capture_output=True, check=True, timeout=300)
        return ocr.paddle_text(Path(str(out) + '.png'))


def clean(text):
    # compatibility ideographs and Kangxi radicals in some text layers (「⾏」「都」) break search; NFKC maps them back
    text = ''.join(unicodedata.normalize('NFKC', c) if 0xF900 <= ord(c) <= 0xFAFF or 0x2E80 <= ord(c) <= 0x2FDF else c
                   for c in text)
    lines = [l.rstrip() for l in text.split('\n')]
    while lines and not lines[0].strip():
        lines.pop(0)
    return '\n'.join(lines).strip()


def case_meta(case):
    date = case.get('PPDATE') or ''
    return {'caseId': int(case['ID']), 'area': (case.get('PPAREA') or '').strip(),
            'title': re.sub(r'\s+', ' ', case.get('PNAME') or '').strip(), 'kind': (case.get('PKIND') or '').strip(),
            'type': (case.get('PTYPE') or '').strip(), 'docNo': sync.doc_no(case),
            'date': date if re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) else ''}


def build(cfg, case, record_sha=False):
    CACHE.mkdir(exist_ok=True)
    pdf = CACHE / f"{cfg['book']}.pdf"
    if not pdf.exists() or (cfg.get('sha256') and hashlib.sha256(pdf.read_bytes()).hexdigest() != cfg['sha256']):
        pdf.unlink(missing_ok=True)
        books.download(books.BASE + pdf.name, pdf)
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    if cfg.get('sha256') != sha:
        if not record_sha:
            raise SystemExit(f"{cfg['id']}: {pdf.name} is not the book the config was written against; recheck the pages")
        cfg['sha256'] = sha
    first, last = cfg['pages']
    pages, ocr = [], load('ocr_engine', 'ocr_engine.py')
    ocr_cache = json.loads(OCR_CACHE.read_text(encoding='utf-8')) if OCR_CACHE.exists() else {}
    for n in range(first, last + 1):
        text, scanned = clean(page_text(pdf, n)), False
        if len(re.sub(r'\s', '', text)) < 40:
            key = f'{sha}:{n}'
            if key not in ocr_cache:
                ocr_cache[key] = ocr_page(pdf, n, ocr)
                OCR_CACHE.write_text(json.dumps(ocr_cache, ensure_ascii=False), encoding='utf-8')
            text, scanned = clean(ocr_cache[key]), True
        if n == last and cfg.get('endBefore'):
            # the chapter ends partway down its last page: drop the next section that follows it there
            at = text.find(cfg['endBefore'])
            if at < 0:
                raise SystemExit(f"{cfg['id']}: endBefore {cfg['endBefore']!r} is not on page {n}")
            text = text[:at].rstrip()
        if not text:
            continue  # a blank page
        page = {'n': n, 'text': text}
        if scanned:
            page['ocr'] = True
        # a page with no text layer whose OCR has a caption (圖…) but no sentences is a figure (map, diagram)
        prose = text.count('，') + text.count('。')
        if n in cfg.get('figures', []) or (scanned and prose < 3 and '圖' in text and n not in cfg.get('textPages', [])):
            page['figure'] = True
        pages.append(page)
    plan = case_meta(case) | {'book': cfg['book'], 'url': books.BASE + pdf.name, 'sha256': sha}
    return {'schemaVersion': 1, 'id': cfg['id'], 'area': plan['area'], 'name': cfg['name'], 'heading': cfg['heading'],
            'scope': cfg['scope'], 'note': cfg.get('note', ''), 'units': cfg.get('units', []),
            'supersedes': cfg.get('supersedes', []), 'plan': plan, 'pages': pages,
            'ocrChecked': cfg.get('ocrChecked', []), 'corrections': cfg.get('corrections', [])}


def apply_corrections(unit):
    by_n = {p['n']: p for p in unit['pages']}
    for fix in unit['corrections']:
        page = by_n[fix['page']]
        if fix['from'] not in page['text']:
            raise SystemExit(f"{unit['id']}: correction on page {fix['page']} does not match: {fix['from']!r}")
        page['text'] = page['text'].replace(fix['from'], fix['to'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--record-sha', action='store_true', help='write the sha256 of the downloaded book into new configs')
    a = ap.parse_args()
    cases = {}
    for page in sync.fetch_listing():
        for case in page['DATA']:
            for f in case.get('FILES') or []:
                if (f.get('fileName') or '').startswith('PF000002'):
                    cases[f['fileName'][:-4]] = case
    OUT.mkdir(parents=True, exist_ok=True)
    configs = sorted(CFG.glob('*.json'))
    for path in configs:
        cfg = json.loads(path.read_text(encoding='utf-8'))
        if a.only and cfg['id'] not in a.only:
            continue
        if cfg['book'] not in cases:
            raise SystemExit(f"{cfg['id']}: {cfg['book']} is no longer listed on the city site")
        unit = build(cfg, cases[cfg['book']], a.record_sha)
        apply_corrections(unit)
        if a.record_sha:
            path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        (OUT / f"{cfg['id']}.json").write_text(json.dumps(unit, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print(cfg['id'], len(unit['pages']), 'pages', sum(1 for p in unit['pages'] if p.get('ocr')), 'OCR', file=sys.stderr)
    index = {}
    for path in configs:
        out = OUT / f'{path.stem}.json'
        if not out.exists():
            continue
        u = json.loads(out.read_text(encoding='utf-8'))
        index[u['id']] = {'area': u['area'], 'name': u['name'], 'date': u['plan']['date'], 'docNo': u['plan']['docNo'],
                          'planTitle': u['plan']['title'], 'pages': [u['pages'][0]['n'], u['pages'][-1]['n']],
                          'units': u['units'], 'supersedes': u['supersedes'], 'file': f'{u["id"]}.json',
                          'ocrPages': sum(1 for p in u['pages'] if p.get('ocr') and not p.get('figure')),
                          'sha256': hashlib.sha256(out.read_bytes()).hexdigest()}
    for stale in OUT.glob('*.json'):
        if stale.stem not in index and stale.name != 'index.json':
            stale.unlink()
    (OUT / 'index.json').write_text(json.dumps({'schemaVersion': 1, 'source': '桃園市政府都市發展局 都市計畫書圖查詢（urplanning.tycg.gov.tw）都市計畫書',
                                                'note': '每筆是某一份都市計畫書裡的都市設計準則（或都市設計管制要點）章節；本庫不判斷是否為現行版本，引用前請確認基地所屬計畫與之後有沒有新的公告。',
                                                'items': index}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
