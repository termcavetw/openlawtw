// 土管要點整編 (scripts/build-landuse-units.py → public/data/landuse-units/): served as is, outside offline packs.
// At every build the units are checked against the current archive (public/data/landuse.json): a unit whose base
// announcement's text changed, or whose plan area has a newer announcement the unit does not account for, is marked
// stale so readers know to look at the newer announcement before trusting the consolidated text.
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join} from './paths.mjs';

const sha = text => createHash('sha256').update(text).digest('hex');

export async function landuseUnits(root) {
  let index;
  try { index = JSON.parse(await readFile(join(root, 'public/data/landuse-units/index.json'), 'utf8')); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
  const archive = JSON.parse(await readFile(join(root, 'public/data/landuse.json'), 'utf8'));
  const byId = new Map(archive.items.map(i => [i.id, i]));
  const units = {};
  for (const [id, u] of Object.entries(index.units).sort(([a], [b]) => a.localeCompare(b))) {
    const bytes = await readFile(join(root, 'public/data/landuse-units', u.file));
    const base = byId.get(u.base.id);
    const baseChanged = !base || sha(base.pages.map(p => p.text).join('\n\f\n')) !== u.sourceSha256;
    const known = new Set(u.known);
    const newer = archive.items.filter(i => i.area === u.area && i.date > u.base.date && !known.has(i.id))
      .sort((a, b) => a.date.localeCompare(b.date)).map(i => ({id: i.id, date: i.date, title: i.title}));
    units[id] = {area: u.area, unit: u.unit, url: '/data/landuse-units/' + encodeURIComponent(u.file), sha256: sha(bytes),
      bytes: bytes.length, base: u.base, points: u.points, zones: u.zones, needsReview: u.needsReview, checked: u.checked,
      stale: baseChanged || newer.length > 0, baseChanged, newerDocs: newer};
  }
  return {schemaVersion: index.schemaVersion, index: '/data/landuse-units/index.json', units};
}
