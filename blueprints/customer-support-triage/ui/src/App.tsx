import { useCallback, useEffect, useState } from 'react';
import { AppShell, type WorkspaceTab } from './components/AppShell';
import { AssistantWidget } from './components/AssistantWidget';
import { DetailDrawer } from './components/DetailDrawer';
import {
  executeAgentAction,
  fetchAgentState,
  fetchThreads,
  type AgentStateResponse,
  type DomainRecord,
  type ThreadSummary,
} from './lib/api';
import { OverviewView } from './views/OverviewView';
import { RuntimeView } from './views/RuntimeView';

export function App() {
  const [state, setState] = useState<AgentStateResponse | null>(null);
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('overview');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [busyRecordId, setBusyRecordId] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [draftPrompt, setDraftPrompt] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setIsRefreshing(true);
    try {
      const [nextState, nextThreads] = await Promise.all([
        fetchAgentState(),
        fetchThreads().catch(() => []),
      ]);
      setState(nextState);
      setThreads(nextThreads);
      setErrorBanner(null);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Failed to load workspace state.');
    } finally {
      setIsRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const selectedRecord = state?.records.find((r) => r.id === selectedId) || null;

  const handleRecordAction = async (
    action: string,
    record: DomainRecord,
    note?: string,
    draftReply?: string,
  ) => {
    setBusyRecordId(record.id);
    try {
      const res = await executeAgentAction({
        action,
        record_id: record.id,
        note,
        draft_reply: draftReply,
      });
      if (res.state) {
        setState(res.state);
      } else {
        await loadWorkspace();
      }
      setErrorBanner(null);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Action failed.');
    } finally {
      setBusyRecordId(null);
    }
  };

  const handleSync = async () => {
    setIsRefreshing(true);
    try {
      const res = await executeAgentAction({ action: 'sync', async: false });
      if (res.state) {
        setState(res.state);
      } else {
        await loadWorkspace();
      }
      setErrorBanner(null);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Sync failed.');
    } finally {
      setIsRefreshing(false);
    }
  };

  const handleBriefAssistant = (record: DomainRecord) => {
    setDraftPrompt(
      `Review ${record.id} (${record.company} — ${record.subject}): ${record.metric_value}m elapsed vs ${record.threshold}m SLA, credit request $${record.requested_credit_usd}. Recommend next step and check policy ${record.policy_ref}.`,
    );
  };

  return (
    <>
      <AppShell
        agentName={state?.agent.name || 'Customer Support Triage'}
        mode={state?.agent.mode || 'hitl-approval'}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        onRefresh={() => void loadWorkspace()}
        isRefreshing={isRefreshing}
        onPrimaryAction={() => void handleSync()}
        primaryActionLabel="Sync Queue"
      >
        {errorBanner && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
            {errorBanner}
          </div>
        )}

        {!state ? (
          <div className="rounded-2xl border border-slate-200/90 bg-white p-10 text-center text-xs text-slate-500">
            Loading support queue...
          </div>
        ) : activeTab === 'overview' ? (
          <OverviewView
            state={state}
            searchQuery={searchQuery}
            selectedId={selectedId}
            onSelect={(rec) => setSelectedId(rec.id)}
          />
        ) : (
          <RuntimeView
            state={state}
            threads={threads}
            onTriggerSync={() => void handleSync()}
            isSyncing={isRefreshing}
          />
        )}
      </AppShell>

      <DetailDrawer
        record={selectedRecord}
        auditEntries={state?.audit_log || []}
        mode={state?.agent.mode || 'hitl-approval'}
        busy={Boolean(selectedRecord && busyRecordId === selectedRecord.id)}
        onClose={() => setSelectedId(null)}
        onAction={(act, rec, note, draftReply) => void handleRecordAction(act, rec, note, draftReply)}
        onBriefAssistant={handleBriefAssistant}
      />

      {(!selectedRecord || assistantOpen) && (
        <AssistantWidget
          contextLabel={activeTab === 'overview' ? 'Triage Queue' : 'Runtime & Connectors'}
          open={assistantOpen}
          onOpenChange={setAssistantOpen}
          draftPrompt={draftPrompt}
          onConsumeDraft={() => setDraftPrompt(null)}
          quickPrompts={['Summarize SLA breaches', 'Check refund cap escalations', 'List security tickets']}
        />
      )}
    </>
  );
}

export default App;
