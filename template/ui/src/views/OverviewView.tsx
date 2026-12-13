import React from 'react';
import { DataTable } from '../components/DataTable';
import { TrendChart } from '../components/TrendChart';
import type { AgentStateResponse, DomainRecord } from '../lib/api';

interface OverviewViewProps {
  state: AgentStateResponse;
  searchQuery: string;
  busyRecordId: string | null;
  onAction: (action: string, record: DomainRecord) => void;
  onBriefAssistant: (record: DomainRecord) => void;
}

const TONE_PILL: Record<string, string> = {
  ok: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  warning: 'bg-amber-50 text-amber-800 border-amber-200/80',
  danger: 'bg-rose-50 text-rose-700 border-rose-200/80',
  neutral: 'bg-slate-100 text-slate-700 border-slate-200/80',
};

export const OverviewView: React.FC<OverviewViewProps> = ({
  state,
  searchQuery,
  busyRecordId,
  onAction,
  onBriefAssistant,
}) => {
  return (
    <div className="space-y-6">
      <section className="grid grid-cols-1 md:grid-cols-3 gap-4" aria-label="Key Metrics">
        {state.kpis.map((kpi) => (
          <div key={kpi.id} className="p-5 rounded-2xl border border-slate-200/90 bg-white shadow-sm">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              {kpi.label}
            </div>
            <div className="mt-2 flex items-baseline justify-between gap-2">
              <span className="text-2xl font-bold text-slate-900 tracking-tight font-mono tabular-nums">
                {kpi.value}
              </span>
              <span
                className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                  TONE_PILL[kpi.tone] || TONE_PILL.neutral
                }`}
              >
                {kpi.delta}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-slate-500">{kpi.subtitle}</p>
          </div>
        ))}
      </section>

      <TrendChart points={state.trend_series} />

      <DataTable
        records={state.records}
        searchQuery={searchQuery}
        mode={state.agent.mode}
        busyRecordId={busyRecordId}
        onAction={onAction}
        onBriefAssistant={onBriefAssistant}
      />

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl border border-slate-200/90 bg-white p-6">
          <h3 className="text-sm font-semibold text-slate-900">Pipeline &amp; Rule Breakdown</h3>
          <p className="text-xs text-slate-500 mb-4">
            Deterministic compliance share grouped by operational category.
          </p>
          <div className="space-y-3.5">
            {state.rule_breakdown.map((item) => (
              <div key={item.category} className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-800">{item.category}</span>
                  <span className="font-mono text-slate-500">
                    {item.total - item.flagged}/{item.total} healthy ({item.healthy_pct.toFixed(0)}%)
                  </span>
                </div>
                <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-indigo-600 transition-all"
                    style={{ width: `${Math.max(0, Math.min(100, item.healthy_pct))}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200/90 bg-white p-6">
          <h3 className="text-sm font-semibold text-slate-900">Live Activity &amp; Audit Stream</h3>
          <p className="text-xs text-slate-500 mb-4">
            Immutable log of deterministic sweeps, policy blocks, and operator approvals.
          </p>
          <div className="space-y-3 max-h-60 overflow-y-auto pr-1">
            {state.audit_log.length === 0 ? (
              <p className="text-xs text-slate-500">No audit entries recorded yet.</p>
            ) : (
              state.audit_log.map((entry) => (
                <div
                  key={entry.id}
                  className="flex items-start justify-between gap-3 border-b border-slate-100 pb-2.5 last:border-none last:pb-0 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] font-semibold text-slate-900">
                        {entry.record_id}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-medium text-slate-700">
                        {entry.action}
                      </span>
                      <span className="text-[11px] text-slate-400">({entry.status})</span>
                    </div>
                    <p className="text-slate-600 mt-0.5">{entry.note}</p>
                  </div>
                  <span className="font-mono text-[10px] text-slate-400 shrink-0">
                    {entry.created_at.replace('T', ' ').replace('Z', '')}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </section>
    </div>
  );
};
