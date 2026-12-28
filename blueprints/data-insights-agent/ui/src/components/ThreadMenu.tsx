import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Pencil, Plus, Trash2, X } from 'lucide-react';
import type { ThreadSummary } from '../lib/api';

interface ThreadMenuProps {
  threads: ThreadSummary[];
  activeThreadId: string;
  activeTitle: string;
  onNewThread: () => void;
  onSelectThread: (threadId: string) => void;
  onRenameThread: (threadId: string, title: string) => Promise<void>;
  onDeleteThread: (threadId: string) => Promise<void>;
}

function formatRelativeTime(iso: string): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return 'just now';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

export const ThreadMenu: React.FC<ThreadMenuProps> = ({
  threads,
  activeThreadId,
  activeTitle,
  onNewThread,
  onSelectThread,
  onRenameThread,
  onDeleteThread,
}) => {
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
        setEditingId(null);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        setEditingId(null);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const startRename = (t: ThreadSummary) => {
    setEditingId(t.thread_id);
    setEditDraft(t.title);
  };

  const commitRename = async (threadId: string) => {
    const clean = editDraft.trim();
    if (!clean) {
      setEditingId(null);
      return;
    }
    setBusyId(threadId);
    try {
      await onRenameThread(threadId, clean);
      setEditingId(null);
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (threadId: string) => {
    setBusyId(threadId);
    try {
      await onDeleteThread(threadId);
    } finally {
      setBusyId(null);
    }
  };

  const triggerLabel = activeTitle?.trim() || 'New thread';

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        data-testid="thread-menu-trigger"
        onClick={() => setOpen((v) => !v)}
        className="bp-btn max-w-[240px] justify-between"
        title={triggerLabel}
      >
        <span className="truncate">{triggerLabel}</span>
        <ChevronDown className="w-3.5 h-3.5 shrink-0 opacity-70" />
      </button>

      {open && (
        <div
          data-testid="thread-menu-popover"
          className="absolute right-0 mt-1.5 w-80 border bp-radius shadow-lg z-40 overflow-hidden"
          style={{
            backgroundColor: 'var(--bp-bg)',
            borderColor: 'var(--bp-border-strong)',
          }}
        >
          <div
            className="px-3 py-2 border-b flex items-center justify-between gap-2"
            style={{
              borderColor: 'var(--bp-border)',
              backgroundColor: 'var(--bp-surface)',
            }}
          >
            <button
              type="button"
              data-testid="new-thread-btn"
              onClick={() => {
                onNewThread();
                setOpen(false);
                setEditingId(null);
              }}
              className="bp-btn-primary text-[11.5px] px-2.5 py-1"
            >
              <Plus className="w-3 h-3" />
              New thread
            </button>
            <span className="bp-mono text-[10.5px]" style={{ color: 'var(--bp-ink-subtle)' }}>
              {threads.length} saved
            </span>
          </div>

          <div className="max-h-72 overflow-y-auto divide-y" style={{ borderColor: 'var(--bp-divider-soft)' }}>
            {threads.length === 0 ? (
              <div className="px-3 py-5 text-center text-[12px]" style={{ color: 'var(--bp-ink-muted)' }}>
                No saved threads yet. Ask a question to start one.
              </div>
            ) : (
              threads.map((t) => {
                const isActive = t.thread_id === activeThreadId;
                const isEditing = editingId === t.thread_id;
                const isBusy = busyId === t.thread_id;
                return (
                  <div
                    key={t.thread_id}
                    className="px-3 py-2 flex items-center justify-between gap-2"
                    style={{
                      backgroundColor: isActive ? 'var(--bp-surface-alt)' : 'var(--bp-bg)',
                      borderLeft: isActive ? '2px solid var(--bp-accent)' : '2px solid transparent',
                    }}
                  >
                    {isEditing ? (
                      <form
                        className="flex items-center gap-1.5 flex-1 min-w-0"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void commitRename(t.thread_id);
                        }}
                      >
                        <input
                          type="text"
                          autoFocus
                          value={editDraft}
                          onChange={(e) => setEditDraft(e.target.value)}
                          data-testid={`rename-input-${t.thread_id}`}
                          className="flex-1 min-w-0 px-2 py-1 text-[12px] border bp-radius focus:outline-none"
                          style={{
                            borderColor: 'var(--bp-accent)',
                            backgroundColor: 'var(--bp-bg)',
                            color: 'var(--bp-ink)',
                          }}
                        />
                        <button
                          type="submit"
                          disabled={isBusy}
                          data-testid={`rename-save-${t.thread_id}`}
                          className="p-1 bg-transparent border-0 cursor-pointer"
                          style={{ color: 'var(--bp-accent)' }}
                          title="Save title"
                        >
                          <Check className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="p-1 bg-transparent border-0 cursor-pointer"
                          style={{ color: 'var(--bp-ink-muted)' }}
                          title="Cancel"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </form>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            onSelectThread(t.thread_id);
                            setOpen(false);
                          }}
                          className="flex-1 min-w-0 text-left bg-transparent border-0 p-0 cursor-pointer"
                        >
                          <div
                            className="text-[12.5px] truncate"
                            style={{
                              color: 'var(--bp-ink)',
                              fontWeight: isActive ? 600 : 400,
                            }}
                            title={t.title}
                          >
                            {t.title}
                          </div>
                          <div className="text-[10.5px] bp-mono mt-0.5" style={{ color: 'var(--bp-ink-subtle)' }}>
                            {t.turn_count} {t.turn_count === 1 ? 'turn' : 'turns'}
                            {t.updated_at ? ` · ${formatRelativeTime(t.updated_at)}` : ''}
                          </div>
                        </button>
                        <div className="flex items-center gap-0.5 shrink-0">
                          <button
                            type="button"
                            disabled={isBusy}
                            data-testid={`rename-thread-${t.thread_id}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              startRename(t);
                            }}
                            className="p-1 bg-transparent border-0 cursor-pointer opacity-60 hover:opacity-100"
                            style={{ color: 'var(--bp-ink-2)' }}
                            title="Rename thread"
                          >
                            <Pencil className="w-3 h-3" />
                          </button>
                          <button
                            type="button"
                            disabled={isBusy}
                            data-testid={`delete-thread-${t.thread_id}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              void handleDelete(t.thread_id);
                            }}
                            className="p-1 bg-transparent border-0 cursor-pointer opacity-60 hover:opacity-100"
                            style={{ color: 'var(--bp-ink-2)' }}
                            title="Delete thread"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};
