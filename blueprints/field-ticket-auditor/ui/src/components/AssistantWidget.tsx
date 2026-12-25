import React, { useEffect, useRef, useState } from 'react';
import { Minimize2, RotateCcw, Send, Sparkles } from 'lucide-react';
import { askAgent } from '../lib/api';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  meta?: string;
}

interface AssistantWidgetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draftPrompt: string | null;
  onConsumeDraft: () => void;
  contextLabel: string;
}

const QUICK_PROMPTS = [
  'Summarize flagged variance',
  'Explain duplicate standby charges',
  'Which AFE budgets are breached?',
];

function createThreadId(): string {
  return `thread-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`;
}

function getOrCreateThreadId(): string {
  try {
    const existing = window.sessionStorage.getItem('fta_thread_id');
    if (existing) return existing;
    const fresh = createThreadId();
    window.sessionStorage.setItem('fta_thread_id', fresh);
    return fresh;
  } catch {
    return createThreadId();
  }
}

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const tokens: React.ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g;
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIdx) tokens.push(text.slice(lastIdx, match.index));
    const raw = match[0];
    if (raw.startsWith('**') && raw.endsWith('**')) {
      tokens.push(
        <strong key={`b-${key++}`} className="font-semibold text-slate-900">
          {raw.slice(2, -2)}
        </strong>,
      );
    } else if (raw.startsWith('`') && raw.endsWith('`')) {
      tokens.push(
        <code key={`c-${key++}`} className="px-1 py-0.5 rounded bg-slate-200/70 font-mono text-[11px] text-slate-900">
          {raw.slice(1, -1)}
        </code>,
      );
    } else {
      tokens.push(<em key={`i-${key++}`}>{raw.slice(1, -1)}</em>);
    }
    lastIdx = pattern.lastIndex;
  }
  if (lastIdx < text.length) tokens.push(text.slice(lastIdx));
  return tokens;
}

const MarkdownMessage: React.FC<{ content: string }> = ({ content }) => {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let bk = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${bk++}`} className="list-disc pl-4 space-y-1 my-1">
          {items.map((it, idx) => (
            <li key={idx}>{renderInlineMarkdown(it)}</li>
          ))}
        </ul>,
      );
      continue;
    }
    if (!line.trim()) {
      i += 1;
      continue;
    }
    blocks.push(
      <p key={`p-${bk++}`} className="leading-relaxed">
        {renderInlineMarkdown(line)}
      </p>,
    );
    i += 1;
  }
  return <div className="space-y-1.5">{blocks}</div>;
};

export const AssistantWidget: React.FC<AssistantWidgetProps> = ({
  open,
  onOpenChange,
  draftPrompt,
  onConsumeDraft,
  contextLabel,
}) => {
  const [threadId, setThreadId] = useState<string>(() => getOrCreateThreadId());
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'assistant',
      content: 'Ask me about any field ticket variance, MSA clause, duplicate standby flag, or AFE budget cap.',
    },
  ]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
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
    if (!trimmed || sending) return;
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', content: trimmed }]);
    setInput('');
    setSending(true);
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
        { id: `a-${Date.now()}`, role: 'assistant', content: reply, meta },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: 'assistant',
          content: `Request error: ${err instanceof Error ? err.message : 'Unable to reach assistant.'}`,
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  const resetThread = () => {
    const fresh = createThreadId();
    setThreadId(fresh);
    try {
      window.sessionStorage.setItem('fta_thread_id', fresh);
    } catch {
      // ignore storage errors
    }
    setMessages([
      {
        id: 'welcome-reset',
        role: 'assistant',
        content: 'Started a fresh audit conversation thread. How can I help?',
      },
    ]);
  };

  if (!open) {
    return (
      <div className="fixed bottom-5 right-5 z-50">
        <button
          type="button"
          onClick={() => onOpenChange(true)}
          className="h-10 px-4 rounded-full bg-slate-900 hover:bg-slate-800 text-white shadow-lg flex items-center gap-2 text-xs font-medium transition-colors"
        >
          <Sparkles className="w-3.5 h-3.5 text-indigo-300" />
          <span>Ask Auditor</span>
          <span className="w-2 h-2 rounded-full bg-emerald-400" />
        </button>
      </div>
    );
  }

  return (
    <div className="fixed bottom-5 right-5 z-50 w-[380px] h-[500px] bg-white border border-slate-200 rounded-2xl shadow-2xl flex flex-col overflow-hidden">
      <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-7 h-7 rounded-lg bg-slate-900 text-white flex items-center justify-center shrink-0">
            <Sparkles className="w-3.5 h-3.5 text-indigo-300" />
          </div>
          <div className="min-w-0">
            <div className="text-xs font-semibold text-slate-900 truncate">Audit Copilot</div>
            <div className="text-[10px] text-slate-500 truncate">
              {contextLabel} · <span className="font-mono">{threadId.slice(-8)}</span>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={resetThread}
            aria-label="New thread"
            className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200/60"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onOpenChange(false)}
            aria-label="Minimize assistant"
            className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200/60"
          >
            <Minimize2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <div className="flex-1 p-3.5 overflow-y-auto space-y-3 bg-white">
        {messages.map((m) => (
          <div key={m.id} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
            <div
              className={
                m.role === 'user'
                  ? 'max-w-[85%] bg-slate-900 text-white rounded-2xl rounded-tr-sm px-3 py-2 text-xs'
                  : 'max-w-[92%] bg-slate-50 border border-slate-200 rounded-2xl rounded-tl-sm px-3 py-2 text-xs text-slate-700'
              }
            >
              {m.role === 'user' ? m.content : <MarkdownMessage content={m.content} />}
            </div>
            {m.meta && <span className="mt-1 text-[10px] font-mono text-slate-400">{m.meta}</span>}
          </div>
        ))}
        {sending && (
          <div className="bg-slate-50 border border-slate-200 rounded-2xl rounded-tl-sm px-3 py-2 text-xs text-slate-500 w-fit">
            Auditing...
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="px-3 pt-2 pb-1 flex flex-wrap gap-1.5 border-t border-slate-100">
        {QUICK_PROMPTS.map((chip) => (
          <button
            key={chip}
            type="button"
            disabled={sending}
            onClick={() => void sendPrompt(chip)}
            className="px-2 py-1 rounded-full bg-slate-100 hover:bg-slate-200/70 text-[10px] font-medium text-slate-700 disabled:opacity-50"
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
        className="p-3"
      >
        <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-xl px-3 py-1.5 focus-within:ring-2 focus-within:ring-indigo-500/20 focus-within:border-indigo-500">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about tickets, rates, or AFEs..."
            className="flex-1 bg-transparent text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none"
          />
          <button
            type="submit"
            disabled={sending || !input.trim()}
            aria-label="Send prompt"
            className="w-7 h-7 rounded-lg bg-slate-900 hover:bg-slate-800 text-white flex items-center justify-center disabled:opacity-40 shrink-0"
          >
            <Send className="w-3.5 h-3.5" />
          </button>
        </div>
      </form>
    </div>
  );
};
