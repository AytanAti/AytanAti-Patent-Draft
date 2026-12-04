import { structures, moleculeKey } from './chemistry.js';
import { activityRows, compoundId, synthesisExamples } from './sources.js';

export const defaultLimits = { a: 50, b: 1000, c: 10000 };
export const matchLabels = { structure: 'Совпадение структуры', identifier: 'Исходный идентификатор', synthesis: 'Через пример синтеза' };
export const roleNames = { structures: 'Структуры', chemistry: 'Синтез и аналитика', biology: 'Биологические протоколы',
  activity: 'Результаты испытаний', reference: 'Патентный источник', notes: 'Справочный материал' };

export const caseTitle = 'Низкомолекулярные ингибиторы убиквитин-специфической протеазы USP1';
export const assayNames = { 'USP1/UAF1': 'Ингибирование комплекса USP1/UAF1', 'MDA-MB-436': 'Жизнеспособность клеток MDA-MB-436' };

export function validateLimits(limits) {
  return [limits.a, limits.b, limits.c].every(value => Number.isFinite(value) && value > 0) &&
    limits.a < limits.b && limits.b < limits.c;
}

export function categoryOf(result, limits) {
  if (result.category) return result.category;
  if (result.unsupported || !Number.isFinite(result.nm) || result.nm <= 0 || !validateLimits(limits)) return '';
  const bucket = n => n <= limits.a ? 'A' : n <= limits.b ? 'B' : n <= limits.c ? 'C' : 'D';
  if (!result.qualifier) return bucket(result.nm);
  const isUpper = /^[<≤]/.test(result.qualifier);
  const inclusive = /[=≤≥]/.test(result.qualifier);
  const below = [limits.a, limits.b, limits.c].findIndex(cutoff =>
    isUpper ? result.nm <= cutoff : inclusive ? result.nm <= cutoff : result.nm < cutoff);
  if (isUpper && below === 0) return 'A';
  if (!isUpper && below < 0) return 'D';
  return '';
}

function resolveExamples(rd, compounds, examples, decisions) {
  const hasMass = examples.filter(item => item.mass);
  const positionMatches = hasMass.filter(item => {
    const byPosition = compounds.find(mol => mol.origins.some(origin => String(origin.record) === item.id));
    return byPosition && Math.abs(byPosition.mass - item.mass) <= 0.2;
  });
  const consistentOrder = positionMatches.length >= 3 && positionMatches.length >= hasMass.length * 0.8;
  return examples.map((example, index) => {
    const key = `${example.source}|${example.id}|${index}`;
    const fromStructure = example.smiles ? moleculeKey(rd, example.smiles) : '';
    const exact = compounds.filter(mol => (fromStructure && mol.smiles === fromStructure) ||
      (example.inchiKey && mol.inchiKey.toUpperCase() === example.inchiKey.toUpperCase()));
    const fromId = compounds.filter(mol => mol.origins.some(origin => origin.id && compoundId(origin.id) === example.id));
    const fromMass = example.mass ? compounds.filter(mol => Math.abs(mol.mass - example.mass) <= 0.2) : [];
    const fromPosition = consistentOrder ? fromMass.find(mol => mol.origins.some(origin => origin.record === Number(example.id))) : undefined;
    let selected;
    let reason = 'Требуется выбор структуры';
    let confidence = 'missing';
    if (exact.length === 1) {
      selected = exact[0]; reason = 'Совпала химическая структура'; confidence = 'confirmed';
    } else if (fromId.length === 1) {
      selected = fromId[0];
      const conflict = example.mass && Math.abs(selected.mass - example.mass) > 0.25;
      reason = conflict ? 'Совпал ID, но расходится [M+H]⁺' : 'Совпал исходный ID';
      confidence = conflict ? 'review' : 'confirmed';
    } else if (fromMass.length === 1) {
      selected = fromMass[0]; reason = 'Единственный кандидат по [M+H]⁺'; confidence = 'review';
    } else if (fromPosition) {
      selected = fromPosition; reason = 'Масса и порядок записей поддерживают связь'; confidence = 'review';
    } else if (fromMass.length > 1 || fromId.length > 1) {
      reason = 'Подходит несколько структур';
    }
    const choice = decisions[key];
    if (choice?.smiles === null) {
      selected = undefined; reason = 'Связь отклонена'; confidence = 'missing';
    } else if (choice?.smiles) {
      const explicit = compounds.find(mol => mol.smiles === choice.smiles);
      if (explicit) { selected = explicit; reason = choice.reason || 'Подтверждено пользователем'; confidence = 'confirmed'; }
    }
    return { ...example, key, number: selected?.number, reason, confidence,
      candidates: [...new Set([...fromId, ...fromMass, ...exact].map(mol => mol.number))] };
  });
}

function resolveResults(rd, compounds, links, input, findings) {
  const resolved = [];
  for (const result of input) {
    const directKey = result.smiles ? moleculeKey(rd, result.smiles) : '';
    const exact = compounds.filter(mol => (directKey && mol.smiles === directKey) ||
      (result.inchiKey && mol.inchiKey.toUpperCase() === String(result.inchiKey).toUpperCase()));
    const byAlias = compounds.filter(mol => mol.origins.some(origin => origin.id && compoundId(origin.id) === result.id));
    const connected = links.filter(link => link.id === result.id && link.number);
    const numbers = [...new Set(connected.map(link => link.number))];
    let number;
    let method = 'unresolved';
    let synthesisKeys = [];
    if (exact.length === 1) {
      number = exact[0].number;
      method = 'structure';
    } else if (byAlias.length === 1) {
      number = byAlias[0].number;
      method = 'identifier';
    } else if (byAlias.length < 2 && numbers.length === 1) {
      number = numbers[0];
      method = 'synthesis';
      synthesisKeys = connected.map(link => link.key);
    }
    if (!number) {
      findings.push({ level: 'warning', title: 'Результат без однозначной структуры',
        message: `${result.source}, ${result.locator} · ID ${result.id} · ${result.assay}` });
    }
    const provisional = method === 'synthesis' && !connected.some(link => link.confidence === 'confirmed');
    resolved.push({ ...result, number, provisional, match: { method, synthesisKeys } });
  }
  return resolved;
}

export function resultsDiffer(records, limits) {
  if (records.length < 2) return false;
  const grades = new Set(records.map(record => categoryOf(record, limits)).filter(Boolean));
  const values = new Set(records.filter(record => Number.isFinite(record.nm)).map(record => {
    const qualifier = (record.qualifier || '').replace('<=', '≤').replace('>=', '≥');
    return qualifier + record.nm.toPrecision(15);
  }));
  return grades.size > 1 || values.size > 1;
}

function findResultDifferences(results, findings) {
  const grouped = new Map();
  for (const result of results.filter(item => item.number)) {
    const key = `${result.number}|${result.assay}`;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(result);
  }
  for (const items of grouped.values()) {
    const [first] = items;
    if (resultsDiffer(items, defaultLimits)) findings.push({ level: 'warning', title: 'Несогласованные результаты',
      message: `№ ${first.number} · ${first.assay} · ${items.map(item => `${item.raw} (${item.source})`).join(' / ')}` });
  }
}

export function analyze(rd, materials, decisions = {}) {
  const { molecules, problems } = structures(rd, materials.filter(file => file.role === 'structures'));
  const allExamples = materials.filter(file => file.role === 'chemistry')
    .flatMap(file => synthesisExamples(file.input.text ?? '', file.name, file.input.images));
  const links = resolveExamples(rd, molecules, allExamples, decisions);
  const protocols = materials.filter(file => file.role === 'biology' && file.input.text)
    .map(file => ({ source: file.name, text: file.input.text }));
  const references = materials.filter(file => file.role === 'reference' && file.input.patent?.id)
    .map(file => ({ source: file.name, ...file.input.patent }));
  const tableResults = materials.filter(file => file.role !== 'reference')
    .flatMap(file => (file.input.tables ?? []).flatMap((table, i) => activityRows(table, file.name, i + 1)));
  const usp = references.some(ref => ref.isUspExample) ||
    [...protocols, ...tableResults].some(record => /USP\s*1|MDA[-\s]*MB[-\s]*436/i.test(record.text ?? record.assay));
  const compatible = usp && (links.filter(link => link.number && link.mass && Math.abs(molecules[link.number - 1].mass - link.mass) <= .2).length >= 5 ||
    materials.some(file => file.input.demo === true));
  const referenceData = compatible ? references.flatMap(ref => ref.activity) : [];
  const findings = [...problems];
  if (!molecules.length) findings.push({ level: 'warning', title: 'Нужны структуры соединений', message: 'Загрузите файл SDF или MOL.' });
  if (molecules.length > 0 && !allExamples.length) findings.push({ level: 'warning', title: 'Требуются синтетические примеры',
    message: 'Добавьте DOCX или TXT с заголовками вида «Соединение 1».' });
  if (!protocols.length) findings.push({ level: 'info', title: 'Протоколы не добавлены', message: 'Добавьте записку биолога для раздела Examples.' });
  if (references.some(ref => ref.activity.length) && !compatible) {
    findings.push({ level: 'info', title: 'Результаты из публикации требуют привязки',
      message: 'Для добавления опубликованных категорий нужны признаки связи структур и синтетических примеров с этой серией.' });
  }
  const results = resolveResults(rd, molecules, links, [...tableResults, ...referenceData], findings);
  const pending = links.filter(link => link.confidence === 'review').length;
  const unmatched = links.filter(link => !link.number).length;
  if (pending) findings.push({ level: 'warning', title: 'Нужно подтвердить сопоставления',
    message: `${pending} предложений по массе или порядку записей. Сверьте структуры перед использованием в заявке.` });
  if (unmatched) findings.push({ level: 'warning', title: 'Есть непривязанные примеры',
    message: `${unmatched} примеров синтеза требуют выбора структуры.` });
  const withExamples = new Set(links.filter(link => link.number).map(link => link.number));
  const noSynthesis = molecules.filter(mol => !withExamples.has(mol.number)).map(mol => mol.number);
  if (noSynthesis.length) findings.push({ level: 'info', title: 'Структуры без примера синтеза',
    message: `Номера ${noSynthesis.map(n => `№${n}`).join(', ')}. В черновике они появятся как структуры из источника.` });
  if (!results.length) findings.push({ level: 'info', title: 'Результаты испытаний не загружены',
    message: 'Добавьте таблицу с ID, тестом, IC₅₀ и единицами или опубликованными категориями.' });
  const exposed = results.filter(result => Number.isFinite(result.nm));
  if (results.length && !exposed.length) findings.push({ level: 'info', title: 'Доступны категории активности',
    message: 'Границы категорий можно применить к новым численным значениям. Опубликованные категории сохранены дословно.' });
  if (usp && references.some(ref => ref.isUspExample) && protocols.some(note => /полной\s+конфлю[эе]нтности/i.test(note.text))) {
    findings.push({ level: 'warning', title: 'Пассирование при разной конфлюэнтности',
      message: 'В биозаписке указана полная конфлюэнтность. В WO 2023/083285 A1, [0254], указана субконфлюэнтность. Проверьте исходную лабораторную запись.' });
  }
  if (results.some(record => record.unsupported)) findings.push({ level: 'warning', title: 'Есть значения без распознанных единиц',
    message: 'Укажите pM, nM, µM или mM в заголовке столбца, ячейке значения или поле «Единица».' });
  findResultDifferences(results, findings);
  const assayList = [...new Set(results.map(result => result.assay))];
  const missingCells = molecules.flatMap(mol => assayList.filter(assay => !results.some(result => result.number === mol.number && result.assay === assay))
    .map(assay => ({ number: mol.number, assay })));
  return { molecules, links, protocols, references, results, findings, assayList, missingCells, noSynthesis, pending, unmatched, usp };
}

export function activityGrid(analysis, limits) {
  const index = new Map();
  for (const result of analysis.results) {
    if (!result.number) continue;
    const key = `${result.number}|${result.assay}`;
    if (!index.has(key)) index.set(key, []);
    const items = index.get(key);
    items.push({ ...result, grade: categoryOf(result, limits) });
  }
  return analysis.molecules.map(molecule => ({
    molecule,
    assays: Object.fromEntries(analysis.assayList.map(assay => [assay, index.get(`${molecule.number}|${assay}`) ?? []]))
  }));
}
