import React from 'react';
import { Database, Cpu, Plug } from 'lucide-react';
import type { RuntimeSummary } from '../lib/api';

interface RuntimeViewProps {
  runtime: RuntimeSummary;
  model: string;
}

export const RuntimeView: React.FC<RuntimeViewProps> = ({ runtime, model }) => {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div className="bg-white border border-slate-200/90 rounded-xl p-4">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold text-slate-900 uppercase tracking-wider">Data Store</span>
            <Database className="w-4 h-4 text-slate-500" />
          </div>
          <div className="text-sm font-semibold text-slate-900">{runtime.data.backend}</div>
          <div className="mt-1 inline-flex px-2 py-0.5 rounded-full text-[10px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 uppercase">
            {runtime.data.provider}
          </div>
          <dl className="mt-3 space-y-1.5 text-xs">
            <div className="flex justify-between">
              <dt className="text-slate-500">Location</dt>
              <dd className="font-mono text-slate-800">{runtime.data.location}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">State Version</dt>
              <dd className="font-mono text-slate-800">v{runtime.sync.state_version}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">Read-Only</dt>
              <dd className="text-slate-800">{runtime.data.read_only ? 'Yes' : 'No (HITL writes)'}</dd>
            </div>
          </dl>
        </div>

        <div className="bg-white border border-slate-200/90 rounded-xl p-4">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold text-slate-900 uppercase tracking-wider">Memory Checkpointer</span>
            <Cpu className="w-4 h-4 text-slate-500" />
          </div>
          <div className="text-sm font-semibold text-slate-900">{runtime.memory.backend}</div>
          <div className="mt-1 inline-flex px-2 py-0.5 rounded-full text-[10px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200 uppercase">
            {runtime.memory.provider}
          </div>
          <dl className="mt-3 space-y-1.5 text-xs">
            <div className="flex justify-between">
              <dt className="text-slate-500">Location</dt>
              <dd className="font-mono text-slate-800">{runtime.memory.location}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">Saved Threads</dt>
              <dd className="font-mono text-slate-800">{runtime.memory.thread_count}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">Model</dt>
              <dd className="font-mono text-[11px] text-slate-800">{model}</dd>
            </div>
          </dl>
        </div>

        <div className="bg-white border border-slate-200/90 rounded-xl p-4">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold text-slate-900 uppercase tracking-wider">MCP Boundary</span>
            <Plug className="w-4 h-4 text-slate-500" />
          </div>
          <div className="text-sm font-semibold text-slate-900">field-ticket-auditor-mcp</div>
          <div className="mt-1 inline-flex px-2 py-0.5 rounded-full text-[10px] font-medium bg-indigo-50 text-indigo-700 border border-indigo-200 uppercase">
            {runtime.mcp.transport}
          </div>
          <dl className="mt-3 space-y-1.5 text-xs">
            <div className="flex justify-between">
              <dt className="text-slate-500">Exposed</dt>
              <dd className="text-slate-800">{runtime.mcp.expose_server ? 'Enabled' : 'Disabled'}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">Registered Tools</dt>
              <dd className="font-mono text-slate-800">{runtime.mcp.inbuilt_tools.length}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-500">Mode</dt>
              <dd className="font-mono text-slate-800">{runtime.mode}</dd>
            </div>
          </dl>
        </div>
      </div>

      <section className="bg-white border border-slate-200/90 rounded-xl p-4">
        <h3 className="text-xs font-semibold text-slate-900 uppercase tracking-wider mb-2.5">
          Registered MCP Tools
        </h3>
        <div className="flex flex-wrap gap-2">
          {runtime.mcp.inbuilt_tools.map((name) => (
            <span
              key={name}
              className="px-2.5 py-1 rounded-lg bg-slate-50 border border-slate-200 font-mono text-xs text-slate-800"
            >
              {name}
            </span>
          ))}
        </div>
      </section>
    </div>
  );
};
