import { useEffect, useRef } from 'react'
import { useAce } from '../store/useAce'

const RISK = ['', 'read-only', 'reversible', 'sensitive', 'destructive']

/**
 * Every action that needs the user's consent appears here, whatever started it.
 * Deny is always the safe default: dismissing or timing out never approves.
 */
export function ApprovalTray() {
  const { pending, decide } = useAce()
  const approveRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (pending.length) approveRef.current?.focus()
  }, [pending.length])

  if (!pending.length) return null
  return (
    <div className="mx-auto mb-2 w-full max-w-3xl space-y-2 px-6" role="region" aria-label="Pending approvals">
      {pending.map((a, i) => (
        <div
          key={a.id}
          role="alertdialog"
          aria-labelledby={`appr-${a.id}`}
          className="glass flex items-center gap-4 rounded-xl border-warn/35 px-4 py-3 shadow-[0_0_30px_-12px_rgba(251,191,36,0.45)]"
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="label !text-warn">Approval required</span>
              <span className={`rounded border px-1.5 font-mono text-[10px] ${a.risk >= 3 ? 'border-bad/40 text-bad' : 'border-warn/40 text-warn'}`}>
                {RISK[a.risk] ?? a.risk}
              </span>
            </div>
            <div id={`appr-${a.id}`} className="mt-1 text-sm text-ink">
              {a.summary}
            </div>
            <div className="mt-0.5 font-mono text-[10.5px] text-dim">
              {a.tool} · {a.reason}
            </div>
          </div>
          <button
            onClick={() => void decide(a.id, false)}
            className="rounded-md border border-line px-3 py-1.5 text-sm text-mute hover:border-bad/40 hover:text-bad"
          >
            Deny
          </button>
          <button
            ref={i === 0 ? approveRef : undefined}
            onClick={() => void decide(a.id, true)}
            className="rounded-md bg-ace/15 px-3 py-1.5 text-sm text-ace-hi hover:bg-ace/25"
          >
            Approve
          </button>
        </div>
      ))}
    </div>
  )
}
