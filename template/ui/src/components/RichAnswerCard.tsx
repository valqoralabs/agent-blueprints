import React, { useMemo, useState } from 'react';
import { BarChart3, ChevronDown, ChevronRight, Code2, Download, FileText, Table2 } from 'lucide-react';
import type { AnswerArtifacts, AnswerChart, AnswerCitation, AnswerTable } from '../lib/api';

interface RichAnswerCardProps {
  artifacts: AnswerArtifacts;
}

const CHART_COLORS = ['#4f46e5', '#0f766e'];

const MiniChart: React.FC<{ chart: AnswerChart }> = ({ chart }) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const w = 320;
  const h = 148;
  const padL = 34;
  const padR = 10;
  const padT = 12;
  const padB = 28;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  const yKeys = chart.y_keys.slice(0, 2);
  const maxVal = useMemo(() => {
    let m = 0;
    for (const row of chart.data) {
      for (const yk of yKeys) {
        const v = Number(row[yk] ?? 0);
        if (v > m) m = v;
      }
    }
    return m > 0 ? m * 1.15 : 1;
  }, [chart.data, yKeys]);

  const xStep = chart.data.length > 0 ? innerW / chart.data.length : innerW;

  const formatNum = (n: number) => {
    if (Math.abs(n) >= 1000) return `${(n / 1000).toFixed(1)}k`;
    return Number.isInteger(n) ? String(n) : n.toFixed(1);
  };

  return (
    <div className="rounded-xl border border-slate-200/80 bg-white p-2.5">
      <div className="flex items-center justify-between mb-1.5 px-0.5">
        <span className="inline-flex items-center gap-1.5 text-[10.5px] font-semibold text-slate-800">
          <BarChart3 className="w-3 h-3 text-indigo-600" />
          {chart.title}
        </span>
        <div className="flex items-center gap-2 text-[9.5px] text-slate-500">
          {yKeys.map((yk, i) => (
            <span key={yk} className="inline-flex items-center gap-1">
              <span
                className="w-2 h-2 rounded-sm inline-block"
                style={{ backgroundColor: CHART_COLORS[i % CHART_COLORS.length] }}
              />
              {yk}
            </span>
          ))}
        </div>
      </div>

      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-auto overflow-visible">
        {[0, 0.5, 1].map((frac) => {
          const y = padT + innerH * (1 - frac);
          return (
            <g key={frac}>
              <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="#e2e8f0" strokeDasharray="2 2" />
              <text x={padL - 5} y={y + 3} textAnchor="end" fontSize="8" fill="#64748b">
                {formatNum(maxVal * frac)}
              </text>
            </g>
          );
        })}

        {chart.type === 'bar'
          ? chart.data.map((row, idx) => {
              const barGroupW = Math.max(8, xStep * 0.72);
              const singleW = barGroupW / yKeys.length;
              const gx = padL + idx * xStep + (xStep - barGroupW) / 2;
              const label = String(row[chart.x_key] ?? '');
              return (
                <g
                  key={idx}
                  onMouseEnter={() => setHoverIdx(idx)}
                  onMouseLeave={() => setHoverIdx(null)}
                >
                  {yKeys.map((yk, ki) => {
                    const v = Number(row[yk] ?? 0);
                    const bh = Math.max(1, (Math.max(0, v) / maxVal) * innerH);
                    return (
                      <rect
                        key={yk}
                        x={gx + ki * singleW}
                        y={padT + innerH - bh}
                        width={Math.max(2, singleW - 1)}
                        height={bh}
                        rx="2"
                        fill={CHART_COLORS[ki % CHART_COLORS.length]}
                        opacity={hoverIdx === null || hoverIdx === idx ? 0.92 : 0.45}
                      />
                    );
                  })}
                  <text
                    x={padL + idx * xStep + xStep / 2}
                    y={h - 10}
                    textAnchor="middle"
                    fontSize="7.5"
                    fill="#64748b"
                  >
                    {label.length > 9 ? `${label.slice(0, 8)}…` : label}
                  </text>
                </g>
              );
            })
          : yKeys.map((yk, ki) => {
              const pts = chart.data.map((row, idx) => {
                const x =
                  chart.data.length === 1
                    ? padL + innerW / 2
                    : padL + (idx / (chart.data.length - 1)) * innerW;
                const v = Number(row[yk] ?? 0);
                const y = padT + innerH - (Math.max(0, v) / maxVal) * innerH;
                return { x, y, v, label: String(row[chart.x_key] ?? '') };
              });
              const d = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ');
              return (
                <g key={yk}>
                  <path d={d} fill="none" stroke={CHART_COLORS[ki % CHART_COLORS.length]} strokeWidth="2" />
                  {pts.map((p, idx) => (
                    <g
                      key={idx}
                      onMouseEnter={() => setHoverIdx(idx)}
                      onMouseLeave={() => setHoverIdx(null)}
                    >
                      <circle cx={p.x} cy={p.y} r={hoverIdx === idx ? 4 : 2.6} fill={CHART_COLORS[ki % CHART_COLORS.length]} />
                      {ki === 0 && (idx === 0 || idx === pts.length - 1 || pts.length <= 7) && (
                        <text x={p.x} y={h - 10} textAnchor="middle" fontSize="7.5" fill="#64748b">
                          {p.label.length > 9 ? `${p.label.slice(0, 8)}…` : p.label}
                        </text>
                      )}
                    </g>
                  ))}
                </g>
              );
            })}
      </svg>

      {hoverIdx !== null && chart.data[hoverIdx] && (
        <div className="mt-1 px-1 text-[10px] font-mono text-slate-600 flex flex-wrap gap-x-2">
          <span className="font-semibold text-slate-900">{String(chart.data[hoverIdx][chart.x_key] ?? '')}</span>
          {yKeys.map((yk) => (
            <span key={yk}>
              {yk}={formatNum(Number(chart.data[hoverIdx][yk] ?? 0))}
            </span>
          ))}
        </div>
      )}
    </div>
  );
};

const MiniTable: React.FC<{ table: AnswerTable }> = ({ table }) => {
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
    a.download = `${table.title.toLowerCase().replace(/[^a-z0-9]+/g, '_') || 'query_results'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="rounded-xl border border-slate-200/80 bg-white overflow-hidden">
      <div className="px-2.5 py-1.5 border-b border-slate-100 flex items-center justify-between bg-slate-50/70">
        <span className="inline-flex items-center gap-1.5 text-[10.5px] font-semibold text-slate-700">
          <Table2 className="w-3 h-3 text-slate-500" />
          {table.title} ({table.rows.length})
        </span>
        <button
          type="button"
          onClick={exportCsv}
          className="inline-flex items-center gap-1 text-[10px] font-medium text-indigo-600 hover:text-indigo-800"
        >
          <Download className="w-3 h-3" />
          CSV
        </button>
      </div>
      <div className="overflow-x-auto max-h-44">
        <table className="w-full text-[10.5px] text-left border-collapse">
          <thead className="bg-slate-50 sticky top-0">
            <tr>
              {table.columns.map((col) => (
                <th
                  key={col}
                  onClick={() => {
                    if (sortCol === col) setSortAsc((p) => !p);
                    else {
                      setSortCol(col);
                      setSortAsc(true);
                    }
                  }}
                  className="px-2 py-1.5 font-semibold text-slate-600 border-b border-slate-100 cursor-pointer whitespace-nowrap hover:text-slate-900"
                >
                  {col}
                  {sortCol === col ? (sortAsc ? ' ↑' : ' ↓') : ''}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {sortedRows.slice(0, 20).map((row, idx) => (
              <tr key={idx} className="hover:bg-slate-50/60">
                {table.columns.map((col) => (
                  <td key={col} className="px-2 py-1 text-slate-700 font-mono whitespace-nowrap">
                    {row[col] === null || row[col] === undefined ? '—' : String(row[col])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

const CitationList: React.FC<{ citations: AnswerCitation[] }> = ({ citations }) => {
  const [openKey, setOpenKey] = useState<string | null>(null);
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap gap-1.5">
        {citations.map((c) => {
          const active = openKey === c.citation_key;
          return (
            <button
              key={`${c.doc_id}-${c.citation_key}`}
              type="button"
              onClick={() => setOpenKey(active ? null : c.citation_key)}
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium border transition-colors ${
                active
                  ? 'bg-indigo-50 text-indigo-800 border-indigo-300'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
              }`}
            >
              <FileText className="w-2.5 h-2.5 text-indigo-500" />
              <span className="font-mono">{c.citation_key}</span>
              <span className="truncate max-w-[130px]">{c.filename}</span>
            </button>
          );
        })}
      </div>
      {openKey && (() => {
        const hit = citations.find((c) => c.citation_key === openKey);
        if (!hit) return null;
        return (
          <div className="rounded-lg border border-indigo-200/80 bg-indigo-50/40 p-2.5 text-[10.5px] text-slate-700 space-y-1">
            <div className="font-semibold text-indigo-900">
              {hit.citation_key} {hit.filename} · <span className="font-normal">{hit.section}</span>
            </div>
            <p className="leading-relaxed whitespace-pre-wrap">{hit.excerpt}</p>
          </div>
        );
      })()}
    </div>
  );
};

export const RichAnswerCard: React.FC<RichAnswerCardProps> = ({ artifacts }) => {
  const [sqlOpen, setSqlOpen] = useState(false);
  const hasContent =
    artifacts.charts.length > 0 ||
    artifacts.tables.length > 0 ||
    artifacts.citations.length > 0 ||
    artifacts.sql_queries.length > 0;
  if (!hasContent) return null;

  return (
    <div className="mt-2.5 space-y-2">
      {artifacts.charts.map((chart, i) => (
        <MiniChart key={`ch-${i}`} chart={chart} />
      ))}

      {artifacts.tables.map((table, i) => (
        <MiniTable key={`tb-${i}`} table={table} />
      ))}

      {artifacts.citations.length > 0 && <CitationList citations={artifacts.citations} />}

      {artifacts.sql_queries.length > 0 && (
        <div className="rounded-lg border border-slate-200/80 bg-white overflow-hidden">
          <button
            type="button"
            onClick={() => setSqlOpen((o) => !o)}
            className="w-full px-2.5 py-1.5 flex items-center justify-between text-[10.5px] font-medium text-slate-600 hover:bg-slate-50"
          >
            <span className="inline-flex items-center gap-1.5">
              <Code2 className="w-3 h-3 text-slate-500" />
              Inspect SQL &amp; Evidence ({artifacts.sql_queries.length})
            </span>
            {sqlOpen ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
          </button>
          {sqlOpen && (
            <div className="p-2 bg-slate-900 text-slate-100 font-mono text-[10px] space-y-1.5 overflow-x-auto">
              {artifacts.sql_queries.map((q, idx) => (
                <pre key={idx} className="whitespace-pre-wrap">
                  {q}
                </pre>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
