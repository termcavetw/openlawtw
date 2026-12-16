// 土管要點整編 (scripts/build-landuse-units.py → public/data/landuse-units/): served as is, outside offline packs.
// At every build the units are checked against the current archive (public/data/landuse.json): a unit whose base
// announcement's text changed, or whose plan area has a newer announcement the unit does not account for, is marked
// stale so readers know to look at the newer announcement before trusting the consolidated text.
import {readFile, readdir} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join} from './paths.mjs';

const sha = text => createHash('sha256').update(text).digest('hex');

export async function landuseUnits(root) {
  let index;
  try { index = JSON.parse(await readFile(join(root, 'public/data/landuse-units/index.json'), 'utf8')); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
  const archive = JSON.parse(await readFile(join(root, 'public/data/landuse.json'), 'utf8'));
  const byId = new Map(archive.items.map(i => [i.id, i]));
  // Plan books with no 土管 extract on the city site (data/landuse-units/books) can be a unit's base too.
  let books = [];
  try { books = await readdir(join(root, 'data/landuse-units/books')); } catch (error) { if (error.code !== 'ENOENT') throw error; }
  for (const name of books.filter(n => n.endsWith('.json'))) {
    const book = JSON.parse(await readFile(join(root, 'data/landuse-units/books', name), 'utf8'));
    byId.set(book.id, book);
  }
  // Announcements the archive held when the units were last built (areas.json seen) were all looked at: each is
  // either part of a unit or listed as pending with its reason. Only an announcement added since then is news.
  let areaFile = {};
  try { areaFile = JSON.parse(await readFile(join(root, 'public/data/landuse-units/areas.json'), 'utf8')).areas; }
  catch (error) { if (error.code !== 'ENOENT') throw error; }
  const seen = new Map(Object.entries(areaFile).map(([name, a]) => [name, new Set(a.seen || [])]));
  const units = {};
  for (const [id, u] of Object.entries(index.units).sort(([a], [b]) => a.localeCompare(b))) {
    const bytes = await readFile(join(root, 'public/data/landuse-units', u.file));
    const base = byId.get(u.base.id);
    const baseChanged = !base || sha(base.pages.map(p => p.text).join('\n\f\n')) !== u.sourceSha256;
    const known = seen.get(u.area) || new Set(u.known);
    const newer = archive.items.filter(i => i.area === u.area && i.date > u.base.date && !known.has(i.id))
      .sort((a, b) => a.date.localeCompare(b.date)).map(i => ({id: i.id, date: i.date, title: i.title}));
    units[id] = {area: u.area, unit: u.unit, url: '/data/landuse-units/' + encodeURIComponent(u.file), sha256: sha(bytes),
      bytes: bytes.length, base: u.base, points: u.points, zones: u.zones, needsReview: u.needsReview, laterPlans: u.laterPlans || [], ocrUnchecked: u.ocrUnchecked || 0, ocrNumbersUnchecked: u.ocrNumbersUnchecked || 0, ...(u.supersededBy ? { supersededBy: u.supersededBy } : {}), checked: u.checked,
      stale: baseChanged || newer.length > 0, baseChanged, newerDocs: newer};
  }
  const areas = Object.fromEntries(Object.entries(areaFile).map(([name, x]) => [name, {units: x.units, documents: x.documents, pending: x.pending.length}]));
  return {schemaVersion: index.schemaVersion, index: '/data/landuse-units/index.json', areasUrl: '/data/landuse-units/areas.json', units, areas};
}
