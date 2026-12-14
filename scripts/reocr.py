"""Re-read every OCR'd page of the Taoyuan minutes and 土管要點 archives with scripts/ocr_engine.py.

  python scripts/reocr.py ocr --shards 20 --shard 3 --cache .reocr-cache --out shard-3.json
  python scripts/reocr.py apply shard-*.json --review reocr-pr.md

ocr: pages are split across shards by a stable order. Each PDF is downloaded again and must
match the sha256 the archive recorded, so new text always belongs to the same file.
apply: replaces only the text of pages read by PaddleOCR (a page that fell back to Tesseract
or was not read keeps its old text), leaves everything else in the archives untouched, and
writes a review with before/after samples.
"""
from pathlib import Path
import argparse, hashlib, importlib.util, json, random, re, sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


sm = load('sync_minutes', 'sync-minutes.py')
sl = load('sync_landuse', 'sync-landuse.py')
DATASETS = {'minutes': (sm.ARCHIVE, sm.download_pdf), 'landuse': (sl.ARCHIVE, sl.download_pdf)}


def table_like(page):
    """Pages worth a table pass: OCR rows with cells, or text-layer lines laid out in columns with figures."""
    lines = page['text'].split('\n')
    if page['ocr']:
        return any(' | ' in a and ' | ' in b for a, b in zip(lines, lines[1:]))
    return sum(1 for l in lines if re.search(r'\S\s{3,}\S', l) and re.search(r'\d', l)) >= 3


def table_targets():
    archive = json.loads(sl.ARCHIVE.read_text(encoding='utf-8'))
    return sorted(('landuse', str(it['id']), p['n']) for it in archive['items'] for p in it['pages'] if p['ocr'] and table_like(p))


def garbled_targets():
    """土管 pages kept from a text layer that turned out garbled (sync-minutes.garbled): read them from the image."""
    archive = json.loads(sl.ARCHIVE.read_text(encoding='utf-8'))
    return sorted(('landuse', str(it['id']), p['n']) for it in archive['items'] if not it.get('manual')
                  for p in it['pages'] if not p['ocr'] and sm.garbled(p['text']))


def targets():
    out = []
    for name, (path, _) in DATASETS.items():
        archive = json.loads(path.read_text(encoding='utf-8'))
        for item in archive['items']:
            if item.get('manual'):
                continue  # hand-supplied text is never rewritten
            for page in item['pages']:
                if page['ocr']:
                    out.append((name, str(item['id']), page['n']))
    return sorted(out)


def ocr(a):
    import ocr_engine
    pages = {}
    if a.mode == 'tables':
        archive = json.loads(sl.ARCHIVE.read_text(encoding='utf-8'))
        pages = {('landuse', str(it['id']), p['n']): p for it in archive['items'] for p in it['pages']}
    todo = table_targets() if a.mode == 'tables' else garbled_targets() if a.mode == 'garbled' else targets()
    mine = [t for i, t in enumerate(todo) if i % a.shards == a.shard]
    sha = {}
    for name, (path, _) in DATASETS.items():
        for item in json.loads(path.read_text(encoding='utf-8'))['items']:
            sha[(name, str(item['id']))] = item.get('sha256')
    a.cache.mkdir(parents=True, exist_ok=True)
    result, files = {}, {}
    print(f'shard {a.shard}/{a.shards}: {len(mine)} pages')
    for n, (name, item_id, page) in enumerate(mine, 1):
        key = (name, item_id)
        if key not in files:
            try:
                pdf, raw = DATASETS[name][1](item_id, a.cache)
                files[key] = pdf if hashlib.sha256(raw).hexdigest() == sha[key] else None
                if files[key] is None:
                    print(f'{name} {item_id}: file changed on the site since it was archived; skipped')
            except Exception as error:
                print(f'{name} {item_id}: download failed ({error}); skipped')
                files[key] = None
        if files[key] is None:
            continue
        if a.mode == 'tables':
            stored = pages[(name, item_id, page)]
            got = ocr_engine.table_page(files[key], page, stored['text'])
            if got is None:
                continue
            result.setdefault(name, {}).setdefault(item_id, {})[str(page)] = {'engine': 'paddle-table', 'tables': got[1]}
        else:
            text, engine = ocr_engine.ocr_page(files[key], page)
            result.setdefault(name, {}).setdefault(item_id, {})[str(page)] = {'engine': engine, 'text': sm.clean(text)}
        if n % 25 == 0:
            print(f'  {n}/{len(mine)}')
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')


PERCENT = re.compile(r'\d%')  # Tesseract often read "%" as 96, so fewer of these survived


def apply_tables(new, review):
    """Rebuilt tables become a comparison beside a scanned page's own text: never on text-layer pages, never
    replacing text, and only when their numbers are exactly the numbers of the lines they stand beside."""
    import ocr_engine
    archive = json.loads(sl.ARCHIVE.read_text(encoding='utf-8'))
    got = new.get('landuse', {})
    found = kept = 0
    rejected = {'text-layer page': 0, 'not a table': 0, 'no matching lines': 0, 'numbers differ': 0, 'overlap': 0}
    samples = []
    for item in archive['items']:
        for page in item['pages']:
            res = got.get(str(item['id']), {}).get(str(page['n']))
            page.pop('tables', None)
            if not res:
                continue
            found += len(res['tables'])
            if not page['ocr']:
                rejected['text-layer page'] += len(res['tables'])
                continue
            lines = page['text'].split('\n')
            ok = []
            for x in res['tables']:
                if not ocr_engine.plausible_table(x['rows']):
                    rejected['not a table'] += 1
                    continue
                a, b = ocr_engine.lines_covered(lines, ocr_engine._norm(''.join(c[0] for r in x['rows'] for c in r)))
                if b - a < 2:
                    rejected['no matching lines'] += 1
                elif not ocr_engine.numbers_match(x['rows'], lines[a:b]):
                    rejected['numbers differ'] += 1
                else:
                    ok.append({'from': a, 'to': b, 'rows': x['rows']})
            tables = ocr_engine.without_overlaps(ok)
            rejected['overlap'] += len(ok) - len(tables)
            if tables:
                page['tables'] = tables
                kept += len(tables)
                samples.append((item, page))
    archive['fetchedAt'] = datetime.now(timezone.utc).date().isoformat()
    sl.ARCHIVE.write_text(json.dumps(archive, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    lines = [f'- 辨識出 {found} 個表格，採用 {kept} 個（{len(samples)} 頁掃描頁），只當對照、不取代原文。',
             '- 剔除：' + '、'.join(f'{k} {v}' for k, v in rejected.items())]
    random.seed(11)
    body = ['## 土管要點掃描頁的表格對照', '', '表格辨識模型重建的表格只放在掃描頁原文旁當對照，數字必須與那幾行原文完全一致才採用；文字層頁面不使用。', ''] + lines + ['', '### 抽樣', '']
    for item, page in random.sample(samples, min(8, len(samples))):
        t = page['tables'][0]
        body += [f'**{item["id"]} 第 {page["n"]} 頁**　{item["title"][:40]}（第 {t["from"] + 1}～{t["to"]} 行）', '']
        for r in t['rows'][:6]:
            body.append('| ' + ' | '.join(c[0].replace('|', '｜') or '　' for c in r) + ' |')
        body.append('')
    Path(review).write_text('\n'.join(body) + '\n', encoding='utf-8')
    print('\n'.join(lines))


def apply_garbled(new, review):
    """Replace garbled text-layer pages with their PaddleOCR reading and mark them as OCR pages."""
    archive = json.loads(sl.ARCHIVE.read_text(encoding='utf-8'))
    wanted = set(garbled_targets())
    replaced, kept, samples = 0, 0, []
    for item in archive['items']:
        for page in item['pages']:
            if ('landuse', str(item['id']), page['n']) not in wanted:
                continue
            got = new.get('landuse', {}).get(str(item['id']), {}).get(str(page['n']))
            if got and got['engine'] == 'paddle' and got['text'].strip() and not sm.garbled(got['text']):
                samples.append((item, page['n'], page['text'], got['text']))
                page['text'], page['ocr'] = got['text'], True
                replaced += 1
            else:
                kept += 1
    if replaced:
        archive['fetchedAt'] = datetime.now(timezone.utc).date().isoformat()
        archive['stats']['ocrPages'] = sum(p['ocr'] for it in archive['items'] for p in it['pages'])
        sl.ARCHIVE.write_text(json.dumps(archive, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    line = f'- 桃園市土管要點：文字層亂碼頁 {len(wanted)} 頁，改用 PaddleOCR {replaced} 頁，未讀到保留原狀 {kept} 頁。'
    body = ['## 土管要點文字層亂碼頁改用 PaddleOCR 辨識', '',
            '這些頁的 PDF 字型沒有可用的 Unicode 對照，文字層抽出來是亂碼（例如「ΟǵՐӻ୔」）。改從頁面圖像辨識，並標為 OCR 頁。', '',
            line, '', '### 抽樣對照（前 300 字）', '']
    random.seed(7)
    for item, n, old, newtext in random.sample(samples, min(10, len(samples))):
        body += [f'**{item["id"]} 第 {n} 頁**　{item.get("title", "")[:40]}', '', '修改前：', '```', old[:300], '```',
                 '修改後：', '```', newtext[:300], '```', '']
    Path(review).write_text('\n'.join(body) + '\n', encoding='utf-8')
    print(line)


def apply(a):
    new = {}
    for f in a.shards_files:
        for name, items in json.loads(Path(f).read_text(encoding='utf-8')).items():
            for item_id, pages in items.items():
                new.setdefault(name, {}).setdefault(item_id, {}).update(pages)
    if a.mode == 'tables':
        return apply_tables(new, a.review)
    if a.mode == 'garbled':
        return apply_garbled(new, a.review)
    wanted = targets()
    lines, samples, today = [], [], datetime.now(timezone.utc).date().isoformat()
    for name, (path, _) in DATASETS.items():
        archive = json.loads(path.read_text(encoding='utf-8'))
        replaced = kept = 0
        before_bad = after_bad = 0
        for item in archive['items']:
            if item.get('manual'):
                continue
            for page in item['pages']:
                if not page['ocr']:
                    continue
                got = new.get(name, {}).get(str(item['id']), {}).get(str(page['n']))
                before_bad += len(PERCENT.findall(page['text']))
                if got and got['engine'] == 'paddle' and got['text'].strip():
                    samples.append((name, item, page['n'], page['text'], got['text']))
                    page['text'] = got['text']
                    replaced += 1
                else:
                    kept += 1
                after_bad += len(PERCENT.findall(page['text']))
        total = sum(1 for t in wanted if t[0] == name)
        if replaced:
            archive['fetchedAt'] = today
            archive['note'] = (sm if name == 'minutes' else sl).NOTE  # the note names the OCR engine
            path.write_text(json.dumps(archive, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        label = '桃園市會議紀錄' if name == 'minutes' else '桃園市土管要點'
        lines.append(f'- {label}：OCR 頁 {total} 頁，改用 PaddleOCR {replaced} 頁，保留原文字 {kept} 頁。'
                     f'正確讀出的「數字%」：{before_bad} → {after_bad} 處。')
    random.seed(7)
    picks = random.sample(samples, min(12, len(samples)))
    body = ['## 桃園會議紀錄與土管要點改用 PaddleOCR 重新辨識', '',
            '掃描頁改用 PaddleOCR（PP-OCRv6，繁體中文）。只換掉 OCR 頁的文字；有文字層的頁、手動資料、檔案雜湊與其他欄位都不變。', ''] + lines + ['', '### 抽樣對照（前 300 字）', '']
    for name, item, n, old, newtext in picks:
        title = item.get('title', '')[:40]
        body += [f'**{name} {item["id"]} 第 {n} 頁**　{title}', '', '修改前：', '```', old[:300], '```', '修改後：', '```', newtext[:300], '```', '']
    Path(a.review).write_text('\n'.join(body) + '\n', encoding='utf-8')
    print('\n'.join(lines))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('ocr')
    o.add_argument('--shards', type=int, required=True)
    o.add_argument('--shard', type=int, required=True)
    o.add_argument('--cache', type=Path, default=Path('.reocr-cache'))
    o.add_argument('--out', required=True)
    o.add_argument('--mode', choices=('text', 'tables', 'garbled'), default='text')
    ap = sub.add_parser('apply')
    ap.add_argument('shards_files', nargs='+')
    ap.add_argument('--review', default='reocr-pr.md')
    ap.add_argument('--mode', choices=('text', 'tables', 'garbled'), default='text')
    a = p.parse_args()
    ocr(a) if a.cmd == 'ocr' else apply(a)


if __name__ == '__main__':
    main()
