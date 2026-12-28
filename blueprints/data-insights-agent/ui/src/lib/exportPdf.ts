import type { AnswerCitation, AnswerTable, ToolTraceStep } from './api';

type FontKey = 'F1' | 'F2' | 'F3';

export interface TablePdfOptions {
  title: string;
  subtitle?: string;
  columns: string[];
  rows: Array<Record<string, unknown>>;
}

export interface ThreadTurnPdfOptions {
  appTitle: string;
  threadTitle?: string;
  prompt: string;
  response: string;
  tables?: AnswerTable[];
  citations?: AnswerCitation[];
  sqlQueries?: string[];
  toolTrace?: ToolTraceStep[];
}

export interface CaseBriefPdfOptions {
  appTitle: string;
  caseId: string;
  statusLabel: string;
  subtitle: string;
  summary: string;
  numbers: Array<{ label: string; value: string; sub: string }>;
  policy?: { filename: string; section: string; quote: string };
  draftTitle?: string;
  draftText?: string;
  checks?: Array<{ label: string }>;
  footerMeta?: string;
}

const enc = new TextEncoder();

export function sanitizePdfText(raw: unknown): string {
  if (raw === null || raw === undefined) return '';
  let s = String(raw);
  s = s
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n')
    .replace(/\u20a6/g, 'NGN ')
    .replace(/[\u201c\u201d\u201e\u201f]/g, '"')
    .replace(/[\u2018\u2019\u201a\u201b]/g, "'")
    .replace(/[\u2013\u2014\u2212]/g, '-')
    .replace(/\u00b7/g, ' | ')
    .replace(/\u2022/g, '-')
    .replace(/\u2026/g, '...')
    .replace(/[\u2192\u2197]/g, '->')
    .replace(/\u00a0/g, ' ')
    .replace(/\t/g, '  ');
  let out = '';
  for (let i = 0; i < s.length; i += 1) {
    const code = s.charCodeAt(i);
    if (code === 10 || (code >= 32 && code <= 126)) {
      out += s[i];
    } else if (code >= 160 && code <= 255) {
      out += s[i];
    }
  }
  return out;
}

function pdfEscape(raw: string): string {
  return raw.replace(/\\/g, '\\\\').replace(/\(/g, '\\(').replace(/\)/g, '\\)');
}

function estimateCharWidth(ch: string, fontSize: number, font: FontKey): number {
  if (font === 'F3') return fontSize * 0.6;
  if ('ilI.,:;!\'|'.includes(ch)) return fontSize * 0.27;
  if ('frtj()[]'.includes(ch)) return fontSize * 0.34;
  if ('mwMW'.includes(ch)) return fontSize * 0.84;
  if (ch >= 'A' && ch <= 'Z') return fontSize * (font === 'F2' ? 0.67 : 0.63);
  if (ch >= '0' && ch <= '9') return fontSize * 0.55;
  if (ch === ' ') return fontSize * 0.28;
  return fontSize * (font === 'F2' ? 0.55 : 0.52);
}

function measureText(text: string, fontSize: number, font: FontKey): number {
  let w = 0;
  for (let i = 0; i < text.length; i += 1) {
    w += estimateCharWidth(text[i], fontSize, font);
  }
  return w;
}

function wrapText(raw: string, maxWidth: number, fontSize: number, font: FontKey): string[] {
  const clean = sanitizePdfText(raw);
  const paragraphs = clean.split('\n');
  const lines: string[] = [];
  for (const para of paragraphs) {
    const trimmed = para.replace(/\s+$/g, '');
    if (!trimmed.trim()) {
      lines.push('');
      continue;
    }
    const words = trimmed.split(/\s+/);
    let current = '';
    for (const word of words) {
      const candidate = current ? `${current} ${word}` : word;
      if (measureText(candidate, fontSize, font) <= maxWidth) {
        current = candidate;
      } else {
        if (current) {
          lines.push(current);
          current = '';
        }
        // Break overly long token cleanly if it exceeds maxWidth by itself
        if (measureText(word, fontSize, font) > maxWidth) {
          let chunk = '';
          for (let i = 0; i < word.length; i += 1) {
            const nextChunk = chunk + word[i];
            if (chunk && measureText(nextChunk, fontSize, font) > maxWidth) {
              lines.push(chunk);
              chunk = word[i];
            } else {
              chunk = nextChunk;
            }
          }
          current = chunk;
        } else {
          current = word;
        }
      }
    }
    if (current) lines.push(current);
  }
  return lines.length > 0 ? lines : [''];
}

function fmtCellValue(val: unknown): string {
  if (val === null || val === undefined || val === '') return '-';
  if (typeof val === 'number') {
    if (Number.isInteger(val)) return val.toLocaleString('en-US');
    return val.toLocaleString('en-US', { maximumFractionDigits: 2 });
  }
  return sanitizePdfText(val);
}

function stripInlineMarkdown(s: string): string {
  return s
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\*([^*\n]+)\*/g, '$1');
}

function fmtTimestamp(): string {
  return `${new Date().toISOString().replace('T', ' ').slice(0, 16)} UTC`;
}

class PdfDoc {
  readonly width: number;
  readonly height: number;
  readonly margin = 44;
  readonly footerGap = 28;
  private pages: string[][] = [];
  private cursorY = 0;
  private footerLeft: string;

  constructor(landscape = false, footerLeft = 'Generated Report') {
    this.width = landscape ? 792 : 612;
    this.height = landscape ? 612 : 792;
    this.footerLeft = sanitizePdfText(footerLeft);
    this.newPage();
  }

  get contentWidth(): number {
    return this.width - this.margin * 2;
  }

  get bottomLimit(): number {
    return this.margin + this.footerGap;
  }

  get y(): number {
    return this.cursorY;
  }

  private current(): string[] {
    return this.pages[this.pages.length - 1];
  }

  newPage(): void {
    this.pages.push([]);
    this.cursorY = this.height - this.margin;
  }

  ensureSpace(needed: number): boolean {
    if (this.cursorY - needed < this.bottomLimit) {
      this.newPage();
      return true;
    }
    return false;
  }

  gap(pts: number): void {
    this.cursorY -= pts;
  }

  rectFill(x: number, y: number, w: number, h: number, r: number, g: number, b: number): void {
    this.current().push(`${r.toFixed(3)} ${g.toFixed(3)} ${b.toFixed(3)} rg ${x.toFixed(2)} ${y.toFixed(2)} ${w.toFixed(2)} ${h.toFixed(2)} re f`);
  }

  rectStroke(x: number, y: number, w: number, h: number, r: number, g: number, b: number, lw = 0.6): void {
    this.current().push(
      `${lw.toFixed(2)} w ${r.toFixed(3)} ${g.toFixed(3)} ${b.toFixed(3)} RG ${x.toFixed(2)} ${y.toFixed(2)} ${w.toFixed(2)} ${h.toFixed(2)} re S`,
    );
  }

  hLine(y: number, r = 0.84, g = 0.86, b = 0.89, lw = 0.6, x1?: number, x2?: number): void {
    const startX = x1 ?? this.margin;
    const endX = x2 ?? this.width - this.margin;
    this.current().push(
      `${lw.toFixed(2)} w ${r.toFixed(3)} ${g.toFixed(3)} ${b.toFixed(3)} RG ${startX.toFixed(2)} ${y.toFixed(2)} m ${endX.toFixed(2)} ${y.toFixed(2)} l S`,
    );
  }

  drawText(
    raw: string,
    x: number,
    y: number,
    opts?: { font?: FontKey; size?: number; rgb?: [number, number, number] },
  ): void {
    const font = opts?.font ?? 'F1';
    const size = opts?.size ?? 9.5;
    const [r, g, b] = opts?.rgb ?? [0.11, 0.13, 0.15];
    const clean = sanitizePdfText(raw);
    if (!clean) return;
    this.current().push(
      `BT /${font} ${size.toFixed(1)} Tf ${r.toFixed(3)} ${g.toFixed(3)} ${b.toFixed(3)} rg 1 0 0 1 ${x.toFixed(2)} ${y.toFixed(2)} Tm (${pdfEscape(clean)}) Tj ET`,
    );
  }

  paragraph(
    raw: string,
    opts?: {
      font?: FontKey;
      size?: number;
      lineHeight?: number;
      rgb?: [number, number, number];
      indent?: number;
      spaceAfter?: number;
    },
  ): void {
    const font = opts?.font ?? 'F1';
    const size = opts?.size ?? 9.5;
    const lh = opts?.lineHeight ?? size * 1.42;
    const indent = opts?.indent ?? 0;
    const lines = wrapText(raw, this.contentWidth - indent, size, font);
    for (const line of lines) {
      this.ensureSpace(lh + 2);
      if (line) {
        this.drawText(line, this.margin + indent, this.cursorY - size, {
          font,
          size,
          rgb: opts?.rgb,
        });
      }
      this.cursorY -= lh;
    }
    if (opts?.spaceAfter) this.cursorY -= opts.spaceAfter;
  }

  sectionHeading(title: string): void {
    this.ensureSpace(26);
    this.gap(8);
    this.drawText(title.toUpperCase(), this.margin, this.cursorY - 8, {
      font: 'F2',
      size: 7.5,
      rgb: [0.37, 0.42, 0.49],
    });
    this.cursorY -= 12;
    this.hLine(this.cursorY, 0.86, 0.88, 0.90, 0.7);
    this.cursorY -= 8;
  }

  boxedCallout(
    headerLeft: string,
    headerRight: string,
    body: string,
    opts?: { mono?: boolean; accentBar?: boolean },
  ): void {
    const bodyFont: FontKey = opts?.mono ? 'F3' : 'F1';
    const bodySize = opts?.mono ? 7.8 : 8.8;
    const lh = bodySize * 1.42;
    const padX = 11;
    const innerW = this.contentWidth - padX * 2 - (opts?.accentBar ? 3 : 0);
    const bodyLines = wrapText(body, innerW, bodySize, bodyFont);
    const headerH = headerLeft || headerRight ? 16 : 0;
    const maxLinesPerChunk = Math.max(4, Math.floor((this.height - this.margin * 2 - this.footerGap - 36) / lh));

    let offset = 0;
    while (offset < bodyLines.length) {
      const chunk = bodyLines.slice(offset, offset + maxLinesPerChunk);
      const isFirst = offset === 0;
      const boxH = (isFirst ? headerH : 0) + chunk.length * lh + 16;
      this.ensureSpace(Math.min(boxH, 120));
      const drawH = Math.min(boxH, this.cursorY - this.bottomLimit);
      const fitLines = Math.max(
        1,
        Math.min(chunk.length, Math.floor((drawH - (isFirst ? headerH : 0) - 16) / lh)),
      );
      const slice = bodyLines.slice(offset, offset + fitLines);
      const actualH = (isFirst ? headerH : 0) + slice.length * lh + 14;
      const topY = this.cursorY;
      const bottomY = topY - actualH;

      this.rectFill(this.margin, bottomY, this.contentWidth, actualH, 0.973, 0.976, 0.984);
      this.rectStroke(this.margin, bottomY, this.contentWidth, actualH, 0.85, 0.87, 0.90, 0.6);
      if (opts?.accentBar) {
        this.rectFill(this.margin, bottomY, 2.5, actualH, 0.11, 0.13, 0.15);
      }

      let ty = topY - 12;
      const textX = this.margin + padX + (opts?.accentBar ? 2 : 0);
      if (isFirst && headerH > 0) {
        this.drawText(headerLeft, textX, ty, { font: 'F2', size: 8.2, rgb: [0.11, 0.13, 0.15] });
        if (headerRight) {
          const rw = measureText(sanitizePdfText(headerRight), 7.6, 'F1');
          this.drawText(headerRight, this.width - this.margin - padX - rw, ty, {
            font: 'F1',
            size: 7.6,
            rgb: [0.37, 0.42, 0.49],
          });
        }
        ty -= headerH;
      }
      for (const line of slice) {
        if (line) {
          this.drawText(line, textX, ty, {
            font: bodyFont,
            size: bodySize,
            rgb: [0.18, 0.21, 0.24],
          });
        }
        ty -= lh;
      }
      this.cursorY = bottomY - 8;
      offset += fitLines;
    }
  }

  table(columns: string[], rows: Array<Record<string, unknown>>, maxRows = 250): void {
    if (columns.length === 0) return;
    const totalW = this.contentWidth;
    const colWeights = columns.map((c) => {
      let maxLen = Math.max(8, c.length);
      for (const r of rows.slice(0, 40)) {
        maxLen = Math.max(maxLen, Math.min(34, fmtCellValue(r[c]).length));
      }
      return Math.max(8, maxLen);
    });
    const weightSum = colWeights.reduce((a, b) => a + b, 0) || 1;
    const colWidths = colWeights.map((w) => (w / weightSum) * totalW);
    const fontSize = columns.length >= 7 ? 7.2 : columns.length >= 5 ? 7.8 : 8.4;
    const lh = fontSize * 1.32;
    const padX = 5;
    const padY = 4;

    const drawHeader = () => {
      const hHeight = fontSize + padY * 2 + 2;
      const topY = this.cursorY;
      this.rectFill(this.margin, topY - hHeight, totalW, hHeight, 0.945, 0.953, 0.965);
      this.rectStroke(this.margin, topY - hHeight, totalW, hHeight, 0.84, 0.86, 0.89, 0.5);
      let x = this.margin;
      for (let i = 0; i < columns.length; i += 1) {
        const hdrLines = wrapText(columns[i], Math.max(18, colWidths[i] - padX * 2), fontSize, 'F2');
        this.drawText(hdrLines[0] || '', x + padX, topY - padY - fontSize, {
          font: 'F2',
          size: fontSize,
          rgb: [0.22, 0.26, 0.31],
        });
        x += colWidths[i];
      }
      this.cursorY = topY - hHeight;
    };

    this.ensureSpace(44);
    drawHeader();

    const limitedRows = rows.slice(0, maxRows);
    for (let rIdx = 0; rIdx < limitedRows.length; rIdx += 1) {
      const row = limitedRows[rIdx];
      const cellLines = columns.map((c, cIdx) =>
        wrapText(fmtCellValue(row[c]), Math.max(18, colWidths[cIdx] - padX * 2), fontSize, 'F1').slice(0, 3),
      );
      const maxLines = Math.max(1, ...cellLines.map((l) => l.length));
      const rowH = maxLines * lh + padY * 2;
      if (this.cursorY - rowH < this.bottomLimit) {
        this.newPage();
        drawHeader();
      }
      const topY = this.cursorY;
      if (rIdx % 2 === 1) {
        this.rectFill(this.margin, topY - rowH, totalW, rowH, 0.985, 0.988, 0.992);
      }
      let x = this.margin;
      for (let cIdx = 0; cIdx < columns.length; cIdx += 1) {
        const lines = cellLines[cIdx];
        for (let lIdx = 0; lIdx < lines.length; lIdx += 1) {
          if (lines[lIdx]) {
            this.drawText(lines[lIdx], x + padX, topY - padY - fontSize - lIdx * lh, {
              font: 'F1',
              size: fontSize,
              rgb: [0.16, 0.19, 0.23],
            });
          }
        }
        x += colWidths[cIdx];
      }
      this.cursorY = topY - rowH;
      this.hLine(this.cursorY, 0.90, 0.92, 0.94, 0.45);
    }

    if (rows.length > maxRows) {
      this.gap(6);
      this.paragraph(`Showing first ${maxRows} of ${rows.length} rows. Use Export CSV for full raw dataset.`, {
        size: 7.8,
        rgb: [0.42, 0.47, 0.54],
      });
    }
    this.gap(8);
  }

  toBytes(): Uint8Array {
    const totalPages = this.pages.length;
    const footerY = this.margin - 6;
    const ts = fmtTimestamp();

    for (let i = 0; i < totalPages; i += 1) {
      const cmds = this.pages[i];
      cmds.push(
        `0.50 w 0.860 0.880 0.900 RG ${this.margin.toFixed(2)} ${(footerY + 12).toFixed(2)} m ${(this.width - this.margin).toFixed(2)} ${(footerY + 12).toFixed(2)} l S`,
      );
      const leftText = `${this.footerLeft} | ${ts}`;
      cmds.push(
        `BT /F1 7.2 Tf 0.450 0.500 0.570 rg 1 0 0 1 ${this.margin.toFixed(2)} ${footerY.toFixed(2)} Tm (${pdfEscape(leftText)}) Tj ET`,
      );
      const rightText = `Page ${i + 1} of ${totalPages}`;
      const rw = measureText(rightText, 7.2, 'F1');
      cmds.push(
        `BT /F1 7.2 Tf 0.450 0.500 0.570 rg 1 0 0 1 ${(this.width - this.margin - rw).toFixed(2)} ${footerY.toFixed(2)} Tm (${pdfEscape(rightText)}) Tj ET`,
      );
    }

    // Object numbering:
    // 1: Catalog, 2: Pages, 3: F1 Helvetica, 4: F2 Helvetica-Bold, 5: F3 Courier
    // Then pairs of (Page, ContentStream) starting at object 6
    const objects: string[] = [];
    const pageObjIds: number[] = [];

    objects.push(''); // 1 placeholder (Catalog)
    objects.push(''); // 2 placeholder (Pages)
    objects.push('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>');
    objects.push('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>');
    objects.push('<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>');

    for (let i = 0; i < totalPages; i += 1) {
      const pageId = objects.length + 1;
      const contentId = pageId + 1;
      const streamBody = this.pages[i].join('\n');
      const streamLen = enc.encode(streamBody).length;
      pageObjIds.push(pageId);
      objects.push(
        `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${this.width} ${this.height}] /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> /Contents ${contentId} 0 R >>`,
      );
      objects.push(`<< /Length ${streamLen} >>\nstream\n${streamBody}\nendstream`);
    }

    objects[0] = '<< /Type /Catalog /Pages 2 0 R >>';
    objects[1] = `<< /Type /Pages /Kids [${pageObjIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${totalPages} >>`;

    const chunks: Uint8Array[] = [];
    const offsets: number[] = [0];
    let pos = 0;

    const pushStr = (s: string) => {
      const b = enc.encode(s);
      chunks.push(b);
      pos += b.length;
    };

    pushStr('%PDF-1.4\n%\xE2\xE3\xCF\xD3\n');
    for (let i = 0; i < objects.length; i += 1) {
      offsets.push(pos);
      pushStr(`${i + 1} 0 obj\n${objects[i]}\nendobj\n`);
    }

    const xrefPos = pos;
    pushStr(`xref\n0 ${objects.length + 1}\n`);
    pushStr('0000000000 65535 f \n');
    for (let i = 1; i <= objects.length; i += 1) {
      pushStr(`${String(offsets[i]).padStart(10, '0')} 00000 n \n`);
    }
    pushStr(
      `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`,
    );

    const out = new Uint8Array(pos);
    let cursor = 0;
    for (const c of chunks) {
      out.set(c, cursor);
      cursor += c.length;
    }
    return out;
  }
}

export function buildTablePdfBytes(opts: TablePdfOptions): Uint8Array {
  const landscape = opts.columns.length >= 6;
  const doc = new PdfDoc(landscape, opts.title || 'Data Export');
  doc.paragraph(opts.title || 'Exported Table', {
    font: 'F2',
    size: 16,
    lineHeight: 20,
    rgb: [0.09, 0.11, 0.13],
  });
  const sub = opts.subtitle || `${opts.rows.length} ${opts.rows.length === 1 ? 'row' : 'rows'} | ${opts.columns.length} columns`;
  doc.paragraph(sub, { size: 9, rgb: [0.37, 0.42, 0.49], spaceAfter: 8 });
  doc.hLine(doc.y, 0.11, 0.13, 0.15, 1.0);
  doc.gap(12);
  doc.table(opts.columns, opts.rows);
  return doc.toBytes();
}

export function buildThreadTurnPdfBytes(opts: ThreadTurnPdfOptions): Uint8Array {
  const doc = new PdfDoc(false, `${opts.appTitle || 'Analysis'} Brief`);
  doc.paragraph(opts.appTitle || 'Analysis Report', {
    font: 'F2',
    size: 10,
    rgb: [0.37, 0.42, 0.49],
    spaceAfter: 2,
  });
  doc.paragraph(opts.threadTitle || 'Grounded Analysis Brief', {
    font: 'F2',
    size: 16,
    lineHeight: 21,
    rgb: [0.09, 0.11, 0.13],
    spaceAfter: 6,
  });
  doc.hLine(doc.y, 0.11, 0.13, 0.15, 1.0);
  doc.gap(8);

  doc.sectionHeading('Question');
  doc.paragraph(opts.prompt, { font: 'F2', size: 10, lineHeight: 14, spaceAfter: 6 });

  doc.sectionHeading('Answer');
  const lines = sanitizePdfText(opts.response || '').split('\n');
  let i = 0;
  while (i < lines.length) {
    const trimmed = lines[i].trim();
    if (!trimmed) {
      doc.gap(4);
      i += 1;
      continue;
    }
    const hMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (hMatch) {
      doc.gap(3);
      doc.paragraph(stripInlineMarkdown(hMatch[2]), {
        font: 'F2',
        size: hMatch[1].length <= 2 ? 10.5 : 9.8,
        lineHeight: 14,
        spaceAfter: 2,
      });
      i += 1;
      continue;
    }
    // Simple GFM pipe table support inside markdown answer
    if (
      trimmed.includes('|') &&
      i + 1 < lines.length &&
      /^\|?[\s:|-]+\|?$/.test(lines[i + 1].trim()) &&
      lines[i + 1].includes('-')
    ) {
      const parseRow = (l: string) =>
        l
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((c) => stripInlineMarkdown(c.trim()));
      const headers = parseRow(trimmed);
      i += 2;
      const body: Array<Record<string, unknown>> = [];
      while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim()) {
        const vals = parseRow(lines[i]);
        const row: Record<string, unknown> = {};
        headers.forEach((h, idx) => {
          row[h] = vals[idx] ?? '';
        });
        body.push(row);
        i += 1;
      }
      doc.gap(4);
      doc.table(headers, body, 60);
      continue;
    }
    if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
      doc.paragraph(`- ${stripInlineMarkdown(trimmed.replace(/^([-*]|\d+\.)\s+/, ''))}`, {
        size: 9.2,
        lineHeight: 13.2,
        indent: 10,
        spaceAfter: 2,
      });
      i += 1;
      continue;
    }
    doc.paragraph(stripInlineMarkdown(trimmed), {
      size: 9.4,
      lineHeight: 13.6,
      spaceAfter: 3,
    });
    i += 1;
  }

  const tables = opts.tables || [];
  if (tables.length > 0) {
    doc.sectionHeading(`Data Tables (${tables.length})`);
    for (const tbl of tables) {
      doc.paragraph(`${tbl.title} (${tbl.rows.length} ${tbl.rows.length === 1 ? 'row' : 'rows'})`, {
        font: 'F2',
        size: 9,
        spaceAfter: 4,
      });
      doc.table(tbl.columns, tbl.rows, 60);
    }
  }

  const citations = opts.citations || [];
  if (citations.length > 0) {
    doc.sectionHeading(`Source Citations (${citations.length})`);
    for (const cite of citations) {
      doc.boxedCallout(
        `${cite.citation_key} ${cite.filename}`,
        cite.section,
        cite.excerpt,
        { accentBar: true },
      );
    }
  }

  const sqlQueries = opts.sqlQueries || [];
  if (sqlQueries.length > 0) {
    doc.sectionHeading(`Executed SQL (${sqlQueries.length})`);
    for (let sIdx = 0; sIdx < sqlQueries.length; sIdx += 1) {
      doc.boxedCallout(`Query #${sIdx + 1}`, 'Read-only SQL', sqlQueries[sIdx], { mono: true });
    }
  }

  const trace = opts.toolTrace || [];
  if (trace.length > 0) {
    doc.sectionHeading(`Tool Trace (${trace.length} steps)`);
    doc.table(
      ['Step', 'Tool', 'Status', 'Duration', 'Summary'],
      trace.map((st) => ({
        Step: st.step,
        Tool: st.tool,
        Status: st.status,
        Duration: `${st.duration_ms} ms`,
        Summary: st.summary,
      })),
      40,
    );
  }

  return doc.toBytes();
}

export function buildCaseBriefPdfBytes(opts: CaseBriefPdfOptions): Uint8Array {
  const doc = new PdfDoc(false, opts.footerMeta || `${opts.appTitle} | Audit Brief`);
  doc.paragraph(opts.appTitle, {
    font: 'F2',
    size: 9.5,
    rgb: [0.37, 0.42, 0.49],
    spaceAfter: 3,
  });
  doc.paragraph(`${opts.caseId}  |  ${opts.statusLabel}`, {
    font: 'F2',
    size: 16,
    lineHeight: 21,
    rgb: [0.09, 0.11, 0.13],
    spaceAfter: 3,
  });
  doc.paragraph(opts.subtitle, { font: 'F2', size: 10, rgb: [0.22, 0.25, 0.29], spaceAfter: 2 });
  doc.paragraph(opts.summary, { size: 9.2, rgb: [0.37, 0.42, 0.49], spaceAfter: 8 });
  doc.hLine(doc.y, 0.11, 0.13, 0.15, 1.0);
  doc.gap(8);

  if (opts.numbers.length > 0) {
    doc.sectionHeading('Key Figures');
    const count = opts.numbers.length;
    const gap = 8;
    const boxW = (doc.contentWidth - gap * (count - 1)) / count;
    const boxH = 54;
    doc.ensureSpace(boxH + 8);
    const topY = doc.y;
    for (let i = 0; i < count; i += 1) {
      const n = opts.numbers[i];
      const bx = doc.margin + i * (boxW + gap);
      doc.rectFill(bx, topY - boxH, boxW, boxH, 0.973, 0.976, 0.984);
      doc.rectStroke(bx, topY - boxH, boxW, boxH, 0.85, 0.87, 0.90, 0.6);
      doc.drawText(sanitizePdfText(n.label), bx + 9, topY - 14, {
        font: 'F1',
        size: 7.6,
        rgb: [0.37, 0.42, 0.49],
      });
      doc.drawText(sanitizePdfText(n.value), bx + 9, topY - 31, {
        font: 'F2',
        size: 12,
        rgb: [0.09, 0.11, 0.13],
      });
      doc.drawText(sanitizePdfText(n.sub), bx + 9, topY - 45, {
        font: 'F1',
        size: 7.2,
        rgb: [0.42, 0.47, 0.54],
      });
    }
    doc.gap(boxH + 10);
  }

  if (opts.policy) {
    doc.sectionHeading('Policy Citation');
    doc.boxedCallout(opts.policy.filename, opts.policy.section, `"${opts.policy.quote}"`, {
      accentBar: true,
    });
  }

  if (opts.draftText) {
    doc.sectionHeading(opts.draftTitle || 'Prepared Draft');
    doc.boxedCallout('', '', opts.draftText);
  }

  if (opts.checks && opts.checks.length > 0) {
    doc.sectionHeading('Verification Checks');
    for (const ck of opts.checks) {
      doc.paragraph(`- ${ck.label}`, { size: 9, lineHeight: 13, indent: 8, spaceAfter: 2 });
    }
  }

  return doc.toBytes();
}

export function downloadPdfBytes(bytes: Uint8Array, filename: string): void {
  const safeName = filename.endsWith('.pdf') ? filename : `${filename}.pdf`;
  const blob = new Blob([bytes.slice()], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = safeName;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
