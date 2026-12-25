export interface KpiCard {
  id: string;
  label: string;
  value: string;
  delta: string;
  tone: 'ok' | 'warning' | 'danger' | 'neutral';
  subtitle: string;
}

export interface RuleFinding {
  rule_id: string;
  record_id: string;
  severity: string;
  title: string;
  detail: string;
  metric_value: number;
  threshold: number;
  recommended_action: string;
  evidence?: Record<string, unknown>;
  provenance: string;
}

export interface LineComparison {
  sku: string;
  description: string;
  qty_invoiced: number;
  unit_price_usd: number;
  billed_usd: number;
  po_unit_price_usd: number;
  po_qty_ordered: number;
  grn_qty_received: number;
  expected_usd: number;
  variance_usd: number;
  status: string;
}

export interface DomainRecord {
  id: string;
  title: string;
  vendor: string;
  po_number: string;
  grn_number: string;
  category: string;
  owner: string;
  invoice_date: string;
  due_date: string;
  period: string;
  external_ref: string;
  billed_usd: number;
  expected_usd: number;
  variance_usd: number;
  variance_pct: number;
  po_authorized_usd: number;
  po_utilization_pct: number;
  approval_tier: string;
  draft_memo: string;
  threshold: number;
  status: string;
  severity: string;
  summary: string;
  updated_at: string;
  findings?: RuleFinding[];
  line_comparisons?: LineComparison[];
  rule_id?: string;
  rule_detail?: string;
  recommended_action?: string;
  provenance?: string;
}

export interface RuleBreakdownItem {
  category: string;
  total: number;
  flagged: number;
  healthy_pct: number;
}

export interface TrendPoint {
  period: string;
  compliance_pct: number;
  exceptions: number;
}

export interface AuditEntry {
  id: number;
  action_id: string;
  record_id: string;
  action: string;
  actor: string;
  mode: string;
  status: string;
  note: string;
  created_at: string;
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
  records: DomainRecord[];
  findings: RuleFinding[];
  rule_breakdown: RuleBreakdownItem[];
  trend_series: TrendPoint[];
  audit_log: AuditEntry[];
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

export interface ThreadSummary {
  thread_id: string;
  checkpoint_id?: string;
  step?: number;
  message_count?: number;
  updated_at?: string;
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
    headers: { Accept: 'application/json' },
  });
  return parseJson<AgentStateResponse>(res);
}

export async function executeAgentAction(payload: {
  action: string;
  record_id?: string;
  note?: string;
  actor?: string;
  draft_memo?: string;
  async?: boolean;
}): Promise<{ status: string; state?: AgentStateResponse; message?: string }> {
  const res = await fetch('./api/action', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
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
    },
    body: JSON.stringify({ prompt, thread_id: threadId }),
  });
  return parseJson<AskResponse>(res);
}

export async function fetchThreads(): Promise<ThreadSummary[]> {
  const res = await fetch('./api/threads', {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  const data = await parseJson<{ threads?: ThreadSummary[] }>(res);
  return data.threads || [];
}
