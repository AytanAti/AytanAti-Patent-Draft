import { AlignmentType, BorderStyle, Document, HeadingLevel, ImageRun, Packer, Paragraph, Table, TableCell,
  TableRow, TextRun, WidthType, Header, Footer, PageNumber } from 'docx';
import { zipSync } from 'fflate';
import { activityGrid, assayNames, caseTitle, matchLabels } from './analysis.js';

export const russianRules = 'https://www.consultant.ru/document/cons_doc_LAW_445029/a0c057d5391f511cec652a087dc70202e205288c/';
export const russianApplicationForm = 'https://rospatent.gov.ru/ru/documentforms/zayavlenie-o-vydache-patenta-rossiyskoy-federacii-na-izobretenie';
export const russianFiling = 'https://rospatent.gov.ru/ru/stateservices/gosudarstvennaya-registraciya-izobreteniya-i-vydacha-patenta-na-izobretenie-ego-dublikata';
export const russianAbstractTarget = 1000;
const structureMarker = '[СТРУКТУРНЫЕ ФОРМУЛЫ]';
const defaultTitle = analysis => analysis.usp ? caseTitle : 'Биологически активные низкомолекулярные соединения';

const russianSectionNames = {
  technical: ['Область техники, к которой относится изобретение'],
  background: ['Уровень техники'],
  summary: ['Раскрытие сущности изобретения'],
  detailed: ['Осуществление изобретения'],
  examples: ['Примеры осуществления'],
  claims: ['Формула изобретения'],
  abstract: ['Реферат']
};

export const sectionNames = {
  technical: ['Technical Field', 'Область техники'],
  background: ['Background', 'Уровень техники'],
  summary: ['Summary', 'Сущность изобретения'],
  detailed: ['Detailed Description', 'Подробное описание'],
  examples: ['Examples', 'Экспериментальные примеры'],
  claims: ['Claims', 'Формула изобретения']
};

export function exportSectionNames(profile) {
  return profile === 'ru' ? russianSectionNames : sectionNames;
}

export const scopeNames = { list: 'Перечень структур', observed: 'Наблюдавшиеся сочетания', broader: 'Расширенный вариант' };
const quote = value => String(value ?? '').replace(/\s+/g, ' ').trim();

export function draftSections(analysis, markush, options) {
  const title = options.title?.trim() || defaultTitle(analysis);
  const ids = (markush?.covers?.length ? markush.covers : analysis.molecules.map(item => item.number)).map(n => `№ ${n}`).join(', ');
  const core = markush?.kind === 'core' && options.scope !== 'list';
  const extrapolated = core && options.scope === 'broader';
  const positions = core ? markush.sites.map(item => `R${item.position}`).join(', ') : '';
  const analyses = analysis.assayList.map(name => assayNames[name] ?? name).join(' и ');
  const related = analysis.references.map(ref => ref.id).filter(Boolean);
  const covered = new Set(markush?.covers?.length ? markush.covers : analysis.molecules.map(item => item.number));
  const usage = [...new Set(analysis.results.filter(result => result.assay === 'USP1/UAF1' &&
    covered.has(result.number) && ['A', 'B'].includes(result.category || '')).map(result => result.number))]
    .sort((a, b) => a - b).map(number => `№ ${number}`);
  const useClaim = index => usage.length ? `\n\n${index}. Применение соединения по п. 1, выбранного из соединений ${usage.join(', ')}, для ингибирования комплекса USP1/UAF1 in vitro. Данные приведены в разделе Examples.` : '';
  return {
    technical: `Настоящее раскрытие относится к медицинской химии и низкомолекулярным соединениям${analysis.usp ? ', направленным на убиквитин-специфическую протеазу 1 (USP1)' : ''}.`,
    background: related.length ? `Материалы для описания уровня техники включают международную публикацию ${related.join(', ')}.${analysis.usp ? ' В публикации описаны низкомолекулярные ингибиторы USP1 и их предполагаемое применение при заболеваниях, связанных с USP1.' : ''} Оценка новизны и изобретательского уровня требует отдельного поиска.`
      : 'Дополните этот раздел проверенными публикациями и описанием технической задачи. Поиск по уровню техники не выполнялся.',
    summary: `${title}. Раскрыты конкретные соединения ${ids || '[добавить структуры]'}. ${core ? 'Семейство описано через общий каркас и переменные заместители.' : 'Структуры представлены индивидуально.'}${analyses ? ` В примерах приведены доступные результаты испытаний: ${analyses}.` : ''}`,
    detailed: core
      ? `Формула (I) определяет общий каркас с ${markush.atoms} общими атомами. Переменные положения: ${positions}. Нумерация R-позиций относится к изображению формулы (I). Соответствие каркасу подтверждено для соединений ${ids}. Таблица ниже связывает заместители и сочетания с конкретными структурами.${extrapolated ? ' Расширенный вариант выходит за пределы приведённых примеров. Дополнительные сочетания и группы требуют проверки химической допустимости, синтеза, активности и патентной поддержки.' : ''}`
      : `Раскрываются структуры ${ids || '[добавить структуры]'}. Структуры и номера представлены в разделе Examples. Номер применяется одинаково к структуре, примеру синтеза и результатам испытаний.`,
    examples: 'Ниже приведены исходные структуры, извлечённые сведения о синтезе и доступные биологические материалы. Предварительные привязки и отсутствующие сведения отмечены в соответствующих примерах.',
    claims: !ids ? '1. [Добавьте подтверждённые структуры.]'
      : !core ? `1. Соединение, выбранное из соединений ${ids}, структуры которых приведены в разделе Examples.${useClaim(2)}`
      : `1. Соединение формулы (I), в котором ${positions} ${extrapolated
        ? (markush.independent ? 'независимо выбираются из значений, приведённых для каждого положения в таблице заместителей.'
          : 'представляют собой заместители в указанных положениях, включая раскрытые в таблице сочетаний. [Определить допустимые классы и ограничения после проверки поддержки.]')
        : 'образуют одно из сочетаний, приведённых в таблице наблюдавшихся сочетаний.'}\n\n2. Соединение по п. 1, выбранное из соединений ${ids}.${useClaim(3)}`
  };
}

function russianSections(analysis, markush, options) {
  const known = analysis.references.map(ref => ref.id).filter(Boolean);
  const core = markush?.kind === 'core' && markush.formulaDrawn && options.scope !== 'list' && markush.sites.length;
  const count = claimedCompounds(analysis, markush).length;
  const assays = analysis.assayList.map(name => assayNames[name] ?? name);
  const experimental = assays.length ? `Приведены результаты исследований: ${assays.join('; ')}.` : '';
  return {
    technical: `Изобретение относится к области медицинской химии${analysis.usp ? ' и касается низкомолекулярных ингибиторов убиквитин-специфической протеазы 1 (USP1)' : ''}.`,
    background: known.length ? `Известные решения описаны в публикациях ${known.join(', ')}.${analysis.usp ? ' Публикация раскрывает низкомолекулярные ингибиторы USP1 и данные об их активности.' : ''}` : '',
    summary: `Раскрывается группа низкомолекулярных соединений, индивидуальные структурные формулы которых представлены в разделе «Примеры осуществления».${experimental ? ' ' + experimental : ''}`,
    detailed: core ? `Общий структурный фрагмент соединений представлен формулой (I). Положения ${markush.sites.map(item => `R${item.position}`).join(', ')} характеризуются заместителями, приведёнными в таблицах 1 и 2.`
      : 'Строение индивидуальных соединений и сведения об их получении приведены в примерах осуществления.',
    examples: '',
    claims: `1. Соединение, выбранное из группы соединений, представленных следующими структурными формулами:\n${structureMarker}`,
    abstract: `Изобретение относится к области медицинской химии и касается низкомолекулярных соединений. Представлены индивидуальные структурные формулы для ${count} соединений.${experimental ? ' ' + experimental : ''}`
  };
}

export function editorSections(analysis, markush, options) {
  return options.profile === 'ru'
    ? { ...russianSections(analysis, markush, options), ...options.ruEdits }
    : { ...draftSections(analysis, markush, options), ...options.edits };
}

export function russianChecks(analysis, markush, options) {
  const sections = editorSections(analysis, markush, { ...options, profile: 'ru' });
  const title = options.title?.trim() || defaultTitle(analysis);
  const issues = [];
  if (!options.ipc?.trim()) issues.push('Укажите индекс МПК для описания.');
  if (!/^[А-Яа-яЁёA-Za-z0-9 -]+$/.test(title)) issues.push('Проверьте специальные знаки в названии изобретения.');
  if (['technical', 'summary', 'detailed'].some(key => !sections[key].trim())) issues.push('Заполните все обязательные разделы описания.');
  if (!sections.background.trim()) issues.push('Добавьте сведения об уровне техники и источники.');
  if (!options.technicalProblem?.trim()) issues.push('Укажите техническую проблему для описания и реферата.');
  if (!options.technicalResult?.trim()) issues.push('Укажите подтверждённый технический результат. Он будет добавлен в описание и реферат.');
  if (!sections.abstract.trim()) issues.push('Заполните текст реферата.');
  if (russianAbstractLength(title, sections.abstract, options) > russianAbstractTarget) issues.push('Проверьте объём реферата относительно ориентира в 1000 печатных знаков.');
  if (analysis.pending || analysis.unmatched || analysis.results.some(result => result.provisional)) issues.push('Проверьте предварительные связи структур, примеров и результатов.');
  const selection = claimedCompounds(analysis, markush);
  const missing = selection.filter(mol => !analysis.links.some(link => link.number === mol.number && link.confidence === 'confirmed')).length;
  if (missing) issues.push(`Для ${missing} выбранных соединений требуется проверить подтверждение получения и осуществимость.`);
  if (!sections.claims.trim()) issues.push('Заполните текст формулы изобретения.');
  else if (!sections.claims.includes(structureMarker)) issues.push('Проверьте, что ручная формула содержит все существенные признаки и необходимые структурные формулы.');
  return issues;
}

function technicalStatements(options) {
  return [
    ['Техническая проблема', options.technicalProblem],
    ['Технический результат', options.technicalResult]
  ].filter(([, value]) => value?.trim()).map(([label, value]) => `${label}: ${quote(value).replace(/[.]+$/, '')}.`);
}

export function russianAbstractLength(title, abstract, options) {
  return [title, abstract?.trim(), ...technicalStatements(options)].filter(Boolean).join(' ').length;
}

function claimedCompounds(analysis, markush) {
  if (!markush?.covers) return analysis.molecules;
  const selected = new Set(markush.covers);
  return analysis.molecules.filter(mol => selected.has(mol.number));
}

function layout(russian) {
  const font = russian ? 'Times New Roman' : 'Aptos';
  const ink = russian ? '000000' : '172B43';
  const muted = russian ? ink : '53657D';
  const size = russian ? 28 : 21;
  const line = russian ? 360 : 275;
  const P = (text, options = {}) => new Paragraph({ spacing: { after: 125, line }, ...options,
    children: [new TextRun({ text: String(text), font, size, color: ink })] });
  const H = (text, level = HeadingLevel.HEADING_1) => new Paragraph({
    heading: level, ...(russian ? { spacing: { before: 150, after: 110, line }, keepNext: true } : {}),
    children: [new TextRun({ text, bold: true, color: ink, font, ...(russian ? { size } : {}) })]
  });
  const paragraphs = text => String(text ?? '').split(/\r?\n+/).map(item => item.trim()).filter(Boolean).map(item => P(item));
  const caption = text => new Paragraph({ alignment: AlignmentType.CENTER, keepNext: russian,
    spacing: { after: 160, ...(russian ? { line } : {}) },
    children: [new TextRun({ text, font, color: muted, size: russian ? size : 18, italics: !russian })] });
  function table(headers, rows, widths) {
    function cell(title, head, index) {
      return new TableCell({ width: { size: widths?.[index] ?? 100 / headers.length, type: WidthType.PERCENTAGE },
        shading: head && !russian ? { fill: 'E9F0F7' } : undefined,
        margins: { top: 100, bottom: 100, left: 100, right: 100 },
        children: [new Paragraph({ spacing: { after: 0, ...(russian ? { line } : {}) },
          children: [new TextRun({ text: String(title), bold: head, font, size: russian ? size : head ? 18 : 17, color: ink })] })] });
    }
    return new Table({ width: { size: 100, type: WidthType.PERCENTAGE }, rows: [
      new TableRow({ tableHeader: true, children: headers.map((head, index) => cell(head, true, index)) }),
      ...rows.map(row => new TableRow({ children: row.map((item, index) => cell(item, false, index)) }))
    ] });
  }
  return { font, ink, muted, size, P, H, paragraphs, caption, table };
}

async function diagram(svg, rasterize, width, height, alt, russian = false) {
  if (!svg || !rasterize) {
    if (russian) throw new Error(`Отсутствует структурная формула: ${alt}.`);
    return [];
  }
  try {
    const image = russian ? svg.replace(/#[0-9a-f]{6}\b/gi, color => /^#ffffff$/i.test(color) ? color : '#000000') : svg;
    const data = await rasterize(image, width * 2, height * 2);
    return [new Paragraph({ alignment: AlignmentType.CENTER, keepNext: russian,
      spacing: { after: 40, ...(russian ? { line: 360 } : {}) },
      children: [new ImageRun({ data, type: 'png', transformation: { width, height }, altText: { title: alt, description: alt, name: alt } })] })];
  } catch {
    if (russian) throw new Error(`Не удалось сформировать структурную формулу: ${alt}.`);
    return [layout(false).P(`Изображение: ${alt}. Структуру можно проверить по указанному SMILES.`)];
  }
}

function gradeText(items, showRaw, russian = false) {
  if (!items.length) return 'Нет данных';
  return [...new Set(items.map(item => {
    const qualifier = russian ? ({
      '<': 'менее ', '>': 'более ', '<=': 'не более ', '≤': 'не более ', '>=': 'не менее ', '≥': 'не менее '
    })[item.qualifier] ?? '' : item.qualifier || '';
    const raw = Number.isFinite(item.nm) ? `${qualifier}${item.nm} нМ` : item.raw;
    const suffix = item.provisional ? ' †' : '';
    return `${item.grade || (Number.isFinite(item.nm) ? 'Вне диапазонов' : 'Проверить')}${showRaw && !item.category ? ` (${raw})` : ''}${suffix}`;
  }))].join(' / ');
}

export async function makeDocx(analysis, markush, options, rasterize) {
  return createDraftDocument(analysis, markush, options, rasterize, 'pct');
}

async function createDraftDocument(analysis, markush, options, rasterize, kind) {
  const russian = kind !== 'pct';
  const { font, ink, muted, size, P, H, paragraphs, caption, table } = layout(russian);
  const sections = editorSections(analysis, markush, { ...options, profile: russian ? 'ru' : 'pct' });
  const maxCompounds = 120;
  if (analysis.molecules.length > maxCompounds) throw new Error(`Один DOCX поддерживает до ${maxCompounds} соединений.`);
  const title = options.title?.trim() || defaultTitle(analysis);
  const headings = exportSectionNames(russian ? 'ru' : 'pct');
  const children = [];
  if (kind === 'pct') {
    children.push(
      new Paragraph({ style: 'Title', children: [new TextRun({ text: title, font, size: 46, bold: true, color: ink })] }),
      new Paragraph({ spacing: { after: 350 }, children: [new TextRun({ text: 'Проект международной патентной заявки', font, size: 25, color: muted })] }),
      P(`Структур: ${analysis.molecules.length}. Синтетических примеров: ${analysis.links.length}. Предварительных привязок: ${analysis.pending}.`)
    );
  } else if (kind === 'description') {
    if (options.ipc?.trim()) children.push(P(`МПК ${quote(options.ipc)}`, { alignment: AlignmentType.RIGHT }));
    children.push(P('Описание изобретения', { alignment: AlignmentType.CENTER, keepNext: true }), H(title));
  } else {
    children.push(H(kind === 'claims' ? 'Формула изобретения' : 'Реферат'));
    if (kind === 'abstract') {
      children.push(P(title), ...paragraphs(sections.abstract), ...technicalStatements(options).map(text => P(text)));
    } else {
      const [before, ...after] = sections.claims.split(structureMarker);
      children.push(...paragraphs(before));
      if (after.length) {
        const compounds = claimedCompounds(analysis, markush);
        if (!compounds.length) throw new Error('Включите хотя бы одну структуру в формулу изобретения.');
        for (const [index, mol] of compounds.entries()) {
          children.push(...await diagram(mol.svg, rasterize, 330, 198, `Соединение ${mol.number}`, true),
            P(`(${mol.number})${index === compounds.length - 1 ? '.' : ';'}`, { alignment: AlignmentType.CENTER }));
        }
        children.push(...paragraphs(after.join('')));
      }
    }
  }
  const bodySections = kind === 'pct' ? Object.keys(sectionNames)
    : kind === 'description' ? ['technical', 'background', 'summary', 'detailed', 'examples'] : [];
  const drawCore = markush?.kind === 'core' && options.scope !== 'list' && (!russian || markush.formulaDrawn && markush.sites.length);
  for (const section of bodySections) {
    if (!russian && (section === 'technical' || section === 'background') && !options.optional) continue;
    const [first, second] = headings[section];
    children.push(H(russian ? first : `${first} · ${second}`, russian && section === 'examples' ? HeadingLevel.HEADING_2 : HeadingLevel.HEADING_1),
      ...paragraphs(sections[section]));
    if (russian && section === 'summary') children.push(...technicalStatements(options).map(text => P(text)));
    if (section === 'detailed' && drawCore) {
      children.push(...await diagram(markush.svg, rasterize, 420, 188, 'Формула (I), общий каркас', russian),
        caption(markush.formulaDrawn ? 'Формула (I). Общий каркас с обозначениями R-позиций.'
          : `Общий каркас выделен на структуре соединения № ${markush.representative}.`));
      if (!russian) children.push(P(`SMARTS каркаса: ${markush.core}`));
      if (russian && markush.sites.length) children.push(caption('Таблица 1. Заместители общего каркаса'));
      if (markush.sites.length) children.push(table(['Позиция', 'Заместитель (SMILES)', 'Соединения'],
        markush.sites.flatMap(site => site.options.map(item => [`R${site.position}`, item.fragment, item.numbers.join(', ')])), [14, 66, 20]));
      if (markush.observed.length) children.push(russian ? caption('Таблица 2. Сочетания заместителей') : H('Наблюдавшиеся сочетания', HeadingLevel.HEADING_2),
        table(['№', 'Позиции и заместители'], markush.observed.map(entry => [entry.number,
          entry.groups.map(group => `R${group.positions.join('/R')} = ${group.fragment}`).join('; ') || 'Совпадает с общим каркасом']), [10, 90]));
    }
    if (section === 'examples') {
      const byNumber = new Map();
      for (const link of analysis.links.filter(item => item.number)) {
        if (!byNumber.has(link.number)) byNumber.set(link.number, []);
        byNumber.get(link.number).push(link);
      }
      for (const mol of analysis.molecules) {
        const links = byNumber.get(mol.number) || [];
        children.push(H(`Соединение ${mol.number}`, HeadingLevel.HEADING_2),
          ...await diagram(mol.svg, rasterize, 260, 155, `Соединение ${mol.number}`, russian), P(`SMILES: ${mol.smiles}`));
        if (!russian) children.push(P(`Источники структуры: ${mol.origins.map(item => `${item.source}, запись ${item.record}${item.id ? ` (ID ${item.id})` : ''}`).join('; ')}.`));
        if (!russian && !links.length) children.push(P('В наборе источников отсутствует привязанный пример синтеза.'));
        for (const link of links) {
          if (!russian) children.push(P(`Источник синтеза: ${link.source}, ${quote(link.heading)}. ${link.confidence === 'confirmed' ? 'Связь подтверждена.' : 'Связь предварительная, требуется сверка.'}`));
          else if (link.confidence !== 'confirmed') children.push(P('Сопоставление синтетического примера со структурой требует подтверждения.'));
          children.push(...paragraphs(link.body));
        }
      }
      if (!russian && analysis.links.some(item => !item.number)) {
        children.push(H('Примеры с неустановленной структурой', HeadingLevel.HEADING_2));
        for (const link of analysis.links.filter(item => !item.number))
          children.push(P(`${link.source} · ${link.heading}`), ...paragraphs(link.body));
      }
      if (analysis.protocols.length) children.push(H('Биологические испытания', HeadingLevel.HEADING_2));
      for (const protocol of analysis.protocols) {
        if (!russian) children.push(P(`Источник: ${protocol.source}`));
        children.push(...paragraphs(protocol.text));
      }
      if (analysis.assayList.length) {
        const { a, b, c } = options.limits;
        const hasMeasurements = analysis.results.some(result => Number.isFinite(result.nm));
        children.push(H('Результаты испытаний', HeadingLevel.HEADING_2),
          ...(russian ? [
            P('Результаты испытаний приведены в таблице ' + (drawCore ? '3.' : '1.')),
            ...(hasMeasurements ? [
              P(`Для численных измерений IC₅₀ в нМ категория A соответствует значениям не более ${a}, категория B — более ${a} и не более ${b}, категория C — более ${b} и не более ${c}, категория D — более ${c}.`)
            ] : []),
            ...analysis.references.filter(ref => ref.activity?.length && analysis.results.some(result => result.source === ref.source && result.reference))
              .map(ref => P(`Категории опубликованных результатов приведены по шкале источника ${ref.id}.`)),
            caption(`Таблица ${drawCore ? 3 : 1}. Активность соединений`)
          ] : [
            ...(hasMeasurements ? [P(`Границы для численных измерений, IC₅₀ (нМ): A ≤ ${a}; ${a} < B ≤ ${b}; ${b} < C ≤ ${c}; D > ${c}.`)] : []),
            ...(analysis.results.some(result => result.category) ? [P('Категории, указанные в источниках, сохранены без пересчёта.')] : [])
          ]),
          table(['№', ...analysis.assayList], activityGrid(analysis, options.limits).map(row =>
            [row.molecule.number, ...analysis.assayList.map(assay => gradeText(row.assays[assay], options.showRaw, russian))])),
          P('† Результат связан по предварительному соответствию. «Нет данных» обозначает пропуск в загруженных материалах.'));
      }
    }
  }
  if (!russian && options.audit) {
    children.push(H('Приложение · Источники и проверка'),
      ...analysis.findings.map(item => P(`${item.title}. ${item.message}`)));
    if (analysis.results.length) children.push(H('Происхождение результатов', HeadingLevel.HEADING_2),
      table(['№', 'Тест', 'Источник', 'Позиция'], analysis.results.map(item => [item.number ?? 'Проверить',
        item.assay, item.source, item.locator]), [12, 24, 34, 30]));
  }
  if (russian) {
    const doc = new Document({
      title,
      styles: { default: { document: { run: { font, size, color: ink, language: { value: 'ru-RU' } },
        paragraph: { spacing: { line: 360 } } } } },
      sections: [{
        properties: { page: {
          size: { width: 11906, height: 16838 },
          margin: { left: 1418, top: 1134, right: 1134, bottom: 1134, header: 567 },
          pageNumbers: { start: 1 }
        } },
        headers: { default: new Header({ children: [new Paragraph({
          alignment: AlignmentType.CENTER, children: [new TextRun({ font, size, color: ink, children: [PageNumber.CURRENT] })]
        })] }) },
        children
      }]
    });
    return Packer.toArrayBuffer(doc);
  }
  const border = { style: BorderStyle.SINGLE, size: 7, color: 'DCE5EE' };
  const doc = new Document({
    creator: 'Patent Workbench', title: options.title || 'Проект международной патентной заявки',
    sections: [{ properties: { page: { margin: { top: 1120, bottom: 1040, left: 1150, right: 1150 } } },
      headers: { default: new Header({ children: [new Paragraph({ border: { bottom: border }, children: [
        new TextRun({ text: 'PATENT WORKBENCH   /   ПРОЕКТ', color: muted, font, size: 17 })
      ] })] }) },
      footers: { default: new Footer({ children: [new Paragraph({ border: { top: border }, alignment: AlignmentType.RIGHT, children: [
        new TextRun({ children: ['Проект · ', PageNumber.CURRENT], color: muted, font, size: 17 })
      ] })] }) }, children }]
  });
  return Packer.toArrayBuffer(doc);
}

export async function makeRussianPackage(analysis, markush, options, rasterize) {
  const assets = new Map();
  const cachedRaster = (svg, width, height) => {
    const key = `${width}x${height}:${svg}`;
    if (!assets.has(key)) assets.set(key, rasterize(svg, width, height));
    return assets.get(key);
  };
  const names = [
    ['description', '01-opisanie-izobreteniya.docx'],
    ['claims', '02-formula-izobreteniya.docx'],
    ['abstract', '03-referat.docx']
  ];
  const entries = {};
  for (const [kind, name] of names) {
    entries[name] = new Uint8Array(await createDraftDocument(analysis, markush, options, cachedRaster, kind));
  }
  return zipSync(entries, { level: 0 });
}

export function evidenceJson(analysis, markush, options) {
  return JSON.stringify({
    project: options.title, scopes: options.scope, thresholdsNM: options.limits,
    compounds: analysis.molecules.map(({ svg, ...molecule }) => molecule),
    synthesis: analysis.links.map(({ body, images, ...link }) => ({ ...link, sourceImages: images?.length ?? 0 })),
    results: analysis.results, findings: analysis.findings,
    markush: markush ? { ...markush, svg: undefined } : null
  }, null, 2);
}

export function exportCsv(analysis, limits) {
  const escape = value => {
    const clean = String(value ?? '');
    const safe = /^[=+\-@\t\r]/.test(clean) ? `'${clean}` : clean;
    return `"${safe.replaceAll('"', '""')}"`;
  };
  const rows = [['№', 'SMILES', 'Тест', 'Категория', 'IC50 (нМ)', 'Источник', 'Позиция', 'Предварительно',
    'ID в источнике', 'Основание сопоставления', 'Опорные примеры синтеза']];
  const linksByKey = new Map(analysis.links.map(link => [link.key, link]));
  for (const { molecule, assays } of activityGrid(analysis, limits)) {
    for (const [assay, records] of Object.entries(assays)) {
      if (!records.length) rows.push([molecule.number, molecule.smiles, assay, '', '', '', '', '', '', '', '']);
      for (const item of records) {
        const examples = (item.match?.synthesisKeys ?? []).map(key => linksByKey.get(key))
          .filter(Boolean).map(link => [link.source, link.heading, link.reason].join(' · '));
        rows.push([molecule.number, molecule.smiles, assay, item.grade,
          Number.isFinite(item.nm) ? item.qualifier + item.nm : '', item.source, item.locator, item.provisional ? 'Да' : 'Нет',
          item.sourceId ?? item.id, matchLabels[item.match?.method] ?? '', examples.join(' / ')]);
      }
    }
  }
  return '\uFEFF' + rows.map(row => row.map(escape).join(';')).join('\r\n');
}
