import React, { useMemo, useState } from 'react';
import type { DictionaryEntry } from '../lib/api';

interface DictionaryViewProps {
  entries: DictionaryEntry[];
  readOnly?: boolean;
  onSave: (entry: DictionaryEntry, description: string, aliases: string) => Promise<void>;
}

const COMPACT_TYPES: Record<string, string> = {
  'TIMESTAMP WITH TIME ZONE': 'TIMESTAMPTZ',
  'TIMESTAMP WITHOUT TIME ZONE': 'TIMESTAMP',
  'CHARACTER VARYING': 'VARCHAR',
  'DOUBLE PRECISION': 'DOUBLE',
  'BIGINT': 'BIGINT',
};

function formatCompactType(raw: string): string {
  const upper = (raw || '').trim().toUpperCase();
  return COMPACT_TYPES[upper] || upper || 'TEXT';
}

export const DictionaryView: React.FC<DictionaryViewProps> = ({ entries, readOnly = false, onSave }) => {
  const [filter, setFilter] = useState('');
  const [tableFilter, setTableFilter] = useState('');
  const [drafts, setDrafts] = useState<Record<string, { description: string; aliases: string }>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState<string | null>(null);

  const tableNames = useMemo(() => {
    const names = Array.from(new Set(entries.map((e) => e.table_name)));
    names.sort();
    return names;
  }, [entries]);

  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return entries.filter((e) => {
      if (tableFilter && e.table_name !== tableFilter) return false;
      if (!q) return true;
      return (
        `${e.table_name}.${e.column_name}`.toLowerCase().includes(q) ||
        (e.description || '').toLowerCase().includes(q) ||
        (e.aliases || '').toLowerCase().includes(q)
      );
    });
  }, [entries, filter, tableFilter]);

  return (
    <div className="w-full max-w-[1600px] mx-auto px-6 py-7 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[16px] font-semibold" style={{ color: 'var(--bp-ink)' }}>
            Data Dictionary
          </h1>
          <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--bp-ink-muted)' }}>
            Define column meanings and domain acronyms once to ground every SQL query.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <select
            value={tableFilter}
            onChange={(e) => setTableFilter(e.target.value)}
            aria-label="Filter by table"
            className="px-2.5 py-1.5 text-[12px] border bp-radius focus:outline-none"
            style={{
              borderColor: 'var(--bp-border-strong)',
              backgroundColor: 'var(--bp-bg)',
              color: 'var(--bp-ink)',
            }}
          >
            <option value="">All tables ({tableNames.length})</option>
            {tableNames.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Search tables, columns, or aliases…"
            className="w-72 px-2.5 py-1.5 text-[12px] border bp-radius focus:outline-none"
            style={{
              borderColor: 'var(--bp-border-strong)',
              backgroundColor: 'var(--bp-bg)',
              color: 'var(--bp-ink)',
            }}
          />
        </div>
      </div>

      <div
        className="border bp-radius overflow-x-auto"
        style={{ borderColor: 'var(--bp-border)' }}
        data-testid="dictionary-table-wrap"
      >
        <table className="bp-table w-full table-fixed">
          <colgroup>
            <col style={{ width: '24%' }} />
            <col style={{ width: '11%' }} />
            <col style={{ width: '39%' }} />
            <col style={{ width: '19%' }} />
            <col style={{ width: '7%', minWidth: '76px' }} />
          </colgroup>
          <thead>
            <tr>
              <th>Column</th>
              <th>Type</th>
              <th>Description</th>
              <th>Aliases</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {visible.map((entry) => {
              const key = `${entry.table_name}.${entry.column_name}`;
              const d = drafts[key] ?? { description: entry.description, aliases: entry.aliases };
              const compactType = formatCompactType(entry.inferred_type);
              return (
                <tr key={key}>
                  <td
                    className="bp-mono truncate"
                    title={key}
                    style={{ color: 'var(--bp-ink)' }}
                  >
                    {key}
                  </td>
                  <td
                    className="bp-mono truncate"
                    title={entry.inferred_type}
                    style={{ color: 'var(--bp-ink-muted)' }}
                  >
                    {compactType}
                  </td>
                  <td>
                    <input
                      type="text"
                      value={d.description}
                      disabled={readOnly}
                      placeholder={readOnly ? '—' : 'Add definition…'}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [key]: { ...d, description: e.target.value },
                        }))
                      }
                      className="w-full px-2 py-1 text-[12px] border bp-radius focus:outline-none"
                      style={{
                        borderColor: 'var(--bp-border)',
                        backgroundColor: 'var(--bp-bg)',
                        color: 'var(--bp-ink)',
                      }}
                    />
                  </td>
                  <td>
                    <input
                      type="text"
                      value={d.aliases}
                      disabled={readOnly}
                      placeholder={readOnly ? '—' : 'comma-separated'}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [key]: { ...d, aliases: e.target.value },
                        }))
                      }
                      className="w-full px-2 py-1 text-[12px] bp-mono border bp-radius focus:outline-none"
                      style={{
                        borderColor: 'var(--bp-border)',
                        backgroundColor: 'var(--bp-bg)',
                        color: 'var(--bp-ink)',
                      }}
                    />
                  </td>
                  <td className="text-right">
                    {!readOnly && (
                      <button
                        type="button"
                        disabled={savingKey === key}
                        className="bp-btn"
                        onClick={async () => {
                          setSavingKey(key);
                          try {
                            await onSave(entry, d.description, d.aliases);
                            setSavedKey(key);
                            window.setTimeout(() => {
                              setSavedKey((cur) => (cur === key ? null : cur));
                            }, 1500);
                          } finally {
                            setSavingKey(null);
                          }
                        }}
                      >
                        {savingKey === key ? 'Saving…' : savedKey === key ? 'Saved' : 'Save'}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
