import React, { useState } from 'react';
import type { TrendPoint } from '../lib/api';

interface TrendChartProps {
  points: TrendPoint[];
  title?: string;
  subtitle?: string;
}

export const TrendChart: React.FC<TrendChartProps> = ({
  points,
  title = 'Policy Compliance Trend',
  subtitle = '6-month deterministic compliance rate (%) and open exception count',
}) => {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  if (!points || points.length === 0) {
    return (
      <section className="rounded-2xl border border-slate-200/90 bg-white p-6">
        <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
        <p className="text-xs text-slate-500 mt-1">No trend series available yet.</p>
      </section>
    );
  }

  const width = 680;
  const height = 210;
  const padLeft = 42;
  const padRight = 24;
  const padTop = 20;
  const padBottom = 32;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const minY = Math.max(0, Math.floor(Math.min(...points.map((p) => p.compliance_pct)) - 5));
  const maxY = 100;
  const spanY = Math.max(10, maxY - minY);

  const coords = points.map((p, idx) => {
    const x =
      points.length === 1
        ? padLeft + plotW / 2
        : padLeft + (idx / (points.length - 1)) * plotW;
    const y = padTop + ((maxY - p.compliance_pct) / spanY) * plotH;
    return { x, y, point: p };
  });

  const linePath = coords.map((c, idx) => `${idx === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(' ');
  const areaPath = `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padTop + plotH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padTop + plotH).toFixed(1)} Z`;

  const gridValues = [minY, Math.round((minY + maxY) / 2), maxY];
  const active = hoveredIdx !== null ? coords[hoveredIdx] : coords[coords.length - 1];

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white p-6">
      <div className="flex flex-wrap items-start justify-between gap-4 mb-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          <p className="text-xs text-slate-500">{subtitle}</p>
        </div>
        {active && (
          <div className="flex items-center gap-3 text-xs font-mono bg-slate-50 border border-slate-200/80 rounded-lg px-3 py-1.5">
            <span className="text-slate-500">{active.point.period}</span>
            <span className="font-semibold text-indigo-600">{active.point.compliance_pct.toFixed(1)}%</span>
            <span className="text-slate-500">{active.point.exceptions} exceptions</span>
          </div>
        )}
      </div>

      <div className="w-full overflow-hidden">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-52 overflow-visible" role="img" aria-label={title}>
          <defs>
            <linearGradient id="trendAreaFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#4f46e5" stopOpacity="0.16" />
              <stop offset="100%" stopColor="#4f46e5" stopOpacity="0.0" />
            </linearGradient>
          </defs>

          {gridValues.map((gv) => {
            const gy = padTop + ((maxY - gv) / spanY) * plotH;
            return (
              <g key={gv}>
                <line
                  x1={padLeft}
                  y1={gy}
                  x2={padLeft + plotW}
                  y2={gy}
                  stroke="#e2e8f0"
                  strokeDasharray="3 3"
                />
                <text
                  x={padLeft - 8}
                  y={gy + 4}
                  textAnchor="end"
                  className="fill-slate-400 text-[10px] font-mono"
                >
                  {gv}%
                </text>
              </g>
            );
          })}

          <path d={areaPath} fill="url(#trendAreaFill)" />
          <path d={linePath} fill="none" stroke="#4f46e5" strokeWidth="2.25" strokeLinecap="round" strokeLinejoin="round" />

          {coords.map((c, idx) => {
            const isHovered = hoveredIdx === idx;
            return (
              <g
                key={c.point.period}
                onMouseEnter={() => setHoveredIdx(idx)}
                onMouseLeave={() => setHoveredIdx(null)}
                className="cursor-pointer"
              >
                <circle
                  cx={c.x}
                  cy={c.y}
                  r={isHovered ? 5.5 : 3.5}
                  fill="#ffffff"
                  stroke="#4f46e5"
                  strokeWidth={isHovered ? 2.5 : 2}
                />
                <text
                  x={c.x}
                  y={padTop + plotH + 18}
                  textAnchor="middle"
                  className="fill-slate-500 text-[10px] font-mono"
                >
                  {c.point.period}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </section>
  );
};
