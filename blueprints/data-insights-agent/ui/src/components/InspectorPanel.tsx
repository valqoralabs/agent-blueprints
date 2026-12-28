import React, { useMemo, useState } from 'react';
import { Check, ChevronLeft, ChevronRight, Copy } from 'lucide-react';
import type {
  AnswerChart,
  AnswerCitation,
  ToolTraceStep,
} from '../lib/api';

export type InspectorTab = 'tools' | 'chart' | 'citation' | 'sql';

interface InspectorPanelProps {
  activeTab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  toolTrace: ToolTraceStep[];
  charts: AnswerChart[];
  citations: AnswerCitation[];
  selectedCitationIdx: number;
  onSelectCitation: (idx: number) => void;
  sqlQueries: string[];
  activeTurnNumber?: number;
  activePrompt?: string;
  totalTurns?: number;
  onStepTurn?: (delta: -1 | 1) => void;
}

function formatChartValue(val: number): string {
  const abs = Math.abs(val);
  if (abs >= 1e9) return `${(val / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${(val / 1e6).toFixed(2)}M`;
  if (abs >= 1e4) return `${(val / 1e3).toFixed(1)}K`;
  return Number.isInteger(val)
    ? val.toLocaleString()
    : val.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function renderExcerptText(text: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    parts.push(
      <strong key={m.index} style={{ color: 'var(--bp-ink)', fontWeight: 600 }}>
        {m[0].slice(2, -2)}
      </strong>,
    );
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

const MonochromeChart: React.FC<{ chart: AnswerChart }> = ({ chart }) => {
  const yKey = chart.y_keys[0];
  const rows = chart.data.slice(0, 10);
  const maxVal = useMemo(() => {
    let m = 0;
    for (const r of rows) {
      const v = Number(r[yKey] ?? 0);
      if (v > m) m = v;
    }
    return m > 0 ? m : 1;
  }, [rows, yKey]);

  const rowH = 30;
  const height = Math.max(80, rows.length * rowH + 16);

  return (
    <div
      className="bp-radius border p-3"
      style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)' }}
    >
      <div className="flex items-center justify-between mb-2">
        <span
          className="text-[11px] font-semibold uppercase tracking-[0.04em]"
          style={{ color: 'var(--bp-ink-muted)' }}
        >
          {chart.title}
        </span>
        <span className="bp-mono text-[10.5px]" style={{ color: 'var(--bp-ink-subtle)' }}>
          {yKey}
        </span>
      </div>
      <svg viewBox={`0 0 430 ${height}`} className="w-full h-auto">
        {rows.map((r, i) => {
          const val = Number(r[yKey] ?? 0);
          const barW = Math.max(3, (Math.max(0, val) / maxVal) * 195);
          const y = 10 + i * rowH;
          const label = String(r[chart.x_key] ?? '');
          const shortLabel = label.length > 18 ? `${label.slice(0, 17)}…` : label;
          const fill =
            i === 0
              ? 'var(--bp-bar-primary)'
              : i < 3
                ? 'var(--bp-bar-secondary)'
                : 'var(--bp-bar-tertiary)';
          return (
            <g key={i}>
              <text x="0" y={y + 13} fontSize="11" fill="var(--bp-ink-2)">
                {shortLabel}
              </text>
              <rect x="132" y={y + 2} width={barW} height="14" rx="1" fill={fill} />
              <text
                x={132 + barW + 8}
                y={y + 13}
                fontSize="11"
                fontWeight="600"
                fill="var(--bp-ink)"
                className="bp-tabnum"
              >
                {formatChartValue(val)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};

export const InspectorPanel: React.FC<InspectorPanelProps> = ({
  activeTab,
  onTabChange,
  toolTrace,
  charts,
  citations,
  selectedCitationIdx,
  onSelectCitation,
  sqlQueries,
  activeTurnNumber,
  activePrompt,
  totalTurns = 0,
  onStepTurn,
}) => {
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);

  const copySql = async (sql: string, idx: number) => {
    try {
      await navigator.clipboard.writeText(sql);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx(null), 1500);
    } catch {
      // ignore clipboard errors
    }
  };

  const tabs: Array<{ id: InspectorTab; label: string }> = [
    { id: 'tools', label: toolTrace.length > 0 ? `Tools (${toolTrace.length})` : 'Tools' },
    { id: 'chart', label: 'Chart' },
    { id: 'citation', label: citations.length > 0 ? `Citation (${citations.length})` : 'Citation' },
    { id: 'sql', label: sqlQueries.length > 0 ? `SQL (${sqlQueries.length})` : 'SQL' },
  ];

  const activeCitation = citations[selectedCitationIdx] || citations[0];
  const canStepPrev = typeof activeTurnNumber === 'number' && activeTurnNumber > 1;
  const canStepNext = typeof activeTurnNumber === 'number' && activeTurnNumber < totalTurns;

  return (
    <aside
      className="flex flex-col h-full overflow-hidden"
      style={{ backgroundColor: 'var(--bp-surface)' }}
    >
      <div
        className="h-10 border-b flex items-stretch px-4 gap-4 overflow-x-auto shrink-0"
        style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface-alt)' }}
      >
        {tabs.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onTabChange(tab.id)}
              data-testid={`inspector-tab-${tab.id}`}
              className="text-[12px] whitespace-nowrap bg-transparent border-0 border-b-2 cursor-pointer px-0.5"
              style={{
                borderBottomColor: isActive ? 'var(--bp-ink)' : 'transparent',
                color: isActive ? 'var(--bp-ink)' : 'var(--bp-ink-muted)',
                fontWeight: isActive ? 600 : 400,
              }}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {typeof activeTurnNumber === 'number' && (
        <div
          data-testid="inspector-turn-context"
          className="px-4 py-2 border-b flex items-center justify-between gap-2 shrink-0"
          style={{
            borderColor: 'var(--bp-border)',
            backgroundColor: 'var(--bp-bg)',
          }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <span
              className="bp-mono text-[10.5px] font-semibold px-1.5 py-0.5 bp-radius border shrink-0"
              style={{
                borderColor: 'var(--bp-accent)',
                color: 'var(--bp-accent)',
                backgroundColor: 'var(--bp-surface-alt)',
              }}
            >
              Turn #{activeTurnNumber}
            </span>
            {activePrompt && (
              <span
                className="text-[11.5px] truncate"
                style={{ color: 'var(--bp-ink-2)' }}
                title={activePrompt}
              >
                {activePrompt}
              </span>
            )}
          </div>
          {totalTurns > 1 && onStepTurn && (
            <div className="flex items-center gap-1 shrink-0">
              <button
                type="button"
                data-testid="inspector-prev-turn"
                disabled={!canStepPrev}
                onClick={() => onStepTurn(-1)}
                title="Previous turn"
                className="w-6 h-6 flex items-center justify-center border bp-radius bg-transparent cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed"
                style={{
                  borderColor: 'var(--bp-border)',
                  color: 'var(--bp-ink-2)',
                }}
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                data-testid="inspector-next-turn"
                disabled={!canStepNext}
                onClick={() => onStepTurn(1)}
                title="Next turn"
                className="w-6 h-6 flex items-center justify-center border bp-radius bg-transparent cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed"
                style={{
                  borderColor: 'var(--bp-border)',
                  color: 'var(--bp-ink-2)',
                }}
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-5 space-y-5">
        {activeTab === 'tools' && (
          <div className="space-y-3">
            <div
              className="text-[10.5px] font-bold uppercase tracking-[0.06em]"
              style={{ color: 'var(--bp-ink-muted)' }}
            >
              Execution Tool Chain
            </div>
            {toolTrace.length === 0 ? (
              <p className="text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                Submit a question to inspect every tool invoked during the response.
              </p>
            ) : (
              <div className="space-y-2.5">
                {toolTrace.map((step) => (
                  <div
                    key={step.step}
                    className="bp-radius border p-3 space-y-1.5"
                    style={{
                      borderColor: 'var(--bp-border)',
                      backgroundColor: 'var(--bp-bg)',
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="bp-mono text-[12px] font-semibold truncate" style={{ color: 'var(--bp-ink)' }}>
                          {step.step}. {step.tool}
                        </span>
                        {step.status && (
                          <span
                            className="text-[10px] bp-mono px-1.5 py-0.5 bp-radius border shrink-0"
                            style={{
                              borderColor:
                                step.status === 'ERROR' || step.status === 'UNAVAILABLE'
                                  ? 'var(--bp-ink)'
                                  : 'var(--bp-border)',
                              color:
                                step.status === 'ERROR' || step.status === 'UNAVAILABLE'
                                  ? 'var(--bp-ink)'
                                  : 'var(--bp-ink-muted)',
                              backgroundColor: 'var(--bp-surface)',
                              fontWeight: step.status === 'ERROR' || step.status === 'UNAVAILABLE' ? 600 : 400,
                            }}
                          >
                            {step.status}
                          </span>
                        )}
                      </div>
                      <span className="bp-mono bp-tabnum text-[11px] shrink-0" style={{ color: 'var(--bp-ink-subtle)' }}>
                        {Math.round(step.duration_ms)} ms
                      </span>
                    </div>
                    <div className="text-[12px]" style={{ color: 'var(--bp-ink-2)' }}>
                      {step.summary}
                    </div>
                    <div
                      className="bp-mono text-[10.5px] p-2 bp-radius border overflow-x-auto"
                      style={{
                        borderColor: 'var(--bp-divider-soft)',
                        backgroundColor: 'var(--bp-code-bg)',
                        color: 'var(--bp-ink-muted)',
                      }}
                    >
                      {JSON.stringify(step.arguments, null, 2)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === 'chart' && (
          <div className="space-y-4">
            <div
              className="text-[10.5px] font-bold uppercase tracking-[0.06em]"
              style={{ color: 'var(--bp-ink-muted)' }}
            >
              Visual Evidence
            </div>
            {charts.length === 0 ? (
              <p className="text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                Charts appear automatically when a query returns numeric breakdowns by category or period.
              </p>
            ) : (
              charts.map((c, i) => <MonochromeChart key={i} chart={c} />)
            )}
          </div>
        )}

        {activeTab === 'citation' && (
          <div className="space-y-4">
            {citations.length === 0 ? (
              <p className="text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                No document citations were attached to the active response.
              </p>
            ) : (
              <>
                {citations.length > 1 && (
                  <div className="flex flex-wrap gap-1.5">
                    {citations.map((c, idx) => (
                      <button
                        key={c.doc_id + idx}
                        type="button"
                        onClick={() => onSelectCitation(idx)}
                        className="bp-btn bp-mono text-[11px]"
                        style={{
                          borderColor:
                            idx === selectedCitationIdx ? 'var(--bp-accent)' : 'var(--bp-border)',
                          color:
                            idx === selectedCitationIdx ? 'var(--bp-accent)' : 'var(--bp-ink-muted)',
                        }}
                      >
                        {c.citation_key}
                      </button>
                    ))}
                  </div>
                )}
                {activeCitation && (
                  <>
                    <div>
                      <div
                        className="text-[10.5px] font-bold uppercase tracking-[0.06em] mb-1"
                        style={{ color: 'var(--bp-ink-muted)' }}
                      >
                        Source Document
                      </div>
                      <div className="text-[13px] font-semibold" style={{ color: 'var(--bp-ink)' }}>
                        {activeCitation.filename}
                      </div>
                      <div className="text-[12px]" style={{ color: 'var(--bp-ink-muted)' }}>
                        {activeCitation.section}
                      </div>
                    </div>
                    <blockquote
                      className="border p-3.5 text-[12.5px] leading-[1.6] bp-radius"
                      style={{
                        backgroundColor: 'var(--bp-bg)',
                        borderColor: 'var(--bp-border)',
                        borderLeftWidth: '2px',
                        borderLeftColor: 'var(--bp-accent)',
                        color: 'var(--bp-ink-2)',
                      }}
                    >
                      “{renderExcerptText(activeCitation.excerpt)}”
                    </blockquote>
                  </>
                )}
              </>
            )}
          </div>
        )}

        {activeTab === 'sql' && (
          <div className="space-y-4">
            <div
              className="text-[10.5px] font-bold uppercase tracking-[0.06em]"
              style={{ color: 'var(--bp-ink-muted)' }}
            >
              Executed Queries · Read-Only
            </div>
            {sqlQueries.length === 0 ? (
              <p className="text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                No SQL queries were executed for the active response.
              </p>
            ) : (
              sqlQueries.map((sql, idx) => (
                <div
                  key={idx}
                  className="bp-radius border overflow-hidden"
                  style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)' }}
                >
                  <div
                    className="px-3 py-1.5 border-b flex items-center justify-between text-[11px]"
                    style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface-alt)' }}
                  >
                    <span className="bp-mono" style={{ color: 'var(--bp-ink-muted)' }}>
                      Query {idx + 1}
                    </span>
                    <button
                      type="button"
                      onClick={() => void copySql(sql, idx)}
                      className="inline-flex items-center gap-1 bg-transparent border-0 cursor-pointer text-[11px]"
                      style={{ color: 'var(--bp-accent)' }}
                    >
                      {copiedIdx === idx ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                      {copiedIdx === idx ? 'Copied' : 'Copy'}
                    </button>
                  </div>
                  <pre
                    className="p-3 bp-mono text-[11px] leading-[1.6] overflow-x-auto whitespace-pre-wrap"
                    style={{ color: 'var(--bp-ink-2)' }}
                  >
                    {sql}
                  </pre>
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
