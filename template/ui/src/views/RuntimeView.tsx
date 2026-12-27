import React, { useCallback, useEffect, useState } from 'react';
import { Database, FileText, HardDrive, Network, RefreshCw, Save, Shield, Upload } from 'lucide-react';
import {
  fetchSources,
  updateDictionaryEntry,
  uploadSource,
  type AgentStateResponse,
  type DictionaryEntry,
  type SourcesResponse,
  type ThreadSummary,
} from '../lib/api';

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
  const [sources, setSources] = useState<SourcesResponse | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [editing, setEditing] = useState<Record<string, { description: string; aliases: string }>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);

  const loadSources = useCallback(async () => {
    try {
      const data = await fetchSources();
      setSources(data);
    } catch {
      // Optional endpoint during legacy mocked tests
    }
  }, []);

  useEffect(() => {
    void loadSources();
  }, [loadSources]);

  const handleFileUpload = async (file: File | null) => {
    if (!file) return;
    setUploadStatus(`Uploading ${file.name}...`);
    try {
      const buffer = await file.arrayBuffer();
      const bytes = new Uint8Array(buffer);
      let binary = '';
      for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
      const contentBase64 = btoa(binary);
      const res = await uploadSource({ filename: file.name, content_base64: contentBase64 });
      setSources({ status: 'OK', ...res.sources, dictionary: res.dictionary });
      const sheetCount = Number((res.ingested as { sheets_ingested?: number } | undefined)?.sheets_ingested ?? 0);
      setUploadStatus(
        sheetCount > 1
          ? `Indexed ${file.name} (${sheetCount} sheets) successfully.`
          : `Indexed ${file.name} successfully.`,
      );
    } catch (err) {
      setUploadStatus(`Upload failed: ${err instanceof Error ? err.message : 'error'}`);
    }
  };

  const handleSaveDictionary = async (entry: DictionaryEntry) => {
    const key = `${entry.table_name}.${entry.column_name}`;
    const draft = editing[key] || { description: entry.description, aliases: entry.aliases };
    setSavingKey(key);
    try {
      const res = await updateDictionaryEntry({
        table_name: entry.table_name,
        column_name: entry.column_name,
        description: draft.description,
        aliases: draft.aliases,
      });
      setSources((prev) =>
        prev
          ? {
              ...prev,
              dictionary: prev.dictionary.map((d) =>
                d.table_name === entry.table_name && d.column_name === entry.column_name ? res.entry : d,
              ),
            }
          : prev,
      );
    } finally {
      setSavingKey(null);
    }
  };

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

      {/* Structured + Unstructured Data Sources & Editable Data Dictionary */}
      <section className="rounded-2xl border border-slate-200/90 bg-white p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Data Sources &amp; Dictionary</h3>
            <p className="text-xs text-slate-500">
              Upload structured <code className="font-mono">.csv/.xlsx</code> tables or unstructured documents (<code className="font-mono">.md, .txt, .docx, .pdf</code>) and annotate column meanings.
            </p>
          </div>
          <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            <span>Upload Source</span>
            <input
              type="file"
              accept=".csv,.xlsx,.md,.markdown,.txt,.docx,.pdf"
              className="hidden"
              onChange={(e) => void handleFileUpload(e.target.files?.[0] || null)}
            />
          </label>
        </div>

        {uploadStatus && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
            {uploadStatus}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200/80 divide-y divide-slate-100">
            <div className="px-3.5 py-2 bg-slate-50/70 text-[11px] font-semibold text-slate-700">
              Structured Tables ({sources?.tables.length ?? 0})
            </div>
            {(sources?.tables || []).map((t) => (
              <div key={t.table_name} className="px-3.5 py-2.5 flex items-center justify-between text-xs">
                <span className="font-mono font-semibold text-slate-900">{t.table_name}</span>
                <span className="text-[11px] text-slate-500 font-mono">
                  {t.row_count} rows · {t.column_count} cols
                </span>
              </div>
            ))}
          </div>

          <div className="rounded-xl border border-slate-200/80 divide-y divide-slate-100">
            <div className="px-3.5 py-2 bg-slate-50/70 text-[11px] font-semibold text-slate-700">
              Indexed Documents ({sources?.documents.length ?? 0})
            </div>
            {(sources?.documents || []).map((d) => (
              <div key={d.doc_id} className="px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 min-w-0">
                  <FileText className="w-3.5 h-3.5 text-indigo-500 shrink-0" />
                  <span className="font-mono text-slate-900 truncate">{d.filename}</span>
                </span>
                <span className="text-[11px] text-slate-500 font-mono shrink-0">
                  {d.chunk_count} chunks
                </span>
              </div>
            ))}
          </div>
        </div>

        {sources && sources.dictionary.length > 0 && (
          <div className="rounded-xl border border-slate-200/80 overflow-hidden">
            <div className="px-3.5 py-2 bg-slate-50/70 text-[11px] font-semibold text-slate-700 border-b border-slate-100">
              Editable Data Dictionary ({sources.dictionary.length} columns)
            </div>
            <div className="overflow-x-auto max-h-72">
              <table className="w-full text-[11px] text-left border-collapse">
                <thead className="bg-slate-50 sticky top-0">
                  <tr>
                    <th className="px-3 py-2 font-semibold text-slate-600 border-b border-slate-100">Column</th>
                    <th className="px-3 py-2 font-semibold text-slate-600 border-b border-slate-100">Type</th>
                    <th className="px-3 py-2 font-semibold text-slate-600 border-b border-slate-100">Description</th>
                    <th className="px-3 py-2 font-semibold text-slate-600 border-b border-slate-100">Aliases</th>
                    <th className="px-3 py-2 border-b border-slate-100" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {sources.dictionary.slice(0, 40).map((entry) => {
                    const key = `${entry.table_name}.${entry.column_name}`;
                    const draft = editing[key] ?? { description: entry.description, aliases: entry.aliases };
                    return (
                      <tr key={key}>
                        <td className="px-3 py-2 font-mono text-slate-900 whitespace-nowrap">{key}</td>
                        <td className="px-3 py-2 font-mono text-slate-500 whitespace-nowrap">{entry.inferred_type}</td>
                        <td className="px-3 py-2 min-w-[200px]">
                          <input
                            type="text"
                            value={draft.description}
                            placeholder="Define business meaning..."
                            onChange={(e) =>
                              setEditing((prev) => ({
                                ...prev,
                                [key]: { ...draft, description: e.target.value },
                              }))
                            }
                            className="w-full px-2 py-1 rounded border border-slate-200 text-[11px] focus:outline-none focus:border-indigo-500"
                          />
                        </td>
                        <td className="px-3 py-2 min-w-[130px]">
                          <input
                            type="text"
                            value={draft.aliases}
                            placeholder="e.g. cost, total"
                            onChange={(e) =>
                              setEditing((prev) => ({
                                ...prev,
                                [key]: { ...draft, aliases: e.target.value },
                              }))
                            }
                            className="w-full px-2 py-1 rounded border border-slate-200 text-[11px] focus:outline-none focus:border-indigo-500"
                          />
                        </td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            disabled={savingKey === key}
                            onClick={() => void handleSaveDictionary(entry)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-200 hover:bg-slate-50 text-[10.5px] font-medium text-slate-700 disabled:opacity-50"
                          >
                            <Save className="w-3 h-3" />
                            Save
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
