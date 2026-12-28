import React, { useMemo, useState } from 'react';
import type { AnswerTable } from '../lib/api';
import { buildTablePdfBytes, downloadPdfBytes } from '../lib/exportPdf';

interface DataTableInlineProps {
  table: AnswerTable;
}

export const DataTableInline: React.FC<DataTableInlineProps> = ({ table }) => {
  const [sortCol, setSortCol] = useState<string | null>(null);
  const [sortAsc, setSortAsc] = useState(true);

  const sortedRows = useMemo(() => {
    if (!sortCol) return table.rows;
    return [...table.rows].sort((a, b) => {
      const av = a[sortCol];
      const bv = b[sortCol];
      if (typeof av === 'number' && typeof bv === 'number') {
        return sortAsc ? av - bv : bv - av;
      }
      return sortAsc
        ? String(av ?? '').localeCompare(String(bv ?? ''))
        : String(bv ?? '').localeCompare(String(av ?? ''));
    });
  }, [table.rows, sortCol, sortAsc]);

  const exportCsv = () => {
    const esc = (v: unknown) => {
      const s = v === null || v === undefined ? '' : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const csv = [
      table.columns.map(esc).join(','),
      ...sortedRows.map((r) => table.columns.map((c) => esc(r[c])).join(',')),
    ].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${table.title.toLowerCase().replace(/[^a-z0-9]+/g, '_') || 'results'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportPdf = () => {
    const slug = table.title.toLowerCase().replace(/[^a-z0-9]+/g, '_') || 'results';
    downloadPdfBytes(
      buildTablePdfBytes({
        title: table.title,
        columns: table.columns,
        rows: sortedRows,
      }),
      `${slug}.pdf`,
    );
  };

  return (
    <div
      className="bp-radius border overflow-hidden"
      style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)' }}
    >
      <div
        className="px-3 py-1.5 border-b flex items-center justify-between gap-3"
        style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)' }}
      >
        <span
          className="text-[11px] font-semibold uppercase tracking-[0.04em]"
          style={{ color: 'var(--bp-ink-muted)' }}
        >
          {table.title} ({table.rows.length} {table.rows.length === 1 ? 'row' : 'rows'})
        </span>
        <div className="flex items-center gap-3 shrink-0">
          <button
            type="button"
            onClick={exportPdf}
            className="text-[11.5px] font-medium cursor-pointer bg-transparent border-0"
            style={{ color: 'var(--bp-accent)' }}
          >
            Export PDF
          </button>
          <button
            type="button"
            onClick={exportCsv}
            className="text-[11.5px] font-medium cursor-pointer bg-transparent border-0"
            style={{ color: 'var(--bp-accent)' }}
          >
            Export CSV
          </button>
        </div>
      </div>
      <div className="overflow-x-auto max-h-72">
        <table className="bp-table">
          <thead>
            <tr>
              {table.columns.map((col) => {
                const isNumCol = table.rows.some((r) => typeof r[col] === 'number');
                return (
                  <th
                    key={col}
                    className={`cursor-pointer select-none ${isNumCol ? 'text-right' : ''}`}
                    onClick={() => {
                      if (sortCol === col) setSortAsc((v) => !v);
                      else {
                        setSortCol(col);
                        setSortAsc(true);
                      }
                    }}
                  >
                    {col}
                    {sortCol === col ? (sortAsc ? ' ↑' : ' ↓') : ''}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sortedRows.slice(0, 50).map((row, idx) => (
              <tr key={idx}>
                {table.columns.map((col) => {
                  const val = row[col];
                  const isNum = typeof val === 'number';
                  return (
                    <td
                      key={col}
                      className={isNum ? 'bp-tabnum text-right' : ''}
                    >
                      {val === null || val === undefined
                        ? '—'
                        : isNum
                          ? Number.isInteger(val)
                            ? val.toLocaleString()
                            : val.toLocaleString(undefined, { maximumFractionDigits: 2 })
                          : String(val)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};
