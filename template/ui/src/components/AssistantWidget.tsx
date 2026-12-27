import React, { useEffect, useRef, useState } from 'react';
import { Minimize2, RotateCcw, Send, Sparkles } from 'lucide-react';
import { askAgent, type AnswerArtifacts } from '../lib/api';
import { RichAnswerCard } from './RichAnswerCard';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  artifacts?: AnswerArtifacts;
  meta?: string;
}

interface AssistantWidgetProps {
  contextLabel: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draftPrompt: string | null;
  onConsumeDraft: () => void;
  quickPrompts?: string[];
}

function createThreadId(): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `thread-${Date.now().toString(36)}-${rand}`;
}

function getOrCreateThreadId(): string {
  try {
    const existing = window.sessionStorage.getItem('valqora_agent_thread_id');
    if (existing) return existing;
    const fresh = createThreadId();
    window.sessionStorage.setItem('valqora_agent_thread_id', fresh);
    return fresh;
  } catch {
    return createThreadId();
  }
}

/**
 * Lightweight, XSS-safe inline Markdown renderer supporting `**bold**`, `*italic*`,
 * and `` `code` `` without rendering raw asterisks.
 */
function renderInlineMarkdown(text: string): React.ReactNode[] {
  const tokens: React.ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*|_[^_\n]+_)/g;
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIdx) {
      tokens.push(text.slice(lastIdx, match.index));
    }
    const raw = match[0];
    if (raw.startsWith('**') && raw.endsWith('**')) {
      tokens.push(
        <strong key={`b-${key++}`} className="font-semibold text-slate-900">
          {raw.slice(2, -2)}
        </strong>,
      );
    } else if (raw.startsWith('`') && raw.endsWith('`')) {
      tokens.push(
        <code
          key={`c-${key++}`}
          className="px-1 py-0.5 rounded bg-slate-200/70 text-slate-900 font-mono text-[11px]"
        >
          {raw.slice(1, -1)}
        </code>,
      );
    } else if ((raw.startsWith('*') && raw.endsWith('*')) || (raw.startsWith('_') && raw.endsWith('_'))) {
      tokens.push(
        <em key={`i-${key++}`} className="italic">
          {raw.slice(1, -1)}
        </em>,
      );
    }
    lastIdx = pattern.lastIndex;
  }

  if (lastIdx < text.length) {
    tokens.push(text.slice(lastIdx));
  }
  return tokens;
}

const MarkdownMessage: React.FC<{ content: string }> = ({ content }) => {
  const blocks: React.ReactNode[] = [];
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  let i = 0;
  let blockKey = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (line.trim().startsWith('```')) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push(
        <pre
          key={`pre-${blockKey++}`}
          className="my-1.5 p-2.5 rounded-lg bg-slate-900 text-slate-100 font-mono text-[11px] overflow-x-auto"
        >
          <code>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${blockKey++}`} className="list-disc pl-4 space-y-1 my-1">
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol key={`ol-${blockKey++}`} className="list-decimal pl-4 space-y-1 my-1">
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    const headingMatch = line.match(/^(#{1,3})\s+(.+)$/);
    if (headingMatch) {
      blocks.push(
        <div key={`h-${blockKey++}`} className="font-semibold text-slate-900 mt-1.5 mb-0.5">
          {renderInlineMarkdown(headingMatch[2])}
        </div>,
      );
      i += 1;
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    blocks.push(
      <p key={`p-${blockKey++}`} className="leading-relaxed">
        {renderInlineMarkdown(line)}
      </p>,
    );
    i += 1;
  }

  return <div className="space-y-1.5">{blocks}</div>;
};

export const AssistantWidget: React.FC<AssistantWidgetProps> = ({
  contextLabel,
  open,
  onOpenChange,
  draftPrompt,
  onConsumeDraft,
  quickPrompts = ['Summarize flagged items', 'Explain threshold breaches', 'Check runtime status'],
}) => {
  const [threadId, setThreadId] = useState<string>(() => getOrCreateThreadId());
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'assistant',
      content: 'Ask me about any flagged record, rule evaluation, or runtime connector status.',
    },
  ]);
  const [input, setInput] = useState('');
  const [isSending, setIsSending] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (draftPrompt) {
      setInput(draftPrompt);
      onOpenChange(true);
      onConsumeDraft();
    }
  }, [draftPrompt, onConsumeDraft, onOpenChange]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, open]);

  const sendPrompt = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || isSending) return;
    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: trimmed,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setIsSending(true);
    try {
      const res = await askAgent(trimmed, threadId);
      const reply = res.response || res.final_output || 'No response returned.';
      const meta = res.guardrail_blocked
        ? `Guardrail: ${res.guardrail_reason || 'BLOCKED'}`
        : res.llm_fallback
          ? 'Deterministic Fallback'
          : undefined;
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: reply,
          artifacts: res.artifacts,
          meta,
        },
      ]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Request failed';
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: 'assistant',
          content: `Request error: ${msg}`,
        },
      ]);
    } finally {
      setIsSending(false);
    }
  };

  const resetThread = () => {
    const fresh = createThreadId();
    setThreadId(fresh);
    try {
      window.sessionStorage.setItem('valqora_agent_thread_id', fresh);
    } catch {
      // ignore storage failure
    }
    setMessages([
      {
        id: 'welcome-reset',
        role: 'assistant',
        content: 'Started a fresh conversation thread. How can I help?',
      },
    ]);
  };

  if (!open) {
    return (
      <div className="fixed bottom-6 right-6 z-50 flex flex-col items-end">
        <button
          type="button"
          onClick={() => onOpenChange(true)}
          className="h-11 px-4 rounded-full bg-slate-900 hover:bg-slate-800 text-white shadow-lg flex items-center gap-2.5 text-xs font-medium transition-colors"
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Ask Assistant</span>
          <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
        </button>
      </div>
    );
  }

  return (
    <div className="fixed bottom-6 right-6 z-50 flex flex-col items-end">
      <div className="w-[390px] h-[520px] bg-white border border-slate-200/90 rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        <div className="px-4 py-3.5 border-b border-slate-200/80 flex items-center justify-between bg-[#FAFAFA]">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="relative w-7 h-7 rounded-lg bg-slate-900 text-white flex items-center justify-center shrink-0">
              <Sparkles className="w-3.5 h-3.5" />
              <span className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-emerald-500 border-2 border-[#FAFAFA]" />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-semibold text-slate-900 truncate">Workspace Assistant</div>
              <div className="text-[10px] text-slate-500 truncate">
                Context: {contextLabel} · <span className="font-mono">{threadId.slice(-8)}</span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={resetThread}
              title="New conversation thread"
              aria-label="New conversation thread"
              className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200/60"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              title="Minimize"
              aria-label="Minimize assistant"
              className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200/60"
            >
              <Minimize2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        <div className="flex-1 p-4 overflow-y-auto space-y-3.5 bg-white">
          {messages.map((m) => (
            <div key={m.id} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
              <div
                className={
                  m.role === 'user'
                    ? 'max-w-[85%] bg-slate-900 text-white rounded-2xl rounded-tr-sm px-3.5 py-2.5 text-xs'
                    : 'max-w-[90%] bg-slate-50 border border-slate-200/80 rounded-2xl rounded-tl-sm px-3.5 py-2.5 text-xs text-slate-700'
                }
              >
                {m.role === 'user' ? (
                  m.content
                ) : (
                  <>
                    <MarkdownMessage content={m.content} />
                    {m.artifacts && <RichAnswerCard artifacts={m.artifacts} />}
                  </>
                )}
              </div>
              {m.meta && <span className="mt-1 text-[10px] text-slate-400 font-mono">{m.meta}</span>}
            </div>
          ))}
          {isSending && (
            <div className="flex items-start">
              <div className="bg-slate-50 border border-slate-200/80 rounded-2xl rounded-tl-sm px-3.5 py-2 text-xs text-slate-500">
                Thinking...
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <div className="px-3 pt-2 pb-1 flex flex-wrap gap-1.5 border-t border-slate-100 bg-white">
          {quickPrompts.map((chip) => (
            <button
              key={chip}
              type="button"
              disabled={isSending}
              onClick={() => void sendPrompt(chip)}
              className="px-2.5 py-1 rounded-full bg-slate-100 hover:bg-slate-200/70 text-[11px] font-medium text-slate-700 disabled:opacity-50"
            >
              {chip}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void sendPrompt(input);
          }}
          className="p-3 bg-white"
        >
          <div className="flex items-center gap-2 bg-slate-50 border border-slate-200/90 rounded-xl px-3 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 focus-within:border-indigo-500">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about records, rules, or runtime..."
              className="flex-1 bg-transparent text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none"
            />
            <button
              type="submit"
              disabled={isSending || !input.trim()}
              aria-label="Send prompt"
              className="w-7 h-7 rounded-lg bg-slate-900 hover:bg-slate-800 text-white flex items-center justify-center disabled:opacity-40 shrink-0"
            >
              <Send className="w-3.5 h-3.5" />
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
