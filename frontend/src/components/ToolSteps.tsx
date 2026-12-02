import type { ToolStep } from '../store/useAce'

const STATE: Record<ToolStep['state'], { label: string; cls: string; dot: string }> = {
  running: { label: 'running', cls: 'text-ace-hi', dot: 'bg-ace animate-pulse' },
  awaiting: { label: 'awaiting approval', cls: 'text-warn', dot: 'bg-warn animate-pulse' },
  ok: { label: 'done', cls: 'text-good', dot: 'bg-good' },
  failed: { label: 'failed', cls: 'text-bad', dot: 'bg-bad' },
  denied: { label: 'not run', cls: 'text-mute', dot: 'bg-dim' },
}

/** Transparent record of every action ACE attempted for this reply. */
export function ToolSteps({ steps }: { steps: ToolStep[] }) {
  if (!steps.length) return null
  return (
    <ul className="mb-2 space-y-1" aria-label="Actions">
      {steps.map((s) => {
        const st = STATE[s.state]
        return (
          <li key={s.callId} className="flex items-start gap-2 rounded-md border border-line/60 bg-deep/60 px-2.5 py-1.5 font-mono text-[11.5px]">
            <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${st.dot}`} aria-hidden />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="text-ink">{s.tool}</span>
                <span className={st.cls}>{st.label}</span>
                {s.riskLabel && s.riskLabel !== 'read-only' && <span className="text-dim">· {s.riskLabel}</span>}
              </div>
              {s.summary !== s.tool && <div className="truncate text-mute" title={s.summary}>{s.summary}</div>}
              {s.result && s.state !== 'running' && (
                <div className="truncate text-dim" title={s.result}>
                  → {s.result}
                </div>
              )}
            </div>
          </li>
        )
      })}
    </ul>
  )
}
