import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import initRdkit from '@rdkit/rdkit';
import { zipSync, unzipSync, strFromU8, strToU8 } from 'fflate';
import { Resvg } from '@resvg/resvg-js';
import { activityGrid, analyze, categoryOf, defaultLimits, resultsDiffer } from '../src/analysis.js';
import { buildMarkush } from '../src/chemistry.js';
import { evidenceJson, exportCsv, makeDocx } from '../src/draft.js';
import { activityRows, inferredRole, readDelimited, readDocx, readXlsx, synthesisExamples } from '../src/sources.js';
const rd = await initRdkit();

test('read CSV with quoted values, Unicode IC₅₀, mixed units and missing cells', () => {
  const csv = 'Compound;usp1 IC₅₀ (µM);MDA-MB-436 IC50 [nM]\n1;"0,05";\n2;1;>10000\n3;NA;C\n';
  const results = activityRows(readDelimited(csv), 'assay.csv');
  assert.equal(results.length, 4);
  assert.deepEqual(results.map(result => categoryOf(result, defaultLimits)), ['A', 'B', 'D', 'C']);
  assert.equal(categoryOf({ nm: 10, qualifier: '>', category: '' }, defaultLimits), '');
});

test('read XLSX shared strings, sparse cells and inline strings', () => {
  const zip = zipSync({
    'xl/sharedStrings.xml': strToU8('<sst><si><t>ID</t></si><si><t>USP1 IC50 (nM)</t></si></sst>'),
    'xl/worksheets/sheet1.xml': strToU8('<worksheet><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row><row><c r="A2" t="inlineStr"><is><t>ABC-1</t></is></c><c r="C2"><v>120</v></c></row></sheetData></worksheet>')
  });
  const result = activityRows(readXlsx(zip)[0], 'data.xlsx')[0];
  assert.equal(result.id, 'abc-1');
  assert.equal(result.nm, 120);
});

test('read DOCX examples with the first paragraph intact', () => {
  const doc = zipSync({
    'word/document.xml': strToU8('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Соединение 1</w:t></w:r></w:p><w:p><w:r><w:t>First route step.</w:t></w:r></w:p><w:p><w:r><w:t>[M+H]⁺ 44,2</w:t></w:r></w:p></w:body></w:document>')
  });
  const material = readDocx(doc);
  assert.equal(inferredRole('data.docx', material), 'chemistry');
  const [example] = synthesisExamples(material.text, 'data.docx');
  assert.equal(example.heading, 'Соединение 1');
  assert.match(example.body, /^First route step/);
  assert.equal(example.mass, 44.2);
});

test('exact structure match takes priority over conflicting record order', () => {
  const materials = [{ name: 'SDF', role: 'structures', input: { structures: [
    { record: 1, smiles: 'CCO' }, { record: 2, smiles: 'CCN' }, { record: 3, smiles: 'OCC' }
  ] } }, { name: 'synthesis', role: 'chemistry', input: { text: 'Compound 1\nSMILES: CCN\nSource paragraph' } }];
  const project = analyze(rd, materials);
  assert.equal(project.molecules.length, 2);
  assert.equal(project.molecules[0].origins.length, 2);
  assert.equal(project.links[0].number, 2);
  assert.equal(project.links[0].confidence, 'confirmed');
});

test('exports original identifiers and distinguishes structural, identifier and unresolved matches', () => {
  const materials = [{ name: 'structures', role: 'structures', input: { structures: [
    { record: 1, id: 'Lot-07', smiles: 'CCO' }, { record: 2, smiles: 'CCN' }
  ] } }, { name: 'measurements', role: 'activity', input: { tables: [[
    ['ID', 'SMILES', 'Assay', 'Category'], ['Lot-07', 'CCN', 'Assay X', 'A'],
    ['LOT-07', '', 'Assay X', 'B'], ['Unknown', '', 'Assay X', 'C']
  ]] } }];
  const project = analyze(rd, materials);
  assert.deepEqual(project.results.map(r => [r.number, r.match.method]), [
    [2, 'structure'], [1, 'identifier'], [undefined, 'unresolved']
  ]);
  const rows = readDelimited(exportCsv(project, defaultLimits));
  assert.deepEqual(rows[1].slice(-3), ['LOT-07', 'Исходный идентификатор', '']);
  assert.deepEqual(rows[2].slice(-3), ['Lot-07', 'Совпадение структуры', '']);
});

test('compares measurements for the same assay after unit conversion and preserves bounds', () => {
  const rows = activityRows([['ID', 'Assay', 'IC50', 'Unit'],
    ['X', 'Assay X', '<=0.25', 'µM'], ['X', 'Assay X', '≤250', 'nM'],
    ['X', 'Assay X', '250', 'nM'], ['X', 'Assay X', '249', 'nM']
  ], 'measurements.csv');
  assert.equal(resultsDiffer(rows.slice(0, 2), defaultLimits), false);
  assert.equal(resultsDiffer(rows.slice(1, 3), defaultLimits), true);
  assert.equal(resultsDiffer(rows.slice(2), defaultLimits), true);
  assert.equal(resultsDiffer([], defaultLimits), false);
  assert.equal(resultsDiffer([rows[0]], defaultLimits), false);
});

test('compares reported and calculated categories with the active project thresholds', () => {
  const rows = [{ category: 'A' }, { nm: 150 }];
  assert.equal(resultsDiffer(rows, defaultLimits), true);
  assert.equal(resultsDiffer(rows, { ...defaultLimits, a: 200 }), false);
  assert.equal(resultsDiffer([{ category: 'A' }, { category: 'B' }], defaultLimits), true);
});

test('traces every USP1 category through its synthesis example and respects expert decisions', async () => {
  const { materials } = JSON.parse(await readFile(new URL('../public/usp1-demo.json', import.meta.url)));
  const project = analyze(rd, materials);
  const journal = JSON.parse(evidenceJson(project, null, { limits: defaultLimits }));
  const links = new Map(journal.synthesis.map(link => [link.key, link]));
  assert.equal(journal.results.length, 21);
  for (const result of journal.results) {
    assert.equal(result.match.method, 'synthesis');
    assert.equal(result.match.synthesisKeys.length, 1);
    const example = links.get(result.match.synthesisKeys[0]);
    assert.equal(example.number, result.number);
    assert.ok(example.source && example.heading && example.reason && result.source && result.locator);
  }
  const csv = readDelimited(exportCsv(project, defaultLimits));
  assert.equal(csv.filter(row => row.at(-2) === 'Через пример синтеза' && row.at(-1)).length, 21);
  assert.equal(csv.slice(1).filter(row => row.slice(3).every(value => value === '')).length, 9);
  const first = project.links[0];
  const chosen = project.molecules[1];
  const confirmed = analyze(rd, materials, { [first.key]: { smiles: chosen.smiles } });
  const after = confirmed.results.find(result => result.id === first.id);
  assert.equal(after.number, chosen.number);
  assert.equal(after.provisional, false);
  assert.deepEqual(after.match.synthesisKeys, [first.key]);
  assert.match(exportCsv(confirmed, defaultLimits), /Подтверждено пользователем/);
  const rejected = analyze(rd, materials, { [first.key]: { smiles: null } });
  assert.deepEqual(rejected.results.find(result => result.id === first.id).match, { method: 'unresolved', synthesisKeys: [] });
});

test('USP1 demo preserves unreported values, coverage, audit and valid DOCX', async () => {
  const { materials } = JSON.parse(await readFile(new URL('../public/usp1-demo.json', import.meta.url)));
  const project = analyze(rd, materials);
  assert.equal(project.molecules.length, 15);
  assert.equal(project.links.length, 12);
  assert.equal(project.pending, 12);
  assert.equal(project.results.length, 21);
  assert.equal(project.missingCells.length, 9);
  assert.equal(activityGrid(project, defaultLimits)[3].assays['MDA-MB-436'].length, 0);
  assert.equal(activityGrid(project, defaultLimits)[9].assays['MDA-MB-436'][0].grade, 'A');
  const model = buildMarkush(rd, project.molecules);
  assert.equal(model.kind, 'core');
  assert.equal(model.covers.length, 15);
  assert.equal(model.atoms, 11);
  assert.equal(model.formulaDrawn, true);
  assert.match(exportCsv(project, defaultLimits), /\.\.\.|WO 2023\/083285 A1/);
  const buffer = await makeDocx(project, model, { scope: 'observed', limits: defaultLimits, optional: true, audit: true, edits: { summary: 'Проверяемая правка.' } },
    (svg, width) => new Resvg(svg, { fitTo: { mode: 'width', value: width } }).render().asPng());
  const zip = unzipSync(new Uint8Array(buffer));
  const xml = strFromU8(zip['word/document.xml']);
  for (const section of ['Technical Field', 'Background', 'Summary', 'Detailed Description', 'Examples', 'Claims', 'Проверяемая правка.', 'Происхождение результатов'])
    assert.ok(xml.includes(section));
  assert.match(xml, /Категории, указанные в источниках, сохранены без пересчёта/);
  assert.doesNotMatch(xml, /Границы для численных измерений/);
  assert.equal(Object.keys(zip).filter(name => /^word\/media\/.*\.png$/.test(name)).length, 16);
});
