import React from 'react';
import { Database, HardDrive, Network, RefreshCw, Shield } from 'lucide-react';
import type { AgentStateResponse, ThreadSummary } from '../lib/api';

interface RuntimeViewProps {
  state: AgentStateResponse;
  threads: ThreadSummary[];
  onTriggerSync: () => void;
  isSyncing: boolean;
}

export const RuntimeView: React.FC<RuntimeViewProps> = ({
  state,
  threads,
  onTriggerSync,
  isSyncing,
}) => {
  const { runtime } = state;

  const providerBadge = (provider: 'inbuilt' | 'external') =>
    provider === 'external'
      ? 'bg-indigo-50 text-indigo-700 border-indigo-200/80'
      : 'bg-emerald-50 text-emerald-700 border-emerald-200/80';

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-base font-semibold text-slate-900">Runtime &amp; Connectors</h2>
        <p className="text-xs text-slate-500 mt-0.5">
          Live declarative topology from <code className="font-mono">infra/config.yaml</code> and{' '}
          <code className="font-mono">mcp/servers.yaml</code>.
        </p>
      </div>

      {/* Data, Memory, MCP Provider Status Cards */}
      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="p-5 rounded-2xl border border-slate-200/90 bg-white shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-slate-900">
              <Database className="w-4 h-4 text-indigo-600" />
              Data Provider
            </span>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${providerBadge(
                runtime.data.provider,
              )}`}
            >
              {runtime.data.provider === 'external' ? 'External' : 'Inbuilt'}
            </span>
          </div>
          <div className="text-xs text-slate-700 font-medium">{runtime.data.backend}</div>
          <div className="text-[11px] font-mono text-slate-500 break-all">
            Source: {runtime.data.location}
          </div>
          <div className="text-[11px] text-slate-500">
            SQL Policy: {runtime.data.read_only ? 'Strict Read-Only Enforced' : 'Inbuilt WAL Managed'}
          </div>
        </div>

        <div className="p-5 rounded-2xl border border-slate-200/90 bg-white shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-slate-900">
              <HardDrive className="w-4 h-4 text-indigo-600" />
              Memory Checkpointer
            </span>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${providerBadge(
                runtime.memory.provider,
              )}`}
            >
              {runtime.memory.provider === 'external' ? 'External' : 'Inbuilt'}
            </span>
          </div>
          <div className="text-xs text-slate-700 font-medium">{runtime.memory.backend}</div>
          <div className="text-[11px] font-mono text-slate-500 break-all">
            Store: {runtime.memory.location}
          </div>
          <div className="text-[11px] text-slate-500">
            Persisted Threads: <span className="font-mono font-semibold text-slate-800">{runtime.memory.thread_count}</span>
          </div>
        </div>

        <div className="p-5 rounded-2xl border border-slate-200/90 bg-white shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-slate-900">
              <Network className="w-4 h-4 text-indigo-600" />
              MCP Server Boundary
            </span>
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium border bg-emerald-50 text-emerald-700 border-emerald-200/80">
              {runtime.mcp.expose_server ? 'Exposed' : 'Internal'}
            </span>
          </div>
          <div className="text-xs text-slate-700 font-medium">
            Inbuilt Standalone ({runtime.mcp.transport})
          </div>
          <div className="flex flex-wrap gap-1">
            {runtime.mcp.inbuilt_tools.map((t) => (
              <span
                key={t}
                className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-mono text-[10px]"
              >
                {t}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* External MCP Servers + Delta Sync + Thread Checkpoints */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl border border-slate-200/90 bg-white p-6 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">External MCP Servers &amp; Sync</h3>
              <p className="text-xs text-slate-500">
                Optional external MCP endpoints declared in <code className="font-mono">mcp/servers.yaml</code>.
              </p>
            </div>
            <button
              type="button"
              onClick={onTriggerSync}
              disabled={isSyncing}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-xs font-medium text-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
              Delta Sync (v{runtime.sync.state_version})
            </button>
          </div>

          <div className="divide-y divide-slate-100 border border-slate-200/80 rounded-xl">
            {runtime.mcp.external_servers.length === 0 ? (
              <div className="p-4 text-xs text-slate-500">No external MCP servers configured.</div>
            ) : (
              runtime.mcp.external_servers.map((srv) => (
                <div key={srv.name} className="p-3.5 flex items-center justify-between gap-3 text-xs">
                  <div>
                    <div className="font-mono font-semibold text-slate-900">{srv.name}</div>
                    <div className="text-[11px] text-slate-500">{srv.description}</div>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                      srv.enabled && srv.configured
                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                        : 'bg-slate-100 text-slate-600 border-slate-200'
                    }`}
                  >
                    {srv.enabled ? (srv.configured ? 'Connected' : 'Missing URL') : 'Disabled'}
                  </span>
                </div>
              ))
            )}
          </div>

          <div className="flex items-center justify-between text-[11px] text-slate-500 pt-1">
            <span className="inline-flex items-center gap-1.5">
              <Shield className="w-3.5 h-3.5 text-slate-400" />
              Policy Mode: <strong className="text-slate-800">{runtime.mode}</strong>
            </span>
            <span className="font-mono">
              Last sync: {runtime.sync.last_synced_at || 'never'}
            </span>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200/90 bg-white p-6 space-y-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Active Conversation Threads</h3>
            <p className="text-xs text-slate-500">
              Multi-turn checkpoints persisted via <code className="font-mono">GET ./api/threads</code>.
            </p>
          </div>

          <div className="divide-y divide-slate-100 border border-slate-200/80 rounded-xl max-h-56 overflow-y-auto">
            {threads.length === 0 ? (
              <div className="p-4 text-xs text-slate-500">
                No conversation checkpoints yet. Send a message in the Assistant widget to start a thread.
              </div>
            ) : (
              threads.map((th) => (
                <div key={th.thread_id} className="p-3 flex items-center justify-between text-xs">
                  <span className="font-mono text-slate-900 truncate max-w-[200px]">{th.thread_id}</span>
                  <span className="text-slate-500 font-mono text-[11px]">
                    {th.message_count ?? 0} msgs · step {th.step ?? 1}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </section>
    </div>
  );
};
