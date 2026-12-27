import React, { useMemo, useState } from 'react';
import type { DictionaryEntry } from '../lib/api';

interface DictionaryViewProps {
  entries: DictionaryEntry[];
  onSave: (entry: DictionaryEntry, description: string, aliases: string) => Promise<void>;
}

export const DictionaryView: React.FC<DictionaryViewProps> = ({ entries, onSave }) => {
  const [filter, setFilter] = useState('');
  const [drafts, setDrafts] = useState<Record<string, { description: string; aliases: string }>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);

  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter(
      (e) =>
        `${e.table_name}.${e.column_name}`.toLowerCase().includes(q) ||
        (e.description || '').toLowerCase().includes(q) ||
        (e.aliases || '').toLowerCase().includes(q),
    );
  }, [entries, filter]);

  return (
    <div className="max-w-6xl mx-auto px-6 py-8 space-y-5">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-[16px] font-semibold" style={{ color: 'var(--bp-ink)' }}>
            Data Dictionary
          </h1>
          <p className="text-[12.5px] mt-0.5" style={{ color: 'var(--bp-ink-muted)' }}>
            Define column meanings and domain acronyms once to ground every SQL query.
          </p>
        </div>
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

      <div className="border bp-radius overflow-x-auto" style={{ borderColor: 'var(--bp-border)' }}>
        <table className="bp-table">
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
              return (
                <tr key={key}>
                  <td className="bp-mono" style={{ color: 'var(--bp-ink)' }}>{key}</td>
                  <td className="bp-mono" style={{ color: 'var(--bp-ink-muted)' }}>{entry.inferred_type}</td>
                  <td className="min-w-[260px]">
                    <input
                      type="text"
                      value={d.description}
                      placeholder="Add definition…"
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
                  <td className="min-w-[160px]">
                    <input
                      type="text"
                      value={d.aliases}
                      placeholder="comma-separated"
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
                    <button
                      type="button"
                      disabled={savingKey === key}
                      className="bp-btn"
                      onClick={async () => {
                        setSavingKey(key);
                        try {
                          await onSave(entry, d.description, d.aliases);
                        } finally {
                          setSavingKey(null);
                        }
                      }}
                    >
                      {savingKey === key ? 'Saving…' : 'Save'}
                    </button>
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
