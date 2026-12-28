import React, { useRef, useState } from 'react';
import { Plus } from 'lucide-react';
import type {
  AnswerArtifacts,
  ToolTraceStep,
} from '../lib/api';
import { DataTableInline } from '../components/DataTableInline';
import { InspectorPanel, type InspectorTab } from '../components/InspectorPanel';
import { QueryProgressIndicator } from '../components/QueryProgressIndicator';
import { ToolChainBar } from '../components/ToolChainBar';
import { buildThreadTurnPdfBytes, downloadPdfBytes } from '../lib/exportPdf';

export interface ThreadMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  artifacts?: AnswerArtifacts;
  tool_trace?: ToolTraceStep[];
}

interface ThreadsViewProps {
  messages: ThreadMessage[];
  busy: boolean;
  uploadNotice: string | null;
  readOnly?: boolean;
  appTitle?: string;
  threadTitle?: string;
  onSend: (prompt: string) => void;
  onAttachFile: (file: File) => void;
}

function renderInlineMarkdown(
  text: string,
  onClickCite: (idx: number) => void,
): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`|\[\d+\]|\*[^*\n]+\*)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    const tok = match[0];
    if (tok.startsWith('**') && tok.endsWith('**')) {
      parts.push(
        <strong key={match.index} style={{ color: 'var(--bp-ink)', fontWeight: 600 }}>
          {tok.slice(2, -2)}
        </strong>,
      );
    } else if (tok.startsWith('`') && tok.endsWith('`')) {
      parts.push(
        <code
          key={match.index}
          className="bp-mono text-[12px] px-1 py-0.5 bp-radius"
          style={{ backgroundColor: 'var(--bp-surface)', color: 'var(--bp-ink)' }}
        >
          {tok.slice(1, -1)}
        </code>,
      );
    } else if (tok.startsWith('[') && tok.endsWith(']')) {
      const idx = Math.max(0, Number(tok.slice(1, -1)) - 1);
      parts.push(
        <button
          key={match.index}
          type="button"
          className="bp-cite-link"
          onClick={() => onClickCite(idx)}
        >
          {tok}
        </button>,
      );
    } else if (tok.startsWith('*') && tok.endsWith('*')) {
      parts.push(<em key={match.index}>{tok.slice(1, -1)}</em>);
    }
    last = match.index + tok.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

function parsePipeRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim());
}

function isSeparatorRow(line: string): boolean {
  const cells = parsePipeRow(line);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function renderMarkdownBlocks(
  content: string,
  onClickCite: (idx: number) => void,
): React.ReactNode[] {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  const nodes: React.ReactNode[] = [];
  let i = 0;
  let key = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) {
      i += 1;
      continue;
    }

    // Headings (#, ##, ###, ####)
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      nodes.push(
        <h3
          key={key++}
          className={level <= 2 ? 'text-[14px] font-semibold pt-1.5 tracking-[-0.01em]' : 'text-[13px] font-semibold pt-1'}
          style={{ color: 'var(--bp-ink)' }}
        >
          {renderInlineMarkdown(headingMatch[2], onClickCite)}
        </h3>,
      );
      i += 1;
      continue;
    }

    // GFM pipe tables
    if (trimmed.includes('|') && i + 1 < lines.length && isSeparatorRow(lines[i + 1])) {
      const headers = parsePipeRow(trimmed);
      const alignments = parsePipeRow(lines[i + 1]).map((c) =>
        c.endsWith(':') && !c.startsWith(':') ? 'text-right' : 'text-left',
      );
      i += 2;
      const bodyRows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim() !== '') {
        bodyRows.push(parsePipeRow(lines[i]));
        i += 1;
      }
      nodes.push(
        <div
          key={key++}
          className="overflow-x-auto border bp-radius"
          style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)' }}
        >
          <table className="bp-table w-full text-[12.5px]">
            <thead>
              <tr>
                {headers.map((h, hIdx) => (
                  <th key={hIdx} className={alignments[hIdx] || 'text-left'}>
                    {renderInlineMarkdown(h, onClickCite)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {bodyRows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => {
                    const cls = alignments[cIdx] === 'text-right' ? 'text-right bp-tabnum' : '';
                    return (
                      <td key={cIdx} className={cls}>
                        {renderInlineMarkdown(row[cIdx] ?? '', onClickCite)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Blockquotes
    if (trimmed.startsWith('> ')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('> ')) {
        quoteLines.push(lines[i].trim().slice(2));
        i += 1;
      }
      nodes.push(
        <blockquote
          key={key++}
          className="border-l-2 pl-3 py-0.5 text-[12.5px] leading-[1.55]"
          style={{ borderLeftColor: 'var(--bp-accent)', color: 'var(--bp-ink-2)' }}
        >
          {renderInlineMarkdown(quoteLines.join(' '), onClickCite)}
        </blockquote>,
      );
      continue;
    }

    // Unordered list
    if (/^[-*]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*]\s+/, ''));
        i += 1;
      }
      nodes.push(
        <ul key={key++} className="list-disc pl-5 space-y-1 text-[13.5px] leading-[1.55]" style={{ color: 'var(--bp-ink-2)' }}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item, onClickCite)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      nodes.push(
        <ol key={key++} className="list-decimal pl-5 space-y-1 text-[13.5px] leading-[1.55]" style={{ color: 'var(--bp-ink-2)' }}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item, onClickCite)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph (stop before heading, list, quote, or table)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i].trim();
      if (!cur) break;
      if (
        /^(#{1,4})\s+/.test(cur) ||
        /^[-*]\s+/.test(cur) ||
        /^\d+\.\s+/.test(cur) ||
        cur.startsWith('> ') ||
        (cur.includes('|') && i + 1 < lines.length && isSeparatorRow(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }
    nodes.push(
      <p key={key++} className="text-[13.5px] leading-[1.6]" style={{ color: 'var(--bp-ink-2)' }}>
        {renderInlineMarkdown(paraLines.join(' '), onClickCite)}
      </p>,
    );
  }
  return nodes;
}

export const ThreadsView: React.FC<ThreadsViewProps> = ({
  messages,
  busy,
  uploadNotice,
  readOnly = false,
  appTitle = 'Data Insights',
  threadTitle = '',
  onSend,
  onAttachFile,
}) => {
  const [draft, setDraft] = useState('');
  const [selectedMsgId, setSelectedMsgId] = useState<string | null>(null);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('citation');
  const [selectedCiteIdx, setSelectedCiteIdx] = useState(0);
  const fileRef = useRef<HTMLInputElement | null>(null);

  // Pair every user prompt with its following assistant response into numbered turns.
  const assistantMsgs: ThreadMessage[] = [];
  const turnByMsgId: Record<string, number> = {};
  const promptByAssistantId: Record<string, string> = {};
  const assistantByUserId: Record<string, string> = {};
  let turnCounter = 0;
  let lastUserMsg: ThreadMessage | null = null;
  for (const m of messages) {
    if (m.role === 'user') {
      turnCounter += 1;
      turnByMsgId[m.id] = turnCounter;
      lastUserMsg = m;
    } else {
      const tNum = turnCounter || assistantMsgs.length + 1;
      turnByMsgId[m.id] = tNum;
      assistantMsgs.push(m);
      if (lastUserMsg) {
        promptByAssistantId[m.id] = lastUserMsg.content;
        assistantByUserId[lastUserMsg.id] = m.id;
        lastUserMsg = null;
      }
    }
  }

  const activeMsg =
    assistantMsgs.find((m) => m.id === selectedMsgId) ||
    assistantMsgs[assistantMsgs.length - 1];
  const activeAssistantIdx = activeMsg ? assistantMsgs.findIndex((m) => m.id === activeMsg.id) : -1;
  const activeTurnNumber = activeMsg ? turnByMsgId[activeMsg.id] : undefined;
  const activePrompt = activeMsg ? promptByAssistantId[activeMsg.id] : undefined;

  const activeArtifacts = activeMsg?.artifacts;
  const activeTrace = activeMsg?.tool_trace || activeArtifacts?.tool_trace || [];
  const activeCharts = activeArtifacts?.charts || [];
  const activeCitations = activeArtifacts?.citations || [];
  const activeSql = activeArtifacts?.sql_queries || [];

  const handleStepTurn = (delta: -1 | 1) => {
    if (activeAssistantIdx < 0) return;
    const next = assistantMsgs[activeAssistantIdx + delta];
    if (next) {
      setSelectedMsgId(next.id);
      setSelectedCiteIdx(0);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = draft.trim();
    if (!q || busy) return;
    setDraft('');
    setSelectedMsgId(null);
    setSelectedCiteIdx(0);
    onSend(q);
  };

  return (
    <div
      className="grid h-[calc(100vh-44px)] overflow-hidden"
      style={{ gridTemplateColumns: '62% 38%' }}
    >
      {/* Left 62% — Clean AIP Thread Column */}
      <section
        className="flex flex-col justify-between h-full border-r overflow-hidden"
        style={{ borderColor: 'var(--bp-border)', backgroundColor: 'var(--bp-bg)' }}
      >
        <div className="flex-1 overflow-y-auto px-9 py-7 space-y-6">
          {messages.length === 0 && (
            <div className="max-w-lg pt-12 space-y-2">
              <h1 className="text-[18px] font-semibold tracking-[-0.01em]" style={{ color: 'var(--bp-ink)' }}>
                Ask across structured data and documents
              </h1>
              <p className="text-[13px] leading-[1.6]" style={{ color: 'var(--bp-ink-muted)' }}>
                Query connected tables via read-only SQL, search uploaded PDFs and policy documents, or attach CSV and Excel files below. Every answer includes citations, SQL, and its full tool trace.
              </p>
            </div>
          )}

          {messages.map((msg) => {
            const turnNum = turnByMsgId[msg.id];
            if (msg.role === 'user') {
              const pairedAssistantId = assistantByUserId[msg.id];
              return (
                <div
                  key={msg.id}
                  onClick={() => {
                    if (pairedAssistantId) {
                      setSelectedMsgId(pairedAssistantId);
                      setSelectedCiteIdx(0);
                    }
                  }}
                  className={`border-l-2 pl-3.5 py-0.5 space-y-1 ${pairedAssistantId ? 'cursor-pointer' : ''}`}
                  style={{ borderLeftColor: 'var(--bp-ink)', color: 'var(--bp-ink)' }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className="text-[10px] font-semibold uppercase tracking-[0.06em]"
                      style={{ color: 'var(--bp-ink-muted)' }}
                    >
                      You
                    </span>
                    <span
                      className="bp-mono text-[10.5px]"
                      style={{ color: 'var(--bp-ink-subtle)' }}
                    >
                      Turn #{turnNum}
                    </span>
                  </div>
                  <div className="text-[14px] font-medium">{msg.content}</div>
                </div>
              );
            }

            const trace = msg.tool_trace || msg.artifacts?.tool_trace || [];
            const tables = msg.artifacts?.tables || [];
            const citations = msg.artifacts?.citations || [];
            const isSelected = activeMsg?.id === msg.id;

            return (
              <div
                key={msg.id}
                data-testid={`assistant-turn-${turnNum}`}
                data-active={isSelected ? 'true' : 'false'}
                onClick={() => {
                  setSelectedMsgId(msg.id);
                  setSelectedCiteIdx(0);
                }}
                className="pl-3.5 pr-3 py-3 border bp-radius border-l-2 space-y-3.5 cursor-pointer transition-colors"
                style={{
                  borderLeftColor: isSelected ? 'var(--bp-accent)' : 'var(--bp-border)',
                  borderColor: isSelected ? 'var(--bp-border-strong)' : 'var(--bp-divider-soft)',
                  backgroundColor: isSelected ? 'var(--bp-surface-alt)' : 'var(--bp-bg)',
                }}
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    {trace.length > 0 && (
                      <ToolChainBar
                        trace={trace}
                        onInspectTools={() => {
                          setSelectedMsgId(msg.id);
                          setInspectorTab('tools');
                        }}
                      />
                    )}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {isSelected ? (
                      <span
                        data-testid="turn-inspecting-badge"
                        className="bp-mono text-[10.5px] font-medium"
                        style={{ color: 'var(--bp-accent)' }}
                      >
                        Inspecting · #{turnNum}
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedMsgId(msg.id);
                          setSelectedCiteIdx(0);
                        }}
                        className="bp-mono text-[10.5px] bg-transparent border-0 p-0 cursor-pointer"
                        style={{ color: 'var(--bp-ink-subtle)' }}
                      >
                        Inspect #{turnNum}
                      </button>
                    )}
                    <span
                      data-testid="ai-response-tag"
                      className="text-[10px] font-medium uppercase tracking-[0.04em] px-1.5 py-0.5 border bp-radius"
                      style={{
                        borderColor: 'var(--bp-border)',
                        backgroundColor: 'var(--bp-surface)',
                        color: 'var(--bp-ink-muted)',
                      }}
                    >
                      AI Response
                    </span>
                  </div>
                </div>

                <div className="space-y-2.5">
                  {renderMarkdownBlocks(msg.content, (cIdx) => {
                    setSelectedMsgId(msg.id);
                    setSelectedCiteIdx(cIdx);
                    setInspectorTab('citation');
                  })}
                </div>

                {tables.map((t, tIdx) => (
                  <DataTableInline key={tIdx} table={t} />
                ))}

                <div
                  className="pt-2 border-t flex items-center gap-4 text-[11.5px]"
                  style={{ borderColor: 'var(--bp-divider-soft)', color: 'var(--bp-ink-muted)' }}
                >
                  {citations.length > 0 && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelectedMsgId(msg.id);
                        setSelectedCiteIdx(0);
                        setInspectorTab('citation');
                      }}
                      className="bg-transparent border-0 p-0 cursor-pointer text-[11.5px]"
                      style={{ color: 'var(--bp-ink-muted)' }}
                    >
                      <span className="bp-cite-link mr-1">[1]</span>
                      {citations[0].filename}
                    </button>
                  )}
                  <div className="ml-auto flex items-center gap-3.5 shrink-0">
                    <button
                      type="button"
                      data-testid={`export-turn-pdf-${turnNum}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        downloadPdfBytes(
                          buildThreadTurnPdfBytes({
                            appTitle,
                            threadTitle: threadTitle || `Turn #${turnNum}`,
                            prompt: promptByAssistantId[msg.id] || 'Analysis Question',
                            response: msg.content,
                            tables,
                            citations,
                            sqlQueries: msg.artifacts?.sql_queries || [],
                            toolTrace: trace,
                          }),
                          `analysis-turn-${turnNum}.pdf`,
                        );
                      }}
                      className="bg-transparent border-0 p-0 cursor-pointer text-[11.5px] font-medium"
                      style={{ color: 'var(--bp-accent)' }}
                    >
                      Export PDF
                    </button>
                    {(msg.artifacts?.sql_queries?.length || 0) > 0 && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedMsgId(msg.id);
                          setInspectorTab('sql');
                        }}
                        className="bg-transparent border-0 p-0 cursor-pointer text-[11.5px]"
                        style={{ color: 'var(--bp-ink-muted)' }}
                      >
                        ▸ View SQL
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}

          {busy && <QueryProgressIndicator />}
        </div>

        <div className="px-9 pb-6 pt-2 shrink-0">
          {uploadNotice && (
            <div
              className="mb-2 px-3 py-1.5 text-[11.5px] border bp-radius"
              style={{
                borderColor: 'var(--bp-border)',
                backgroundColor: 'var(--bp-surface)',
                color: 'var(--bp-ink-2)',
              }}
            >
              {uploadNotice}
            </div>
          )}
          <form
            onSubmit={handleSubmit}
            className="flex items-center gap-2.5 border bp-radius px-3 py-2"
            style={{ borderColor: 'var(--bp-border-strong)', backgroundColor: 'var(--bp-bg)' }}
          >
            {!readOnly && (
              <>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".csv,.xlsx,.parquet,.pdf,.docx,.md,.markdown,.txt,.png,.jpg,.jpeg,.tif,.tiff,.webp"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) onAttachFile(f);
                    e.target.value = '';
                  }}
                />
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  title="Attach CSV, XLSX, Parquet, PDF, or DOCX"
                  className="w-[22px] h-[22px] border bp-radius flex items-center justify-center shrink-0 cursor-pointer"
                  style={{
                    borderColor: 'var(--bp-border)',
                    backgroundColor: 'var(--bp-surface)',
                    color: 'var(--bp-ink-2)',
                  }}
                >
                  <Plus className="w-3.5 h-3.5" />
                </button>
              </>
            )}
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Ask a question or attach CSV, XLSX, Parquet, PDF, or DOCX…"
              className="flex-1 bg-transparent border-0 text-[13px] focus:outline-none"
              style={{ color: 'var(--bp-ink)' }}
            />
            <button type="submit" disabled={busy || !draft.trim()} className="bp-btn-primary">
              {busy ? 'Running…' : 'Run'}
            </button>
          </form>
        </div>
      </section>

      {/* Right 38% — Flat Blueprint Inspector */}
      <InspectorPanel
        activeTab={inspectorTab}
        onTabChange={setInspectorTab}
        toolTrace={activeTrace}
        charts={activeCharts}
        citations={activeCitations}
        selectedCitationIdx={selectedCiteIdx}
        onSelectCitation={setSelectedCiteIdx}
        sqlQueries={activeSql}
        activeTurnNumber={activeTurnNumber}
        activePrompt={activePrompt}
        totalTurns={assistantMsgs.length}
        onStepTurn={handleStepTurn}
      />
    </div>
  );
};
