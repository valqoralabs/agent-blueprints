export function fmtUsd(value: number, signed = false): string {
  const abs = Math.abs(value).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  if (signed) {
    if (value > 0.004) return `+$${abs}`;
    if (value < -0.004) return `-$${abs}`;
    return '$0.00';
  }
  return value < 0 ? `-$${abs}` : `$${abs}`;
}

export function fmtUsdCompact(value: number): string {
  return `$${Math.round(value).toLocaleString('en-US')}`;
}

export function fmtTime(iso: string): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function statusMeta(status: string): { label: string; cls: string } {
  switch (status.toLowerCase()) {
    case 'approved':
      return {
        label: 'Approved',
        cls: 'bg-emerald-50 text-emerald-700 border-emerald-200',
      };
    case 'disputed':
      return {
        label: 'Disputed',
        cls: 'bg-rose-50 text-rose-700 border-rose-200',
      };
    case 'revision_requested':
      return {
        label: 'Revision Requested',
        cls: 'bg-amber-50 text-amber-800 border-amber-200',
      };
    case 'flagged':
      return {
        label: 'Flagged',
        cls: 'bg-rose-50 text-rose-700 border-rose-200',
      };
    default:
      return {
        label: 'Pending',
        cls: 'bg-slate-100 text-slate-700 border-slate-200',
      };
  }
}

export function severityPill(severity: string): string {
  switch (severity.toLowerCase()) {
    case 'critical':
      return 'bg-rose-50 text-rose-700 border-rose-200';
    case 'warning':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    default:
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
  }
}
