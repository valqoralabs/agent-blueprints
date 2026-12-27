import React, { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Database, X } from 'lucide-react';
import {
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

const ENGINE_LABELS: Record<string, string> = {
  postgresql: 'PostgreSQL',
  mssql: 'SQL Server / Azure SQL',
  mysql: 'MySQL',
  snowflake: 'Snowflake',
  bigquery: 'BigQuery',
  sqlite: 'Local SQLite',
};

export const DatabaseConnectModal: React.FC<DatabaseConnectModalProps> = ({
  open,
  database,
  onClose,
  onUpdated,
}) => {
  const isExternal = database?.provider === 'external';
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
      setLoading(true);
      fetchDatabaseTables()
        .then((res) => {
          setTables(res.tables || []);
          setSelected(new Set((res.tables || []).filter((t) => t.selected).map((t) => t.table_name)));
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : 'Unable to load database tables.');
        })
        .finally(() => setLoading(false));
    } else {
      setTables([]);
      setSelected(new Set());
    }
  }, [open, database?.provider]);

  const visibleTables = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return tables;
    return tables.filter((t) => t.table_name.toLowerCase().includes(q));
  }, [tables, filter]);

  if (!open) return null;

  const activeLabel = ENGINE_LABELS[database?.engine || ''] || 'SQL Database';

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
                {isExternal ? `Select ${activeLabel} Tables` : 'Database Connection'}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--bp-ink-muted)' }}>
                {isExternal
                  ? 'Read-only connection managed via deployment settings — choose which tables are exposed to Threads and Dictionary.'
                  : 'Database credentials are managed centrally in deployment settings.'}
              </div>
            </div>
          </div>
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

        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
          {error && (
            <div
              className="px-3 py-2 text-[12px] border bp-radius"
              style={{ borderColor: '#c23030', backgroundColor: 'var(--bp-surface)', color: '#c23030' }}
            >
              {error}
            </div>
          )}

          {!isExternal ? (
            <div
              className="border bp-radius p-4 space-y-2.5 text-[12.5px]"
              style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface-alt)', color: 'var(--bp-ink-2)' }}
            >
              <div className="font-medium" style={{ color: 'var(--bp-ink)' }}>
                Managed in Deployment Settings
              </div>
              <p className="m-0 leading-relaxed" style={{ color: 'var(--bp-ink-muted)' }}>
                To protect credentials and persist connections across restarts, database DSNs and warehouse keys are configured in your platform&apos;s encrypted deployment settings rather than inside this workspace.
              </p>
              <div className="pt-1 text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                Supported read-only engines:{' '}
                <span className="bp-mono" style={{ color: 'var(--bp-ink)' }}>
                  PostgreSQL · SQL Server / Azure SQL · MySQL · Snowflake · BigQuery
                </span>
              </div>
              <p className="m-0 text-[11.5px]" style={{ color: 'var(--bp-ink-subtle)' }}>
                Once connected by an administrator, click Connect here to pick which tables are exposed and inspect column structures.
              </p>
            </div>
          ) : (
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
            {isExternal ? 'Cancel' : 'Close'}
          </button>
          {isExternal && (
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
