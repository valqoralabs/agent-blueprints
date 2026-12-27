import React, { useEffect, useMemo, useState } from 'react';
import { FolderOpen, Table2, X } from 'lucide-react';
import {
  browseCloudDrive,
  importCloudItems,
  previewCloudItem,
  type CloudBrowseItem,
  type CloudDriveStatus,
  type CloudImportItemSpec,
  type CloudItemStructurePreview,
  type ConnectorsResponse,
  type DictionaryEntry,
  type SourcesResponse,
} from '../lib/api';

interface CloudConnectModalProps {
  drive: CloudDriveStatus | null;
  onClose: () => void;
  onOpenDictionary: () => void;
  onUpdated: (payload: {
    connectors: ConnectorsResponse;
    sources: Omit<SourcesResponse, 'status' | 'dictionary'>;
    dictionary: DictionaryEntry[];
    notice: string;
  }) => void;
}

interface ItemStructureDraft {
  tableName: string;
  selectedColumns: Set<string>;
  columnTypes: Record<string, string>;
}

const KIND_LABELS: Record<CloudBrowseItem['kind'], string> = {
  sharepoint_list: 'SharePoint List',
  table_file: 'Table File',
  document: 'Document',
};

const SECRET_HINTS: Record<string, { scope: string; auth: string }> = {
  sharepoint: {
    scope: 'SHAREPOINT_SITE_ID (optional: SHAREPOINT_FOLDER_PATH, SHAREPOINT_DRIVE_ID)',
    auth: 'MS_GRAPH_TENANT_ID, MS_GRAPH_CLIENT_ID, MS_GRAPH_CLIENT_SECRET',
  },
  onedrive: {
    scope: 'ONEDRIVE_USER_ID (optional: ONEDRIVE_FOLDER_PATH)',
    auth: 'MS_GRAPH_TENANT_ID, MS_GRAPH_CLIENT_ID, MS_GRAPH_CLIENT_SECRET',
  },
  google_drive: {
    scope: 'GDRIVE_FOLDER_ID',
    auth: 'GDRIVE_CREDENTIALS_JSON (or GDRIVE_CLIENT_ID, GDRIVE_CLIENT_SECRET, GDRIVE_REFRESH_TOKEN)',
  },
};

export const CloudConnectModal: React.FC<CloudConnectModalProps> = ({
  drive,
  onClose,
  onOpenDictionary,
  onUpdated,
}) => {
  const provider = drive?.id || '';
  const [items, setItems] = useState<CloudBrowseItem[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [previews, setPreviews] = useState<Record<string, CloudItemStructurePreview>>({});
  const [drafts, setDrafts] = useState<Record<string, ItemStructureDraft>>({});
  const [previewLoading, setPreviewLoading] = useState<string | null>(null);
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importedCount, setImportedCount] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!drive) return;
    setError(null);
    setImportedCount(null);
    setItems([]);
    setSelectedIds(new Set());
    setPreviews({});
    setDrafts({});
    setFilter('');
    if (drive.configured) {
      setLoading(true);
      browseCloudDrive(drive.id)
        .then((res) => setItems(res.items || []))
        .catch((err) => {
          setError(err instanceof Error ? err.message : 'Unable to browse accessible items.');
        })
        .finally(() => setLoading(false));
    }
  }, [drive]);

  const visibleItems = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (i) =>
        i.display_name.toLowerCase().includes(q) ||
        i.format.toLowerCase().includes(q) ||
        KIND_LABELS[i.kind].toLowerCase().includes(q),
    );
  }, [items, filter]);

  if (!drive) return null;

  const secretHint = SECRET_HINTS[provider] || SECRET_HINTS.sharepoint;

  const handleInspectStructure = async (item: CloudBrowseItem) => {
    if (previews[item.id]) {
      setPreviews((prev) => {
        const copy = { ...prev };
        delete copy[item.id];
        return copy;
      });
      return;
    }
    setError(null);
    setPreviewLoading(item.id);
    try {
      const res = await previewCloudItem(provider, item.id, item.kind, item.name);
      const pv = res.preview;
      setPreviews((prev) => ({ ...prev, [item.id]: pv }));
      if (pv.columns?.length) {
        const colTypes: Record<string, string> = {};
        pv.columns.forEach((c) => {
          colTypes[c.column_name] = ['INTEGER', 'REAL', 'TEXT'].includes(c.inferred_type)
            ? c.inferred_type
            : 'TEXT';
        });
        setDrafts((prev) => ({
          ...prev,
          [item.id]: {
            tableName: pv.suggested_table_name || '',
            selectedColumns: new Set(pv.columns.map((c) => c.column_name)),
            columnTypes: colTypes,
          },
        }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to inspect item structure.');
    } finally {
      setPreviewLoading(null);
    }
  };

  const toggleItem = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleImportSelected = async () => {
    const specs: CloudImportItemSpec[] = items
      .filter((it) => selectedIds.has(it.id))
      .map((it) => {
        const draft = drafts[it.id];
        const spec: CloudImportItemSpec = { id: it.id, kind: it.kind, name: it.name };
        if (draft && (it.kind === 'sharepoint_list' || it.kind === 'table_file')) {
          if (draft.tableName.trim()) spec.table_name = draft.tableName.trim();
          spec.selected_columns = Array.from(draft.selectedColumns);
          spec.column_types = draft.columnTypes;
        }
        return spec;
      });
    if (specs.length === 0) return;

    setError(null);
    setImporting(true);
    try {
      const res = await importCloudItems(provider, specs);
      setImportedCount(res.imported.length);
      onUpdated({
        connectors: res.connectors,
        sources: res.sources,
        dictionary: res.dictionary,
        notice: `Connected ${res.imported.length} item(s) from ${drive.label}.`,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Import failed.');
    } finally {
      setImporting(false);
    }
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
        data-testid={`cloud-connect-modal-${provider}`}
      >
        <div
          className="px-4 py-3 border-b flex items-center justify-between"
          style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)' }}
        >
          <div className="flex items-center gap-2">
            <FolderOpen className="w-4 h-4" style={{ color: 'var(--bp-ink-2)' }} />
            <div>
              <div className="text-[13.5px] font-semibold" style={{ color: 'var(--bp-ink)' }}>
                Connect {drive.label}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--bp-ink-muted)' }}>
                {drive.configured
                  ? 'Select accessible lists, spreadsheets, or documents and inspect their structure before importing.'
                  : `${drive.label} credentials are managed centrally in deployment settings.`}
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

          {importedCount !== null && (
            <div
              className="px-3 py-2.5 text-[12px] border bp-radius flex items-center justify-between gap-3"
              style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-surface)', color: 'var(--bp-ink)' }}
            >
              <span>Connected {importedCount} item(s) from {drive.label}.</span>
              <button
                type="button"
                className="bp-btn"
                onClick={() => {
                  onClose();
                  onOpenDictionary();
                }}
              >
                Open Data Dictionary →
              </button>
            </div>
          )}

          {!drive.configured ? (
            <div
              className="border bp-radius p-4 space-y-3 text-[12.5px]"
              style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface-alt)', color: 'var(--bp-ink-2)' }}
            >
              <div className="font-medium" style={{ color: 'var(--bp-ink)' }}>
                Configured via Deployment Settings
              </div>
              <p className="m-0 leading-relaxed" style={{ color: 'var(--bp-ink-muted)' }}>
                Access tokens and service credentials are never entered in this app. Ask an administrator to add the encrypted secrets below in your platform&apos;s deployment settings so the connection persists across restarts.
              </p>
              <div
                className="border bp-radius p-3 space-y-2 text-[11.5px]"
                style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)' }}
              >
                <div>
                  <div className="uppercase tracking-[0.04em] text-[10.5px] font-semibold" style={{ color: 'var(--bp-ink-subtle)' }}>
                    Scope
                  </div>
                  <div className="bp-mono mt-0.5" style={{ color: 'var(--bp-ink)' }}>
                    {secretHint.scope}
                  </div>
                </div>
                <div>
                  <div className="uppercase tracking-[0.04em] text-[10.5px] font-semibold" style={{ color: 'var(--bp-ink-subtle)' }}>
                    Credentials (Secret)
                  </div>
                  <div className="bp-mono mt-0.5" style={{ color: 'var(--bp-ink)' }}>
                    {secretHint.auth}
                  </div>
                </div>
              </div>
              <p className="m-0 text-[11.5px]" style={{ color: 'var(--bp-ink-subtle)' }}>
                Once enabled, clicking Connect here opens the live {drive.label} explorer where you can pick lists, tables, and files and configure columns &amp; types before importing.
              </p>
            </div>
          ) : loading ? (
            <div className="py-10 text-center text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
              Loading accessible {drive.label} items…
            </div>
          ) : items.length === 0 ? (
            <div className="py-10 text-center text-[12.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
              No supported lists, tables, or documents found in the configured {drive.label} scope.
            </div>
          ) : (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-3">
                <input
                  type="text"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  placeholder="Filter accessible lists & files…"
                  className="w-64 px-2.5 py-1.5 text-[12px] border bp-radius focus:outline-none"
                  style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                />
                <span className="text-[11.5px] bp-mono bp-tabnum" style={{ color: 'var(--bp-ink-muted)' }}>
                  {selectedIds.size} of {items.length} selected
                </span>
              </div>

              <div className="border bp-radius divide-y" style={{ borderColor: 'var(--bp-border)' }}>
                {visibleItems.map((item) => {
                  const checked = selectedIds.has(item.id);
                  const pv = previews[item.id];
                  const draft = drafts[item.id];
                  return (
                    <div key={item.id} style={{ borderColor: 'var(--bp-divider-soft)' }}>
                      <div className="px-3 py-2.5 flex items-center justify-between gap-3">
                        <label className="flex items-center gap-2.5 min-w-0 cursor-pointer flex-1">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleItem(item.id)}
                          />
                          <div className="min-w-0">
                            <div className="text-[12.5px] font-medium truncate" style={{ color: 'var(--bp-ink)' }}>
                              {item.display_name}
                            </div>
                            {item.description && (
                              <div className="text-[11px] truncate" style={{ color: 'var(--bp-ink-muted)' }}>
                                {item.description}
                              </div>
                            )}
                          </div>
                        </label>
                        <div className="flex items-center gap-2 shrink-0">
                          <span
                            className="text-[10.5px] bp-mono px-1.5 py-0.5 border bp-radius"
                            style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)', color: 'var(--bp-ink-muted)' }}
                          >
                            {KIND_LABELS[item.kind]} · {item.format.toUpperCase()}
                          </span>
                          {(item.kind === 'sharepoint_list' || item.kind === 'table_file') && (
                            <button
                              type="button"
                              className="bp-btn inline-flex items-center gap-1"
                              disabled={previewLoading === item.id}
                              onClick={() => void handleInspectStructure(item)}
                            >
                              <Table2 className="w-3 h-3" />
                              {previewLoading === item.id
                                ? 'Loading…'
                                : pv
                                  ? 'Hide Structure'
                                  : 'Inspect Structure'}
                            </button>
                          )}
                        </div>
                      </div>

                      {pv && draft && (
                        <div
                          className="px-4 py-3 border-t space-y-2.5"
                          style={{ borderColor: 'var(--bp-divider-soft)', backgroundColor: 'var(--bp-surface-alt)' }}
                        >
                          <div className="flex items-center justify-between gap-4">
                            <label className="flex items-center gap-2 text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                              Target table name
                              <input
                                value={draft.tableName}
                                onChange={(e) =>
                                  setDrafts((prev) => ({
                                    ...prev,
                                    [item.id]: { ...draft, tableName: e.target.value },
                                  }))
                                }
                                className="px-2 py-1 text-[12px] bp-mono border bp-radius"
                                style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                              />
                            </label>
                            <span className="text-[11px] bp-mono" style={{ color: 'var(--bp-ink-subtle)' }}>
                              ~{pv.row_count_estimate ?? 0} sample/est. rows
                            </span>
                          </div>
                          <table className="w-full text-[11.5px] border-collapse">
                            <thead>
                              <tr style={{ color: 'var(--bp-ink-muted)' }}>
                                <th className="w-7 text-left py-1">Use</th>
                                <th className="text-left py-1 pr-3 font-medium">Column</th>
                                <th className="text-left py-1 pr-3 font-medium w-28">Type</th>
                                <th className="text-left py-1 font-medium">Samples</th>
                              </tr>
                            </thead>
                            <tbody>
                              {pv.columns.map((col) => {
                                const useCol = draft.selectedColumns.has(col.column_name);
                                return (
                                  <tr key={col.column_name} className="border-t" style={{ borderColor: 'var(--bp-divider-soft)' }}>
                                    <td className="py-1">
                                      <input
                                        type="checkbox"
                                        checked={useCol}
                                        onChange={() => {
                                          const nextCols = new Set(draft.selectedColumns);
                                          if (nextCols.has(col.column_name)) nextCols.delete(col.column_name);
                                          else nextCols.add(col.column_name);
                                          setDrafts((prev) => ({
                                            ...prev,
                                            [item.id]: { ...draft, selectedColumns: nextCols },
                                          }));
                                        }}
                                      />
                                    </td>
                                    <td className="py-1 pr-3 bp-mono" style={{ color: 'var(--bp-ink)' }}>{col.column_name}</td>
                                    <td className="py-1 pr-3">
                                      <select
                                        value={draft.columnTypes[col.column_name] || 'TEXT'}
                                        onChange={(e) =>
                                          setDrafts((prev) => ({
                                            ...prev,
                                            [item.id]: {
                                              ...draft,
                                              columnTypes: { ...draft.columnTypes, [col.column_name]: e.target.value },
                                            },
                                          }))
                                        }
                                        className="px-1.5 py-0.5 text-[11px] bp-mono border bp-radius"
                                        style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                                      >
                                        <option value="TEXT">TEXT</option>
                                        <option value="INTEGER">INTEGER</option>
                                        <option value="REAL">REAL</option>
                                      </select>
                                    </td>
                                    <td className="py-1 bp-mono truncate max-w-[240px]" style={{ color: 'var(--bp-ink-subtle)' }}>
                                      {(col.sample_values || []).join(', ') || '—'}
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div
          className="px-4 py-3 border-t flex items-center justify-end gap-2"
          style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)' }}
        >
          <button type="button" className="bp-btn" onClick={onClose}>
            Close
          </button>
          {drive.configured && items.length > 0 && (
            <button
              type="button"
              disabled={importing || selectedIds.size === 0}
              className="bp-btn-primary"
              data-testid="cloud-import-selected"
              onClick={() => void handleImportSelected()}
            >
              {importing ? 'Connecting…' : `Connect Selected (${selectedIds.size})`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
