import { useEffect, useState } from 'react'
import { api, type ToolInfo } from '../services/api'
import { useAce } from '../store/useAce'

const RISK_TONE = ['', 'text-good', 'text-ace-hi', 'text-warn', 'text-bad']

function Switch({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button
      role="switch"
      aria-checked={on}
      aria-label={label}
      onClick={() => onChange(!on)}
      className={`relative h-5 w-9 shrink-0 rounded-full border transition-colors ${on ? 'border-ace/60 bg-ace/30' : 'border-line bg-deep'}`}
    >
      <span className={`absolute top-0.5 h-3.5 w-3.5 rounded-full transition-all ${on ? 'left-[18px] bg-ace-hi' : 'left-0.5 bg-dim'}`} />
    </button>
  )
}

/** Tool permissions, automation pause and the execution policy, all user-controlled. */
export function PermissionsSection() {
  const { paused, setPaused, toolsRev } = useAce()
  const [tools, setTools] = useState<ToolInfo[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    void api.tools().then(setTools).catch((e) => setError((e as Error).message))
  }, [toolsRev])

  const toggle = async (t: ToolInfo, enabled: boolean) => {
    try {
      await api.setTool(t.name, enabled)
      setTools((ts) => ts.map((x) => (x.name === t.name ? { ...x, enabled } : x)))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <section className="glass mt-4 rounded-xl p-5">
      <div className="flex items-center justify-between gap-4">
        <div>
          <div className="label">Permissions</div>
          <p className="mt-1 text-xs text-mute">
            ACE can only act through these tools. Read-only tools run automatically. Anything that changes your data asks
            first, and so does any action after ACE has read untrusted content.
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-3 rounded-lg border border-line/60 px-3 py-2">
          <span className={`text-sm ${paused ? 'text-warn' : 'text-mute'}`}>{paused ? 'Automation paused' : 'Pause all automation'}</span>
          <Switch on={paused} onChange={(v) => void setPaused(v)} label="Pause all automation" />
        </div>
      </div>
      {error && <div className="mt-3 text-sm text-bad">{error}</div>}
      <ul className="mt-4 divide-y divide-line/40">
        {tools.map((t) => (
          <li key={t.name} className={`flex items-center gap-4 py-2.5 ${paused ? 'opacity-50' : ''}`}>
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline gap-2">
                <span className="font-mono text-[13px] text-ink">{t.name}</span>
                <span className={`font-mono text-[10.5px] ${RISK_TONE[t.risk]}`}>{t.risk_label}</span>
                {(t.always_confirm || t.risk >= 3) && <span className="font-mono text-[10.5px] text-warn">asks first</span>}
              </div>
              <div className="truncate text-xs text-mute" title={t.description}>
                {t.description}
              </div>
            </div>
            <Switch on={t.enabled} onChange={(v) => void toggle(t, v)} label={`${t.enabled ? 'Disable' : 'Enable'} ${t.name}`} />
          </li>
        ))}
      </ul>
    </section>
  )
}
