import test from 'node:test';
import assert from 'node:assert/strict';
import { DOMParser } from '@xmldom/xmldom';
import { strFromU8, unzipSync } from 'fflate';
import { Resvg } from '@resvg/resvg-js';
import { defaultLimits } from '../src/analysis.js';
import { editorSections, makeRussianPackage, russianChecks } from '../src/draft.js';

const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180"><path stroke="#FF0000" d="M1 1L100 100"/></svg>';
const analysis = {
  usp: false, molecules: [1, 2].map(number => ({ number, smiles: 'CCO', svg })),
  references: [], links: [], protocols: [], assayList: [], results: [], pending: 0, unmatched: 0
};
const options = {
  profile: 'ru', title: 'Гетероциклические соединения', ipc: 'C07D 487/04',
  technicalProblem: 'получение соединений', technicalResult: 'ингибирование in vitro',
  limits: defaultLimits, audit: true, optional: false, scope: 'list',
  edits: { abstract: 'International content' },
  ruEdits: { background: 'Уровень техники проанализирован.' }
};
const rasterize = svgText => {
  assert.doesNotMatch(svgText, /#FF0000/);
  return new Resvg(svgText, { background: 'white' }).render().asPng();
};

test('exports three Russian DOCX with A4, margins, line spacing and page numbering', async () => {
  const bundle = unzipSync(await makeRussianPackage(analysis, { covers: [2] }, options, rasterize));
  assert.deepEqual(Object.keys(bundle), ['01-opisanie-izobreteniya.docx', '02-formula-izobreteniya.docx', '03-referat.docx']);
  const documents = Object.values(bundle).map(bin => unzipSync(bin));
  const body = documents.map(files => strFromU8(files['word/document.xml']));
  for (const [index, document] of body.entries()) {
    for (const attribute of ['w:w="11906"', 'w:h="16838"', 'w:left="1418"', 'w:right="1134"', 'w:top="1134"', 'w:bottom="1134"', 'w:line="360"', 'w:start="1"'])
      assert.ok(document.includes(attribute), attribute);
    assert.match(strFromU8(documents[index]['word/header1.xml']), /\bPAGE\b/);
    assert.doesNotMatch(document, /PATENT WORKBENCH|Проект международной|Приложение · Источники|СТРУКТУРНЫЕ ФОРМУЛЫ/);
  }
  const description = new DOMParser().parseFromString(body[0], 'application/xml');
  const firstParagraph = description.getElementsByTagName('w:p')[0];
  assert.equal(firstParagraph.textContent, 'МПК C07D 487/04');
  assert.equal(firstParagraph.getElementsByTagName('w:jc')[0].getAttribute('w:val'), 'right');
  for (const document of body.slice(1)) assert.doesNotMatch(document, /МПК C07D 487\/04/);
  assert.match(body[0], /Раскрытие сущности изобретения/);
  assert.match(body[0], /Осуществление изобретения/);
  assert.match(body[0], /получение соединений/);
  assert.match(body[1], /следующими структурными формулами/);
  assert.equal((body[1].match(/<w:drawing>/g) ?? []).length, 1);
  assert.match(body[1], /\(2\)\./);
  assert.match(body[2], /Реферат.*Гетероциклические соединения.*ингибирование in vitro/);
});

test('flags missing Russian filing details and keeps international edits separate', () => {
  const incomplete = { profile: 'ru', ruEdits: { abstract: 'а'.repeat(1001) }, edits: { summary: 'PCT edit' } };
  const sections = editorSections(analysis, null, incomplete);
  assert.doesNotMatch(sections.summary, /PCT edit/);
  assert.equal(editorSections(analysis, null, { ...incomplete, profile: 'pct' }).summary, 'PCT edit');
  const issues = russianChecks(analysis, null, incomplete);
  for (const item of [/МПК/, /проблему/, /результат/, /1000/]) assert.ok(issues.some(issue => item.test(issue)));
});
