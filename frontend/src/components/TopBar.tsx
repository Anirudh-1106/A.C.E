import { useEffect, useRef, useState } from 'react'
import { api, type Provider } from '../services/api'
import { useAce } from '../store/useAce'
import { phaseLabel } from './CoreOrb'
import { Loop, Speaker, SpeakerOff } from './Icons'

function Pill({ children, tone = 'mute' }: { children: React.ReactNode; tone?: 'good' | 'bad' | 'warn' | 'mute' | 'ace' }) {
  const color = {
    good: 'text-good',
    bad: 'text-bad',
    warn: 'text-warn',
    mute: 'text-mute',
    ace: 'text-ace-hi',
  }[tone]
  return (
    <span className={`flex items-center gap-1.5 rounded-full border border-line/70 px-2.5 py-1 font-mono text-[11px] ${color}`}>
      {children}
    </span>
  )
}

function ModelPicker() {
  const { status, refreshStatus } = useAce()
  const [open, setOpen] = useState(false)
  const [providers, setProviders] = useState<Provider[]>([])
  const [busy, setBusy] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    void api.providers().then(setProviders).catch(() => setProviders([]))
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  const p = status?.provider
  const choose = async (provider: string, model: string) => {
    setBusy(true)
    try {
      await api.selectProvider(provider, model)
      await refreshStatus()
      setOpen(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="listbox">
        <Pill tone={p ? (p.available ? 'ace' : 'warn') : 'mute'}>
          <span className="text-dim">MODEL</span> {p ? p.model : '-'}
          <span className="text-dim">▾</span>
        </Pill>
      </button>
      {open && (
        <div className="glass absolute top-9 right-0 z-30 w-80 rounded-lg p-2 shadow-2xl shadow-black/60" role="listbox">
          {providers.length === 0 && <div className="p-3 text-xs text-dim">Loading providers…</div>}
          {providers.map((pv) => (
            <div key={pv.name} className="mb-1">
              <div className="flex items-center justify-between px-2 pt-1.5 pb-1">
                <span className="label">{pv.name === 'ollama' ? 'Ollama (local)' : 'OpenAI-compatible (cloud)'}</span>
                <span className={`text-[10px] ${pv.available ? 'text-good' : 'text-warn'}`}>{pv.detail}</span>
              </div>
              {(pv.models.length ? pv.models : [pv.model]).slice(0, 40).map((m) => (
                <button
                  key={m}
                  disabled={busy || (!pv.available && pv.name !== 'ollama')}
                  onClick={() => void choose(pv.name, m)}
                  className={`block w-full truncate rounded px-2 py-1.5 text-left font-mono text-xs disabled:opacity-40 ${
                    pv.active && pv.model === m ? 'bg-ace/10 text-ace-hi' : 'text-ink hover:bg-white/[0.04]'
                  }`}
                >
                  {m}
                </button>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function TopBar() {
  const { backendOk, phase, prefs, setPrefs, paused, pending, wake, wakeEnabled, setWake, emergencyStop } = useAce()
  const micLive = phase === 'listening'
  const busy = phase !== 'idle' || pending.length > 0
  const wakeLabel = { off: 'WAKE', starting: 'WAKE …', listening: 'SAY “ACE”', paused: 'SAY “ACE”', command: 'LISTENING', error: 'WAKE ✕' }[wake]

  return (
    <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line/50 px-5">
      <div className="flex items-center gap-2">
        <span
          className={`h-2 w-2 rounded-full ${phase === 'idle' ? 'bg-ace-lo' : 'bg-ace-hi shadow-[0_0_10px_#22d3ee]'}`}
          aria-hidden
        />
        <span className="label !text-ink">{phaseLabel(phase)}</span>
      </div>
      <div className="flex-1" />

      {micLive && (
        <Pill tone="bad">
          <span className="live-dot h-1.5 w-1.5 rounded-full bg-bad" aria-hidden /> MIC LIVE
        </Pill>
      )}
      {paused && (
        <Pill tone="warn">
          <span className="h-1.5 w-1.5 rounded-full bg-warn" aria-hidden /> AUTOMATION PAUSED
        </Pill>
      )}
      <button
        onClick={() => void setWake(!wakeEnabled)}
        aria-pressed={wakeEnabled}
        title={
          wakeEnabled
            ? 'Listening locally for “Ace” (also “Hey/Hi/Hello Ace”). Only short speech clips are checked, on this computer. Click to turn off.'
            : 'Turn on the wake word: say “Ace” (uses the microphone continuously while on)'
        }
      >
        <Pill tone={wakeEnabled ? 'warn' : 'mute'}>
          {wakeEnabled && <span className={`h-1.5 w-1.5 rounded-full bg-warn ${wake === 'listening' ? 'live-dot' : ''}`} aria-hidden />}
          {wakeLabel}
        </Pill>
      </button>
      <Pill tone={backendOk ? 'good' : backendOk === false ? 'bad' : 'mute'}>
        <span className={`h-1.5 w-1.5 rounded-full ${backendOk ? 'bg-good' : backendOk === false ? 'bg-bad' : 'bg-dim'}`} />
        {backendOk ? 'CORE ONLINE' : backendOk === false ? 'CORE OFFLINE' : 'CONNECTING'}
      </Pill>
      <ModelPicker />
      <button
        onClick={() => setPrefs({ voiceOut: !prefs.voiceOut })}
        aria-pressed={prefs.voiceOut}
        title={prefs.voiceOut ? 'Spoken replies on' : 'Spoken replies off'}
      >
        <Pill tone={prefs.voiceOut ? 'ace' : 'mute'}>
          {prefs.voiceOut ? <Speaker width={14} height={14} /> : <SpeakerOff width={14} height={14} />}
          VOICE
        </Pill>
      </button>
      <button
        onClick={() => setPrefs({ handsFree: !prefs.handsFree })}
        aria-pressed={prefs.handsFree}
        title="Hands-free: keep listening after each spoken reply"
      >
        <Pill tone={prefs.handsFree ? 'ace' : 'mute'}>
          <Loop width={14} height={14} /> HANDS-FREE
        </Pill>
      </button>
      <button
        onClick={() => void emergencyStop()}
        title="Emergency stop (Esc): cancels generation, speech, microphone and every pending action"
        aria-label="Emergency stop"
        className={`rounded-full border px-3 py-1 font-mono text-[11px] font-semibold tracking-wider transition-colors ${
          busy ? 'border-bad/60 bg-bad/15 text-bad hover:bg-bad/25' : 'border-line/70 text-dim hover:border-bad/40 hover:text-bad'
        }`}
      >
        STOP
      </button>
    </header>
  )
}
