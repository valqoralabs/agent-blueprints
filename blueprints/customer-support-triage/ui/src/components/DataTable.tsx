import React, { useMemo, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import type { DomainRecord } from '../lib/api';

interface DataTableProps {
  records: DomainRecord[];
  searchQuery: string;
  selectedId: string | null;
  onSelect: (record: DomainRecord) => void;
}

type StatusFilter = 'all' | 'critical' | 'needs_review' | 'approved' | 'escalated';

const STATUS_BADGE: Record<string, string> = {
  flagged: 'bg-amber-50 text-amber-800 border-amber-200/80',
  escalated: 'bg-rose-50 text-rose-700 border-rose-200/80',
  revision_requested: 'bg-indigo-50 text-indigo-700 border-indigo-200/80',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  resolved: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  rejected: 'bg-slate-200 text-slate-700 border-slate-300',
  open: 'bg-slate-100 text-slate-700 border-slate-200',
};

const TIER_BADGE: Record<string, string> = {
  Enterprise: 'bg-slate-900 text-white',
  Growth: 'bg-slate-100 text-slate-700 border border-slate-200',
  Starter: 'bg-white text-slate-500 border border-slate-200',
};

const STATUS_LABEL: Record<string, string> = {
  revision_requested: 'revision',
  flagged: 'needs review',
};

export const DataTable: React.FC<DataTableProps> = ({
  records,
  searchQuery,
  selectedId,
  onSelect,
}) => {
  const [filter, setFilter] = useState<StatusFilter>('all');
  const [categoryFilter, setCategoryFilter] = useState<string>('All');

  const categories = useMemo(
    () => ['All', ...Array.from(new Set(records.map((r) => r.category))).sort()],
    [records],
  );

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return records.filter((rec) => {
      const st = rec.status.toLowerCase();
      if (filter === 'critical' && rec.severity !== 'critical') return false;
      if (filter === 'needs_review' && st !== 'flagged' && st !== 'open' && st !== 'revision_requested') return false;
      if (filter === 'approved' && st !== 'approved' && st !== 'resolved') return false;
      if (filter === 'escalated' && st !== 'escalated') return false;
      if (categoryFilter !== 'All' && rec.category !== categoryFilter) return false;
      if (!q) return true;
      return (
        rec.id.toLowerCase().includes(q) ||
        rec.title.toLowerCase().includes(q) ||
        rec.company.toLowerCase().includes(q) ||
        rec.customer_name.toLowerCase().includes(q) ||
        rec.category.toLowerCase().includes(q) ||
        rec.policy_ref.toLowerCase().includes(q)
      );
    });
  }, [records, filter, categoryFilter, searchQuery]);

  const urgencyColor = (score: number) => {
    if (score >= 70) return 'bg-rose-500';
    if (score >= 45) return 'bg-amber-500';
    return 'bg-emerald-500';
  };

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white overflow-hidden">
      <div className="px-6 py-4 border-b border-slate-200/80 flex flex-wrap items-center justify-between gap-3 bg-[#FAFAFA]">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Priority Triage Queue</h2>
          <p className="text-xs text-slate-500">
            Ranked by deterministic urgency score. Select any ticket to inspect findings and approve its reply.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-xs text-slate-700 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
          >
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat === 'All' ? 'All Categories' : cat}
              </option>
            ))}
          </select>

          <div className="flex items-center gap-1">
            {(
              [
                ['all', 'All'],
                ['critical', 'Critical'],
                ['needs_review', 'Pending'],
                ['escalated', 'Escalated'],
                ['approved', 'Approved'],
              ] as [StatusFilter, string][]
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setFilter(key)}
                className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                  filter === key
                    ? 'bg-slate-900 text-white'
                    : 'bg-white border border-slate-200 text-slate-600 hover:text-slate-900'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200/80 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <th className="py-3 px-6">Ticket</th>
              <th className="py-3 px-4">Customer &amp; Subject</th>
              <th className="py-3 px-4">Category</th>
              <th className="py-3 px-4">Urgency</th>
              <th className="py-3 px-4 text-right">SLA Wait</th>
              <th className="py-3 px-4">Status</th>
              <th className="py-3 px-5 text-right">Inspect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-xs">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-10 text-center text-slate-500">
                  No tickets match the current filter.
                </td>
              </tr>
            ) : (
              filtered.map((rec) => {
                const badgeClass = STATUS_BADGE[rec.status.toLowerCase()] || STATUS_BADGE.open;
                const tierClass = TIER_BADGE[rec.account_tier] || TIER_BADGE.Starter;
                const score = rec.urgency_score ?? 0;
                const overdue = rec.metric_value > rec.threshold && rec.status !== 'approved' && rec.status !== 'resolved';
                const isSelected = selectedId === rec.id;

                return (
                  <tr
                    key={rec.id}
                    onClick={() => onSelect(rec)}
                    className={`cursor-pointer transition-colors ${
                      isSelected ? 'bg-indigo-50/60' : 'hover:bg-slate-50/80'
                    }`}
                  >
                    <td className="py-3.5 px-6 whitespace-nowrap">
                      <div className="font-mono text-xs font-semibold text-slate-900">{rec.id}</div>
                      <span className={`mt-1 inline-block px-1.5 py-0.5 rounded text-[10px] font-medium ${tierClass}`}>
                        {rec.account_tier}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 max-w-[340px]">
                      <div className="font-medium text-slate-900 truncate">{rec.company} · {rec.customer_name}</div>
                      <div className="text-[11px] text-slate-500 truncate">{rec.subject}</div>
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <span className="text-slate-700 font-medium">{rec.category}</span>
                      {rec.requested_credit_usd > 0 && (
                        <div className="font-mono text-[10px] text-amber-700">
                          ${rec.requested_credit_usd.toFixed(0)} credit req.
                        </div>
                      )}
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-semibold text-slate-900 w-7 tabular-nums">
                          {score}
                        </span>
                        <div className="w-16 h-1.5 rounded-full bg-slate-100 overflow-hidden">
                          <div
                            className={`h-full rounded-full ${urgencyColor(score)}`}
                            style={{ width: `${score}%` }}
                          />
                        </div>
                      </div>
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono tabular-nums whitespace-nowrap">
                      <span className={overdue ? 'font-semibold text-rose-700' : 'font-semibold text-slate-900'}>
                        {rec.metric_value.toFixed(0)}m
                      </span>
                      <span className="text-slate-400"> / {rec.threshold.toFixed(0)}m</span>
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${badgeClass}`}
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-current" />
                        {STATUS_LABEL[rec.status] || rec.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-5 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(rec);
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-200 bg-white hover:bg-slate-50 text-[11px] font-medium text-slate-700"
                      >
                        Review
                        <ChevronRight className="w-3 h-3" />
                      </button>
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
