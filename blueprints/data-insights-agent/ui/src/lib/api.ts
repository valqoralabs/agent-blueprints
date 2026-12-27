export interface ToolTraceStep {
  step: number;
  tool: string;
  arguments: Record<string, unknown>;
  duration_ms: number;
  status: string;
  summary: string;
}

export interface AnswerChart {
  type: 'bar' | 'line';
  title: string;
  x_key: string;
  y_keys: string[];
  data: Array<Record<string, string | number>>;
}

export interface AnswerTable {
  title: string;
  sql: string;
  columns: string[];
  rows: Array<Record<string, unknown>>;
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
  tool_trace?: ToolTraceStep[];
}

export interface AskResponse {
  status: string;
  response: string;
  thread_id?: string;
  llm_fallback?: boolean;
  guardrail_blocked?: boolean;
  tool_calls?: string[];
  tool_trace?: ToolTraceStep[];
  artifacts?: AnswerArtifacts;
}

export interface SourceTable {
  table_name: string;
  row_count: number;
  column_count: number;
  origin: string;
}

export interface SourceDocument {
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
  tables: SourceTable[];
  documents: SourceDocument[];
  dictionary_count: number;
  fts_enabled: boolean;
  dictionary: DictionaryEntry[];
}

export interface AgentMeta {
  name?: string;
  title?: string;
  domain_pack?: string;
  suggested_prompts?: string[];
  mode?: string;
}

export interface AgentStateResponse {
  status: string;
  agent?: AgentMeta;
}

async function readJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = (await res.json()) as { error?: string };
      if (err?.error) msg = err.error;
    } catch {
      // keep HTTP code
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export async function fetchState(): Promise<AgentStateResponse> {
  const res = await fetch('./api/state', { credentials: 'same-origin' });
  return readJson<AgentStateResponse>(res);
}

export async function fetchSources(): Promise<SourcesResponse> {
  const res = await fetch('./api/sources', { credentials: 'same-origin' });
  return readJson<SourcesResponse>(res);
}

export async function askAgent(prompt: string, threadId: string): Promise<AskResponse> {
  const payload = threadId ? { prompt, ui_context: { thread_id: threadId } } : { prompt };
  const res = await fetch('./ask', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return readJson<AskResponse>(res);
}

export async function uploadSource(payload: {
  filename: string;
  content_base64: string;
  category?: string;
  description?: string;
}): Promise<{
  status: string;
  ingested: { kind: string; sheets_ingested?: number; table_name?: string; filename?: string; chunk_count?: number };
  sources: Omit<SourcesResponse, 'status' | 'dictionary'>;
  dictionary: DictionaryEntry[];
}> {
  const res = await fetch('./api/sources/upload', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return readJson(res);
}

export async function updateDictionaryEntry(payload: {
  table_name: string;
  column_name: string;
  description: string;
  aliases: string;
}): Promise<{ status: string; entry: DictionaryEntry }> {
  const res = await fetch('./api/dictionary', {
    method: 'PUT',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return readJson(res);
}

export interface CloudDriveStatus {
  id: string;
  label: string;
  configured: boolean;
  last_synced_at: string;
  files_synced: number;
  last_error: string;
}

export interface DatabaseStatus {
  provider: string;
  engine?: string;
  backend: string;
  read_only: boolean;
  supported_engines?: string[];
}

export interface ConnectorsResponse {
  status: string;
  database: DatabaseStatus;
  cloud_drives: CloudDriveStatus[];
  upload_formats: string[];
}

export async function fetchConnectors(): Promise<ConnectorsResponse> {
  const res = await fetch('./api/connectors', { credentials: 'same-origin' });
  return readJson<ConnectorsResponse>(res);
}

export async function syncConnectors(provider?: string): Promise<{
  status: string;
  synced: Array<{ provider: string; status: string; files_synced: number; error?: string }>;
  connectors: ConnectorsResponse;
  sources: Omit<SourcesResponse, 'status' | 'dictionary'>;
  dictionary: DictionaryEntry[];
}> {
  const res = await fetch('./api/connectors/sync', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ provider: provider || '' }),
  });
  return readJson(res);
}
