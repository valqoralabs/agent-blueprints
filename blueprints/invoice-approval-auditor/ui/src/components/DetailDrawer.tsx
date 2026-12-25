import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  MessageSquarePlus,
  RotateCcw,
  Save,
  ShieldAlert,
  X,
  XCircle,
} from 'lucide-react';
import type { AuditEntry, DomainRecord } from '../lib/api';

interface DetailDrawerProps {
  record: DomainRecord | null;
  auditEntries: AuditEntry[];
  mode: 'read-only' | 'hitl-approval' | 'autonomous';
  busy: boolean;
  onClose: () => void;
  onAction: (action: string, record: DomainRecord, note?: string, draftMemo?: string) => void;
  onBriefAssistant: (record: DomainRecord) => void;
}

const FINDING_STYLE: Record<string, string> = {
  critical: 'border-rose-200 bg-rose-50/70 text-rose-900',
  warning: 'border-amber-200 bg-amber-50/70 text-amber-900',
  ok: 'border-emerald-200 bg-emerald-50/70 text-emerald-900',
};

const money = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2 }).format(n);

export const DetailDrawer: React.FC<DetailDrawerProps> = ({
  record,
  auditEntries,
  mode,
  busy,
  onClose,
  onAction,
  onBriefAssistant,
}) => {
  const [memo, setMemo] = useState('');
  const [note, setNote] = useState('');

  useEffect(() => {
    setMemo(record?.draft_memo || '');
    setNote('');
  }, [record?.id, record?.draft_memo]);

  if (!record) return null;

  const canMutate = mode !== 'read-only';
  const findings = record.findings || [];
  const lines = record.line_comparisons || [];
  const invAudit = auditEntries.filter((e) => e.record_id === record.id);

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label={`Audit ${record.id}`}>
      <button
        type="button"
        aria-label="Close drawer backdrop"
        className="flex-1 bg-slate-900/20 backdrop-blur-[1px]"
        onClick={onClose}
      />

      <aside className="w-full max-w-[620px] h-full bg-white border-l border-slate-200 shadow-2xl flex flex-col overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 flex items-start justify-between gap-3 bg-[#FAFAFA]">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-mono text-xs font-bold text-slate-900">{record.id}</span>
              <span className="px-2 py-0.5 rounded bg-slate-900 text-white text-[10px] font-medium">
                {record.approval_tier}
              </span>
              <span className="font-mono text-[10px] px-2 py-0.5 rounded border border-slate-200 bg-white text-slate-600">
                {record.po_number || 'NO PO'} · {record.grn_number || 'NO GRN'}
              </span>
            </div>
            <h2 className="mt-1.5 text-sm font-semibold text-slate-900 leading-snug">{record.title}</h2>
            <p className="text-[11px] text-slate-500 mt-0.5">
              Ref: {record.external_ref} · Invoice Date: {record.invoice_date} · Due: {record.due_date}
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close invoice drawer"
            className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200/60"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {/* Dollar Variance Receipt Strip */}
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-xl border border-slate-200/90 bg-slate-50/60 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Billed Total</div>
              <div className="mt-1 font-mono text-base font-bold text-slate-900 tabular-nums">
                {money(record.billed_usd)}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200/90 bg-slate-50/60 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">PO Expected</div>
              <div className="mt-1 font-mono text-base font-bold text-slate-900 tabular-nums">
                {money(record.expected_usd)}
              </div>
            </div>
            <div
              className={`rounded-xl border p-3 ${
                record.variance_usd > 0.01
                  ? 'border-rose-200 bg-rose-50/70'
                  : 'border-emerald-200 bg-emerald-50/70'
              }`}
            >
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-600">Variance Receipt</div>
              <div
                className={`mt-1 font-mono text-base font-bold tabular-nums ${
                  record.variance_usd > 0.01 ? 'text-rose-700' : 'text-emerald-700'
                }`}
              >
                {record.variance_usd > 0.01 ? `+${money(record.variance_usd)}` : '$0.00'}
              </div>
            </div>
          </div>

          {record.po_authorized_usd > 0 && (
            <div className="rounded-xl border border-slate-200/90 p-3.5 bg-white space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-slate-700">{record.po_number} Budget Utilization (incl. invoice)</span>
                <span className="font-mono font-semibold text-slate-900">
                  {record.po_utilization_pct.toFixed(0)}% of {money(record.po_authorized_usd)}
                </span>
              </div>
              <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                <div
                  className={`h-full rounded-full ${
                    record.po_utilization_pct > 100 ? 'bg-rose-600' : record.po_utilization_pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500'
                  }`}
                  style={{ width: `${Math.min(100, record.po_utilization_pct)}%` }}
                />
              </div>
            </div>
          )}

          {/* 3-Way Match Line Comparison Table */}
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Line-by-Line 3-Way Match (PO vs GRN vs Invoice)
            </h3>
            <div className="rounded-xl border border-slate-200/90 overflow-x-auto">
              <table className="w-full text-left border-collapse text-[11px]">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-slate-500 uppercase tracking-wider text-[10px]">
                    <th className="py-2 px-3">SKU / Item</th>
                    <th className="py-2 px-2 text-right">PO Rate</th>
                    <th className="py-2 px-2 text-right">GRN Qty</th>
                    <th className="py-2 px-2 text-right">Invoiced</th>
                    <th className="py-2 px-3 text-right">Variance</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {lines.map((line) => (
                    <tr key={line.sku}>
                      <td className="py-2.5 px-3 font-sans">
                        <div className="font-mono font-semibold text-slate-900">{line.sku}</div>
                        <div className="text-[10px] text-slate-500">{line.description}</div>
                      </td>
                      <td className="py-2.5 px-2 text-right text-slate-700">
                        {line.po_unit_price_usd > 0 ? money(line.po_unit_price_usd) : '—'}
                      </td>
                      <td className="py-2.5 px-2 text-right text-slate-700">
                        {line.grn_qty_received > 0 ? line.grn_qty_received : '—'}
                      </td>
                      <td className="py-2.5 px-2 text-right text-slate-900">
                        {line.qty_invoiced} × {money(line.unit_price_usd)}
                      </td>
                      <td
                        className={`py-2.5 px-3 text-right font-semibold ${
                          line.variance_usd > 0.01 ? 'text-rose-700' : 'text-emerald-700'
                        }`}
                      >
                        {line.variance_usd > 0.01 ? `+${money(line.variance_usd)}` : '$0.00'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Deterministic Findings */}
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Deterministic Audit Findings (0 LLM)
            </h3>
            {findings.map((f, idx) => (
              <div
                key={`${f.rule_id}-${idx}`}
                className={`rounded-xl border p-3 text-xs space-y-1 ${FINDING_STYLE[f.severity] || FINDING_STYLE.ok}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold">
                    {f.severity === 'critical' ? (
                      <ShieldAlert className="w-3.5 h-3.5" />
                    ) : f.severity === 'warning' ? (
                      <AlertTriangle className="w-3.5 h-3.5" />
                    ) : (
                      <CheckCircle2 className="w-3.5 h-3.5" />
                    )}
                    {f.title}
                  </span>
                  <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-white/70 border border-current/15">
                    {f.rule_id}
                  </span>
                </div>
                <p className="opacity-90">{f.detail}</p>
              </div>
            ))}
          </div>

          {/* Editable Vendor Memo */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Dispute / Review Memo Draft
              </h3>
              <button
                type="button"
                onClick={() => onBriefAssistant(record)}
                className="inline-flex items-center gap-1 text-indigo-600 hover:text-indigo-700 text-[11px] font-medium"
              >
                <MessageSquarePlus className="w-3 h-3" />
                Ask Copilot
              </button>
            </div>
            <textarea
              aria-label="Vendor dispute memo draft"
              value={memo}
              onChange={(e) => setMemo(e.target.value)}
              rows={5}
              disabled={!canMutate || busy}
              className="w-full rounded-xl border border-slate-200/90 bg-slate-50/50 p-3 text-xs text-slate-800 leading-relaxed focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 disabled:opacity-70"
            />
            {canMutate && (
              <div className="flex justify-end">
                <button
                  type="button"
                  disabled={busy || !memo.trim()}
                  onClick={() => onAction('save_draft', record, note || 'Memo updated.', memo)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-[11px] font-medium text-slate-700 disabled:opacity-50"
                >
                  <Save className="w-3 h-3" />
                  Save Memo
                </button>
              </div>
            )}
          </div>

          {canMutate && (
            <div className="space-y-1.5">
              <label htmlFor="audit-note" className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Sign-Off / Audit Note
              </label>
              <input
                id="audit-note"
                type="text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Optional note logged in the immutable audit trail..."
                className="w-full px-3 py-2 rounded-lg border border-slate-200/90 text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
              />
            </div>
          )}

          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Invoice Audit Trail</h3>
            <div className="rounded-xl border border-slate-200/80 divide-y divide-slate-100">
              {invAudit.length === 0 ? (
                <p className="p-3 text-xs text-slate-500">No actions recorded for this invoice yet.</p>
              ) : (
                invAudit.map((entry) => (
                  <div key={entry.id} className="p-3 text-xs flex items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono font-semibold text-slate-900">{entry.action}</span>
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                          {entry.status}
                        </span>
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
        </div>

        {canMutate && (
          <div className="px-6 py-4 border-t border-slate-200 bg-[#FAFAFA] flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => onAction('request_revision', record, note || 'Returned for corrected invoice.', memo)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Revision
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAction('dispute', record, note || 'Placed on dispute hold.', memo)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-xs font-medium text-amber-900 disabled:opacity-50"
              >
                <AlertTriangle className="w-3.5 h-3.5" />
                Dispute
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAction('reject', record, note || 'Invoice rejected from payment run.', memo)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 text-xs font-medium text-rose-700 disabled:opacity-50"
              >
                <XCircle className="w-3.5 h-3.5" />
                Reject
              </button>
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={() => onAction('approve', record, note || 'Approved for payment run.', memo)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-xs font-semibold text-white disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              {busy ? 'Saving...' : 'Approve Payment'}
            </button>
          </div>
        )}
      </aside>
    </div>
  );
};
