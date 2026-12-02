import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import initRdkit from '@rdkit/rdkit';
import { zipSync, unzipSync, strFromU8, strToU8 } from 'fflate';
import { Resvg } from '@resvg/resvg-js';
import { activityGrid, analyze, categoryOf, defaultLimits } from '../src/analysis.js';
import { buildMarkush } from '../src/chemistry.js';
import { exportCsv, makeDocx } from '../src/draft.js';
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
