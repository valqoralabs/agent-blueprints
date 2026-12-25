import React, { useMemo, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import type { DomainRecord } from '../lib/api';

interface DataTableProps {
  records: DomainRecord[];
  searchQuery: string;
  selectedId: string | null;
  onSelect: (record: DomainRecord) => void;
}

type StatusFilter = 'all' | 'critical' | 'needs_review' | 'disputed' | 'approved';

const STATUS_BADGE: Record<string, string> = {
  flagged: 'bg-amber-50 text-amber-800 border-amber-200/80',
  disputed: 'bg-rose-50 text-rose-700 border-rose-200/80',
  revision_requested: 'bg-indigo-50 text-indigo-700 border-indigo-200/80',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  resolved: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
  rejected: 'bg-slate-200 text-slate-700 border-slate-300',
  open: 'bg-slate-100 text-slate-700 border-slate-200',
};

const TIER_BADGE: Record<string, string> = {
  'CFO / VP Finance': 'bg-slate-900 text-white',
  'Finance Manager': 'bg-amber-50 text-amber-900 border border-amber-200',
  'Auto-Clear': 'bg-emerald-50 text-emerald-700 border border-emerald-200',
};

const formatUsd = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n);

export const DataTable: React.FC<DataTableProps> = ({
  records,
  searchQuery,
  selectedId,
  onSelect,
}) => {
  const [filter, setFilter] = useState<StatusFilter>('all');

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return records.filter((rec) => {
      const st = rec.status.toLowerCase();
      if (filter === 'critical' && rec.severity !== 'critical') return false;
      if (filter === 'needs_review' && st !== 'flagged' && st !== 'open' && st !== 'revision_requested') return false;
      if (filter === 'disputed' && st !== 'disputed') return false;
      if (filter === 'approved' && st !== 'approved' && st !== 'resolved') return false;
      if (!q) return true;
      return (
        rec.id.toLowerCase().includes(q) ||
        rec.vendor.toLowerCase().includes(q) ||
        rec.po_number.toLowerCase().includes(q) ||
        rec.grn_number.toLowerCase().includes(q) ||
        rec.category.toLowerCase().includes(q) ||
        rec.approval_tier.toLowerCase().includes(q)
      );
    });
  }, [records, filter, searchQuery]);

  return (
    <section className="rounded-2xl border border-slate-200/90 bg-white overflow-hidden">
      <div className="px-6 py-4 border-b border-slate-200/80 flex flex-wrap items-center justify-between gap-3 bg-[#FAFAFA]">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">AP 3-Way Match Audit Queue</h2>
          <p className="text-xs text-slate-500">
            Vendor invoices compared against Purchase Orders and Goods Receipts with variance dollar receipts.
          </p>
        </div>

        <div className="flex items-center gap-1">
          {(
            [
              ['all', 'All'],
              ['critical', 'Critical'],
              ['needs_review', 'Pending'],
              ['disputed', 'Disputed'],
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

      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200/80 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <th className="py-3 px-6">Invoice / PO</th>
              <th className="py-3 px-4">Vendor</th>
              <th className="py-3 px-4">Routing Tier</th>
              <th className="py-3 px-4 text-right">Billed</th>
              <th className="py-3 px-4 text-right">Variance</th>
              <th className="py-3 px-4">Status</th>
              <th className="py-3 px-5 text-right">Inspect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-xs">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-10 text-center text-slate-500">
                  No invoices match the current filter.
                </td>
              </tr>
            ) : (
              filtered.map((rec) => {
                const badgeClass = STATUS_BADGE[rec.status.toLowerCase()] || STATUS_BADGE.open;
                const tierClass = TIER_BADGE[rec.approval_tier] || TIER_BADGE['Finance Manager'];
                const hasVariance = rec.variance_usd > 0.01 && rec.status !== 'approved' && rec.status !== 'resolved';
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
                      <div className="font-mono text-[10px] text-slate-500">
                        {rec.po_number || 'NO PO'} · {rec.grn_number || 'NO GRN'}
                      </div>
                    </td>
                    <td className="py-3.5 px-4 max-w-[300px]">
                      <div className="font-medium text-slate-900 truncate">{rec.vendor}</div>
                      <div className="text-[11px] text-slate-500 truncate">{rec.rule_detail || rec.summary}</div>
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-medium ${tierClass}`}>
                        {rec.approval_tier}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono font-semibold text-slate-900 tabular-nums whitespace-nowrap">
                      {formatUsd(rec.billed_usd)}
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono tabular-nums whitespace-nowrap">
                      {hasVariance ? (
                        <span className="font-semibold text-rose-700">+{formatUsd(rec.variance_usd)}</span>
                      ) : (
                        <span className="text-emerald-700 font-medium">$0</span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${badgeClass}`}
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-current" />
                        {rec.status === 'revision_requested' ? 'revision' : rec.status}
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
                        Audit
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
