import React from 'react';
import { Activity, Cpu, LayoutDashboard, RefreshCw, Search, ShieldCheck } from 'lucide-react';

export type WorkspaceTab = 'overview' | 'runtime';

interface AppShellProps {
  agentName: string;
  mode: string;
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onRefresh: () => void;
  isRefreshing: boolean;
  onPrimaryAction?: () => void;
  primaryActionLabel?: string;
  children: React.ReactNode;
}

export const AppShell: React.FC<AppShellProps> = ({
  agentName,
  mode,
  activeTab,
  onSelectTab,
  searchQuery,
  onSearchChange,
  onRefresh,
  isRefreshing,
  onPrimaryAction,
  primaryActionLabel = 'Run Sync',
  children,
}) => {
  const navItems: { id: WorkspaceTab; label: string; icon: React.ReactNode }[] = [
    { id: 'overview', label: 'Overview', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'runtime', label: 'Runtime & Connectors', icon: <Cpu className="w-4 h-4" /> },
  ];

  const monogram = (agentName || 'VA').slice(0, 2).toUpperCase();

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-white text-slate-900">
      {/* Zone 1: Left Icon Tab Rail */}
      <aside className="w-[68px] h-full bg-[#FAFAFA] border-r border-slate-200/90 flex flex-col items-center py-4 shrink-0 select-none z-20">
        <div
          className="w-10 h-10 rounded-xl bg-slate-900 text-white flex items-center justify-center text-xs font-bold tracking-wider shadow-sm mb-6"
          title={agentName}
        >
          {monogram}
        </div>

        <nav className="flex flex-col gap-2 flex-1 w-full px-2.5 items-center" aria-label="Workspace Views">
          {navItems.map((item) => {
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                title={item.label}
                aria-label={item.label}
                className={`group relative w-10 h-10 rounded-xl flex items-center justify-center transition-colors ${
                  active
                    ? 'bg-slate-900/5 text-slate-900'
                    : 'text-slate-500 hover:text-slate-900 hover:bg-slate-100'
                }`}
              >
                {active && (
                  <span className="absolute -left-2.5 w-1 h-5 bg-slate-900 rounded-r-full" />
                )}
                {item.icon}
              </button>
            );
          })}
        </nav>

        <div className="flex flex-col gap-3 items-center mt-auto">
          <div
            className="w-2.5 h-2.5 rounded-full bg-emerald-500 ring-4 ring-emerald-500/15"
            title="Agent runtime connected"
          />
          <div className="w-8 h-8 rounded-full bg-slate-100 border border-slate-300 flex items-center justify-center text-[11px] font-semibold text-slate-700">
            OP
          </div>
        </div>
      </aside>

      {/* Zone 2: Center White Operational Canvas */}
      <main className="flex-1 h-full overflow-y-auto flex flex-col bg-white">
        <header className="h-16 px-8 border-b border-slate-200/80 flex items-center justify-between shrink-0 sticky top-0 bg-white/90 backdrop-blur-md z-10">
          <div className="flex items-center gap-3 min-w-0">
            <h1 className="text-[15px] font-semibold text-slate-900 truncate">{agentName}</h1>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200/70">
              <ShieldCheck className="w-3 h-3" />
              {mode}
            </span>
          </div>

          <div className="flex items-center gap-2.5">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                placeholder="Filter records..."
                className="w-56 pl-8 pr-3 py-1.5 bg-slate-50 border border-slate-200/90 rounded-lg text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
              />
            </div>

            <button
              type="button"
              onClick={onRefresh}
              disabled={isRefreshing}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200/90 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-60"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
              Refresh
            </button>

            {onPrimaryAction && (
              <button
                type="button"
                onClick={onPrimaryAction}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-xs font-medium text-white"
              >
                <Activity className="w-3.5 h-3.5" />
                {primaryActionLabel}
              </button>
            )}
          </div>
        </header>

        <div className="p-8 max-w-[1440px] w-full mx-auto space-y-6 pb-24">{children}</div>
      </main>
    </div>
  );
};
