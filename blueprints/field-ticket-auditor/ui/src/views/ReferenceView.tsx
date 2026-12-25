import React from 'react';
import type { AfeBudget, MsaRate, RuleBreakdownItem } from '../lib/api';
import { fmtUsd, severityPill } from '../lib/format';

interface ReferenceViewProps {
  afeBudgets: AfeBudget[];
  msaRates: MsaRate[];
  ruleBreakdown: RuleBreakdownItem[];
}

export const ReferenceView: React.FC<ReferenceViewProps> = ({
  afeBudgets,
  msaRates,
  ruleBreakdown,
}) => {
  return (
    <div className="space-y-4">
      {/* AFE / PO Utilization Cards */}
      <section className="bg-white border border-slate-200/90 rounded-xl p-4">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Active AFE / PO Budgets</h2>
            <p className="text-xs text-slate-500">
              Cumulative committed spend plus non-disputed field tickets against authorized cap
            </p>
          </div>
          <span className="text-xs font-medium text-slate-600">{afeBudgets.length} active AFEs</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {afeBudgets.map((afe) => {
            const pct = Math.min(100, Math.max(0, afe.utilization_pct));
            const barCls =
              afe.status === 'breach'
                ? 'bg-rose-500'
                : afe.status === 'warning'
                  ? 'bg-amber-500'
                  : 'bg-emerald-500';
            const badgeCls =
              afe.status === 'breach'
                ? 'bg-rose-50 text-rose-700 border-rose-200'
                : afe.status === 'warning'
                  ? 'bg-amber-50 text-amber-800 border-amber-200'
                  : 'bg-emerald-50 text-emerald-700 border-emerald-200';
            return (
              <div key={afe.afe_id} className="border border-slate-200 rounded-lg p-3.5 bg-slate-50/40">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-bold text-slate-900">{afe.afe_id}</span>
                      <span className="font-mono text-[11px] text-slate-500">{afe.po_number}</span>
                    </div>
                    <div className="text-xs font-medium text-slate-800 mt-0.5">
                      {afe.well_name} · <span className="text-slate-500 font-normal">{afe.district}</span>
                    </div>
                  </div>
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border uppercase ${badgeCls}`}>
                    {afe.status === 'breach' ? 'Cap Breach' : afe.status === 'warning' ? 'Watch' : 'Healthy'}
                  </span>
                </div>

                <div className="mt-3 relative h-2.5 w-full bg-slate-200 rounded-full overflow-hidden">
                  <div className={`h-full ${barCls}`} style={{ width: `${pct}%` }} />
                  <div
                    className="absolute top-0 bottom-0 w-0.5 bg-slate-700/70"
                    style={{ left: `${afe.warning_threshold_pct}%` }}
                  />
                </div>

                <div className="mt-2 flex items-center justify-between text-[11px] tabular-nums text-slate-600">
                  <span>
                    <strong className="text-slate-900">{fmtUsd(afe.projected_total_usd)}</strong> / {fmtUsd(afe.budget_cap_usd)}
                  </span>
                  <span className="font-semibold text-slate-900">{afe.utilization_pct.toFixed(1)}%</span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[10px] text-slate-500 tabular-nums">
                  <span>
                    Prior {fmtUsd(afe.prior_committed_usd)} · Active {fmtUsd(afe.active_tickets_usd)}
                  </span>
                  <span>Approver: {afe.approver_role}</span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Rule Breakdown */}
      {ruleBreakdown.length > 0 && (
        <section className="bg-white border border-slate-200/90 rounded-xl p-4">
          <h2 className="text-sm font-semibold text-slate-900 mb-3">Detected Anomaly Breakdown</h2>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-2.5">
            {ruleBreakdown.map((rb) => (
              <div key={rb.rule_id} className="border border-slate-200 rounded-lg p-3 bg-slate-50/40">
                <span className={`inline-block px-1.5 py-0.5 rounded border text-[10px] font-medium ${severityPill(rb.severity)}`}>
                  {rb.severity}
                </span>
                <div className="text-xs font-semibold text-slate-900 mt-1.5">{rb.label}</div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-slate-600 tabular-nums">
                  <span>{rb.count} finding(s)</span>
                  <span className="font-semibold text-rose-700">{fmtUsd(rb.variance_usd)}</span>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* MSA Rate Sheet */}
      <section className="bg-white border border-slate-200/90 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Contracted MSA Rate Schedule</h2>
            <p className="text-xs text-slate-500">
              Authoritative 2026 baseline rates used by the deterministic 0-LLM audit engine
            </p>
          </div>
          <span className="text-xs text-slate-500 tabular-nums">{msaRates.length} rate items</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase tracking-wider text-slate-500">
                <th className="text-left font-medium px-3 py-2">Vendor / MSA</th>
                <th className="text-left font-medium px-3 py-2">Code</th>
                <th className="text-left font-medium px-3 py-2">Description</th>
                <th className="text-left font-medium px-3 py-2">Category</th>
                <th className="text-right font-medium px-3 py-2">MSA Rate</th>
                <th className="text-right font-medium px-3 py-2">Max OT</th>
                <th className="text-right font-medium px-3 py-2">Flat Cap</th>
                <th className="text-left font-medium px-3 py-2">Clause</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {msaRates.map((r) => (
                <tr key={`${r.vendor_id}-${r.rate_code}`} className="hover:bg-slate-50/70">
                  <td className="px-3 py-2">
                    <div className="font-medium text-slate-900">{r.vendor_name}</div>
                    <div className="font-mono text-[10px] text-slate-500">{r.msa_number}</div>
                  </td>
                  <td className="px-3 py-2 font-mono font-semibold text-slate-800">{r.rate_code}</td>
                  <td className="px-3 py-2 text-slate-700">{r.description}</td>
                  <td className="px-3 py-2 text-slate-500">{r.category.replace('_', ' ')}</td>
                  <td className="px-3 py-2 text-right font-medium text-slate-900">
                    {fmtUsd(r.contract_rate_usd)}/{r.unit}
                  </td>
                  <td className="px-3 py-2 text-right text-slate-600">{r.max_ot_multiplier.toFixed(1)}x</td>
                  <td className="px-3 py-2 text-right text-slate-600">
                    {r.flat_cap_usd != null ? fmtUsd(r.flat_cap_usd) : '—'}
                  </td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-600">{r.clause_ref}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};
