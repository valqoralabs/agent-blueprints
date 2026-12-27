import React, { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import type { ToolTraceStep } from '../lib/api';

interface ToolChainBarProps {
  trace: ToolTraceStep[];
  onInspectTools: () => void;
  defaultExpanded?: boolean;
}

export const ToolChainBar: React.FC<ToolChainBarProps> = ({
  trace,
  onInspectTools,
  defaultExpanded = false,
}) => {
  const [open, setOpen] = useState(defaultExpanded);

  if (!trace || trace.length === 0) return null;

  const totalMs = Math.round(trace.reduce((acc, s) => acc + (Number(s.duration_ms) || 0), 0));
  const previewNames = trace.map((s) => `${s.tool} (${Math.round(s.duration_ms)}ms)`).join(' · ');

  return (
    <div
      className="bp-radius border"
      style={{
        backgroundColor: 'var(--bp-surface)',
        borderColor: 'var(--bp-border)',
      }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        data-testid="toolchain-toggle"
        className="w-full px-2.5 py-1.5 flex items-center gap-2 text-left text-[11.5px]"
        style={{ color: 'var(--bp-ink-muted)' }}
      >
        {open ? (
          <ChevronDown className="w-3.5 h-3.5 shrink-0" />
        ) : (
          <ChevronRight className="w-3.5 h-3.5 shrink-0" />
        )}
        <span className="font-semibold" style={{ color: 'var(--bp-ink-2)' }}>
          {trace.length} {trace.length === 1 ? 'tool' : 'tools'}
        </span>
        <span style={{ color: 'var(--bp-border-strong)' }}>|</span>
        <span className="bp-mono truncate flex-1 text-[11px]">{previewNames}</span>
        <span className="bp-mono bp-tabnum shrink-0 text-[11px]">{totalMs} ms</span>
      </button>

      {open && (
        <div
          className="border-t divide-y"
          style={{
            borderColor: 'var(--bp-border)',
            backgroundColor: 'var(--bp-bg)',
          }}
        >
          {trace.map((step) => (
            <div
              key={step.step}
              className="px-3 py-2 flex items-start justify-between gap-3 text-[11.5px]"
              style={{ borderColor: 'var(--bp-divider-soft)' }}
            >
              <div className="min-w-0 flex-1 space-y-0.5">
                <div className="flex items-center gap-2">
                  <span
                    className="bp-mono text-[10.5px] font-semibold"
                    style={{ color: 'var(--bp-ink-subtle)' }}
                  >
                    {step.step}.
                  </span>
                  <span className="bp-mono font-semibold" style={{ color: 'var(--bp-ink)' }}>
                    {step.tool}
                  </span>
                  <span
                    className="text-[10.5px] bp-mono px-1.5 py-0.5 bp-radius border"
                    style={{
                      borderColor: 'var(--bp-border)',
                      color:
                        step.status === 'ERROR' || step.status === 'UNAVAILABLE'
                          ? 'var(--bp-ink)'
                          : 'var(--bp-ink-muted)',
                      backgroundColor: 'var(--bp-surface)',
                    }}
                  >
                    {step.status}
                  </span>
                </div>
                {step.summary && (
                  <div style={{ color: 'var(--bp-ink-muted)' }}>{step.summary}</div>
                )}
                {step.arguments && Object.keys(step.arguments).length > 0 && (
                  <div
                    className="bp-mono text-[10.5px] truncate"
                    style={{ color: 'var(--bp-ink-subtle)' }}
                    title={JSON.stringify(step.arguments)}
                  >
                    {JSON.stringify(step.arguments)}
                  </div>
                )}
              </div>
              <span
                className="bp-mono bp-tabnum text-[11px] shrink-0 pt-0.5"
                style={{ color: 'var(--bp-ink-subtle)' }}
              >
                {Math.round(step.duration_ms)} ms
              </span>
            </div>
          ))}
          <div className="px-3 py-1.5 flex justify-end" style={{ backgroundColor: 'var(--bp-surface-alt)' }}>
            <button
              type="button"
              onClick={onInspectTools}
              className="bp-cite-link text-[11px]"
            >
              Open full trace in Inspector
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
