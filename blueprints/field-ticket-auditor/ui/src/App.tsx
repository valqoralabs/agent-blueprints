import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { AppShell, type NavTab } from './components/AppShell';
import { AssistantWidget } from './components/AssistantWidget';
import { KpiStrip } from './components/KpiStrip';
import { TicketInspector } from './components/TicketInspector';
import { TicketQueue, type QueueFilter } from './components/TicketQueue';
import {
  executeTicketAction,
  fetchAgentState,
  generateTicketDraft,
  type AgentStateResponse,
  type DraftItem,
} from './lib/api';
import { AuditTrailView } from './views/AuditTrailView';
import { ReferenceView } from './views/ReferenceView';
import { RuntimeView } from './views/RuntimeView';

export const App: React.FC = () => {
  const [state, setState] = useState<AgentStateResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<NavTab>('queue');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<QueueFilter>('all');
  const [actionBusy, setActionBusy] = useState(false);

  const [assistantOpen, setAssistantOpen] = useState(false);
  const [draftPrompt, setDraftPrompt] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 3200);
  }, []);

  const loadState = useCallback(async (isRefresh = false) => {
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const data = await fetchAgentState();
      setState(data);
      setSelectedId((prev) => {
        if (prev && data.tickets.some((t) => t.ticket_id === prev)) return prev;
        const firstFlagged = data.tickets.find((t) => !t.clean_pass);
        return firstFlagged?.ticket_id || data.tickets[0]?.ticket_id || null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load audit workspace.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadState(false);
  }, [loadState]);

  const counts = useMemo<Record<QueueFilter, number>>(() => {
    const tickets = state?.tickets || [];
    return {
      all: tickets.length,
      flagged: tickets.filter((t) => !t.clean_pass).length,
      pending: tickets.filter((t) =>
        ['open', 'flagged', 'revision_requested'].includes(t.workflow_status.toLowerCase()),
      ).length,
      approved: tickets.filter((t) => t.workflow_status.toLowerCase() === 'approved').length,
      disputed: tickets.filter((t) => t.workflow_status.toLowerCase() === 'disputed').length,
      revision_requested: tickets.filter((t) => t.workflow_status.toLowerCase() === 'revision_requested').length,
    };
  }, [state]);

  const filteredTickets = useMemo(() => {
    const tickets = state?.tickets || [];
    const q = search.trim().toLowerCase();
    return tickets.filter((t) => {
      const st = t.workflow_status.toLowerCase();
      if (filter === 'flagged' && t.clean_pass) return false;
      if (filter === 'pending' && !['open', 'flagged', 'revision_requested'].includes(st)) return false;
      if (filter === 'approved' && st !== 'approved') return false;
      if (filter === 'disputed' && st !== 'disputed') return false;
      if (filter === 'revision_requested' && st !== 'revision_requested') return false;
      if (!q) return true;
      return (
        t.ticket_id.toLowerCase().includes(q) ||
        t.vendor_name.toLowerCase().includes(q) ||
        t.well_name.toLowerCase().includes(q) ||
        t.afe_id.toLowerCase().includes(q) ||
        t.msa_number.toLowerCase().includes(q)
      );
    });
  }, [state, search, filter]);

  const selectedTicket = useMemo(() => {
    const tickets = state?.tickets || [];
    return tickets.find((t) => t.ticket_id === selectedId) || filteredTickets[0] || null;
  }, [state, selectedId, filteredTickets]);

  const selectedAuditEntries = useMemo(() => {
    if (!selectedTicket || !state) return [];
    return state.audit_log.filter((e) => e.ticket_id === selectedTicket.ticket_id);
  }, [selectedTicket, state]);

  const handleAction = async (
    action: 'approve' | 'dispute' | 'request_revision',
    ticketId: string,
    note: string,
  ) => {
    setActionBusy(true);
    try {
      const res = await executeTicketAction({ action, ticket_id: ticketId, note });
      if (res.state) {
        setState(res.state);
      } else {
        await loadState(true);
      }
      showToast(res.message || `Updated ${ticketId}`);
    } finally {
      setActionBusy(false);
    }
  };

  const handleDraft = async (
    ticketId: string,
    kind: 'dispute' | 'summary',
  ): Promise<DraftItem | null> => {
    const res = await generateTicketDraft(ticketId, kind);
    showToast(`Generated ${res.draft.provenance} ${kind} draft for ${ticketId}.`);
    return res.draft;
  };

  const agentName = state?.agent.name || 'Field Ticket Auditor';
  const mode = state?.agent.mode || 'hitl-approval';

  return (
    <AppShell
      activeTab={activeTab}
      onTabChange={setActiveTab}
      agentName={agentName}
      mode={mode}
      flaggedCount={counts.flagged}
      refreshing={refreshing}
      onRefresh={() => void loadState(true)}
    >
      {toast && (
        <div
          role="status"
          className="fixed top-16 right-5 z-40 px-3.5 py-2 rounded-lg bg-slate-900 text-white text-xs font-medium shadow-lg"
        >
          {toast}
        </div>
      )}

      {loading ? (
        <div className="bg-white border border-slate-200 rounded-xl p-12 text-center text-sm text-slate-500">
          Loading field ticket audit workbench...
        </div>
      ) : error || !state ? (
        <div className="bg-rose-50 border border-rose-200 rounded-xl p-6 text-sm text-rose-700">
          <div className="font-semibold">Unable to load audit state</div>
          <p className="mt-1 text-xs">{error || 'Empty response from server.'}</p>
        </div>
      ) : (
        <>
          {activeTab === 'queue' && (
            <>
              <KpiStrip kpis={state.kpis} />
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start pb-20">
                <div className="lg:col-span-4 min-w-0">
                  <TicketQueue
                    tickets={filteredTickets}
                    selectedId={selectedTicket?.ticket_id || null}
                    onSelect={(id) => setSelectedId(id)}
                    search={search}
                    onSearchChange={setSearch}
                    filter={filter}
                    onFilterChange={setFilter}
                    counts={counts}
                  />
                </div>
                <div className="lg:col-span-8 min-w-0">
                  <TicketInspector
                    ticket={selectedTicket}
                    auditEntries={selectedAuditEntries}
                    onAction={handleAction}
                    onDraft={handleDraft}
                    onAskAssistant={(prompt) => setDraftPrompt(prompt)}
                    actionBusy={actionBusy}
                    readOnly={state.agent.mode === 'read-only'}
                  />
                </div>
              </div>
            </>
          )}

          {activeTab === 'reference' && (
            <ReferenceView
              afeBudgets={state.afe_budgets}
              msaRates={state.msa_rates}
              ruleBreakdown={state.rule_breakdown}
            />
          )}

          {activeTab === 'audit' && <AuditTrailView entries={state.audit_log} />}

          {activeTab === 'runtime' && (
            <RuntimeView runtime={state.runtime} model={state.agent.model} />
          )}

          <AssistantWidget
            open={assistantOpen}
            onOpenChange={setAssistantOpen}
            draftPrompt={draftPrompt}
            onConsumeDraft={() => setDraftPrompt(null)}
            contextLabel={selectedTicket ? selectedTicket.ticket_id : 'Queue Overview'}
          />
        </>
      )}
    </AppShell>
  );
};

export default App;
