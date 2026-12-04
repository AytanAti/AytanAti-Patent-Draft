import { unzipSync, strFromU8 } from 'fflate';
import { DOMParser } from '@xmldom/xmldom';

function decodeText(bytes) {
  if (bytes[0] === 255 && bytes[1] === 254) return new TextDecoder('utf-16le').decode(bytes);
  if (bytes[0] === 254 && bytes[1] === 255) return new TextDecoder('utf-16be').decode(bytes);
  try { return new TextDecoder('utf-8', { fatal: true }).decode(bytes); }
  catch { return new TextDecoder('windows-1251').decode(bytes); }
}
const simple = value => String(value ?? '').normalize('NFKC').trim().toLowerCase().replace(/ё/g, 'е');
export const normalizedHeader = value => simple(value).replace(/[^\p{L}\dµμ%]+/gu, '');
export function compoundId(value) {
  const clean = simple(value).replace(/^(?:соединение|compound|cpd|example|пример)[\s:#_–-]*/i, '').trim();
  if (/^\d+$/.test(clean)) return String(Number(clean));
  return clean;
}

function xmlFile(zip, name) {
  if (!zip[name]) throw new Error(`В архиве отсутствует ${name}.`);
  return new DOMParser({ onError(level, message) { if (level !== 'warning') throw new Error(message); } })
    .parseFromString(strFromU8(zip[name]), 'application/xml');
}

function elements(root, name) {
  return Array.from(root.getElementsByTagNameNS('*', name));
}

function directElements(root, name) {
  return Array.from(root.childNodes).filter(node => node.nodeType === 1 && node.localName === name);
}

function imageData(bytes) {
  const png = bytes[0] === 137 && bytes[1] === 80 && bytes[2] === 78 && bytes[3] === 71;
  const jpeg = bytes[0] === 255 && bytes[1] === 216;
  if (!png && !jpeg) return '';
  const parts = [];
  for (let i = 0; i < bytes.length; i += 32768) parts.push(String.fromCharCode(...bytes.subarray(i, i + 32768)));
  return `data:image/${png ? 'png' : 'jpeg'};base64,${btoa(parts.join(''))}`;
}

export function readDocx(bytes) {
  let totalImageBytes = 0;
  const zip = unzipSync(bytes, { filter: entry => {
    if (['word/document.xml', 'word/_rels/document.xml.rels'].includes(entry.name)) return entry.originalSize <= 20_000_000;
    if (!/^word\/media\/[^/]+\.(png|jpe?g)$/i.test(entry.name) || entry.originalSize + totalImageBytes > 10_000_000) return false;
    totalImageBytes += entry.originalSize;
    return true;
  } });
  const doc = xmlFile(zip, 'word/document.xml');
  const body = elements(doc, 'body')[0];
  const references = zip['word/_rels/document.xml.rels']
    ? new Map(elements(xmlFile(zip, 'word/_rels/document.xml.rels'), 'Relationship')
      .filter(node => node.getAttribute('Type').endsWith('/image') && !node.getAttribute('TargetMode'))
      .map(node => [node.getAttribute('Id'), 'word/' + node.getAttribute('Target')]))
    : new Map();
  let text = '';
  const images = [];
  const visited = new Set();
  const paragraphs = body.getElementsByTagNameNS(body.namespaceURI, 'p');
  for (const paragraph of Array.from(paragraphs)) {
    const content = elements(paragraph, 't').map(part => part.textContent).join('').trim();
    if (content) text += (text ? '\n' : '') + content;
    for (const drawing of elements(paragraph, 'blip')) {
      const ref = drawing.getAttribute('r:embed');
      const path = references.get(ref);
      if (!zip[path] || visited.has(path)) continue;
      visited.add(path);
      const data = imageData(zip[path]);
      if (data) images.push({ offset: text.length, data });
    }
  }
  const tables = elements(body, 'tbl').map(table => directElements(table, 'tr').map(row =>
    directElements(row, 'tc').map(cell => elements(cell, 't').map(part => part.textContent).join(' ').trim())
  ));
  return { text, tables, images };
}

export function readXlsx(bytes) {
  const zip = unzipSync(bytes, { filter: entry =>
    (/^xl\/worksheets\/sheet\d+\.xml$/.test(entry.name) || entry.name === 'xl/sharedStrings.xml') &&
    entry.originalSize <= 20_000_000
  });
  const strings = zip['xl/sharedStrings.xml']
    ? elements(xmlFile(zip, 'xl/sharedStrings.xml'), 'si').map(node => elements(node, 't').map(part => part.textContent).join(''))
    : [];
  return Object.keys(zip).filter(name => /^xl\/worksheets\/sheet\d+\.xml$/.test(name)).sort().map(name =>
    elements(xmlFile(zip, name), 'row').slice(0, 10001).map(row => {
      const values = [];
      for (const cell of directElements(row, 'c')) {
        const col = cell.getAttribute('r').match(/^[A-Z]+/i)?.[0] ?? 'A';
        const index = [...col.toUpperCase()].reduce((acc, letter) => acc * 26 + letter.charCodeAt(0) - 64, 0) - 1;
        if (index >= 256) continue;
        const type = cell.getAttribute('t');
        const raw = elements(cell, 'v')[0]?.textContent ?? '';
        values[index] = type === 's' ? strings[Number(raw)] ?? ''
          : type === 'inlineStr' ? elements(cell, 't').map(part => part.textContent).join('')
          : raw;
      }
      return values;
    })
  );
}

export function readDelimited(text) {
  const input = text.replace(/^\uFEFF/, '');
  const header = input.split(/\r?\n/, 1)[0].replace(/"([^"]|"")*"/g, '');
  const delimiter = ['\t', ';', ','].sort((a, b) => header.split(b).length - header.split(a).length)[0];
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < input.length; i++) {
    const char = input[i];
    if (char === '"') {
      if (quoted && input[i + 1] === '"') {
        field += '"';
        i++;
      } else {
        quoted = !quoted;
      }
    } else if (!quoted && [delimiter, '\n', '\r'].includes(char)) {
      row.push(field.trim());
      field = '';
      if (char !== delimiter) {
        if (row.some(Boolean)) rows.push(row);
        row = [];
        if (char === '\r' && input[i + 1] === '\n') i++;
      }
    } else {
      field += char;
    }
  }
  if (quoted) throw new Error('В таблице есть незакрытая кавычка.');
  if (field || row.length) rows.push([...row, field.trim()]);
  return rows;
}

export function parseSdf(text) {
  const blocks = text.replace(/\r\n?/g, '\n').split(/^\$\$\$\$[ \t]*(?:\n|$)/m);
  return blocks.filter(block => block.trim()).map((block, index) => {
    const end = block.search(/^M  END\s*$/m);
    if (end < 0) return { molblock: block, properties: {}, record: index + 1 };
    const molblock = block.slice(0, end + 6) + '\n';
    const properties = Object.fromEntries([...block.slice(end + 6).matchAll(/^>.*?<([^>]+)>[^\n]*\n([\s\S]*?)(?=\n\s*\n|\n>|$)/gm)]
      .map(match => [match[1].trim(), match[2].trim()]));
    const header = molblock.split('\n')[0].trim();
    const id = Object.entries(properties).find(([key]) => /^(?:id|compound(?:id|no|number)?|example(?:no|number)?|code|registryid|соединение|номер|код)$/i.test(normalizedHeader(key)))?.[1]
      ?? (/^(?:(?:compound|соединение|example)\s+)?\d+$|^[a-z]{2,12}[-_]\d+$/i.test(header) ? header : '');
    return { molblock, properties, id, label: header, record: index + 1 };
  });
}

export function synthesisExamples(text, source, images = []) {
  const headings = [...text.matchAll(/^[ \t]*(?:#{1,4}\s*)?(?:(?:Example\s+[A-Z]?\d+\s*[:–-]\s*Synthesis of (?:Compound|Example))|(?:Соединение|Compound|Пример|Example))\s+(\d+|[A-ZА-Я][\w-]*\d[\w-]*)(?:[ \t.:–-][^\n]*)?$/gim)];
  return headings.map((match, index) => {
    const body = text.slice(match.index + match[0].length, headings[index + 1]?.index ?? text.length).trim();
    const masses = [...body.matchAll(/\[\s*M\s*\+\s*H\s*\]\s*[⁺+]?\s*(?:[:=]\s*)?(\d+[.,]\d+)/gi)];
    const smiles = body.match(/^(?:SMILES|Canonical SMILES)\s*[:=]\s*(\S+)/mi)?.[1];
    const inchiKey = body.match(/^(?:InChIKey)\s*[:=]\s*([A-Z-]{27})/mi)?.[1];
    return { id: compoundId(match[1]), label: match[1], body, heading: match[0].trim(),
      images: images.filter(image => image.offset >= match.index && image.offset < (headings[index + 1]?.index ?? text.length + 1)),
      mass: masses.length ? Number(masses.at(-1)[1].replace(',', '.')) : undefined, smiles, inchiKey, source };
  }).filter(example => example.body);
}

export function assayLabel(label) {
  const name = normalizedHeader(label);
  if (/mdamb436|cellular|cellviability|cellproliferation|клето/.test(name)) return 'MDA-MB-436';
  if (/usp[1l]|uaf1|enzym|фермент/.test(name)) return 'USP1/UAF1';
  return String(label ?? '').trim() || 'IC₅₀';
}

function measure(raw, column, fallback) {
  const value = String(raw ?? '').trim();
  if (!value || /^(?:[-–—]+|nd|n\/?a|н\/?д|н\.\s*д\.)$/i.test(value)) return null;
  if (/^[A-DАВСД]$/i.test(value)) {
    const translated = { А: 'A', В: 'B', С: 'C', Д: 'D' };
    const upper = value.toUpperCase();
    return { category: translated[upper] ?? upper, raw: value };
  }
  const match = value.match(/^\s*([<>≤≥]=?)?\s*(\d+(?:[.,]\d+)?(?:e[+-]?\d+)?)\s*([pnumµμмкнпм]?\s*[mм]|мкм)?\s*$/i);
  if (!match) return { raw: value, unsupported: true };
  const unit = simple(match[3] || fallback || String(column).match(/(?:^|[^\p{L}])(pM|nM|uM|µM|μM|mM|пМ|нМ|мкМ|мМ)(?=$|[^\p{L}])/iu)?.[1]).replace(/\s/g, '');
  const factors = { pm: .001, 'пм': .001, nm: 1, 'нм': 1, um: 1000, 'µm': 1000, 'μm': 1000, 'мкм': 1000, mm: 1e6, 'мм': 1e6 };
  const magnitude = Number(match[2].replace(',', '.'));
  const nm = magnitude * factors[unit];
  return { raw: value, unit, qualifier: match[1] || '', nm: Number.isFinite(nm) ? nm : null, unsupported: !factors[unit] };
}

function isId(name) {
  return /^(?:id|compound|compoundid|compoundno|compoundnumber|example|exampleno|exampleid|sample|sampleid|соединение|номерсоединения|nсоединения|noсоединения|idсоединения|идентификатор|номер|образец|код|cpd|cpdid|no|n)$/.test(name);
}

function namesOf(row) {
  return Array.from(row, value => normalizedHeader(value) || (String(value).trim() === '№' ? 'n' : ''));
}

function isResult(name) {
  return /ic50|usp[1l]|mdamb436|клеточн|фермент|^(?:activity|активность|result|результат|value|значение|category|категория)$/.test(name);
}

function tableStructures(tables) {
  const matches = [];
  for (const [tableIndex, table] of tables.entries()) {
    const headingIndex = table.findIndex(row => namesOf(row).some(name => /^(?:smiles|canonicalsmiles|isomericsmiles)$/.test(name)));
    if (headingIndex < 0) continue;
    const columns = namesOf(table[headingIndex]);
    const smilesIndex = columns.findIndex(name => /^(?:smiles|canonicalsmiles|isomericsmiles)$/.test(name));
    const idIndex = columns.findIndex(isId);
    for (let index = headingIndex + 1; index < table.length; index += 1) {
      const row = table[index];
      const smiles = String(row[smilesIndex] ?? '').trim();
      if (smiles) matches.push({ smiles, id: String(row[idIndex] ?? '').trim(), record: matches.length + 1,
        locator: `таблица ${tableIndex + 1}, строка ${index + 1}` });
    }
  }
  return matches;
}

export function activityRows(rows, source, tableNumber = 1) {
  const headerIndex = rows.findIndex(row => {
    const names = namesOf(row);
    return names.some(isId) && names.some(isResult);
  });
  if (headerIndex < 0) return [];
  const columns = rows[headerIndex];
  const names = namesOf(columns);
  const idIndex = names.findIndex(isId);
  const assayIndex = names.findIndex(name => /^(?:assay|test|endpoint|target|мишень|тест|метод)$/.test(name));
  const unitIndex = names.findIndex(name => /^(?:unit|units|единица|единицы|едизм)$/.test(name));
  const smilesIndex = names.findIndex(name => /^(?:smiles|canonicalsmiles|isomericsmiles|inchikey)$/.test(name));
  const values = names.map((name, index) => ({ index, name })).filter(({ name }) => isResult(name));
  return rows.slice(headerIndex + 1).flatMap((row, index) => {
    const id = compoundId(row[idIndex]);
    if (!id) return [];
    return values.flatMap(({ index: at }) => {
      const measured = measure(row[at], columns[at], row[unitIndex]);
      return measured ? [{ id, sourceId: String(row[idIndex]).trim(), assay: assayLabel(row[assayIndex] || columns[at]), ...measured, source,
        locator: `таблица ${tableNumber}, строка ${headerIndex + index + 2}`,
        smiles: names[smilesIndex] === 'inchikey' ? '' : row[smilesIndex],
        inchiKey: names[smilesIndex] === 'inchikey' ? row[smilesIndex] : '' }] : [];
    });
  });
}

export function patentReference(pages, source) {
  const text = pages.map(page => page.text).join('\n');
  const identification = text.match(/WO\s*(\d{4})\s*\/?\s*(\d{6})\s*A[1l]?/i);
  const id = identification ? `WO${identification[1]}${identification[2]}A1` : '';
  const activity = [];
  let startPage = 0;
  let activeTable = false;
  let cellX = 0;
  if (id === 'WO2023083285A1') {
    for (const page of pages) {
      for (const row of page.rows) {
        const line = row.map(item => item.str).join(' ').trim();
        if (/Table\s+2\s*:/i.test(line)) {
          startPage = page.number;
          activeTable = true;
        }
        if (!activeTable || page.number > startPage + 1) continue;
        if (/\[0177\]/.test(line)) {
          activeTable = false;
          break;
        }
        const tokens = row.flatMap(item => item.str.trim().split(/\s+/).filter(Boolean).map(str => ({ ...item, str })));
        const [number, ...categories] = tokens;
        if (!/^\d{1,2}$/.test(number?.str ?? '') || !categories.length || categories.some(item => !/^[A-D]$/.test(item.str))) continue;
        if (categories.length === 2) cellX = categories[1].x;
        for (const [index, item] of categories.entries()) {
          const cellular = index === 1 || (categories.length === 1 && cellX && Math.abs(item.x - cellX) < 14);
          activity.push({ id: compoundId(number.str), sourceId: number.str, assay: cellular ? 'MDA-MB-436' : 'USP1/UAF1', category: item.str,
            raw: item.str, source, locator: `таблица 2, стр. PDF ${page.number}`, reference: true });
        }
      }
    }
  }
  return { id, activity, text, isUspExample: id === 'WO2023083285A1' };
}

export function parseMaterial(name, bytes) {
  const extension = name.split('.').at(-1).toLowerCase();
  let input;
  if (extension === 'docx') input = readDocx(bytes);
  else if (extension === 'xlsx') input = { tables: readXlsx(bytes) };
  else if (['sdf', 'mol'].includes(extension)) return { structures: parseSdf(decodeText(bytes)) };
  else if (['csv', 'tsv'].includes(extension)) input = { tables: [readDelimited(decodeText(bytes))] };
  else if (['txt', 'md'].includes(extension)) return { text: decodeText(bytes), tables: [] };
  else throw new Error('Поддерживаются SDF, MOL, DOCX, PDF, XLSX, CSV, TSV и TXT.');

  const structures = extension === 'docx' ? [] : tableStructures(input.tables);
  return structures.length ? { ...input, structures } : input;
}

export function inferredRole(name, input) {
  if (input.structures) return 'structures';
  if (input.patent?.id) return 'reference';
  if (input.text?.trim()) {
    if (synthesisExamples(input.text, name).length || /синтет|синтез|synthe|chemistry/i.test(name)) return 'chemistry';
    if (/биолог|biolog|assay|protocol|протокол/i.test(name)) return 'biology';
  }
  if (input.tables?.some(table => activityRows(table, name).length)) return 'activity';
  return 'notes';
}
