import test from 'node:test';
import assert from 'node:assert/strict';
import initRdkit from '@rdkit/rdkit';
import { ingestSource, sourceFacts } from '../src/ingest.js';
import { analyze } from '../src/analysis.js';

function upload(name, contents) {
  return new File([contents], name);
}

test('loads a single CSV with structures and activity via the upload entry point', async () => {
  const csv = upload('assay.csv', '№ соединения;SMILES;IC50 (nM)\nC-1;CCO;25\nC-2;CCCN;250\n');
  const { status, source } = await ingestSource(csv, []);
  assert.equal(status, 'added');
  assert.equal(source.role, 'structures');
  const rdkit = await initRdkit();
  const analysis = analyze(rdkit, [source]);
  assert.equal(analysis.molecules.length, 2);
  assert.deepEqual(analysis.results.map(result => [result.number, result.nm]), [[1, 25], [2, 250]]);
  assert.deepEqual(sourceFacts(source, analysis), {
    totalStructures: 2, structures: 2, examples: 0, results: 2, tables: 1, chars: 0
  });
});

test('accepts a results table without downloading the chemistry engine', async () => {
  const source = (await ingestSource(upload('assay.csv', 'ID;IC50 (nM)\nC-1;48\n'), [])).source;
  assert.equal(source.role, 'activity');
  const analysis = analyze(undefined, [source]);
  assert.equal(analysis.molecules.length, 0);
  assert.equal(sourceFacts(source, analysis).results, 1);
});

test('reports duplicate uploads and accepts a same-size edited file', async () => {
  const first = upload('activity.csv', 'ID;IC50 (nM)\nA;15\n');
  const { source } = await ingestSource(first, []);
  const duplicate = await ingestSource(first, [source]);
  const edited = await ingestSource(upload('activity.csv', 'ID;IC50 (nM)\nA;25\n'), [source]);
  assert.equal(duplicate.status, 'duplicate');
  assert.equal(edited.status, 'added');
  assert.equal(edited.source.size, source.size);
  assert.equal(edited.source.name, 'activity (2).csv');
});

test('explains unreadable files and routes project JSON to its own picker', async () => {
  await assert.rejects(ingestSource(upload('old.doc', 'old format'), []), /Выберите SDF/);
  await assert.rejects(ingestSource(upload('project.json', '{}'), []), /Открыть JSON/);
  await assert.rejects(ingestSource(upload('empty.csv', ''), []), /Файл пуст/);
  await assert.rejects(ingestSource(upload('not-a-molecule.sdf', 'unrelated text'), []), /MOL\/SDF/);
  await assert.rejects(ingestSource(upload('scan.pdf', 'textless'), [], async () => [{ text: '', rows: [] }]), /нет читаемого текста/);
});

test('recognizes Russian CSV headers saved by legacy Excel', async () => {
  const cp1251Id = new Uint8Array([0xCA, 0xEE, 0xE4]); // Код
  const file = new File([cp1251Id, ';IC50 (nM)\nA;30\n'], 'table.csv');
  const { source } = await ingestSource(file, []);
  assert.equal(source.input.tables[0][0][0], 'Код');
  assert.equal(sourceFacts(source).results, 1);
});
