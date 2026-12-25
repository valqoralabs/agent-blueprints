import React from 'react';
import {
  Activity,
  BookOpenCheck,
  ClipboardCheck,
  History,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';

export type NavTab = 'queue' | 'reference' | 'audit' | 'runtime';

interface AppShellProps {
  activeTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  agentName: string;
  mode: string;
  flaggedCount: number;
  refreshing: boolean;
  onRefresh: () => void;
  children: React.ReactNode;
}

const NAV_ITEMS: Array<{ id: NavTab; label: string; shortLabel: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: 'queue', label: 'Audit Queue', shortLabel: 'Queue', icon: ClipboardCheck },
  { id: 'reference', label: 'MSA & AFE', shortLabel: 'MSA/AFE', icon: BookOpenCheck },
  { id: 'audit', label: 'Audit Trail', shortLabel: 'History', icon: History },
  { id: 'runtime', label: 'Runtime', shortLabel: 'Runtime', icon: Activity },
];

export const AppShell: React.FC<AppShellProps> = ({
  activeTab,
  onTabChange,
  agentName,
  mode,
  flaggedCount,
  refreshing,
  onRefresh,
  children,
}) => {
  const modeLabel =
    mode === 'hitl-approval'
      ? 'HITL Sign-Off'
      : mode === 'read-only'
        ? 'Read-Only'
        : 'Autonomous';

  return (
    <div className="min-h-screen w-full flex bg-slate-50 text-slate-900">
      {/* Zone 1: Compact Icon Rail */}
      <aside className="w-16 shrink-0 bg-slate-900 text-slate-300 flex flex-col items-center py-4 gap-3 sticky top-0 h-screen z-30">
        <div
          className="w-9 h-9 rounded-lg bg-indigo-500 text-white font-bold text-xs flex items-center justify-center tracking-tight shadow-sm mb-2"
          title={agentName}
        >
          FT
        </div>

        <nav className="flex flex-col gap-1.5 w-full px-2" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onTabChange(item.id)}
                title={item.label}
                aria-label={item.label}
                aria-current={active ? 'page' : undefined}
                className={`relative group flex flex-col items-center justify-center py-2.5 rounded-lg transition-colors ${
                  active
                    ? 'bg-slate-800 text-white shadow-inner'
                    : 'text-slate-400 hover:text-white hover:bg-slate-800/60'
                }`}
              >
                {active && (
                  <span className="absolute left-0 top-2 bottom-2 w-0.5 rounded-r bg-indigo-400" />
                )}
                <Icon className="w-4 h-4" />
                <span className="text-[9px] font-medium mt-1 leading-none tracking-tight">
                  {item.shortLabel}
                </span>
                {item.id === 'queue' && flaggedCount > 0 && (
                  <span className="absolute top-1.5 right-1.5 min-w-[14px] h-[14px] px-1 rounded-full bg-rose-500 text-white text-[9px] font-semibold flex items-center justify-center leading-none tabular-nums">
                    {flaggedCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="mt-auto pt-4 flex flex-col items-center gap-2">
          <div
            className="w-8 h-8 rounded-full bg-slate-800 border border-slate-700 flex items-center justify-center text-emerald-400"
            title="Deterministic 0-LLM rules active"
          >
            <ShieldCheck className="w-4 h-4" />
          </div>
        </div>
      </aside>

      {/* Zone 2: Sticky Header + Workspace Canvas */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-14 sticky top-0 z-20 bg-white/95 backdrop-blur border-b border-slate-200 px-5 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <h1 className="text-sm font-semibold text-slate-900 tracking-tight truncate">
              {agentName}
            </h1>
            <span className="hidden sm:inline-block h-4 w-px bg-slate-200" />
            <p className="hidden sm:block text-xs text-slate-500 truncate">
              MSA Rate-Sheet &amp; AFE/PO Reconciliation Workbench
            </p>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-50 border border-indigo-200/80 text-indigo-700 text-[11px] font-medium">
              <span className="w-1.5 h-1.5 rounded-full bg-indigo-500" />
              {modeLabel}
            </span>
            <button
              type="button"
              onClick={onRefresh}
              disabled={refreshing}
              className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-white border border-slate-200 hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-60 transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
          </div>
        </header>

        <main className="flex-1 min-w-0 px-5 py-4 pb-20">{children}</main>
      </div>
    </div>
  );
};
