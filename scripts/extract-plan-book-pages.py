#!/usr/bin/env python3
"""Archive the 土管要點 pages of a Taoyuan plan book that has no 土管 extract on the city site.

Some announcements publish only the 都市計畫書 (PF000002) and no separate 土管要點 file (PF000005), so the
archive (public/data/landuse.json) never sees them, although the book carries the full amended 土管要點
(e.g. 小烏來細部計畫第一次通盤檢討, 航空客運園區細部計畫第一次通盤檢討). This script downloads the book,
reads the given pages (text layer; PaddleOCR for pages without one) and writes
data/landuse-units/books/<book>.json in the shape of a landuse.json item, so build-landuse-units.py can use it
as a unit's base, previous version or amendment exactly like an archived announcement:

    python scripts/extract-plan-book-pages.py PF000002001244 --pages 30-33

A rerun with a different PDF on the city site stops: check the pages again, then pass --update.
"""
import argparse, re, hashlib, importlib.util, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data/landuse-units/books'
spec = importlib.util.spec_from_file_location('urban_design', ROOT / 'scripts/sync-urban-design.py')
ud = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ud)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('book', help='plan book file id, e.g. PF000002001244')
    ap.add_argument('--pages', required=True, help='PDF pages of the 土管要點, e.g. 30-33')
    ap.add_argument('--update', action='store_true', help='accept a book whose sha256 differs from the archived one')
    a = ap.parse_args()
    first, _, last = a.pages.partition('-')
    first, last = int(first), int(last or first)
    case = None
    for page in ud.sync.fetch_listing():
        for c in page['DATA']:
            if any((f.get('fileName') or '') == a.book + '.pdf' for f in c.get('FILES') or []):
                case = c
    if case is None:
        raise SystemExit(f'{a.book} is not listed on the city site')
    ud.CACHE.mkdir(exist_ok=True)
    pdf = ud.CACHE / f'{a.book}.pdf'
    if not pdf.exists():
        ud.books.download(ud.books.BASE + pdf.name, pdf)
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    out = OUT / f'{a.book}.json'
    if out.exists() and json.loads(out.read_text(encoding='utf-8'))['sha256'] != sha and not a.update:
        raise SystemExit(f'{a.book}: the PDF changed since it was archived; check the pages and pass --update')
    ocr = ud.load('ocr_engine', 'ocr_engine.py')
    pages = []
    for n in range(first, last + 1):
        text = ud.clean(ud.page_text(pdf, n))
        chars = re.sub(r'\s', '', text)
        # a scan, or a text layer whose font maps to the wrong code points (mostly non-CJK symbols)
        scanned = len(chars) < 40 or len(re.findall(r'[\u4e00-\u9fff]', chars)) < 0.3 * len(chars)
        if scanned:
            text = ud.clean(ud.ocr_page(pdf, n, ocr))
        pages.append({'n': n, 'text': text, 'ocr': scanned})
    meta = ud.case_meta(case)
    item = {'id': a.book, 'caseId': meta['caseId'], 'area': meta['area'], 'title': meta['title'], 'kind': meta['kind'],
            'type': meta['type'], 'docNo': meta['docNo'], 'date': meta['date'], 'url': ud.books.BASE + pdf.name,
            'sha256': sha, 'source': 'plan-book', 'pageRange': [first, last], 'pages': pages}
    OUT.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(item, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(a.book, meta['date'], meta['title'], len(pages), 'pages', sum(p['ocr'] for p in pages), 'OCR', file=sys.stderr)


if __name__ == '__main__':
    main()
