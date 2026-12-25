import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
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
  onAction: (action: string, record: DomainRecord, note?: string, draftReply?: string) => void;
  onBriefAssistant: (record: DomainRecord) => void;
}

const FINDING_STYLE: Record<string, string> = {
  critical: 'border-rose-200 bg-rose-50/70 text-rose-900',
  warning: 'border-amber-200 bg-amber-50/70 text-amber-900',
  ok: 'border-emerald-200 bg-emerald-50/70 text-emerald-900',
};

export const DetailDrawer: React.FC<DetailDrawerProps> = ({
  record,
  auditEntries,
  mode,
  busy,
  onClose,
  onAction,
  onBriefAssistant,
}) => {
  const [draft, setDraft] = useState('');
  const [note, setNote] = useState('');

  useEffect(() => {
    setDraft(record?.draft_reply || '');
    setNote('');
  }, [record?.id, record?.draft_reply]);

  if (!record) return null;

  const canMutate = mode !== 'read-only';
  const findings = record.findings || [];
  const slaRatio = Math.round((record.metric_value / Math.max(1, record.threshold)) * 100);
  const ticketAudit = auditEntries.filter((e) => e.record_id === record.id);

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label={`Inspect ${record.id}`}>
      <button
        type="button"
        aria-label="Close drawer backdrop"
        className="flex-1 bg-slate-900/20 backdrop-blur-[1px]"
        onClick={onClose}
      />

      <aside className="w-full max-w-[560px] h-full bg-white border-l border-slate-200 shadow-2xl flex flex-col overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 flex items-start justify-between gap-3 bg-[#FAFAFA]">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-mono text-xs font-bold text-slate-900">{record.id}</span>
              <span className="px-2 py-0.5 rounded bg-slate-900 text-white text-[10px] font-medium">
                {record.account_tier}
              </span>
              <span className="px-2 py-0.5 rounded-full border border-slate-200 bg-white text-[10px] font-medium text-slate-700">
                Urgency {record.urgency_score ?? 0}/100
              </span>
            </div>
            <h2 className="mt-1.5 text-sm font-semibold text-slate-900 leading-snug">{record.subject}</h2>
            <p className="text-[11px] text-slate-500 mt-0.5">
              {record.customer_name} · {record.company} · via {record.channel} · {record.prior_replies} prior follow-ups
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close ticket drawer"
            className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200/60"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {/* SLA Progress */}
          <div className="rounded-xl border border-slate-200/90 p-4 bg-slate-50/50 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="inline-flex items-center gap-1.5 font-medium text-slate-700">
                <Clock className="w-3.5 h-3.5 text-slate-500" />
                SLA Elapsed vs Target
              </span>
              <span className="font-mono font-semibold text-slate-900 tabular-nums">
                {record.metric_value.toFixed(0)} / {record.threshold.toFixed(0)} min ({slaRatio}%)
              </span>
            </div>
            <div className="h-2 rounded-full bg-slate-200 overflow-hidden">
              <div
                className={`h-full rounded-full ${
                  slaRatio >= 150 ? 'bg-rose-600' : slaRatio > 100 ? 'bg-amber-500' : 'bg-emerald-500'
                }`}
                style={{ width: `${Math.min(100, slaRatio)}%` }}
              />
            </div>
          </div>

          {/* Inbound Message */}
          <div className="space-y-1.5">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Customer Message</h3>
            <div className="rounded-xl border border-slate-200/90 bg-white p-3.5 text-xs text-slate-700 leading-relaxed">
              {record.message}
            </div>
          </div>

          {/* Deterministic Findings */}
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Deterministic Policy Findings (0 LLM)
            </h3>
            {findings.map((f, idx) => (
              <div
                key={`${f.rule_id}-${idx}`}
                className={`rounded-xl border p-3 text-xs space-y-1 ${
                  FINDING_STYLE[f.severity] || FINDING_STYLE.ok
                }`}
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
                    {f.policy_ref || f.rule_id}
                  </span>
                </div>
                <p className="opacity-90">{f.detail}</p>
              </div>
            ))}
          </div>

          {/* Editable Draft Reply */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Policy-Grounded Reply Draft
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
              aria-label="Policy-grounded reply draft"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              rows={6}
              disabled={!canMutate || busy}
              className="w-full rounded-xl border border-slate-200/90 bg-slate-50/50 p-3 text-xs text-slate-800 leading-relaxed focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 disabled:opacity-70"
            />
            {canMutate && (
              <div className="flex justify-end">
                <button
                  type="button"
                  disabled={busy || !draft.trim()}
                  onClick={() => onAction('save_draft', record, note || 'Edited draft saved.', draft)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-[11px] font-medium text-slate-700 disabled:opacity-50"
                >
                  <Save className="w-3 h-3" />
                  Save Draft
                </button>
              </div>
            )}
          </div>

          {/* Reviewer Note */}
          {canMutate && (
            <div className="space-y-1.5">
              <label htmlFor="reviewer-note" className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Approval / Audit Note
              </label>
              <input
                id="reviewer-note"
                type="text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Optional reason logged in the immutable audit trail..."
                className="w-full px-3 py-2 rounded-lg border border-slate-200/90 text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
              />
            </div>
          )}

          {/* Ticket Audit Trail */}
          <div className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Ticket Audit Trail</h3>
            <div className="rounded-xl border border-slate-200/80 divide-y divide-slate-100">
              {ticketAudit.length === 0 ? (
                <p className="p-3 text-xs text-slate-500">No actions recorded for this ticket yet.</p>
              ) : (
                ticketAudit.map((entry) => (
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

        {/* Sticky Human Approval Action Gate */}
        {canMutate && (
          <div className="px-6 py-4 border-t border-slate-200 bg-[#FAFAFA] flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => onAction('request_revision', record, note || 'Returned for draft revision.', draft)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-50"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Revision
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAction('escalate', record, note || 'Escalated for specialist review.', draft)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-xs font-medium text-amber-900 disabled:opacity-50"
              >
                <AlertTriangle className="w-3.5 h-3.5" />
                Escalate
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAction('reject', record, note || 'Held from external send.', draft)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 text-xs font-medium text-rose-700 disabled:opacity-50"
              >
                <XCircle className="w-3.5 h-3.5" />
                Hold
              </button>
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={() => onAction('approve', record, note || 'Approved under human approval gate.', draft)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-xs font-semibold text-white disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              {busy ? 'Saving...' : 'Approve & Send'}
            </button>
          </div>
        )}
      </aside>
    </div>
  );
};
