export async function readPdf(pdfjs, bytes, onPage) {
  const loading = pdfjs.getDocument({ data: bytes.slice(), isEvalSupported: false, useSystemFonts: false, disableFontFace: true });
  const pdf = await loading.promise;
  const pages = [];
  try {
    const total = Math.min(pdf.numPages, 300);
    for (let number = 1; number <= total; number++) {
      const page = await pdf.getPage(number);
      const content = await page.getTextContent();
      const lines = new Map();
      for (const item of content.items) {
        if (!item.str?.trim()) continue;
        const row = Math.round(item.transform[5] / 2.5);
        if (!lines.has(row)) lines.set(row, []);
        lines.get(row).push({ str: item.str.trim(), x: item.transform[4] });
      }
      const rows = [...lines.entries()].sort((a, b) => b[0] - a[0])
        .map(([, row]) => row.sort((a, b) => a.x - b.x));
      pages.push({ number, rows, text: rows.map(row => row.map(item => item.str).join(' ')).join('\n') });
      page.cleanup();
      onPage?.(number, total);
    }
  } finally {
    await pdf.destroy();
  }
  return pages;
}
