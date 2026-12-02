import { AlignmentType, BorderStyle, Document, HeadingLevel, ImageRun, Packer, Paragraph, Table, TableCell,
  TableRow, TextRun, WidthType, Header, Footer, PageNumber } from 'docx';
import { activityGrid, assayNames, caseTitle } from './analysis.js';

export const sectionNames = {
  technical: ['Technical Field', 'Область техники'],
  background: ['Background', 'Уровень техники'],
  summary: ['Summary', 'Сущность изобретения'],
  detailed: ['Detailed Description', 'Подробное описание'],
  examples: ['Examples', 'Экспериментальные примеры'],
  claims: ['Claims', 'Формула изобретения']
};

export const scopeNames = { list: 'Перечень структур', observed: 'Наблюдавшиеся сочетания', broader: 'Расширенный вариант' };
const quote = value => String(value ?? '').replace(/\s+/g, ' ').trim();

export function draftSections(analysis, markush, options) {
  const title = options.title || (analysis.usp ? caseTitle : 'Биологически активные низкомолекулярные соединения');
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

const font = 'Aptos';
const ink = '172B43';
const description = '53657D';
const H = (text, level = HeadingLevel.HEADING_1) => new Paragraph({ heading: level, children: [new TextRun({ text, bold: true, color: ink, font })] });
const P = (text, options = {}) => new Paragraph({ spacing: { after: 125, line: 275 }, ...options,
  children: [new TextRun({ text: String(text), font, size: 21, color: ink })] });
const paragraphs = text => String(text ?? '').split(/\r?\n+/).map(item => item.trim()).filter(Boolean).map(item => P(item));
const caption = text => new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 160 },
  children: [new TextRun({ text, font, color: description, size: 18, italics: true })] });

function table(headers, rows, widths) {
  function cell(title, head, size, index) {
    return new TableCell({ width: { size: widths?.[index] ?? 100 / headers.length, type: WidthType.PERCENTAGE },
      shading: head ? { fill: 'E9F0F7' } : undefined,
      margins: { top: 100, bottom: 100, left: 100, right: 100 },
      children: [new Paragraph({ spacing: { after: 0 }, children: [new TextRun({ text: String(title), bold: head, font, size, color: ink })] })] });
  }
  return new Table({ width: { size: 100, type: WidthType.PERCENTAGE },
    rows: [
      new TableRow({ tableHeader: true, children: headers.map((head, index) => cell(head, true, 18, index)) }),
      ...rows.map(row => new TableRow({ children: row.map((item, index) => cell(item, false, 17, index)) }))
    ] });
}

async function diagram(svg, rasterize, width, height, alt) {
  if (!svg || !rasterize) return [];
  try {
    const data = await rasterize(svg, width * 2, height * 2);
    return [new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 40 },
      children: [new ImageRun({ data, type: 'png', transformation: { width, height }, altText: { title: alt, description: alt, name: alt } })] })];
  } catch {
    return [P(`Изображение: ${alt}. Структуру можно проверить по указанному SMILES.`)];
  }
}

function gradeText(items, showRaw) {
  if (!items.length) return 'Нет данных';
  return [...new Set(items.map(item => {
    const raw = Number.isFinite(item.nm) ? `${item.qualifier || ''}${item.nm} нМ` : item.raw;
    const suffix = item.provisional ? ' †' : '';
    return `${item.grade || (Number.isFinite(item.nm) ? 'Вне диапазонов' : 'Проверить')}${showRaw && !item.category ? ` (${raw})` : ''}${suffix}`;
  }))].join(' / ');
}

export async function makeDocx(analysis, markush, options, rasterize) {
  const sections = { ...draftSections(analysis, markush, options), ...options.edits };
  const maxCompounds = 120;
  if (analysis.molecules.length > maxCompounds) throw new Error(`Один DOCX поддерживает до ${maxCompounds} соединений.`);
  const children = [
    new Paragraph({ style: 'Title', children: [new TextRun({ text: options.title || (analysis.usp ? caseTitle : 'Биологически активные соединения'),
      font, size: 46, bold: true, color: ink })] }),
    new Paragraph({ spacing: { after: 350 }, children: [new TextRun({ text: 'Проект международной патентной заявки', font, size: 25, color: description })] }),
    P(`Структур: ${analysis.molecules.length}. Синтетических примеров: ${analysis.links.length}. Предварительных привязок: ${analysis.pending}.`)
  ];
  for (const [section, [english, russian]] of Object.entries(sectionNames)) {
    if ((section === 'technical' || section === 'background') && !options.optional) continue;
    children.push(H(`${english} · ${russian}`), ...paragraphs(sections[section]));
    if (section === 'detailed' && markush?.kind === 'core' && options.scope !== 'list') {
      children.push(...await diagram(markush.svg, rasterize, 420, 188, 'Формула (I), общий каркас'),
        caption(markush.formulaDrawn ? 'Формула (I). Общий каркас с обозначениями R-позиций.'
          : `Общий каркас выделен на структуре соединения № ${markush.representative}.`),
        P(`SMARTS каркаса: ${markush.core}`));
      if (markush.sites.length) children.push(table(['Позиция', 'Заместитель (SMILES)', 'Соединения'],
        markush.sites.flatMap(site => site.options.map(item => [`R${site.position}`, item.fragment, item.numbers.join(', ')])), [14, 66, 20]));
      if (markush.observed.length) children.push(H('Наблюдавшиеся сочетания', HeadingLevel.HEADING_2),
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
          ...await diagram(mol.svg, rasterize, 260, 155, `Соединение ${mol.number}`), P(`SMILES: ${mol.smiles}`),
          P(`Источники структуры: ${mol.origins.map(item => `${item.source}, запись ${item.record}${item.id ? ` (ID ${item.id})` : ''}`).join('; ')}.`));
        if (!links.length) children.push(P('В наборе источников отсутствует привязанный пример синтеза.'));
        for (const link of links) {
          children.push(P(`Источник синтеза: ${link.source}, ${quote(link.heading)}. ${link.confidence === 'confirmed' ? 'Связь подтверждена.' : 'Связь предварительная, требуется сверка.'}`),
            ...paragraphs(link.body));
        }
      }
      if (analysis.links.some(item => !item.number)) {
        children.push(H('Примеры с неустановленной структурой', HeadingLevel.HEADING_2));
        for (const link of analysis.links.filter(item => !item.number))
          children.push(P(`${link.source} · ${link.heading}`), ...paragraphs(link.body));
      }
      if (analysis.protocols.length) children.push(H('Биологические испытания', HeadingLevel.HEADING_2));
      for (const protocol of analysis.protocols) children.push(P(`Источник: ${protocol.source}`), ...paragraphs(protocol.text));
      if (analysis.assayList.length) {
        const { a, b, c } = options.limits;
        children.push(H('Результаты испытаний', HeadingLevel.HEADING_2),
          P(`Границы для численных измерений, IC₅₀ (нМ): A ≤ ${a}; ${a} < B ≤ ${b}; ${b} < C ≤ ${c}; D > ${c}. Категории из источников сохранены как опубликованы.`),
          table(['№', ...analysis.assayList], activityGrid(analysis, options.limits).map(row =>
            [row.molecule.number, ...analysis.assayList.map(assay => gradeText(row.assays[assay], options.showRaw))])),
          P('† Результат связан по предварительному соответствию. «Нет данных» обозначает пропуск в загруженных материалах.'));
      }
    }
  }
  if (options.audit) {
    children.push(H('Приложение · Источники и проверка'),
      ...analysis.findings.map(item => P(`${item.title}. ${item.message}`)));
    if (analysis.results.length) children.push(H('Происхождение результатов', HeadingLevel.HEADING_2),
      table(['№', 'Тест', 'Источник', 'Позиция'], analysis.results.map(item => [item.number ?? 'Проверить',
        item.assay, item.source, item.locator]), [12, 24, 34, 30]));
  }
  const border = { style: BorderStyle.SINGLE, size: 7, color: 'DCE5EE' };
  const doc = new Document({
    creator: 'Patent Workbench', title: options.title || 'Проект международной патентной заявки',
    sections: [{ properties: { page: { margin: { top: 1120, bottom: 1040, left: 1150, right: 1150 } } },
      headers: { default: new Header({ children: [new Paragraph({ border: { bottom: border }, children: [
        new TextRun({ text: 'PATENT WORKBENCH   /   ПРОЕКТ', color: description, font, size: 17 })
      ] })] }) },
      footers: { default: new Footer({ children: [new Paragraph({ border: { top: border }, alignment: AlignmentType.RIGHT, children: [
        new TextRun({ children: ['Проект · ', PageNumber.CURRENT], color: description, font, size: 17 })
      ] })] }) }, children }]
  });
  return Packer.toArrayBuffer(doc);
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
  const rows = [['№', 'SMILES', 'Тест', 'Категория', 'IC50 (нМ)', 'Источник', 'Позиция', 'Предварительно']];
  for (const { molecule, assays } of activityGrid(analysis, limits)) {
    for (const [assay, records] of Object.entries(assays)) {
      if (!records.length) rows.push([molecule.number, molecule.smiles, assay, '', '', '', '', '']);
      for (const item of records) rows.push([molecule.number, molecule.smiles, assay, item.grade,
        Number.isFinite(item.nm) ? item.qualifier + item.nm : '', item.source, item.locator, item.provisional ? 'Да' : 'Нет']);
    }
  }
  return '\uFEFF' + rows.map(row => row.map(escape).join(';')).join('\r\n');
}
