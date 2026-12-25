import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  FileText,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  XCircle,
} from 'lucide-react';
import type { AuditEntry, AuditedTicket, DraftItem } from '../lib/api';
import { fmtTime, fmtUsd, severityPill, statusMeta } from '../lib/format';

interface TicketInspectorProps {
  ticket: AuditedTicket | null;
  auditEntries: AuditEntry[];
  onAction: (action: 'approve' | 'dispute' | 'request_revision', ticketId: string, note: string) => Promise<void>;
  onDraft: (ticketId: string, kind: 'dispute' | 'summary') => Promise<DraftItem | null>;
  onAskAssistant: (prompt: string) => void;
  actionBusy: boolean;
  readOnly: boolean;
}

export const TicketInspector: React.FC<TicketInspectorProps> = ({
  ticket,
  auditEntries,
  onAction,
  onDraft,
  onAskAssistant,
  actionBusy,
  readOnly,
}) => {
  const [note, setNote] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);
  const [draft, setDraft] = useState<DraftItem | null>(null);
  const [draftBusy, setDraftBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setNote('');
    setLocalError(null);
    setDraft(null);
    setCopied(false);
  }, [ticket?.ticket_id]);

  if (!ticket) {
    return (
      <div className="bg-white border border-slate-200/90 rounded-xl p-12 text-center text-sm text-slate-500">
        Select a field ticket from the queue to inspect line-by-line MSA variance receipts.
      </div>
    );
  }

  const st = statusMeta(ticket.workflow_status);
  const afe = ticket.afe_utilization;
  const afeBarPct = afe ? Math.min(100, Math.max(0, afe.utilization_pct)) : 0;
  const afeBarColor =
    afe?.status === 'breach'
      ? 'bg-rose-500'
      : afe?.status === 'warning'
        ? 'bg-amber-500'
        : 'bg-emerald-500';

  const handleDecision = async (action: 'approve' | 'dispute' | 'request_revision') => {
    setLocalError(null);
    const trimmed = note.trim();
    if ((action === 'dispute' || action === 'request_revision') && !trimmed) {
      setLocalError(
        `Please enter a reviewer note before marking this ticket as ${
          action === 'dispute' ? 'Disputed' : 'Revision Requested'
        }.`,
      );
      return;
    }
    try {
      await onAction(action, ticket.ticket_id, trimmed);
      setNote('');
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Action failed.');
    }
  };

  const handleGenerateDraft = async (kind: 'dispute' | 'summary') => {
    setDraftBusy(true);
    setLocalError(null);
    try {
      const res = await onDraft(ticket.ticket_id, kind);
      if (res) {
        setDraft(res);
        if (kind === 'dispute' && !note.trim()) {
          const summaryReason = ticket.findings.map((f) => f.title).join('; ');
          if (summaryReason) setNote(`Disputed: ${summaryReason}`);
        }
      }
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Failed to generate draft.');
    } finally {
      setDraftBusy(false);
    }
  };

  const handleCopyDraft = async () => {
    if (!draft) return;
    try {
      await navigator.clipboard.writeText(`${draft.subject}\n\n${draft.body}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="bg-white border border-slate-200/90 rounded-xl overflow-hidden flex flex-col">
      {/* Header & Dollar Receipts */}
      <div className="p-4 border-b border-slate-200/80 bg-slate-50/40">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-mono text-base font-bold text-slate-900">
                {ticket.ticket_id}
              </h2>
              <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${st.cls}`}>
                {st.label}
              </span>
              <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-[11px] font-mono text-slate-700">
                {ticket.msa_number}
              </span>
              <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-[11px] font-mono text-slate-700">
                {ticket.afe_id} / {ticket.po_number}
              </span>
            </div>
            <div className="mt-1.5 text-xs text-slate-600 flex flex-wrap gap-x-3 gap-y-1">
              <span className="font-medium text-slate-900">{ticket.vendor_name}</span>
              <span>Well: <strong className="text-slate-800">{ticket.well_name}</strong></span>
              <span>Date: <strong className="text-slate-800">{ticket.service_date}</strong></span>
              <span>Signer: <strong className="text-slate-800">{ticket.field_signer}</strong></span>
            </div>
            <p className="mt-1.5 text-xs text-slate-600 leading-relaxed max-w-3xl">
              {ticket.work_summary}
            </p>
          </div>

          <button
            type="button"
            onClick={() =>
              onAskAssistant(
                `Explain every audit finding and dollar variance on field ticket ${ticket.ticket_id}.`,
              )
            }
            className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-white border border-slate-200 hover:bg-slate-50 text-xs font-medium text-slate-700 shrink-0"
          >
            <Sparkles className="w-3.5 h-3.5 text-indigo-600" />
            <span>Brief Copilot</span>
          </button>
        </div>

        {/* Variance Dollar Receipts */}
        <div className="grid grid-cols-3 gap-2.5 mt-3.5">
          <div className="bg-white border border-slate-200 rounded-lg px-3 py-2">
            <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
              Billed USD
            </div>
            <div className="text-base font-semibold text-slate-900 tabular-nums mt-0.5">
              {fmtUsd(ticket.billed_usd)}
            </div>
          </div>
          <div className="bg-white border border-slate-200 rounded-lg px-3 py-2">
            <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
              Contract (MSA)
            </div>
            <div className="text-base font-semibold text-slate-900 tabular-nums mt-0.5">
              {fmtUsd(ticket.contract_usd)}
            </div>
          </div>
          <div
            className={`border rounded-lg px-3 py-2 ${
              ticket.variance_usd > 0.004
                ? 'bg-rose-50/70 border-rose-200'
                : 'bg-emerald-50/70 border-emerald-200'
            }`}
          >
            <div className="text-[10px] font-medium uppercase tracking-wider text-slate-600">
              Variance Receipt
            </div>
            <div
              className={`text-base font-semibold tabular-nums mt-0.5 ${
                ticket.variance_usd > 0.004 ? 'text-rose-700' : 'text-emerald-700'
              }`}
            >
              {fmtUsd(ticket.variance_usd, true)}
            </div>
          </div>
        </div>

        {/* Evidence Badges */}
        <div className="flex flex-wrap items-center gap-1.5 mt-3">
          {ticket.evidence_badges.map((b, i) => (
            <span
              key={`${b.rule_id}-${i}`}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full border text-[11px] font-medium ${severityPill(b.severity)}`}
            >
              {b.severity === 'critical' ? (
                <ShieldAlert className="w-3 h-3" />
              ) : b.severity === 'warning' ? (
                <AlertTriangle className="w-3 h-3" />
              ) : (
                <CheckCircle2 className="w-3 h-3" />
              )}
              <span>{b.label}</span>
            </span>
          ))}
        </div>
      </div>

      {/* Line-by-Line Comparison Table */}
      <div className="p-4 border-b border-slate-200/80">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-xs font-semibold text-slate-900 uppercase tracking-wider">
            Line-by-Line Contract vs. Billed Comparison
          </h3>
          <span className="text-[11px] text-slate-500">
            {ticket.line_items.length} line item(s)
          </span>
        </div>

        <div className="overflow-x-auto border border-slate-200 rounded-lg">
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="bg-slate-50 text-slate-500 text-[10px] uppercase tracking-wider border-b border-slate-200">
                <th className="text-left font-medium px-2.5 py-2 whitespace-nowrap">Code / Clause</th>
                <th className="text-left font-medium px-2.5 py-2">Description</th>
                <th className="text-right font-medium px-2 py-2 whitespace-nowrap">Qty</th>
                <th className="text-right font-medium px-2 py-2 whitespace-nowrap">Mult</th>
                <th className="text-right font-medium px-2 py-2 whitespace-nowrap">Billed</th>
                <th className="text-right font-medium px-2 py-2 whitespace-nowrap">MSA</th>
                <th className="text-right font-medium px-2 py-2 whitespace-nowrap">Billed $</th>
                <th className="text-right font-medium px-2 py-2 whitespace-nowrap">Contract $</th>
                <th className="text-right font-medium px-2.5 py-2 whitespace-nowrap">Var $</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {ticket.line_items.map((li) => {
                const flagged = li.rule_id !== 'CLEAN_PASS';
                return (
                  <React.Fragment key={li.line_no}>
                    <tr className={flagged ? 'bg-rose-50/40' : 'bg-white hover:bg-slate-50/60'}>
                      <td className="px-2.5 py-2.5 align-top whitespace-nowrap">
                        <div className="font-mono font-semibold text-slate-900 text-[11px]">
                          {li.rate_code}
                        </div>
                        <div className="text-[10px] text-slate-500">{li.clause_ref}</div>
                      </td>
                      <td className="px-2.5 py-2.5 align-top">
                        <div className="text-slate-800 font-medium">{li.description}</div>
                        {flagged && (
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px]">
                            <span
                              className={`px-1.5 py-0.5 rounded border font-medium ${severityPill(li.severity)}`}
                            >
                              {li.rule_id.replace(/_/g, ' ')}
                            </span>
                            <span className="text-slate-600">{li.note}</span>
                          </div>
                        )}
                      </td>
                      <td className="px-2 py-2.5 text-right align-top whitespace-nowrap text-slate-700">
                        {li.qty} <span className="text-slate-400">{li.unit}</span>
                      </td>
                      <td className={`px-2 py-2.5 text-right align-top whitespace-nowrap ${li.multiplier > li.max_ot_multiplier && !li.ot_preapproved ? 'font-semibold text-amber-700' : 'text-slate-700'}`}>
                        {li.multiplier.toFixed(1)}x
                      </td>
                      <td className={`px-2 py-2.5 text-right align-top whitespace-nowrap ${li.billed_rate_usd > li.contract_rate_usd ? 'font-semibold text-rose-700' : 'text-slate-700'}`}>
                        {fmtUsd(li.billed_rate_usd)}
                      </td>
                      <td className="px-2 py-2.5 text-right align-top whitespace-nowrap text-slate-600">
                        {fmtUsd(li.contract_rate_usd)}
                      </td>
                      <td className="px-2 py-2.5 text-right align-top whitespace-nowrap font-medium text-slate-900">
                        {fmtUsd(li.billed_usd)}
                      </td>
                      <td className="px-2 py-2.5 text-right align-top whitespace-nowrap text-slate-700">
                        {fmtUsd(li.contract_usd)}
                      </td>
                      <td
                        className={`px-2.5 py-2.5 text-right align-top whitespace-nowrap font-semibold ${
                          li.variance_usd > 0.004 ? 'text-rose-700' : 'text-emerald-700'
                        }`}
                      >
                        {fmtUsd(li.variance_usd, true)}
                      </td>
                    </tr>
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* AFE / PO Utilization Bar */}
      {afe && (
        <div className="px-4 py-3 border-b border-slate-200/80 bg-slate-50/40">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs mb-1.5">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-slate-900">
                AFE Exposure: {afe.afe_id}
              </span>
              <span className="text-slate-500">({afe.po_number} · {afe.well_name})</span>
              {afe.status === 'breach' && (
                <span className="px-2 py-0.5 rounded-full bg-rose-50 border border-rose-200 text-rose-700 text-[10px] font-semibold">
                  Cap Exceeded
                </span>
              )}
            </div>
            <div className="tabular-nums text-slate-700">
              <strong>{fmtUsd(afe.projected_total_usd)}</strong> / {fmtUsd(afe.budget_cap_usd)}{' '}
              <span className={`font-semibold ${afe.status === 'breach' ? 'text-rose-700' : afe.status === 'warning' ? 'text-amber-700' : 'text-emerald-700'}`}>
                ({afe.utilization_pct.toFixed(1)}%)
              </span>
            </div>
          </div>

          <div className="relative h-2.5 w-full bg-slate-200 rounded-full overflow-hidden">
            <div
              className={`h-full transition-all duration-300 ${afeBarColor}`}
              style={{ width: `${afeBarPct}%` }}
            />
            <div
              className="absolute top-0 bottom-0 w-0.5 bg-slate-700/70"
              style={{ left: `${afe.warning_threshold_pct}%` }}
              title={`${afe.warning_threshold_pct}% warning threshold`}
            />
          </div>
          <div className="flex flex-wrap justify-between gap-2 mt-1 text-[10px] text-slate-500 tabular-nums">
            <span>
              Prior committed {fmtUsd(afe.prior_committed_usd)} + Active tickets {fmtUsd(afe.active_tickets_usd)}
              {afe.disputed_tickets_usd > 0 ? ` · Disputed excluded ${fmtUsd(afe.disputed_tickets_usd)}` : ''}
            </span>
            <span>Approver: {afe.approver_role}</span>
          </div>
        </div>
      )}

      {/* HITL Sign-Off Actions & Draft Generator */}
      <div className="p-4 border-b border-slate-200/80 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-semibold text-slate-900 uppercase tracking-wider">
            Supervisor Sign-Off &amp; Actions
          </h3>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={draftBusy}
              onClick={() => void handleGenerateDraft('summary')}
              className="inline-flex items-center gap-1.5 h-7 px-2.5 rounded-md bg-white border border-slate-200 hover:bg-slate-50 text-[11px] font-medium text-slate-700 disabled:opacity-50"
            >
              <FileText className="w-3 h-3" />
              <span>Supervisor Summary</span>
            </button>
            <button
              type="button"
              disabled={draftBusy}
              onClick={() => void handleGenerateDraft('dispute')}
              className="inline-flex items-center gap-1.5 h-7 px-2.5 rounded-md bg-indigo-50 border border-indigo-200 hover:bg-indigo-100 text-[11px] font-medium text-indigo-700 disabled:opacity-50"
            >
              <FileText className="w-3 h-3" />
              <span>{draftBusy ? 'Drafting...' : 'Draft Dispute Letter'}</span>
            </button>
          </div>
        </div>

        <textarea
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          disabled={readOnly || actionBusy}
          placeholder="Add reviewer note (required for Dispute or Request Revision)..."
          className="w-full px-3 py-2 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 resize-none"
        />

        {localError && (
          <div className="px-3 py-2 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
            {localError}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={readOnly || actionBusy}
            onClick={() => void handleDecision('approve')}
            className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium disabled:opacity-50 transition-colors"
          >
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>Approve Ticket</span>
          </button>
          <button
            type="button"
            disabled={readOnly || actionBusy}
            onClick={() => void handleDecision('request_revision')}
            className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg bg-amber-500 hover:bg-amber-600 text-white text-xs font-medium disabled:opacity-50 transition-colors"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Request Revision</span>
          </button>
          <button
            type="button"
            disabled={readOnly || actionBusy}
            onClick={() => void handleDecision('dispute')}
            className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-medium disabled:opacity-50 transition-colors"
          >
            <XCircle className="w-3.5 h-3.5" />
            <span>Dispute</span>
          </button>
          <span className="text-[11px] text-slate-500 ml-auto hidden sm:inline">
            {ticket.recommended_action}
          </span>
        </div>

        {draft && (
          <div className="mt-2 border border-indigo-200 rounded-xl bg-indigo-50/40 overflow-hidden">
            <div className="px-3.5 py-2 border-b border-indigo-200/70 bg-white flex items-center justify-between gap-2">
              <div className="min-w-0 flex items-center gap-2">
                <span className="text-xs font-semibold text-slate-900 truncate">
                  {draft.subject}
                </span>
                <span className="px-2 py-0.5 rounded-full bg-slate-100 border border-slate-200 text-[10px] font-medium text-slate-600 shrink-0">
                  {draft.provenance === 'llm-assisted' ? 'LLM-Assisted Draft' : 'Deterministic Draft'}
                </span>
              </div>
              <button
                type="button"
                onClick={() => void handleCopyDraft()}
                className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-100 hover:bg-slate-200 text-[11px] font-medium text-slate-700 shrink-0"
              >
                {copied ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
                <span>{copied ? 'Copied' : 'Copy'}</span>
              </button>
            </div>
            <pre className="p-3.5 text-[11px] font-mono text-slate-800 whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto">
              {draft.body}
            </pre>
          </div>
        )}
      </div>

      {/* Inline Immutable Audit History for Ticket */}
      <div className="p-4 bg-slate-50/40">
        <h3 className="text-xs font-semibold text-slate-900 uppercase tracking-wider mb-2">
          Immutable Audit History ({auditEntries.length})
        </h3>
        {auditEntries.length === 0 ? (
          <p className="text-xs text-slate-500">
            No workflow actions recorded for {ticket.ticket_id} yet.
          </p>
        ) : (
          <div className="space-y-2">
            {auditEntries.map((entry) => (
              <div
                key={entry.action_id}
                className="bg-white border border-slate-200 rounded-lg px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[10px] text-slate-400">{entry.action_id}</span>
                    <span className="font-semibold text-slate-900 uppercase text-[11px]">
                      {entry.action.replace('_', ' ')}
                    </span>
                    <span className="text-slate-500 text-[11px]">
                      {entry.previous_status} → {entry.new_status}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-600 mt-0.5">{entry.note}</div>
                </div>
                <div className="text-right text-[11px] text-slate-500 tabular-nums shrink-0">
                  <div className="font-medium text-slate-700">{entry.actor}</div>
                  <div>{fmtTime(entry.created_at)}</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
