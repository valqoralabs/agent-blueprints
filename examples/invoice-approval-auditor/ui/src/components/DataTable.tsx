import React, { useMemo, useState } from 'react';
import { MessageSquarePlus } from 'lucide-react';
import type { DomainRecord } from '../lib/api';

interface DataTableProps {
  records: DomainRecord[];
  searchQuery: string;
  mode: 'read-only' | 'hitl-approval' | 'autonomous';
  busyRecordId: string | null;
  onAction: (action: string, record: DomainRecord) => void;
  onBriefAssistant: (record: DomainRecord) => void;
}

type StatusFilter = 'all' | 'flagged' | 'approved';

const STATUS_BADGE: Record<string, string> = {
  flagged: 'bg-amber-50 text-amber-800 border-amber-200/80',
  escalated: 'bg-rose-50 text-rose-700 border-rose-200/80',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  resolved: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  rejected: 'bg-rose-50 text-rose-700 border-rose-200/80',
  open: 'bg-slate-100 text-slate-700 border-slate-200',
};

export const DataTable: React.FC<DataTableProps> = ({
  records,
  searchQuery,
  mode,
  busyRecordId,
  onAction,
  onBriefAssistant,
}) => {
  const [filter, setFilter] = useState<StatusFilter>('all');

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return records.filter((rec) => {
      const st = rec.status.toLowerCase();
      if (filter === 'flagged' && st !== 'flagged' && st !== 'escalated') return false;
      if (filter === 'approved' && st !== 'approved' && st !== 'resolved') return false;
      if (!q) return true;
      return (
        rec.id.toLowerCase().includes(q) ||
        rec.title.toLowerCase().includes(q) ||
        rec.category.toLowerCase().includes(q) ||
        rec.owner.toLowerCase().includes(q)
      );
    });
  }, [records, filter, searchQuery]);

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white overflow-hidden">
      <div className="px-6 py-4 border-b border-slate-200/80 flex flex-wrap items-center justify-between gap-3 bg-[#FAFAFA]">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Operational Queue &amp; Rule Evaluations</h2>
          <p className="text-xs text-slate-500">
            Deterministic thresholds evaluated at zero LLM cost with audited operator actions.
          </p>
        </div>

        <div className="flex items-center gap-1.5">
          {(['all', 'flagged', 'approved'] as StatusFilter[]).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setFilter(tab)}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
                filter === tab
                  ? 'bg-slate-900 text-white'
                  : 'bg-white border border-slate-200 text-slate-600 hover:text-slate-900'
              }`}
            >
              {tab === 'all' ? 'All' : tab === 'flagged' ? 'Needs Review' : 'Approved'}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200/80 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <th className="py-3 px-6">ID</th>
              <th className="py-3 px-4">Record</th>
              <th className="py-3 px-4">Category</th>
              <th className="py-3 px-4">Status</th>
              <th className="py-3 px-4 text-right">Metric / Threshold</th>
              <th className="py-3 px-4">Owner</th>
              <th className="py-3 px-6 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-xs">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-10 text-center text-slate-500">
                  No records match the current filter.
                </td>
              </tr>
            ) : (
              filtered.map((rec) => {
                const badgeClass = STATUS_BADGE[rec.status.toLowerCase()] || STATUS_BADGE.open;
                const isBusy = busyRecordId === rec.id;
                const canMutate = mode !== 'read-only';
                return (
                  <tr key={rec.id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="py-3.5 px-6 font-mono text-xs font-medium text-slate-900 whitespace-nowrap">
                      {rec.id}
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="font-medium text-slate-900">{rec.title}</div>
                      <div className="text-[11px] text-slate-500 line-clamp-1">
                        {rec.rule_detail || rec.summary}
                      </div>
                    </td>
                    <td className="py-3.5 px-4 text-slate-600">{rec.category}</td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${badgeClass}`}
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-current" />
                        {rec.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono tabular-nums whitespace-nowrap">
                      <span className="font-semibold text-slate-900">{rec.metric_value.toFixed(1)}</span>
                      <span className="text-slate-400"> / {rec.threshold.toFixed(1)}</span>
                    </td>
                    <td className="py-3.5 px-4 text-slate-500 font-mono text-[11px]">{rec.owner}</td>
                    <td className="py-3.5 px-6 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => onBriefAssistant(rec)}
                          className="inline-flex items-center gap-1 text-indigo-600 bg-indigo-50/80 hover:bg-indigo-100 px-2.5 py-1 rounded-md text-[11px] font-medium"
                        >
                          <MessageSquarePlus className="w-3 h-3" />
                          Brief Assistant
                        </button>
                        {canMutate && rec.status.toLowerCase() !== 'approved' && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => onAction('approve', rec)}
                            className="px-2.5 py-1 rounded-md bg-slate-900 hover:bg-slate-800 text-white text-[11px] font-medium disabled:opacity-50"
                          >
                            {isBusy ? '...' : 'Approve'}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
};
