import { activityRows, inferredRole, parseMaterial, patentReference, synthesisExamples } from './sources.js';

const formats = new Set(['sdf', 'mol', 'docx', 'pdf', 'xlsx', 'csv', 'tsv', 'txt', 'md']);

async function fingerprint(bytes) {
  if (!globalThis.crypto?.subtle) return '';
  const digest = new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256', bytes));
  return Array.from(digest, value => value.toString(16).padStart(2, '0')).join('');
}

function uniqueName(name, materials) {
  let index = 2;
  let candidate = name;
  const extension = name.lastIndexOf('.');
  const start = extension > 0 ? name.slice(0, extension) : name;
  const suffix = extension > 0 ? name.slice(extension) : '';
  while (materials.some(material => !material.error && material.name === candidate)) candidate = `${start} (${index++})${suffix}`;
  return candidate;
}

export async function ingestSource(file, materials, readPages) {
  const name = file.name;
  const extension = name.split('.').at(-1).toLowerCase();
  if (!formats.has(extension)) {
    if (extension === 'json') throw new Error('Для сохранённого проекта выберите «Открыть JSON».');
    throw new Error('Выберите SDF, MOL, DOCX, PDF, XLSX, CSV, TSV или TXT.');
  }
  if (!file.size) throw new Error('Файл пуст. Проверьте содержимое и выберите его снова.');
  if (file.size > 25_000_000) throw new Error('Размер файла превышает 25 МБ.');
  const bytes = new Uint8Array(await file.arrayBuffer());
  let key = '';
  try { key = await fingerprint(bytes); } catch { /* The same file can still be imported when hashing is unavailable. */ }
  const duplicate = key && materials.find(item => (item.originalName ?? item.name) === name && item.fingerprint === key);
  if (duplicate) return { status: 'duplicate', source: duplicate };

  const sourceName = uniqueName(name, materials);
  let input;
  if (extension === 'pdf') {
    const pages = await readPages(bytes);
    const { text, ...patent } = patentReference(pages, sourceName);
    if (!text.trim()) throw new Error('В PDF нет читаемого текста. Выберите PDF с текстовым слоем или сохраните текст в DOCX.');
    input = patent.id ? { text, patent } : { text, tables: [] };
  } else {
    input = parseMaterial(name, bytes);
  }
  const tables = input.tables?.some(table => table.some(row => row.some(value => String(value ?? '').trim())));
  if (input.structures && !input.structures.some(record => record.smiles || (record.molblock?.includes('M  END') &&
      /V(?:2000|3000)/.test(record.molblock)))) throw new Error('В файле не найдены записи структуры в формате MOL/SDF.');
  if (!input.structures?.length && !input.text?.trim() && !tables) {
    throw new Error('Не найдены читаемый текст или заполненные ячейки. Проверьте содержимое файла.');
  }
  return { status: 'added', source: { name: sourceName, originalName: name, fingerprint: key, size: file.size,
    input, role: inferredRole(name, input) } };
}

export function sourceFacts(file, analysis) {
  const { input, role, name } = file;
  const totalStructures = input.structures?.length ?? 0;
  const structures = totalStructures ? (analysis?.molecules.reduce((sum, molecule) => sum + molecule.origins.filter(item => item.source === name).length, 0) ?? 0) : 0;
  const examples = role === 'chemistry' ? synthesisExamples(input.text ?? '', name).length : 0;
  const tableResults = (input.tables ?? []).reduce((count, table) => count + activityRows(table, name).length, 0);
  const results = tableResults + (input.patent?.activity?.length ?? 0);
  const tables = input.tables?.length ?? 0;
  const chars = input.text?.length ?? 0;
  return { totalStructures, structures, examples, results, tables, chars };
}
