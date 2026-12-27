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

export const CloudConnectModal: React.FC<CloudConnectModalProps> = ({
  drive,
  onClose,
  onOpenDictionary,
  onUpdated,
}) => {
  const provider = drive?.id || '';
  const [showAuth, setShowAuth] = useState(true);
  const [authMode, setAuthMode] = useState<'token' | 'app'>('token');
  const [siteId, setSiteId] = useState('');
  const [folderPath, setFolderPath] = useState('');
  const [userId, setUserId] = useState('');
  const [folderId, setFolderId] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [tenantId, setTenantId] = useState('');
  const [clientId, setClientId] = useState('');
  const [clientSecret, setClientSecret] = useState('');
  const [refreshToken, setRefreshToken] = useState('');
  const [serviceAccountJson, setServiceAccountJson] = useState('');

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
      setShowAuth(false);
      setLoading(true);
      browseCloudDrive(drive.id)
        .then((res) => setItems(res.items || []))
        .catch((err) => {
          setShowAuth(true);
          setError(err instanceof Error ? err.message : 'Unable to browse source.');
        })
        .finally(() => setLoading(false));
    } else {
      setShowAuth(true);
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

  const buildConfig = (): Record<string, string> => {
    const cfg: Record<string, string> = {};
    if (provider === 'sharepoint') {
      if (siteId.trim()) cfg.site_id = siteId.trim();
      if (folderPath.trim()) cfg.folder_path = folderPath.trim();
      if (authMode === 'token' && accessToken.trim()) cfg.access_token = accessToken.trim();
      if (authMode === 'app') {
        if (tenantId.trim()) cfg.tenant_id = tenantId.trim();
        if (clientId.trim()) cfg.client_id = clientId.trim();
        if (clientSecret.trim()) cfg.client_secret = clientSecret.trim();
      }
    } else if (provider === 'onedrive') {
      if (userId.trim()) cfg.user_id = userId.trim();
      if (folderPath.trim()) cfg.folder_path = folderPath.trim();
      if (authMode === 'token' && accessToken.trim()) cfg.access_token = accessToken.trim();
      if (authMode === 'app') {
        if (tenantId.trim()) cfg.tenant_id = tenantId.trim();
        if (clientId.trim()) cfg.client_id = clientId.trim();
        if (clientSecret.trim()) cfg.client_secret = clientSecret.trim();
      }
    } else if (provider === 'google_drive') {
      if (folderId.trim()) cfg.folder_id = folderId.trim();
      if (authMode === 'token' && accessToken.trim()) cfg.access_token = accessToken.trim();
      if (authMode === 'app') {
        if (serviceAccountJson.trim()) cfg.credentials_json = serviceAccountJson.trim();
        if (clientId.trim()) cfg.client_id = clientId.trim();
        if (clientSecret.trim()) cfg.client_secret = clientSecret.trim();
        if (refreshToken.trim()) cfg.refresh_token = refreshToken.trim();
      }
    }
    return cfg;
  };

  const handleConnectBrowse = async () => {
    setError(null);
    setLoading(true);
    try {
      const res = await browseCloudDrive(provider, buildConfig());
      setItems(res.items || []);
      setShowAuth(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to connect and list items.');
    } finally {
      setLoading(false);
    }
  };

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

  const helperLabel =
    provider === 'sharepoint'
      ? 'Inspect accessible SharePoint Lists and Document Library files, configure columns & types, and connect.'
      : provider === 'onedrive'
        ? 'Browse OneDrive spreadsheets, Parquet files, and documents before importing.'
        : 'Browse Google Drive folders (Google Sheets & Docs supported) and inspect tabular structure before importing.';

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
                {helperLabel}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {items.length > 0 && (
              <button
                type="button"
                className="bp-btn"
                onClick={() => setShowAuth((s) => !s)}
              >
                {showAuth ? 'Hide credentials' : 'Edit connection'}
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

          {showAuth && (
            <div className="space-y-3 border bp-radius p-3.5" style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface-alt)' }}>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {provider === 'sharepoint' && (
                  <>
                    <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                      SharePoint Site URL or Site ID
                      <input
                        value={siteId}
                        onChange={(e) => setSiteId(e.target.value)}
                        placeholder="contoso.sharepoint.com:/sites/operations"
                        className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                        style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                      />
                    </label>
                    <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                      Document Library Folder (optional)
                      <input
                        value={folderPath}
                        onChange={(e) => setFolderPath(e.target.value)}
                        placeholder="Shared Reports/2026"
                        className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                        style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                      />
                    </label>
                  </>
                )}

                {provider === 'onedrive' && (
                  <>
                    <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                      User ID or Email (optional)
                      <input
                        value={userId}
                        onChange={(e) => setUserId(e.target.value)}
                        placeholder="analyst@company.com"
                        className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                        style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                      />
                    </label>
                    <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                      Folder Path (optional)
                      <input
                        value={folderPath}
                        onChange={(e) => setFolderPath(e.target.value)}
                        placeholder="Operations/Exports"
                        className="mt-1 w-full px-2 py-1.5 text-[12px] border bp-radius"
                        style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                      />
                    </label>
                  </>
                )}

                {provider === 'google_drive' && (
                  <label className="sm:col-span-2 block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Google Drive Folder ID
                    <input
                      value={folderId}
                      onChange={(e) => setFolderId(e.target.value)}
                      placeholder="1AbCdEfGhIjKlMnOpQrStUvWxYz"
                      className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                )}
              </div>

              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  className={authMode === 'token' ? 'bp-btn-primary' : 'bp-btn'}
                  onClick={() => setAuthMode('token')}
                >
                  Access Token
                </button>
                <button
                  type="button"
                  className={authMode === 'app' ? 'bp-btn-primary' : 'bp-btn'}
                  onClick={() => setAuthMode('app')}
                >
                  {provider === 'google_drive' ? 'Service Account / OAuth' : 'Azure App Credentials'}
                </button>
              </div>

              {authMode === 'token' ? (
                <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                  Read-only Access Token
                  <input
                    type="password"
                    value={accessToken}
                    onChange={(e) => setAccessToken(e.target.value)}
                    placeholder="Bearer token (kept strictly in memory)"
                    className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                    style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                  />
                </label>
              ) : provider === 'google_drive' ? (
                <div className="space-y-2.5">
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Service Account JSON
                    <textarea
                      rows={3}
                      value={serviceAccountJson}
                      onChange={(e) => setServiceAccountJson(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[11.5px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <div className="grid grid-cols-3 gap-2">
                    <input
                      placeholder="OAuth Client ID"
                      value={clientId}
                      onChange={(e) => setClientId(e.target.value)}
                      className="px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                    <input
                      type="password"
                      placeholder="Client Secret"
                      value={clientSecret}
                      onChange={(e) => setClientSecret(e.target.value)}
                      className="px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                    <input
                      type="password"
                      placeholder="Refresh Token"
                      value={refreshToken}
                      onChange={(e) => setRefreshToken(e.target.value)}
                      className="px-2 py-1.5 text-[12px] border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Tenant ID
                    <input
                      value={tenantId}
                      onChange={(e) => setTenantId(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Client ID
                    <input
                      value={clientId}
                      onChange={(e) => setClientId(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                  <label className="block text-[11.5px]" style={{ color: 'var(--bp-ink-muted)' }}>
                    Client Secret
                    <input
                      type="password"
                      value={clientSecret}
                      onChange={(e) => setClientSecret(e.target.value)}
                      className="mt-1 w-full px-2 py-1.5 text-[12px] bp-mono border bp-radius"
                      style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)', color: 'var(--bp-ink)' }}
                    />
                  </label>
                </div>
              )}

              <div className="flex items-center justify-between pt-1">
                <span className="text-[11px]" style={{ color: 'var(--bp-ink-subtle)' }}>
                  Credentials can also be supplied via Studio Secrets environment variables.
                </span>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleConnectBrowse()}
                  className="bp-btn-primary"
                  data-testid="cloud-connect-browse"
                >
                  {loading ? 'Connecting…' : 'Connect & Inspect'}
                </button>
              </div>
            </div>
          )}

          {items.length > 0 && (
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
          {items.length > 0 && (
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
