#!/usr/bin/env python3
"""Read the text layer of every Taoyuan 都市計畫書 (plan book, PF000002*.pdf) on urplanning.tycg.gov.tw.

The 土管要點 archive (scripts/sync-landuse.py) only holds the PF000005 extracts. Urban design rules
(都市設計準則／都市設計管制要點) are chapters of the plan books, which together are about 17 GB, so this
runs in parallel shards on GitHub (.github/workflows/plan-books.yml) and keeps only text:

    python scripts/scan-plan-books.py --shards 20 --shard 3 --out books-3.jsonl.gz

Each line: {file, caseId, url, sha256, bytes, pages: [text per page] | null, error}. Pages without a text
layer come back as empty strings (scanned books); nothing is OCR'd here. A book that cannot be
downloaded is recorded with its error, never retried in the same run.
"""
import argparse, gzip, hashlib, importlib.util, json, subprocess, sys, tempfile, time, urllib.request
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--shards', type=int, default=1)
    ap.add_argument('--shard', type=int, default=0)
    ap.add_argument('--sizes', type=Path, help='{file: bytes} to balance shards by size')
    ap.add_argument('--only', nargs='*', help='file names to read')
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args()
    listing = sync.fetch_listing()
    items = books(listing)
    if a.only:
        items = [x for x in items if x[0] in set(a.only)]
    sizes = json.loads(a.sizes.read_text()) if a.sizes else {}
    # largest first, dealt round-robin, so every shard gets a similar number of bytes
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
                row['pages'] = pages_of(path)
            except Exception as error:  # recorded, the run goes on
                row.update(pages=None, error=f'{type(error).__name__}: {error}'[:300])
            finally:
                path.unlink(missing_ok=True)
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
            out.flush()
            print(name, row.get('bytes'), len(row['pages'] or []), 'pages', f'{time.time() - started:.0f}s',
                  row.get('error', ''), file=sys.stderr)


if __name__ == '__main__':
    main()
