export interface KpiCard {
  id: string;
  label: string;
  value: string;
  delta: string;
  tone: 'ok' | 'warning' | 'danger' | 'neutral';
  subtitle: string;
}

export interface DomainRecord {
  id: string;
  title: string;
  category: string;
  owner: string;
  metric_label: string;
  metric_value: number;
  threshold: number;
  status: string;
  severity: string;
  summary: string;
  period: string;
  updated_at: string;
  rule_id?: string;
  rule_detail?: string;
  recommended_action?: string;
  provenance?: string;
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
  provenance: string;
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

export interface AnswerTable {
  title: string;
  sql: string;
  columns: string[];
  rows: Array<Record<string, unknown>>;
}

export interface AnswerChart {
  type: 'bar' | 'line';
  title: string;
  x_key: string;
  y_keys: string[];
  data: Array<Record<string, string | number>>;
}

export interface AnswerCitation {
  citation_key: string;
  doc_id: string;
  filename: string;
  section: string;
  excerpt: string;
}

export interface AnswerArtifacts {
  tables: AnswerTable[];
  charts: AnswerChart[];
  citations: AnswerCitation[];
  sql_queries: string[];
}

export interface SourceTableProfile {
  table_name: string;
  row_count: number;
  column_count: number;
  origin: string;
  columns: Array<{
    column_name: string;
    inferred_type: string;
    description: string;
    aliases: string;
    sample_values: string[];
  }>;
}

export interface SourceDocumentSummary {
  doc_id: string;
  filename: string;
  category: string;
  mime_type: string;
  char_count: number;
  chunk_count: number;
  created_at: string;
}

export interface DictionaryEntry {
  table_name: string;
  column_name: string;
  inferred_type: string;
  description: string;
  aliases: string;
  sample_values: string[];
  updated_at: string;
}

export interface SourcesResponse {
  status: string;
  tables: SourceTableProfile[];
  documents: SourceDocumentSummary[];
  dictionary: DictionaryEntry[];
  dictionary_count: number;
  fts_enabled: boolean;
}

export interface AskResponse {
  status?: string;
  response?: string;
  final_output?: string;
  thread_id?: string;
  llm_fallback?: boolean;
  guardrail_blocked?: boolean;
  guardrail_reason?: string;
  artifacts?: AnswerArtifacts;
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
  const payload = threadId ? { prompt, ui_context: { thread_id: threadId } } : { prompt };
  const res = await fetch('./ask', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-Valqora-Thread-ID': threadId,
    },
    body: JSON.stringify(payload),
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

export async function fetchSources(): Promise<SourcesResponse> {
  const res = await fetch('./api/sources', {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  return parseJson<SourcesResponse>(res);
}

export async function uploadSource(payload: {
  filename: string;
  content_base64?: string;
  content?: string;
  category?: string;
  description?: string;
}): Promise<{ status: string; ingested: Record<string, unknown>; sources: Omit<SourcesResponse, 'status' | 'dictionary'>; dictionary: DictionaryEntry[] }> {
  const res = await fetch('./api/sources/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJson(res);
}

export async function updateDictionaryEntry(payload: {
  table_name: string;
  column_name: string;
  description: string;
  aliases?: string;
}): Promise<{ status: string; entry: DictionaryEntry }> {
  const res = await fetch('./api/dictionary', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJson(res);
}
