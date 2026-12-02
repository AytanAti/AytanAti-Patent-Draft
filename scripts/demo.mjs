import initRdkit from '@rdkit/rdkit';
import { Resvg } from '@resvg/resvg-js';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { basename, join } from 'node:path';
import { analyze, caseTitle, defaultLimits } from '../src/analysis.js';
import { buildMarkush } from '../src/chemistry.js';
import { evidenceJson, exportCsv, makeDocx, makeRussianPackage } from '../src/draft.js';
import { readPdf } from '../src/pdf.js';
import { ingestSource } from '../src/ingest.js';

const argumentsList = process.argv.slice(2);
const destination = argumentsList.shift() || './demo-output';
const rdkit = await initRdkit();
let materials;
if (argumentsList.length) {
  materials = [];
  for (const path of argumentsList) {
    const file = new File([await readFile(path)], basename(path));
    const { status, source } = await ingestSource(file, materials, async bytes => {
      const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs');
      return readPdf(pdfjs, bytes);
    });
    if (status === 'added') materials.push(source);
  }
} else {
  materials = JSON.parse(await readFile(new URL('../public/usp1-demo.json', import.meta.url))).materials;
}

const data = analyze(rdkit, materials);
const markush = buildMarkush(rdkit, data.molecules);
const opts = { title: data.usp ? caseTitle : '', scope: markush.kind === 'core' ? 'observed' : 'list',
  optional: true, audit: true, showRaw: false, limits: defaultLimits };

async function rasterize(svg, width) {
  return new Resvg(svg, { background: 'white', fitTo: { mode: 'width', value: width } }).render().asPng();
}

await mkdir(destination, { recursive: true });
const binary = await makeDocx(data, markush, opts, rasterize);
await writeFile(join(destination, 'patent-draft.docx'), new Uint8Array(binary));
const uspReference = data.references.some(ref => ref.isUspExample);
const russian = await makeRussianPackage(data, markush, {
  ...opts, profile: 'ru', ipc: uspReference ? 'C07D 487/04' : '',
  technicalProblem: uspReference ? 'оценка ингибирующей активности низкомолекулярных соединений в отношении USP1' : '',
  technicalResult: uspReference ? 'в опубликованных данных для ряда исследованных соединений зарегистрировано ингибирование комплекса USP1/UAF1 в ферментативном тесте in vitro' : ''
}, rasterize);
await writeFile(join(destination, 'patent-rf-draft.zip'), russian);

await writeFile(join(destination, 'evidence.json'), evidenceJson(data, markush, opts));
await writeFile(join(destination, 'compound-activities.csv'), exportCsv(data, opts.limits));
if (markush.svg) await writeFile(join(destination, 'markush.svg'), markush.svg);
console.log(JSON.stringify({ files: materials.map(file => [file.name, file.role]), structures: data.molecules.length,
  examples: data.links.length, matchedExamples: data.links.filter(link => link.number).length,
  pendingReviews: data.pending, sourceImages: data.links.reduce((total, link) => total + link.images.length, 0), protocols: data.protocols.length,
  activityRecords: data.results.length, missingCells: data.missingCells.length,
  scaffoldAtoms: markush.atoms, coverage: markush.covers.length, formulaDrawn: markush.formulaDrawn, sites: markush.sites.length,
  findings: data.findings.map(item => item.title) }, null, 2));
