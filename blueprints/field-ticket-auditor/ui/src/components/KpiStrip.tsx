import React from 'react';
import { AlertTriangle, CheckCircle2, Clock, Receipt } from 'lucide-react';
import type { KpiCard } from '../lib/api';

interface KpiStripProps {
  kpis: KpiCard[];
}

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  total_billed: Receipt,
  flagged_variance: AlertTriangle,
  pending_signoff: Clock,
  clean_pass_rate: CheckCircle2,
};

function toneStyles(tone: KpiCard['tone']): { border: string; iconBg: string; valueCls: string } {
  switch (tone) {
    case 'danger':
      return {
        border: 'border-l-rose-500',
        iconBg: 'bg-rose-50 text-rose-600',
        valueCls: 'text-rose-700',
      };
    case 'warning':
      return {
        border: 'border-l-amber-500',
        iconBg: 'bg-amber-50 text-amber-600',
        valueCls: 'text-slate-900',
      };
    case 'ok':
      return {
        border: 'border-l-emerald-500',
        iconBg: 'bg-emerald-50 text-emerald-600',
        valueCls: 'text-emerald-700',
      };
    default:
      return {
        border: 'border-l-slate-400',
        iconBg: 'bg-slate-100 text-slate-600',
        valueCls: 'text-slate-900',
      };
  }
}

export const KpiStrip: React.FC<KpiStripProps> = ({ kpis }) => {
  return (
    <section
      aria-label="Key audit metrics"
      className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4"
    >
      {kpis.map((card) => {
        const Icon = ICONS[card.id] || Receipt;
        const styles = toneStyles(card.tone);
        return (
          <div
            key={card.id}
            className={`bg-white border border-slate-200/90 border-l-[3px] ${styles.border} rounded-xl px-4 py-3 shadow-xs flex flex-col justify-between min-w-0`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium uppercase tracking-wider text-slate-500 truncate">
                {card.label}
              </span>
              <span className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${styles.iconBg}`}>
                <Icon className="w-3.5 h-3.5" />
              </span>
            </div>
            <div className={`text-xl xl:text-2xl font-semibold tracking-tight tabular-nums mt-1.5 ${styles.valueCls}`}>
              {card.value}
            </div>
            <div className="flex items-center justify-between gap-2 mt-1 text-[11px]">
              <span className="text-slate-500 truncate">{card.subtitle}</span>
              <span className="font-medium text-slate-700 shrink-0 tabular-nums">{card.delta}</span>
            </div>
          </div>
        );
      })}
    </section>
  );
};
