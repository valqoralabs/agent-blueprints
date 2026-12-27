import React, { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Database, X } from 'lucide-react';
import {
  connectDatabase,
  fetchDatabaseTables,
  saveSelectedDatabaseTables,
  type ConnectorsResponse,
  type DatabaseStatus,
  type DictionaryEntry,
  type ExternalTableInfo,
  type SourcesResponse,
} from '../lib/api';

interface DatabaseConnectModalProps {
  open: boolean;
  database: DatabaseStatus | null;
  onClose: () => void;
  onUpdated: (payload: {
    connectors: ConnectorsResponse;
    sources: Omit<SourcesResponse, 'status' | 'dictionary'>;
    dictionary: DictionaryEntry[];
    notice: string;
  }) => void;
}

const ENGINE_OPTIONS: Array<{ id: string; label: string; port: string }> = [
  { id: 'postgresql', label: 'PostgreSQL', port: '5432' },
  { id: 'mssql', label: 'SQL Server / Azure SQL', port: '1433' },
  { id: 'mysql', label: 'MySQL', port: '3306' },
  { id: 'snowflake', label: 'Snowflake', port: '' },
  { id: 'bigquery', label: 'BigQuery', port: '' },
];

export const DatabaseConnectModal: React.FC<DatabaseConnectModalProps> = ({
  open,
  database,
  onClose,
  onUpdated,
}) => {
  const isExternal = database?.provider === 'external';
  const [showForm, setShowForm] = useState(!isExternal);
  const [engine, setEngine] = useState<string>(database?.engine && database.engine !== 'sqlite' ? database.engine : 'postgresql');
  const [dsn, setDsn] = useState('');
  const [host, setHost] = useState('');
  const [port, setPort] = useState('5432');
  const [dbName, setDbName] = useState('');
  const [schema, setSchema] = useState('dbo');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [projectId, setProjectId] = useState('');
  const [dataset, setDataset] = useState('');
  const [credentialsJson, setCredentialsJson] = useState('');
  const [account, setAccount] = useState('');
  const [warehouse, setWarehouse] = useState('');
  const [role, setRole] = useState('');

  const [tables, setTables] = useState<ExternalTableInfo[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setFilter('');
    setExpanded(new Set());
    if (database?.provider === 'external') {
      setShowForm(false);
      setEngine(database.engine || 'postgresql');
      setLoading(true);
      fetchDatabaseTables()
        .then((res) => {
          setTables(res.tables || []);
          const initial = new Set<string>(
            (res.tables || []).filter((t) => t.selected).map((t) => t.table_name),
          );
          setSelected(initial);
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : 'Unable to load tables.');
        })
        .finally(() => setLoading(false));
    } else {
      setShowForm(true);
      setTables([]);
      setSelected(new Set());
    }
  }, [open, database?.provider, database?.engine]);

  const visibleTables = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return tables;
    return tables.filter((t) => t.table_name.toLowerCase().includes(q));
  }, [tables, filter]);

  if (!open) return null;

  const handleEngineChange = (next: string) => {
    setEngine(next);
    const meta = ENGINE_OPTIONS.find((e) => e.id === next);
    setPort(meta?.port || '');
    setError(null);
  };

  const handleTestAndBrowse = async () => {
    setError(null);
    setLoading(true);
    try {
      const payload: Record<string, unknown> = { engine };
      if (engine === 'bigquery') {
        payload.project_id = projectId;
        payload.dataset = dataset;
        payload.credentials_json = credentialsJson;
      } else if (engine === 'snowflake') {
        payload.account = account;
        payload.warehouse = warehouse;
        payload.database = dbName;
        payload.schema = schema || 'PUBLIC';
        payload.role = role;
        payload.username = username;
        payload.password = password;
      } else if (dsn.trim()) {
        payload.dsn = dsn.trim();
      } else {
        payload.host = host;
        payload.port = port;
        payload.database = dbName;
        payload.username = username;
        payload.password = password;
        if (engine === 'mssql') payload.schema = schema || 'dbo';
      }
      const res = await connectDatabase(payload);
      setTables(res.tables || []);
      setSelected(new Set((res.tables || []).filter((t) => t.selected).map((t) => t.table_name)));
      setShowForm(false);
      onUpdated({
        connectors: res.connectors,
        sources: res.sources,
        dictionary: res.dictionary,
        notice: `Connected to ${ENGINE_OPTIONS.find((e) => e.id === engine)?.label || engine} (${(res.tables || []).length} tables discovered).`,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Connection failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveSelection = async () => {
    setError(null);
    setSaving(true);
    try {
      const allSelected = tables.length > 0 && selected.size === tables.length;
      const target = allSelected ? null : Array.from(selected).sort();
      const res = await saveSelectedDatabaseTables(target);
      onUpdated({
        connectors: res.connectors,
        sources: res.sources,
        dictionary: res.dictionary,
        notice: allSelected
          ? `Connected all ${tables.length} database table(s).`
          : `Connected ${selected.size} of ${tables.length} database table(s).`,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save selection.');
    } finally {
      setSaving(false);
    }
  };

  const toggleTable = (name: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const toggleExpand = (name: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const activeLabel = ENGINE_OPTIONS.find((e) => e.id === (database?.engine || engine))?.label || 'SQL Database';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ backgroundColor: 'rgba(17, 20, 24, 0.45)' }}
      onClick={onClose}
    >
      <div
        className="w-full max-w-3xl max-h-[86vh] flex flex-col border bp-radius shadow-xl"
        style={{ backgroundColor: 'var(--bp-bg)', borderColor: 'var(--bp-border-strong)' }}
        onClick={(e) => e.stopPropagation()}
        data-testid="db-connect-modal"
      >
        <div
          className="px-4 py-3 border-b flex items-center justify-between"
          style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)' }}
        >
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4" style={{ color: 'var(--bp-ink-2)' }} />
            <div>
              <div className="text-[13.5px] font-semibold" style={{ color: 'var(--bp-ink)' }}>
                {isExternal && !showForm ? `Connect ${activeLabel} Tables` : 'Connect SQL Database or Warehouse'}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--bp-ink-muted)' }}>
                {isExternal && !showForm
                  ? `Read-only${database?.location_hint ? ` · ${database.location_hint}` : ''} — choose which tables are exposed to Threads and Dictionary.`
                  : 'Read-only credentials stay strictly in memory for this session.'}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {isExternal && (
              <button
                type="button"
                className="bp-btn"
                onClick={() => setShowForm((s) => !s)}
              >
                {showForm ? 'Back to tables' : 'Change connection'}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-1 border-0 bg-transparent cursor-pointer"
              style={{ color: 'var(--bp-ink-muted)' }}
              aria-label="Close"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
          {error && (
            <div
              className="px-3 py-2 text-[12px] border bp-radius"
              style={{ borderColor: '#c23030', backgroundColor: 'var(--bp-surface)', color: '#c23030' }}
            >
              {error}
            </div>
          )}

          {showForm && (
            <div className="space-y-3 border bp-radius p-3.5" style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface-alt)' }}>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                  Engine
                  <select
                    value={engine}
                    onChange={(e) => handleEngineChange(e.target.value)}
                    className="mt-1 w-full px-2 py-1.5 text-[12.5px] border bp-radius"
                    style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                  >
                    {ENGINE_OPTIONS.map((opt) => (
                      <option key={opt.id} value={opt.id}>{opt.label}</option>
                    ))}
                  </select>
                </label>

                {(engine === 'postgresql' || engine === 'mysql' || engine === 'mssql') && (
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Connection DSN (optional — overrides fields below)
                    <input
                      type="password"
                      value={dsn}
                      onChange={(e) => setDsn(e.target.value)}
                      placeholder={`${engine}://readonly:password@host:${port || '5432'}/database`}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                )}
              </div>

              {(engine === 'postgresql' || engine === 'mysql' || engine === 'mssql') && !dsn.trim() && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                  <label className="col-span-2 block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Host
                    <input
                      value={host}
                      onChange={(e) => setHost(e.target.value)}
                      placeholder="db.company.com"
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Port
                    <input
                      value={port}
                      onChange={(e) => setPort(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Database
                    <input
                      value={dbName}
                      onChange={(e) => setDbName(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="col-span-2 block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Read-only Username
                    <input
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="col-span-2 block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Password
                    <input
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                </div>
              )}

              {engine === 'bigquery' && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    GCP Project ID
                    <input
                      value={projectId}
                      onChange={(e) => setProjectId(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Dataset (optional)
                    <input
                      value={dataset}
                      onChange={(e) => setDataset(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="sm:col-span-2 block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Service Account JSON (optional if ADC configured)
                    <textarea
                      rows={3}
                      value={credentialsJson}
                      onChange={(e) => setCredentialsJson(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[11.5px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                </div>
              )}

              {engine === 'snowflake' && (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Account
                    <input
                      value={account}
                      onChange={(e) => setAccount(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Warehouse
                    <input
                      value={warehouse}
                      onChange={(e) => setWarehouse(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Database
                    <input
                      value={dbName}
                      onChange={(e) => setDbName(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Schema
                    <input
                      value={schema}
                      onChange={(e) => setSchema(e.target.value)}
                      placeholder="PUBLIC"
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    User
                    <input
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Password
                    <input
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Role (optional)
                    <input
                      value={role}
                      onChange={(e) => setRole(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                </div>
              )}

              <div className="flex justify-end pt-1">
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleTestAndBrowse()}
                  className="bp-btn-primary"
                >
                  {loading ? 'Connecting…' : 'Test & Browse Tables'}
                </button>
              </div>
            </div>
          )}

          {!showForm && (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-3">
                <input
                  type="text"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  placeholder="Filter tables…"
                  className="w-64 px-2.5 py-1.5 text-[12px] border bp-radius focus:outline-none"
                  style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                />
                <div className="flex items-center gap-2 text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                  <span className="bp-mono bp-tabnum">
                    {selected.size} of {tables.length} selected
                  </span>
                  <button
                    type="button"
                    className="bp-btn"
                    onClick={() => setSelected(new Set(tables.map((t) => t.table_name)))}
                  >
                    Select all
                  </button>
                  <button
                    type="button"
                    className="bp-btn"
                    onClick={() => setSelected(new Set())}
                  >
                    Clear
                  </button>
                </div>
              </div>

              {loading ? (
                <div className="py-10 text-center text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                  Loading available tables…
                </div>
              ) : (
                <div className="border bp-radius divide-y" style={{ borderColor: 'var(--bp-border)' }}>
                  {visibleTables.length === 0 ? (
                    <div className="px-3 py-6 text-center text-[12px]" style={{ color: 'var(--bp-ink-muted)' }}>
                      No matching tables found.
                    </div>
                  ) : (
                    visibleTables.map((tbl) => {
                      const isChecked = selected.has(tbl.table_name);
                      const isOpen = expanded.has(tbl.table_name);
                      return (
                        <div key={tbl.table_name} style={{ borderColor: 'var(--bp-divider-soft)' }}>
                          <div className="px-3 py-2.5 flex items-center justify-between gap-3">
                            <label className="flex items-center gap-2.5 min-w-0 cursor-pointer flex-1">
                              <input
                                type="checkbox"
                                checked={isChecked}
                                onChange={() => toggleTable(tbl.table_name)}
                                data-testid={`db-table-check-${tbl.table_name}`}
                              />
                              <span className="bp-mono text-[12.5px] font-medium truncate" style={{ color: 'var(--bp-ink)' }}>
                                {tbl.table_name}
                              </span>
                            </label>
                            <div className="flex items-center gap-3 shrink-0 text-[11.5px] bp-tabnum" style={{ color: 'var(--bp-ink-muted)' }}>
                              <span>{tbl.row_count.toLocaleString()} rows</span>
                              <span>{tbl.column_count} cols</span>
                              <button
                                type="button"
                                className="bp-btn inline-flex items-center gap-1"
                                onClick={() => toggleExpand(tbl.table_name)}
                                data-testid={`db-table-structure-${tbl.table_name}`}
                              >
                                {isOpen ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                                Structure
                              </button>
                            </div>
                          </div>

                          {isOpen && (
                            <div
                              className="px-4 py-2.5 border-t"
                              style={{ borderColor: 'var(--bp-divider-soft)', backgroundColor: 'var(--bp-surface-alt)' }}
                            >
                              <table className="w-full text-[11.5px] border-collapse">
                                <thead>
                                  <tr style={{ color: 'var(--bp-ink-muted)' }}>
                                    <th className="text-left py-1 pr-3 font-medium">Column</th>
                                    <th className="text-left py-1 pr-3 font-medium">Type</th>
                                    <th className="text-left py-1 font-medium">Sample values</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {tbl.columns.map((c) => (
                                    <tr key={c.column_name} className="border-t" style={{ borderColor: 'var(--bp-divider-soft)' }}>
                                      <td className="py-1 pr-3 bp-mono" style={{ color: 'var(--bp-ink)' }}>{c.column_name}</td>
                                      <td className="py-1 pr-3 bp-mono" style={{ color: 'var(--bp-ink-muted)' }}>{c.inferred_type}</td>
                                      <td className="py-1 bp-mono truncate max-w-[260px]" style={{ color: 'var(--bp-ink-subtle)' }}>
                                        {(c.sample_values || []).join(', ') || '—'}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        <div
          className="px-4 py-3 border-t flex items-center justify-end gap-2"
          style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)' }}
        >
          <button type="button" className="bp-btn" onClick={onClose}>
            Cancel
          </button>
          {!showForm && (
            <button
              type="button"
              disabled={saving || loading}
              className="bp-btn-primary"
              data-testid="db-save-selection"
              onClick={() => void handleSaveSelection()}
            >
              {saving ? 'Saving…' : 'Save Table Selection'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
