// 桃園市（縣）都市計畫委員會會議紀錄 (scripts/sync-ucm.py → public/data/ucm/): served as is, outside offline packs.
// The index lists every meeting with its cases (報告／討論／臨時動議, 案由, pages, 決議); each meeting's page text is a
// separate file. The manifest gives the index's address and hash and the per-meeting files' hashes.
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join} from './paths.mjs';

const sha = text => createHash('sha256').update(text).digest('hex');

export async function ucm(root) {
  let raw;
  try { raw = await readFile(join(root, 'public/data/ucm/index.json')); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
  const index = JSON.parse(raw);
  const meetings = {};
  for (const m of index.meetings) {
    const bytes = await readFile(join(root, 'public/data/ucm', m.id + '.json'));
    meetings[m.id] = {url: '/data/ucm/' + m.id + '.json', sha256: sha(bytes), bytes: bytes.length};
  }
  return {index: '/data/ucm/index.json', sha256: sha(raw), source: index.sourceUrl, note: index.note,
    fetchedAt: index.fetchedAt, stats: index.stats, meetings};
}
