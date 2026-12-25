import React from 'react';
import { Download } from 'lucide-react';
import type { AuditEntry } from '../lib/api';
import { fmtTime, fmtUsd, statusMeta } from '../lib/format';

interface AuditTrailViewProps {
  entries: AuditEntry[];
}

export const AuditTrailView: React.FC<AuditTrailViewProps> = ({ entries }) => {
  const handleExportCsv = () => {
    const header = ['action_id', 'ticket_id', 'action', 'previous_status', 'new_status', 'variance_usd', 'actor', 'mode', 'note', 'created_at'];
    const escape = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const rows = entries.map((e) =>
      [e.action_id, e.ticket_id, e.action, e.previous_status, e.new_status, e.variance_usd, e.actor, e.mode, e.note, e.created_at]
        .map(escape)
        .join(','),
    );
    const blob = new Blob([[header.join(','), ...rows].join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'field-ticket-audit-trail.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="bg-white border border-slate-200/90 rounded-xl overflow-hidden">
      <div className="px-4 py-3 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Immutable Workflow Audit Trail</h2>
          <p className="text-xs text-slate-500">
            Append-only SQLite WAL record of every human-in-the-loop ticket sign-off decision
          </p>
        </div>
        <button
          type="button"
          onClick={handleExportCsv}
          disabled={entries.length === 0}
          className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-white border border-slate-200 hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-50"
        >
          <Download className="w-3.5 h-3.5" />
          <span>Export CSV</span>
        </button>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs border-collapse">
          <thead>
            <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase tracking-wider text-slate-500">
              <th className="text-left font-medium px-3 py-2">Audit ID</th>
              <th className="text-left font-medium px-3 py-2">Ticket</th>
              <th className="text-left font-medium px-3 py-2">Action</th>
              <th className="text-left font-medium px-3 py-2">Transition</th>
              <th className="text-right font-medium px-3 py-2">Variance $</th>
              <th className="text-left font-medium px-3 py-2">Actor</th>
              <th className="text-left font-medium px-3 py-2">Reviewer Note</th>
              <th className="text-left font-medium px-3 py-2">Timestamp</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {entries.length === 0 ? (
              <tr>
                <td colSpan={8} className="p-8 text-center text-slate-500">
                  No audit trail entries recorded yet.
                </td>
              </tr>
            ) : (
              entries.map((e) => {
                const st = statusMeta(e.new_status);
                return (
                  <tr key={e.action_id} className="hover:bg-slate-50/70">
                    <td className="px-3 py-2.5 font-mono text-[11px] text-slate-500">{e.action_id}</td>
                    <td className="px-3 py-2.5 font-mono font-semibold text-slate-900">{e.ticket_id}</td>
                    <td className="px-3 py-2.5 font-medium text-slate-800 uppercase text-[11px]">
                      {e.action.replace('_', ' ')}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className="text-slate-500">{e.previous_status} → </span>
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${st.cls}`}>
                        {st.label}
                      </span>
                    </td>
                    <td className={`px-3 py-2.5 text-right font-semibold ${e.variance_usd > 0.004 ? 'text-rose-700' : 'text-emerald-700'}`}>
                      {fmtUsd(e.variance_usd, true)}
                    </td>
                    <td className="px-3 py-2.5 text-slate-700">{e.actor}</td>
                    <td className="px-3 py-2.5 text-slate-600 max-w-xs">{e.note}</td>
                    <td className="px-3 py-2.5 text-slate-500 whitespace-nowrap">{fmtTime(e.created_at)}</td>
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
