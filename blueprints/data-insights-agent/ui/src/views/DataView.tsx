import React, { useRef } from 'react';
import { RefreshCw, Upload } from 'lucide-react';
import type { ConnectorsResponse, SourcesResponse } from '../lib/api';

interface DataViewProps {
  sources: SourcesResponse | null;
  connectors: ConnectorsResponse | null;
  syncingProvider: string | null;
  uploadNotice: string | null;
  readOnly?: boolean;
  onAttachFile: (file: File) => void;
  onSyncConnector: (provider?: string) => void;
  onOpenDatabaseConnect: () => void;
  onOpenCloudConnect: (provider: string) => void;
}

const ENGINE_LABELS: Record<string, string> = {
  postgresql: 'PostgreSQL',
  mssql: 'SQL Server / Azure SQL',
  mysql: 'MySQL',
  snowflake: 'Snowflake',
  bigquery: 'BigQuery',
  sqlite: 'Local SQLite',
};

export const DataView: React.FC<DataViewProps> = ({
  sources,
  connectors,
  syncingProvider,
  uploadNotice,
  readOnly = false,
  onAttachFile,
  onSyncConnector,
  onOpenDatabaseConnect,
  onOpenCloudConnect,
}) => {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const dbEngine = connectors?.database?.engine || 'sqlite';
  const dbLabel = ENGINE_LABELS[dbEngine] || dbEngine;
  const supportedEngines = (connectors?.database?.supported_engines || [
    'postgresql',
    'mssql',
    'mysql',
    'snowflake',
    'bigquery',
  ])
    .map((e) => ENGINE_LABELS[e] || e)
    .join(' · ');

  return (
    <div className="max-w-5xl mx-auto px-6 py-8 space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-[16px] font-semibold" style={{ color: 'var(--bp-ink)' }}>
            Connected Data &amp; Documents
          </h1>
          <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--bp-ink-muted)' }}>
            Read-only SQL databases, warehouses, cloud drives, and uploaded files (CSV, XLSX, Parquet, PDF/OCR, DOCX).
          </p>
        </div>
        <div>
          {!readOnly ? (
            <>
              <input
                ref={fileRef}
                type="file"
                accept=".csv,.xlsx,.parquet,.pdf,.docx,.md,.markdown,.txt,.png,.jpg,.jpeg,.tif,.tiff,.webp"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) onAttachFile(f);
                  e.target.value = '';
                }}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="bp-btn-primary"
              >
                <Upload className="w-3.5 h-3.5" />
                Upload File
              </button>
            </>
          ) : (
            <span
              className="text-[11px] bp-mono px-2 py-1 bp-radius border"
              style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)', color: 'var(--bp-ink-muted)' }}
            >
              Read-only access
            </span>
          )}
        </div>
      </div>

      {uploadNotice && (
        <div
          className="px-3 py-2 text-[12px] border bp-radius"
          style={{
            borderColor: 'var(--bp-border)',
            backgroundColor: 'var(--bp-surface)',
            color: 'var(--bp-ink-2)',
          }}
        >
          {uploadNotice}
        </div>
      )}

      {connectors && (
        <div className="border bp-radius overflow-hidden" style={{ borderColor: 'var(--bp-border)' }}>
          <div
            className="px-3 py-2 border-b text-[11px] font-semibold uppercase tracking-[0.04em] flex items-center justify-between"
            style={{
              borderColor: 'var(--bp-border)',
              backgroundColor: 'var(--bp-surface)',
              color: 'var(--bp-ink-muted)',
            }}
          >
            <span>Connected Sources</span>
            <span className="font-normal normal-case tracking-normal text-[11px]">
              OCR enabled for scanned PDFs &amp; images
            </span>
          </div>
          <div className="divide-y" style={{ borderColor: 'var(--bp-divider-soft)', backgroundColor: 'var(--bp-bg)' }}>
            <div className="px-3 py-2.5 flex items-center justify-between gap-4 text-[12.5px]">
              <div>
                <div className="font-medium" style={{ color: 'var(--bp-ink)' }}>
                  {dbLabel}
                  <span className="ml-2 text-[11px] bp-mono" style={{ color: 'var(--bp-ink-muted)' }}>
                    {connectors.database.read_only ? 'read-only' : 'local'}
                  </span>
                </div>
                <div className="text-[11.5px] mt-0.5" style={{ color: 'var(--bp-ink-muted)' }}>
                  {connectors.database.provider === 'external' &&
                  typeof connectors.database.selected_tables_count === 'number' &&
                  typeof connectors.database.available_tables_count === 'number'
                    ? `${connectors.database.selected_tables_count} of ${connectors.database.available_tables_count} tables connected · Supported: ${supportedEngines}`
                    : `Supported engines: ${supportedEngines}`}
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <span
                  className="text-[11px] bp-mono px-2 py-0.5 bp-radius border"
                  style={{
                    borderColor: 'var(--bp-border)',
                    backgroundColor: 'var(--bp-surface)',
                    color: 'var(--bp-ink-2)',
                  }}
                >
                  Active
                </span>
                {!readOnly && (
                  <button
                    type="button"
                    onClick={onOpenDatabaseConnect}
                    className="bp-btn"
                    data-testid="db-connect-btn"
                  >
                    Connect
                  </button>
                )}
              </div>
            </div>

            {connectors.cloud_drives.map((drive) => (
              <div
                key={drive.id}
                className="px-3 py-2.5 flex items-center justify-between gap-4 text-[12.5px]"
                style={{ borderColor: 'var(--bp-divider-soft)' }}
              >
                <div>
                  <div className="font-medium" style={{ color: 'var(--bp-ink)' }}>
                    {drive.label}
                  </div>
                  <div className="text-[11.5px] mt-0.5" style={{ color: 'var(--bp-ink-muted)' }}>
                    {drive.last_error
                      ? `Last error: ${drive.last_error}`
                      : drive.configured
                        ? drive.last_synced_at
                          ? `Last synced ${drive.last_synced_at} (${drive.files_synced} item(s))`
                          : 'Connected — click Connect to browse tables & files'
                        : 'Managed in deployment settings — click Connect for setup & table browser'}
                  </div>
                </div>
                {!readOnly && (
                  <div className="flex items-center gap-2 shrink-0">
                    {drive.configured && (
                      <button
                        type="button"
                        disabled={syncingProvider !== null}
                        onClick={() => onSyncConnector(drive.id)}
                        className="bp-btn inline-flex items-center gap-1.5"
                      >
                        <RefreshCw className="w-3 h-3" />
                        {syncingProvider === drive.id ? 'Syncing…' : 'Sync Now'}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onOpenCloudConnect(drive.id)}
                      className="bp-btn"
                      data-testid={`cloud-connect-${drive.id}`}
                    >
                      Connect
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="border bp-radius overflow-hidden" style={{ borderColor: 'var(--bp-border)' }}>
        <div
          className="px-3 py-2 border-b text-[11px] font-semibold uppercase tracking-[0.04em]"
          style={{
            borderColor: 'var(--bp-border)',
            backgroundColor: 'var(--bp-surface)',
            color: 'var(--bp-ink-muted)',
          }}
        >
          Structured Tables ({sources?.tables.length ?? 0})
        </div>
        <table className="bp-table">
          <thead>
            <tr>
              <th>Table</th>
              <th>Origin</th>
              <th className="text-right">Rows</th>
              <th className="text-right">Columns</th>
            </tr>
          </thead>
          <tbody>
            {(sources?.tables || []).map((t) => (
              <tr key={t.table_name}>
                <td className="bp-mono" style={{ color: 'var(--bp-ink)' }}>{t.table_name}</td>
                <td>{t.origin}</td>
                <td className="bp-tabnum text-right">{t.row_count.toLocaleString()}</td>
                <td className="bp-tabnum text-right">{t.column_count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="border bp-radius overflow-hidden" style={{ borderColor: 'var(--bp-border)' }}>
        <div
          className="px-3 py-2 border-b text-[11px] font-semibold uppercase tracking-[0.04em]"
          style={{
            borderColor: 'var(--bp-border)',
            backgroundColor: 'var(--bp-surface)',
            color: 'var(--bp-ink-muted)',
          }}
        >
          Indexed Documents ({sources?.documents.length ?? 0})
        </div>
        <table className="bp-table">
          <thead>
            <tr>
              <th>Filename</th>
              <th>Category</th>
              <th className="text-right">Chunks</th>
              <th className="text-right">Characters</th>
            </tr>
          </thead>
          <tbody>
            {(sources?.documents || []).map((d) => (
              <tr key={d.doc_id}>
                <td className="bp-mono" style={{ color: 'var(--bp-ink)' }}>{d.filename}</td>
                <td>{d.category}</td>
                <td className="bp-tabnum text-right">{d.chunk_count}</td>
                <td className="bp-tabnum text-right">{d.char_count.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};
