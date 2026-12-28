import React, { useCallback, useEffect, useState } from 'react';
import {
  askUserThread,
  deleteUserThread,
  fetchConnectors,
  fetchCurrentUser,
  fetchSources,
  fetchState,
  fetchUserThreadDetail,
  fetchUserThreads,
  renameUserThread,
  syncConnectors,
  updateDictionaryEntry,
  uploadSource,
  type ConnectorsResponse,
  type DictionaryEntry,
  type SourcesResponse,
  type ThreadSummary,
  type UserIdentity,
} from './lib/api';
import { CloudConnectModal } from './components/CloudConnectModal';
import { DatabaseConnectModal } from './components/DatabaseConnectModal';
import { ThreadMenu } from './components/ThreadMenu';
import { DataView } from './views/DataView';
import { DictionaryView } from './views/DictionaryView';
import { ThreadsView, type ThreadMessage } from './views/ThreadsView';

type ActiveRoute = 'threads' | 'data' | 'dictionary';

export const App: React.FC = () => {
  const [route, setRoute] = useState<ActiveRoute>('threads');
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [title, setTitle] = useState('Data Insights');
  const [user, setUser] = useState<UserIdentity | null>(null);
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activeThreadTitle, setActiveThreadTitle] = useState('');
  const [sources, setSources] = useState<SourcesResponse | null>(null);
  const [connectors, setConnectors] = useState<ConnectorsResponse | null>(null);
  const [syncingProvider, setSyncingProvider] = useState<string | null>(null);
  const [threadId, setThreadId] = useState('');
  const [messages, setMessages] = useState<ThreadMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [dbModalOpen, setDbModalOpen] = useState(false);
  const [cloudModalProvider, setCloudModalProvider] = useState<string | null>(null);

  const isViewer = user?.permission === 'viewer';

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    document.title = title;
  }, [title]);

  const loadThreadDetail = useCallback(async (tid: string) => {
    const detail = await fetchUserThreadDetail(tid);
    setThreadId(detail.thread.thread_id);
    setActiveThreadTitle(detail.thread.title);
    setMessages(
      (detail.messages || []).map((m) => ({
        id: m.id,
        role: m.role,
        content: m.content,
        artifacts: m.artifacts,
        tool_trace: m.tool_trace,
      })),
    );
  }, []);

  const loadBootstrap = useCallback(async () => {
    try {
      const [st, src, conn, meRes, thrRes] = await Promise.all([
        fetchState(),
        fetchSources(),
        fetchConnectors().catch(() => null),
        fetchCurrentUser().catch(() => null),
        fetchUserThreads().catch(() => null),
      ]);
      const resolvedTitle = st.agent?.title || st.agent?.name;
      if (resolvedTitle) setTitle(resolvedTitle);
      setSources(src);
      if (conn) setConnectors(conn);
      if (meRes?.user) setUser(meRes.user);
      if (thrRes?.user && !meRes?.user) setUser(thrRes.user);
      const userList = thrRes?.threads || [];
      setThreads(userList);
      if (userList.length > 0) {
        try {
          await loadThreadDetail(userList[0].thread_id);
        } catch {
          // Stay on fresh thread if latest fails to load
        }
      }
    } catch {
      // Keep UI usable while backend starts
    }
  }, [loadThreadDetail]);

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  const handleSend = async (prompt: string) => {
    const userMsg: ThreadMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: prompt,
    };
    setMessages((prev) => [...prev, userMsg]);
    setBusy(true);
    try {
      const res = await askUserThread(prompt, threadId);
      if (res.thread_id) setThreadId(res.thread_id);
      if (res.thread?.title) setActiveThreadTitle(res.thread.title);
      if (Array.isArray(res.threads)) setThreads(res.threads);
      const assistantMsg: ThreadMessage = {
        id: `a-${Date.now()}`,
        role: 'assistant',
        content: res.response || '',
        artifacts: res.artifacts,
        tool_trace: res.tool_trace || res.artifacts?.tool_trace || [],
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: 'assistant',
          content: `Request failed: ${err instanceof Error ? err.message : 'Unable to reach service.'}`,
        },
      ]);
    } finally {
      setBusy(false);
    }
  };

  const handleAttachFile = async (file: File) => {
    setUploadNotice(`Indexing ${file.name}…`);
    try {
      const buf = await file.arrayBuffer();
      const bytes = new Uint8Array(buf);
      let bin = '';
      for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
      const res = await uploadSource({
        filename: file.name,
        content_base64: btoa(bin),
      });
      setSources({ status: 'OK', ...res.sources, dictionary: res.dictionary });
      const sheets = Number(res.ingested?.sheets_ingested ?? 0);
      setUploadNotice(
        sheets > 1
          ? `Indexed ${file.name} (${sheets} sheets).`
          : `Indexed ${file.name}.`,
      );
    } catch (err) {
      setUploadNotice(`Upload failed: ${err instanceof Error ? err.message : 'error'}`);
    }
  };

  const handleSaveDictionary = async (
    entry: DictionaryEntry,
    description: string,
    aliases: string,
  ) => {
    const res = await updateDictionaryEntry({
      table_name: entry.table_name,
      column_name: entry.column_name,
      description,
      aliases,
    });
    setSources((prev) =>
      prev
        ? {
            ...prev,
            dictionary: prev.dictionary.map((d) =>
              d.table_name === entry.table_name && d.column_name === entry.column_name
                ? res.entry
                : d,
            ),
          }
        : prev,
    );
  };

  const handleSyncConnector = async (provider?: string) => {
    const key = provider || 'all';
    setSyncingProvider(key);
    setUploadNotice(`Syncing ${provider || 'connected cloud drives'}…`);
    try {
      const res = await syncConnectors(provider);
      setConnectors(res.connectors);
      setSources({ status: 'OK', ...res.sources, dictionary: res.dictionary });
      const total = (res.synced || []).reduce((acc, s) => acc + (s.files_synced || 0), 0);
      const errs = (res.synced || []).filter((s) => s.status === 'error');
      setUploadNotice(
        errs.length > 0
          ? `Sync finished with error: ${errs[0].error || 'failed'}`
          : `Synced ${total} file(s).`,
      );
    } catch (err) {
      setUploadNotice(`Sync failed: ${err instanceof Error ? err.message : 'error'}`);
    } finally {
      setSyncingProvider(null);
    }
  };

  const handleNewThread = () => {
    setThreadId('');
    setActiveThreadTitle('');
    setMessages([]);
    setRoute('threads');
  };

  const handleSelectThread = async (tid: string) => {
    try {
      await loadThreadDetail(tid);
      setRoute('threads');
    } catch (err) {
      setUploadNotice(`Unable to open thread: ${err instanceof Error ? err.message : 'error'}`);
    }
  };

  const handleRenameThread = async (tid: string, nextTitle: string) => {
    const res = await renameUserThread(tid, nextTitle);
    setThreads(res.threads);
    if (tid === threadId) setActiveThreadTitle(res.thread.title);
  };

  const handleDeleteThread = async (tid: string) => {
    const res = await deleteUserThread(tid);
    setThreads(res.threads);
    if (tid === threadId) {
      if (res.threads.length > 0) {
        await loadThreadDetail(res.threads[0].thread_id);
      } else {
        setThreadId('');
        setActiveThreadTitle('');
        setMessages([]);
      }
    }
  };

  const navItems: Array<{ id: ActiveRoute; label: string }> = [
    { id: 'threads', label: 'Threads' },
    { id: 'data', label: 'Data' },
    { id: 'dictionary', label: 'Dictionary' },
  ];

  return (
    <div className="min-h-screen flex flex-col" style={{ backgroundColor: 'var(--bp-bg)' }}>
      <header
        className="h-[44px] border-b flex items-center justify-between px-5 shrink-0"
        style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-surface)' }}
      >
        <div className="flex items-center gap-6 h-full">
          <div
            className="text-[13px] font-semibold tracking-[-0.01em] whitespace-nowrap"
            style={{ color: 'var(--bp-ink)' }}
          >
            {title}
          </div>
          <nav className="flex items-stretch gap-0.5 h-full">
            {navItems.map((item) => {
              const isActive = route === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setRoute(item.id)}
                  data-testid={`nav-${item.id}`}
                  className="px-3 text-[12.5px] bg-transparent border-0 border-b-2 cursor-pointer"
                  style={{
                    borderBottomColor: isActive
                      ? theme === 'dark'
                        ? 'var(--bp-accent)'
                        : 'var(--bp-ink)'
                      : 'transparent',
                    color: isActive ? 'var(--bp-ink)' : 'var(--bp-ink-muted)',
                    fontWeight: isActive ? 600 : 400,
                  }}
                >
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center gap-2">
          <ThreadMenu
            threads={threads}
            activeThreadId={threadId}
            activeTitle={activeThreadTitle}
            onNewThread={handleNewThread}
            onSelectThread={(tid) => void handleSelectThread(tid)}
            onRenameThread={handleRenameThread}
            onDeleteThread={handleDeleteThread}
          />
          <button
            type="button"
            data-testid="theme-toggle"
            className="bp-btn"
            onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
          >
            {theme === 'light' ? 'Dark' : 'Light'}
          </button>
          {user && (
            <>
              <div className="h-4 w-px mx-0.5" style={{ backgroundColor: 'var(--bp-border)' }} />
              <div
                data-testid="user-identity-chip"
                title={`${user.email} (${user.permission})`}
                className="flex items-center gap-1.5 text-[12px] select-none"
                style={{ color: 'var(--bp-ink-2)' }}
              >
                <span
                  className="w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-semibold border shrink-0"
                  style={{
                    borderColor: 'var(--bp-border-strong)',
                    backgroundColor: 'var(--bp-bg)',
                    color: 'var(--bp-ink)',
                  }}
                >
                  {user.initial}
                </span>
                <span className="max-w-[120px] truncate">{user.display_name}</span>
              </div>
            </>
          )}
        </div>
      </header>

      <main className="flex-1 min-h-0">
        {route === 'threads' && (
          <ThreadsView
            messages={messages}
            busy={busy}
            uploadNotice={uploadNotice}
            readOnly={isViewer}
            appTitle={title}
            threadTitle={activeThreadTitle}
            onSend={handleSend}
            onAttachFile={(f) => void handleAttachFile(f)}
          />
        )}
        {route === 'data' && (
          <DataView
            sources={sources}
            connectors={connectors}
            syncingProvider={syncingProvider}
            uploadNotice={uploadNotice}
            readOnly={isViewer}
            onAttachFile={(f) => void handleAttachFile(f)}
            onSyncConnector={(provider) => void handleSyncConnector(provider)}
            onOpenDatabaseConnect={() => setDbModalOpen(true)}
            onOpenCloudConnect={(provider) => setCloudModalProvider(provider)}
          />
        )}
        {route === 'dictionary' && (
          <DictionaryView
            entries={sources?.dictionary || []}
            readOnly={isViewer}
            onSave={handleSaveDictionary}
          />
        )}
      </main>

      {!isViewer && (
        <>
          <DatabaseConnectModal
            open={dbModalOpen}
            database={connectors?.database || null}
            onClose={() => setDbModalOpen(false)}
            onUpdated={({ connectors: c, sources: s, dictionary: d, notice }) => {
              setConnectors(c);
              setSources({ status: 'OK', ...s, dictionary: d });
              setUploadNotice(notice);
            }}
          />

          <CloudConnectModal
            drive={
              cloudModalProvider
                ? (connectors?.cloud_drives || []).find((d) => d.id === cloudModalProvider) || null
                : null
            }
            onClose={() => setCloudModalProvider(null)}
            onOpenDictionary={() => setRoute('dictionary')}
            onUpdated={({ connectors: c, sources: s, dictionary: d, notice }) => {
              setConnectors(c);
              setSources({ status: 'OK', ...s, dictionary: d });
              setUploadNotice(notice);
            }}
          />
        </>
      )}
    </div>
  );
};

export default App;
