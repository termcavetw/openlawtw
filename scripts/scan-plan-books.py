#!/usr/bin/env python3
"""Read the text layer of every Taoyuan 都市計畫書 (plan book, PF000002*.pdf) on urplanning.tycg.gov.tw.

The 土管要點 archive (scripts/sync-landuse.py) only holds the PF000005 extracts. Urban design rules
(都市設計準則／都市設計管制要點) are chapters of the plan books, which together are about 17 GB, so this
runs in parallel shards on GitHub (.github/workflows/plan-books.yml) and keeps only text:

    python scripts/scan-plan-books.py --shards 20 --shard 3 --out books-3.jsonl.gz

Each line: {file, caseId, url, sha256, bytes, pages: [text per page] | null, error}. Pages without a text
layer come back as empty strings (scanned books). A book that cannot be downloaded is recorded with its
error, never retried in the same run.

--ocr data/plan-book-scans.json reads only the scanned books listed there ({file: "pages, as 1-3,7"}: books
mostly without a text layer, or whose text layer is in a broken font) and runs Tesseract (chi_tra, 150 dpi)
on those pages, enough to find a chapter heading; each line then has ocr: {page: text} instead of pages.
The chapters found are read again properly by scripts/sync-urban-design.py (PaddleOCR).
"""
import argparse, gzip, hashlib, importlib.util, json, os, subprocess, sys, tempfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('sync_landuse', ROOT / 'scripts/sync-landuse.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)
BASE = 'https://urplanning.tycg.gov.tw/tycgfiles/Plans/Final/'


def books(listing):
    """[(file name, case)] for every plan-book file in the listing, in a stable order."""
    out = {}
    for page in listing:
        for case in page['DATA']:
            for f in case.get('FILES') or []:
                name = f.get('fileName') or ''
                if name.startswith('PF000002') and name.endswith('.pdf'):
                    out.setdefault(name, case)
    return sorted(out.items())


def download(url, path, timeout=600, tries=8):
    """Stream to disk; the server drops long transfers, so resume with a Range request."""
    for attempt in range(tries):
        have = path.stat().st_size if path.exists() else 0
        headers = {'User-Agent': 'OpenLawTW/official-source-snapshot'}
        if have:
            headers['Range'] = f'bytes={have}-'
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as response:
                if have and response.status != 206:
                    path.unlink()  # the server ignored the range: start over
                    have = 0
                total = have + int(response.headers.get('Content-Length') or 0)
                with open(path, 'ab' if have else 'wb') as out:
                    while chunk := response.read(1 << 20):
                        out.write(chunk)
            if not total or path.stat().st_size >= total:
                return
        except (OSError, TimeoutError) as error:
            if attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))
    raise OSError('download did not complete')


def pages_of(path):
    result = subprocess.run(['pdftotext', '-enc', 'UTF-8', str(path), '-'], capture_output=True, timeout=900)
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf-8', 'ignore')[:200])
    text = result.stdout.decode('utf-8', 'ignore').split('\f')
    return text[:-1] if text and not text[-1].strip() else text


def page_list(spec):
    out = []
    for part in spec.split(','):
        a, _, b = part.partition('-')
        out += range(int(a), int(b or a) + 1)
    return out


def ocr_page(path, n, work):
    """Tesseract text of one page, rendered in grey with the longer side at 1600 px (about 190 dpi for A4):
    rough, but enough to find headings; fold-out maps come out small and fast. A page that fails is ''."""
    png = Path(work) / f'{path.stem}-{n}'
    try:
        subprocess.run(['pdftoppm', '-f', str(n), '-l', str(n), '-scale-to', '1600', '-gray', '-png', '-singlefile',
                        str(path), str(png)], check=True, capture_output=True, timeout=120)
        result = subprocess.run(['tesseract', f'{png}.png', '-', '-l', 'chi_tra', '--psm', '3'], capture_output=True,
                                timeout=90, env={**os.environ, 'OMP_THREAD_LIMIT': '1'})
        return result.stdout.decode('utf-8', 'ignore')
    except (subprocess.SubprocessError, OSError):
        return ''
    finally:
        Path(f'{png}.png').unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--shards', type=int, default=1)
    ap.add_argument('--shard', type=int, default=0)
    ap.add_argument('--sizes', type=Path, help='{file: bytes} to balance shards by size')
    ap.add_argument('--only', nargs='*', help='file names to read')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--ocr', type=Path, help='{file: pages} of scanned books to OCR instead of reading text layers')
    a = ap.parse_args()
    scans = {k: page_list(v) for k, v in json.loads(a.ocr.read_text()).items()} if a.ocr else None
    listing = sync.fetch_listing()
    items = books(listing)
    if a.only:
        items = [x for x in items if x[0] in set(a.only)]
    sizes = json.loads(a.sizes.read_text()) if a.sizes else {}
    if scans is not None:
        items = [x for x in items if x[0][:-4] in scans]
        sizes = {x[0]: len(scans[x[0][:-4]]) for x in items}  # OCR time goes by pages
    # largest first, dealt round-robin, so every shard gets a similar amount of work
    items.sort(key=lambda x: -sizes.get(x[0], 0))
    mine = [x for i, x in enumerate(items) if i % a.shards == a.shard]
    print(f'shard {a.shard}/{a.shards}: {len(mine)} books', file=sys.stderr)
    with gzip.open(a.out, 'wt', encoding='utf-8') as out, tempfile.TemporaryDirectory() as work:
        for name, case in mine:
            url, row, started = BASE + name, {'file': name[:-4], 'caseId': int(case['ID'])}, time.time()
            row['url'] = url
            path = Path(work) / name
            try:
                download(url, path)
                raw = path.read_bytes()
                row.update(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
                if not raw.startswith(b'%PDF'):
                    raise ValueError('not a PDF')
                if scans is None:
                    row['pages'] = pages_of(path)
                else:
                    wanted = scans[name[:-4]]
                    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
                        texts = pool.map(lambda n: ocr_page(path, n, work), wanted)
                    row['ocr'] = dict(zip(map(str, wanted), texts))
            except Exception as error:  # recorded, the run goes on
                row.update(pages=None, error=f'{type(error).__name__}: {error}'[:300])
            finally:
                path.unlink(missing_ok=True)
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
            out.flush()
            print(name, row.get('bytes'), len(row.get('pages') or row.get('ocr') or []), 'pages', f'{time.time() - started:.0f}s',
                  row.get('error', ''), file=sys.stderr)


if __name__ == '__main__':
    main()
