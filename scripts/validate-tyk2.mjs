import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';
import initRdkit from '@rdkit/rdkit';
import { activityGrid, analyze, defaultLimits } from '../src/analysis.js';
import { ingestSource } from '../src/ingest.js';
import { readDelimited } from '../src/sources.js';

const folder = new URL('../public/validation/tyk2/', import.meta.url);
const get = name => readFile(new URL(name, folder), 'utf8');
const [structures, cards, activity, reference] = await Promise.all(
  ['structures.csv', 'identity.txt', 'table-8.csv', 'reference.csv'].map(get));
const expected = new Map(readDelimited(reference).slice(1).map(([id, registry, nm]) => [id, { registry, nm: Number(nm) }]));
assert.equal(expected.size, 15);
const rd = await initRdkit();

// Use fixed seeds. Run 0 preserves all three files and run 1 reverses each.
function order(items, run, salt) {
  const copy = [...items];
  if (run === 0) return copy;
  if (run === 1) return copy.reverse();
  let seed = run * 997 + salt;
  for (let i = copy.length - 1; i > 0; i--) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const j = Math.floor((seed / 2 ** 32) * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}
function table(text, run, salt) {
  const [header, ...rows] = text.trimEnd().split('\n');
  return [header, ...order(rows, run, salt)].join('\n');
}
async function materialsFor(run, includeCards = true) {
  const files = [
    ['structures.csv', table(structures, run, 1)],
    ['table-8.csv', table(activity, run, 2)]
  ];
  if (includeCards) files.push(['identity.txt', order(cards.trim().split(/\n\s*\n/), run, 3).join('\n\n')]);
  const materials = [];
  for (const [name, content] of files) {
    const imported = await ingestSource(new File([content], name), materials);
    assert.equal(imported.status, 'added');
    materials.push(imported.source);
  }
  return materials;
}
const durations = [];
const runs = 22;
for (let run = 0; run < runs; run++) {
  const start = performance.now();
  const data = analyze(rd, await materialsFor(run));
  durations.push(performance.now() - start);
  assert.equal(data.molecules.length, 11);
  assert.equal(data.results.length, expected.size);
  assert.equal(data.links.length, expected.size);
  const compounds = new Map(data.molecules.map(m => [m.number, m.origins[0].id]));
  const grid = activityGrid(data, defaultLimits);
  const seen = new Set();
  for (const row of grid) {
    for (const record of row.assays.TYK2) {
      assert(!seen.has(record.id));
      seen.add(record.id);
      const ref = expected.get(record.id);
      assert(ref, 'Unexpected source row');
      assert.equal(compounds.get(record.number), ref.registry);
      assert.equal(record.nm, ref.nm);
      assert.equal(record.grade, ref.nm <= 50 ? 'A' : 'B'); // All measured values in this series are <= 1000 nM.
      assert.equal(record.assay, 'TYK2');
      assert.equal(record.provisional, false);
      assert.equal(record.match.method, 'synthesis');
      assert.equal(record.match.synthesisKeys.length, 1);
      const card = data.links.find(link => link.key === record.match.synthesisKeys[0]);
      assert.equal(card.id, record.id);
      assert.equal(card.number, record.number);
    }
  }
  assert.equal(seen.size, expected.size);
  assert(!seen.has('3') && !seen.has('13'));
}
const control = analyze(rd, await materialsFor(0, false));
assert.equal(control.results.length, 15);
assert(control.results.every(record => record.match.method === 'unresolved' && !record.number));
durations.sort((a,b) => a - b);
console.log(JSON.stringify({ series: 'US10336752B2, Table 8', structures: 11,
  measured: expected.size, noMeasurement: [3, 13], runs, correctPerRun: 15, incorrectPerRun: 0,
  unresolvedWithNoCards: 15, medianImportAndMatchMs: Number(((durations[10] + durations[11]) / 2).toFixed(1)) }, null, 2));
