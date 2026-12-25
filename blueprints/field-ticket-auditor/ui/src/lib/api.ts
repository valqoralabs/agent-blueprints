export interface KpiCard {
  id: string;
  label: string;
  value: string;
  delta: string;
  tone: 'ok' | 'warning' | 'danger' | 'neutral';
  subtitle: string;
}

export interface EvidenceBadge {
  rule_id: string;
  label: string;
  severity: 'ok' | 'warning' | 'critical';
  evidence_ref: string;
}

export interface AuditedLineItem {
  line_no: number;
  rate_code: string;
  description: string;
  category: string;
  qty: number;
  unit: string;
  multiplier: number;
  max_ot_multiplier: number;
  ot_preapproved: boolean;
  billed_rate_usd: number;
  contract_rate_usd: number;
  flat_cap_usd: number | null;
  clause_ref: string;
  billed_usd: number;
  contract_usd: number;
  variance_usd: number;
  rule_id: string;
  severity: 'ok' | 'warning' | 'critical';
  evidence_ref: string;
  note: string;
}

export interface AuditFinding {
  rule_id: string;
  ticket_id: string;
  line_no: number | null;
  severity: 'ok' | 'warning' | 'critical';
  title: string;
  detail: string;
  billed_usd: number;
  contract_usd: number;
  variance_usd: number;
  clause_ref: string;
  evidence_ref: string;
  recommended_action: string;
  provenance: string;
}

export interface AfeBudget {
  afe_id: string;
  po_number: string;
  well_name: string;
  district: string;
  description: string;
  budget_cap_usd: number;
  prior_committed_usd: number;
  active_tickets_usd: number;
  disputed_tickets_usd: number;
  projected_total_usd: number;
  remaining_usd: number;
  utilization_pct: number;
  warning_threshold_pct: number;
  approver_role: string;
  status: 'ok' | 'warning' | 'breach';
  ticket_count: number;
}

export interface MsaRate {
  vendor_id: string;
  vendor_name: string;
  msa_number: string;
  effective_from: string;
  effective_to: string;
  rate_code: string;
  description: string;
  category: string;
  unit: string;
  contract_rate_usd: number;
  max_ot_multiplier: number;
  flat_cap_usd: number | null;
  clause_ref: string;
}

export interface AuditedTicket {
  ticket_id: string;
  vendor_id: string;
  vendor_name: string;
  msa_number: string;
  afe_id: string;
  po_number: string;
  well_name: string;
  service_date: string;
  submitted_at: string;
  field_signer: string;
  work_summary: string;
  workflow_status: string;
  updated_at: string;
  billed_usd: number;
  contract_usd: number;
  variance_usd: number;
  line_variance_usd: number;
  clean_pass: boolean;
  severity: 'ok' | 'warning' | 'critical';
  primary_rule_id: string;
  anomaly_codes: string[];
  evidence_badges: EvidenceBadge[];
  recommended_action: string;
  line_items: AuditedLineItem[];
  findings: AuditFinding[];
  afe_utilization: AfeBudget;
}

export interface AuditEntry {
  id: number;
  action_id: string;
  ticket_id: string;
  action: string;
  previous_status: string;
  new_status: string;
  actor: string;
  mode: string;
  variance_usd: number;
  note: string;
  created_at: string;
}

export interface DraftItem {
  id: number;
  ticket_id: string;
  kind: 'dispute' | 'summary';
  provenance: 'deterministic' | 'llm-assisted';
  subject: string;
  body: string;
  created_by: string;
  created_at: string;
}

export interface RuleBreakdownItem {
  rule_id: string;
  label: string;
  count: number;
  severity: string;
  variance_usd: number;
}

export interface ExternalMcpServer {
  name: string;
  enabled: boolean;
  transport: string;
  configured: boolean;
  description: string;
}

export interface RuntimeSummary {
  mode: 'read-only' | 'hitl-approval' | 'autonomous';
  data: {
    provider: 'inbuilt' | 'external';
    backend: string;
    dsn_env: string | null;
    read_only: boolean;
    location: string;
  };
  memory: {
    provider: 'inbuilt' | 'external';
    backend: string;
    dsn_env: string | null;
    location: string;
    thread_count: number;
  };
  mcp: {
    expose_server: boolean;
    transport: string;
    inbuilt_tools: string[];
    external_servers: ExternalMcpServer[];
  };
  sync: {
    sync_in_progress: boolean;
    state_version: number;
    cursor: string;
    last_synced_at: string;
    last_error: string;
  };
}

export interface AgentStateResponse {
  status: string;
  agent: {
    name: string;
    slug: string;
    mode: 'read-only' | 'hitl-approval' | 'autonomous';
    model: string;
  };
  kpis: KpiCard[];
  tickets: AuditedTicket[];
  findings: AuditFinding[];
  rule_breakdown: RuleBreakdownItem[];
  afe_budgets: AfeBudget[];
  msa_rates: MsaRate[];
  audit_log: AuditEntry[];
  drafts: DraftItem[];
  runtime: RuntimeSummary;
}

export interface AskResponse {
  status?: string;
  response?: string;
  final_output?: string;
  thread_id?: string;
  llm_fallback?: boolean;
  guardrail_blocked?: boolean;
  guardrail_reason?: string;
  error?: string;
}

function getDevAuthHeaders(): Record<string, string> {
  const token =
    typeof window !== 'undefined' ? window.sessionStorage.getItem('valqora_api_key') || '' : '';
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function parseJson<T>(res: Response): Promise<T> {
  const data = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export async function fetchAgentState(): Promise<AgentStateResponse> {
  const res = await fetch('./api/state', {
    method: 'GET',
    headers: { Accept: 'application/json', ...getDevAuthHeaders() },
  });
  return parseJson<AgentStateResponse>(res);
}

export async function executeTicketAction(payload: {
  action: 'approve' | 'dispute' | 'request_revision' | 'sync';
  ticket_id?: string;
  note?: string;
  actor?: string;
}): Promise<{
  status: string;
  message?: string;
  audit_entry?: AuditEntry;
  state?: AgentStateResponse;
}> {
  const res = await fetch('./api/action', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      ...getDevAuthHeaders(),
    },
    body: JSON.stringify(payload),
  });
  return parseJson(res);
}

export async function generateTicketDraft(
  ticketId: string,
  kind: 'dispute' | 'summary',
): Promise<{ status: string; draft: DraftItem }> {
  const res = await fetch('./api/draft', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      ...getDevAuthHeaders(),
    },
    body: JSON.stringify({ ticket_id: ticketId, kind }),
  });
  return parseJson(res);
}

export async function askAgent(prompt: string, threadId: string): Promise<AskResponse> {
  const res = await fetch('./ask', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-Valqora-Thread-ID': threadId,
      ...getDevAuthHeaders(),
    },
    body: JSON.stringify({ prompt, thread_id: threadId }),
  });
  return parseJson<AskResponse>(res);
}
