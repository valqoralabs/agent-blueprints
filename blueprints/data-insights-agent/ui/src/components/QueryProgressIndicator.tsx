import React, { useEffect, useRef, useState } from 'react';

interface QueryProgressIndicatorProps {
  startedAt?: number;
}

function stageLabelForElapsed(elapsedSec: number): string {
  if (elapsedSec < 2.5) return 'Connecting to tables and indexed documents…';
  if (elapsedSec < 7.0) return 'Running read-only SQL and searching policy citations…';
  if (elapsedSec < 15.0) return 'Cross-checking figures and verifying sources…';
  return 'Synthesizing grounded answer and tool trace…';
}

export const QueryProgressIndicator: React.FC<QueryProgressIndicatorProps> = ({ startedAt }) => {
  const [mountTime] = useState<number>(() => startedAt ?? Date.now());
  const [elapsedMs, setElapsedMs] = useState<number>(() => Math.max(0, Date.now() - (startedAt ?? Date.now())));
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const origin = startedAt ?? mountTime;
    const id = window.setInterval(() => {
      setElapsedMs(Math.max(0, Date.now() - origin));
    }, 200);
    return () => window.clearInterval(id);
  }, [startedAt, mountTime]);

  useEffect(() => {
    rootRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, []);

  const elapsedSec = elapsedMs / 1000;
  const stageText = stageLabelForElapsed(elapsedSec);

  return (
    <div
      ref={rootRef}
      data-testid="query-progress-indicator"
      role="status"
      aria-live="polite"
      className="border bp-radius overflow-hidden"
      style={{
        borderColor: 'var(--bp-border)',
        backgroundColor: 'var(--bp-surface-alt)',
      }}
    >
      <div className="bp-progress-track">
        <div className="bp-progress-bar" />
      </div>
      <div className="px-3.5 py-2.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="bp-pulse-dot shrink-0" aria-hidden="true" />
          <span className="text-[12.5px] font-medium truncate" style={{ color: 'var(--bp-ink-2)' }}>
            {stageText}
          </span>
        </div>
        <span
          className="bp-mono bp-tabnum text-[11px] shrink-0"
          style={{ color: 'var(--bp-ink-muted)' }}
        >
          {elapsedSec.toFixed(1)}s
        </span>
      </div>
    </div>
  );
};
