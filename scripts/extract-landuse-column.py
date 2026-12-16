#!/usr/bin/env python3
"""Read one column of a 土管要點 comparison table (原條文 | 修正條文 | 說明).

Many Taoyuan announcements publish the land-use control points only as a comparison table. The
text layer (or OCR) of such a page interleaves the columns line by line, so the points cannot be
split from it. This script reads the column with the amended text on its own:

* pages with a text layer: the table's column boundaries come from its ruling lines (pdfplumber),
  and only the words inside the chosen column are kept;
* scanned pages: the vertical ruling lines are found in the rendered image, the column is cropped
  and the crop alone is read by PaddleOCR (scripts/ocr_engine.py).

The result goes to data/landuse-units/columns/<id>.json and is used by build-landuse-units.py when a
unit's base has "column": true. The PDF must be the one archived in public/data/landuse.json
(same sha256); the archived page text decides which pages are scanned.

    python scripts/extract-landuse-column.py PF000005000452 --col 2
    python scripts/extract-landuse-column.py PF000005000473 --col 2 --pages 2-5
    python scripts/extract-landuse-column.py PF000005000452 --col 0 --label 原條文 --name PF000005000452-original
"""
import argparse, hashlib, json, re, sys, tempfile, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data/landuse-units/columns'
CACHE = ROOT / '.landuse-pdf-cache'
HEADER = re.compile(r'^[\s|｜]*(?:表\s*[\d一二三四五六七八九十]+.*|.*(?:原(?:計畫)?條文|現行條文|修正條文|修訂條文|增[(（]?修[)）]?訂條文|檢討後條文|變更後條文|新條文|說\s*明|備\s*註).*|\(?續\)?|[-－]?\s*\d+\s*[-－]?|[\d\-－]+)\s*$')


def pdf_for(doc):
    CACHE.mkdir(exist_ok=True)
    path = CACHE / f"{doc['id']}.pdf"
    if not path.exists():
        with urllib.request.urlopen(doc['url'], timeout=120) as r:
            path.write_bytes(r.read())
    if hashlib.sha256(path.read_bytes()).hexdigest() != doc['sha256']:
        raise SystemExit(f"{doc['id']}: PDF does not match the archived sha256; re-sync landuse first")
    return path


def page_range(spec, archived):
    if not spec:
        return archived
    out = []
    for part in spec.split(','):
        a, _, b = part.partition('-')
        out += list(range(int(a), int(b or a) + 1))
    return out


def text_column(pdf_path, page_no, col):
    import pdfplumber
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[page_no - 1]
        tables = sorted(page.find_tables(), key=lambda t: (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1]), reverse=True)
        if not tables or len(tables[0].columns) <= col:
            raise SystemExit(f'page {page_no}: no table with {col + 1} columns')
        x0, top, x1, bottom = tables[0].columns[col].bbox
        crop = page.crop((x0 + 1, top, x1 - 1, bottom))
        text = crop.extract_text(x_tolerance=1.5, y_tolerance=3) or ''
        return text, [round(v, 1) for v in (x0, top, x1, bottom)]


def vertical_lines(gray, ncols=None):
    import cv2, numpy as np
    h, w = gray.shape
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, h // 12)))
    lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    profile = lines.sum(axis=0) / 255
    # table borders run the height of the table, which may be only part of the page, and scanned
    # rulings are often faint or broken: keep every long vertical run, away from the page edge
    xs = [x for x in range(40, w - 40) if profile[x] > max(h * 0.06, profile.max() * 0.25)]
    groups = []
    for x in xs:
        if groups and x - groups[-1][-1] <= 15:
            groups[-1].append(x)
        else:
            groups.append([x])
    if ncols and len(groups) > ncols + 1:
        # a short stray line (a nested table, a scan artefact) is weaker than the table's own borders
        groups = sorted(sorted(groups, key=lambda g: -profile[g].max())[:ncols + 1], key=lambda g: g[0])
    return [sum(g) // len(g) for g in groups]


def scan_column(pdf_path, page_no, col, edges=None, ncols=None):
    import cv2
    sys.path.insert(0, str(ROOT / 'scripts'))
    import ocr_engine
    with tempfile.TemporaryDirectory() as work:
        png = ocr_engine.render(pdf_path, page_no, Path(work) / 'p')
        img = cv2.imread(str(png))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        xs = edges or vertical_lines(gray, ncols)
        if len(xs) < col + 2:
            raise SystemExit(f'page {page_no}: found column lines {xs}; pass --edges')
        x0, x1 = xs[col] + 4, xs[col + 1] - 4
        crop = Path(work) / 'c.png'
        cv2.imwrite(str(crop), img[:, x0:x1])
        return ocr_engine.paddle_text(crop), [x0, x1]


KEEP = re.compile(r'^\s*(?:維持|同)原(?:條文|規定|計畫)?[。.]?\s*$')


def horizontal_lines(gray, x0, x1):
    import cv2
    h, w = gray.shape
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, (x1 - x0) // 6), 1))
    lines = cv2.morphologyEx(binary[:, x0:x1], cv2.MORPH_OPEN, kernel)
    profile = lines.sum(axis=1) / 255
    # ruling lines in scans are often broken; the opening above already removed text
    ys = [y for y in range(h) if profile[y] > (x1 - x0) * 0.15]
    groups = []
    for y in ys:
        if groups and y - groups[-1][-1] <= 6:
            groups[-1].append(y)
        else:
            groups.append([y])
    return [sum(g) // len(g) for g in groups]


def scan_cells(pdf_path, page_no, cols, edges=None, ncols=None):
    """[[text per requested column] per table row] for a scanned page."""
    import cv2
    sys.path.insert(0, str(ROOT / 'scripts'))
    import ocr_engine
    with tempfile.TemporaryDirectory() as work:
        png = ocr_engine.render(pdf_path, page_no, Path(work) / 'p')
        img = cv2.imread(str(png))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        xs = edges or vertical_lines(gray, ncols)
        if len(xs) < max(cols) + 2:
            raise SystemExit(f'page {page_no}: found column lines {xs}; pass --edges')
        ys = horizontal_lines(gray, xs[0], xs[-1])
        rows = []
        for y0, y1 in zip(ys, ys[1:]):
            if y1 - y0 < 20:
                continue
            row = []
            for c in cols:
                cell = gray[y0 + 4:y1 - 3, xs[c] + 5:xs[c + 1] - 4]
                if cell.size == 0 or (cell < 128).sum() < 30:
                    row.append('')
                    continue
                path = Path(work) / 'cell.png'
                cv2.imwrite(str(path), img[y0 + 4:y1 - 3, xs[c] + 5:xs[c + 1] - 4])
                row.append(ocr_engine.paddle_text(path).replace(' | ', ''))
            rows.append(row)
        return rows, {'columns': xs, 'rows': ys}


def text_cells(pdf_path, page_no, cols):
    import pdfplumber
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[page_no - 1]
        table = max(page.find_tables(), key=lambda t: (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1]))
        rows = []
        for r in table.rows:
            row = []
            for c in cols:
                box = r.cells[c] if c < len(r.cells) else None
                row.append((page.crop((box[0] + 1, box[1], box[2] - 1, box[3])).extract_text(x_tolerance=1.5, y_tolerance=3) or '') if box else '')
            rows.append(row)
        return rows, {'table': [round(v, 1) for v in table.bbox]}


def is_header(row):
    """The column-title row repeated at the top of each page (原條文 | 修正條文 …), OCR'd cell by cell."""
    cells = [re.sub(r'\s', '', c) for c in row]
    if any(re.match(r'(?:第?[一二三四五六七八九十百壹貳參肆伍陸柒捌玖拾]+[、點]|[(（][一二三四五六七八九十]+[)）]|\d+[.、])', c) for c in cells):
        return False  # a numbered point is content, however short
    return any(re.search(r'條文|理由|說明|備註|討前|討後', c) and len(c) <= 12 and not KEEP.match(c) for c in cells) \
        or all(len(c) <= 4 for c in cells)


POINT = re.compile(r'^\s*(?:第?[一二三四五六七八九十百]+[、點]|[(（][一二三四五六七八九十]+[)）])')


def resolve(rows, keeping=False):
    """Amended cell, or the original cell where the table says the point is kept unchanged.

    A kept point that runs on (onto the next row or page) has an empty amended cell there: the original
    cell is taken too, until a row has amended text or the original starts a new point. Returns the
    text, the number of cells taken from the original, and whether the last row was being kept."""
    out, filled = [], 0
    for new, old in rows:
        if is_header([new, old]) or re.fullmatch(r'\s*[(（]?\s*(?:刪除|本點刪除|予以刪除)[)）。]?\s*', new):
            continue
        if KEEP.match(new.replace('\n', '')):
            out.append(old)
            filled += 1
            keeping = True
        elif new.strip():
            out.append(new)
            keeping = False
        elif keeping and old.strip() and not POINT.match(old):
            out.append(old)
            filled += 1
        else:
            keeping = False
    return '\n'.join(out), filled, keeping


def clean(text):
    lines = [l.rstrip() for l in text.splitlines()]
    head = lambda l: HEADER.match(re.sub(r'(?<=\S) (?=\S)', '', l))  # "變 更 後 條 文" spaced out in the text layer
    while lines and (not lines[0].strip() or head(lines[0])):
        lines.pop(0)
    while lines and (not lines[-1].strip() or head(lines[-1])):
        lines.pop()
    # an empty cell of the other column ("(增列)" opposite a new point, "(刪除)" opposite a deleted one)
    lines = [l for l in lines if not re.fullmatch(r'\s*[(（]\s*(?:增列|新增|增訂|刪除|本點刪除)\s*[)）]\s*', l)]
    return '\n'.join(l.replace(' | ', '') for l in lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('id')
    ap.add_argument('--col', type=int, required=True, help='0-based column of the amended text')
    ap.add_argument('--pages', help='PDF pages, e.g. 2-5 (default: all archived pages)')
    ap.add_argument('--edges', action='append', default=[],
                    help='scanned pages: pixel x of the column lines at 200 dpi, e.g. 120,700,1290,1600 for every page, or 4=175,679,1185,1445 for page 4 (repeatable)')
    ap.add_argument('--label', default='修正後條文', help='what the column is called in the table')
    ap.add_argument('--fill', type=int, help='0-based column of the original text, used where the amended cell says 維持原條文 (reads the table cell by cell)')
    ap.add_argument('--ncols', type=int, help='scanned pages: number of table columns, to ignore stray vertical lines')
    ap.add_argument('--name', help='output file name (default: the document id); e.g. PF000005000452-original for the 原條文 column')
    a = ap.parse_args()
    items = {x['id']: x for x in json.loads((ROOT / 'public/data/landuse.json').read_text(encoding='utf-8'))['items']}
    for book in sorted((ROOT / 'data/landuse-units/books').glob('*.json')):  # plan-book bases, see extract-plan-book-pages.py
        b = json.loads(book.read_text(encoding='utf-8'))
        items[b['id']] = b
    doc = items[a.id]
    path = pdf_for(doc)
    scanned = {p['n'] for p in doc['pages'] if p.get('ocr')}
    edges, page_edges = None, {}
    for spec in a.edges:
        page, _, xs = spec.rpartition('=')
        xs = [int(x) for x in xs.split(',')]
        if page:
            page_edges[int(page)] = xs
        else:
            edges = xs
    pages, keeping = [], False
    for n in page_range(a.pages, [p['n'] for p in doc['pages']]):
        filled = None
        if a.fill is not None:
            rows, box = (scan_cells(path, n, [a.col, a.fill], page_edges.get(n, edges), a.ncols) if n in scanned else text_cells(path, n, [a.col, a.fill]))
            text, filled, keeping = resolve(rows, keeping)
        elif n in scanned:
            text, box = scan_column(path, n, a.col, page_edges.get(n, edges), a.ncols)
        else:
            text, box = text_column(path, n, a.col)
        pages.append({'n': n, 'ocr': n in scanned, 'box': box, 'text': clean(text)})
        if filled:
            pages[-1]['keptFromOriginal'] = filled
        print(a.id, 'page', n, 'ocr' if n in scanned else 'text', len(pages[-1]['text']), 'chars', file=sys.stderr)
    OUT.mkdir(parents=True, exist_ok=True)
    out = {'schemaVersion': 1, 'id': a.id, 'sha256': doc['sha256'], 'column': a.col, 'label': a.label, 'pages': pages}
    if a.fill is not None:
        out['fill'] = a.fill
    (OUT / f'{a.name or a.id}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
