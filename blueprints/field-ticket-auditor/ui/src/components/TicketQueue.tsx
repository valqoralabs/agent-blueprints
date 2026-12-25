import React from 'react';
import { Search } from 'lucide-react';
import type { AuditedTicket } from '../lib/api';
import { fmtUsd, severityPill, statusMeta } from '../lib/format';

export type QueueFilter = 'all' | 'flagged' | 'pending' | 'approved' | 'disputed' | 'revision_requested';

interface TicketQueueProps {
  tickets: AuditedTicket[];
  selectedId: string | null;
  onSelect: (ticketId: string) => void;
  search: string;
  onSearchChange: (val: string) => void;
  filter: QueueFilter;
  onFilterChange: (f: QueueFilter) => void;
  counts: Record<QueueFilter, number>;
}

const FILTER_TABS: Array<{ id: QueueFilter; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'flagged', label: 'Flagged' },
  { id: 'pending', label: 'Pending' },
  { id: 'approved', label: 'Approved' },
  { id: 'disputed', label: 'Disputed' },
  { id: 'revision_requested', label: 'Revision' },
];

export const TicketQueue: React.FC<TicketQueueProps> = ({
  tickets,
  selectedId,
  onSelect,
  search,
  onSearchChange,
  filter,
  onFilterChange,
  counts,
}) => {
  return (
    <div className="bg-white border border-slate-200/90 rounded-xl flex flex-col overflow-hidden h-full">
      <div className="p-3 border-b border-slate-200/80 space-y-2.5 bg-slate-50/60">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold text-slate-900 uppercase tracking-wider">
            Ticket Queue
          </h2>
          <span className="text-[11px] text-slate-500 tabular-nums">
            {tickets.length} shown
          </span>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search ticket, vendor, well, AFE..."
            className="w-full h-8 pl-8 pr-3 rounded-lg bg-white border border-slate-200 text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
          />
        </div>

        <div className="flex flex-wrap gap-1">
          {FILTER_TABS.map((tab) => {
            const active = filter === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onFilterChange(tab.id)}
                className={`px-2 py-1 rounded-md text-[11px] font-medium transition-colors tabular-nums ${
                  active
                    ? 'bg-slate-900 text-white'
                    : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-100'
                }`}
              >
                {tab.label} <span className={active ? 'text-slate-300' : 'text-slate-400'}>{counts[tab.id]}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="divide-y divide-slate-100 overflow-y-auto max-h-[680px]">
        {tickets.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            No field tickets match the current search and status filter.
          </div>
        ) : (
          tickets.map((t) => {
            const active = t.ticket_id === selectedId;
            const st = statusMeta(t.workflow_status);
            const hasVar = t.variance_usd > 0.004;
            return (
              <button
                key={t.ticket_id}
                type="button"
                onClick={() => onSelect(t.ticket_id)}
                className={`w-full text-left px-3.5 py-3 transition-colors border-l-[3px] ${
                  active
                    ? 'bg-indigo-50/70 border-l-indigo-600'
                    : 'bg-white border-l-transparent hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-slate-900">
                    {t.ticket_id}
                  </span>
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${st.cls}`}>
                    {st.label}
                  </span>
                </div>

                <div className="mt-1 text-xs font-medium text-slate-800 truncate">
                  {t.vendor_name}
                </div>
                <div className="text-[11px] text-slate-500 truncate">
                  {t.well_name} · {t.afe_id} · {t.service_date}
                </div>

                <div className="mt-2 flex items-center justify-between gap-2 text-[11px] tabular-nums">
                  <span className="text-slate-600">
                    Billed <span className="font-semibold text-slate-900">{fmtUsd(t.billed_usd)}</span>
                  </span>
                  <span
                    className={`font-semibold ${
                      hasVar ? 'text-rose-700' : t.clean_pass ? 'text-emerald-700' : 'text-amber-700'
                    }`}
                  >
                    {hasVar ? `${fmtUsd(t.variance_usd, true)} var` : t.clean_pass ? 'Clean pass' : 'AFE cap'}
                  </span>
                </div>

                <div className="mt-1.5 flex flex-wrap gap-1">
                  {t.evidence_badges.slice(0, 2).map((b, idx) => (
                    <span
                      key={`${b.rule_id}-${idx}`}
                      className={`px-1.5 py-0.5 rounded border text-[10px] font-medium leading-tight ${severityPill(b.severity)}`}
                    >
                      {b.label}
                    </span>
                  ))}
                  {t.evidence_badges.length > 2 && (
                    <span className="px-1.5 py-0.5 rounded bg-slate-100 border border-slate-200 text-[10px] text-slate-600">
                      +{t.evidence_badges.length - 2}
                    </span>
                  )}
                </div>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
};
