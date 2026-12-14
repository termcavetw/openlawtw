// 都市設計準則 (scripts/sync-urban-design.py → public/data/urban-design/): served as is, outside offline packs.
// Each item is the design-guideline chapter of one Taoyuan plan book; the manifest lists them with their plan,
// the consolidated 土管 units they belong to, and newer plan books of the same area that the item may predate.
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join} from './paths.mjs';

const sha = text => createHash('sha256').update(text).digest('hex');

export async function urbanDesign(root) {
  let index;
  try { index = JSON.parse(await readFile(join(root, 'public/data/urban-design/index.json'), 'utf8')); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
  const items = {};
  const superseded = new Set(Object.values(index.items).flatMap(i => i.supersedes || []));
  for (const [id, i] of Object.entries(index.items).sort(([a], [b]) => a.localeCompare(b))) {
    const bytes = await readFile(join(root, 'public/data/urban-design', i.file));
    items[id] = {area: i.area, name: i.name, date: i.date, docNo: i.docNo, planTitle: i.planTitle, pages: i.pages,
      units: i.units, ocrPages: i.ocrPages, url: '/data/urban-design/' + encodeURIComponent(i.file), sha256: sha(bytes),
      bytes: bytes.length, ...(superseded.has(id) ? {supersededBy: Object.entries(index.items).filter(([, x]) => (x.supersedes || []).includes(id)).map(([k]) => k)} : {})};
  }
  return {schemaVersion: index.schemaVersion, index: '/data/urban-design/index.json', note: index.note, items};
}
