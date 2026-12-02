import { useEffect, useState } from 'react'
import { api, type AuditEntry } from '../services/api'
import { useAce } from '../store/useAce'
import { FilesSection } from './FilesSection'
import { PermissionsSection } from './PermissionsSection'

const RISK = ['', 'read-only', 'reversible', 'sensitive', 'destructive']

function Row({ k, v, tone }: { k: string; v: React.ReactNode; tone?: 'good' | 'warn' | 'bad' }) {
  const c = tone === 'good' ? 'text-good' : tone === 'warn' ? 'text-warn' : tone === 'bad' ? 'text-bad' : 'text-ink'
  return (
    <div className="flex justify-between gap-4 border-b border-line/40 py-2 text-sm last:border-0">
      <span className="text-mute">{k}</span>
      <span className={`text-right font-mono text-[12.5px] ${c}`}>{v}</span>
    </div>
  )
}

export function SystemPanel() {
  const { status, backendOk, prefs, setPrefs, refreshStatus, eventsOk, wakeStats, wake } = useAce()
  const [audit, setAudit] = useState<AuditEntry[]>([])

  useEffect(() => {
    void refreshStatus()
    void api.audit(50).then(setAudit).catch(() => setAudit([]))
  }, [refreshStatus])

  const v = status?.voice
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl px-6 py-8">
        <div className="label !text-ace">System</div>
        <h1 className="mt-1 text-2xl font-light">Core status &amp; controls</h1>

        <div className="mt-6 grid gap-4 md:grid-cols-2">
          <section className="glass rounded-xl p-5">
            <div className="label mb-2">Intelligence</div>
            <Row k="Backend" v={backendOk ? 'online' : 'offline'} tone={backendOk ? 'good' : 'bad'} />
            <Row k="Provider" v={status?.provider.name ?? '-'} />
            <Row k="Model" v={status?.provider.model ?? '-'} />
            <Row k="Model state" v={status?.provider.detail ?? '-'} tone={status?.provider.available ? 'good' : 'warn'} />
            <Row k="Stored memories" v={status?.memory_count ?? '-'} />
            <Row
              k="Semantic index"
              v={
                status?.memory_index.enabled
                  ? status.memory_index.error
                    ? 'keyword-only (embedder offline)'
                    : `${status.memory_index.indexed}/${status.memory_index.total} · ${status.memory_index.model}`
                  : 'disabled'
              }
              tone={status?.memory_index.error ? 'warn' : status?.memory_index.enabled ? 'good' : undefined}
            />
            <Row k="Live events" v={eventsOk ? 'connected' : 'reconnecting'} tone={eventsOk ? 'good' : 'warn'} />
          </section>

          <section className="glass rounded-xl p-5">
            <div className="label mb-2">Voice</div>
            <Row k="Speech recognition" v={`faster-whisper ${v?.stt_model ?? ''}`} />
            <Row k="Recognizer" v={v?.stt_error ? 'error' : v?.stt_loaded ? 'loaded' : 'loads on first use'} tone={v?.stt_error ? 'bad' : v?.stt_loaded ? 'good' : undefined} />
            <Row
              k="Speech synthesis"
              v={v?.tts_ready ? `Piper · ${v.tts_default}` : 'Piper voice missing - using system voice'}
              tone={v?.tts_ready ? 'good' : 'warn'}
            />
            <Row k="Wake word" v={`“Ace” · whisper ${status?.wake_model ?? ''} · ${status?.wake_loaded ? 'loaded' : 'loads when enabled'}`} />
            {wakeStats && (
              <Row
                k="Wake diagnostics"
                v={`${wake} · ${wakeStats.clips} clips · ${wakeStats.detections} detected · ${wakeStats.dropped} dropped · last ${wakeStats.lastResult ?? '-'}${wakeStats.lastMs ? ` (${wakeStats.lastMs} ms)` : ''}`}
              />
            )}
            <div className="mt-3 flex items-center gap-3 text-sm">
              <label htmlFor="speed" className="text-mute">
                Speaking speed
              </label>
              <input
                id="speed"
                type="range"
                min={0.7}
                max={1.5}
                step={0.05}
                value={prefs.speed}
                onChange={(e) => setPrefs({ speed: Number(e.target.value) })}
                className="flex-1 accent-cyan-400"
              />
              <span className="w-10 text-right font-mono text-xs">{prefs.speed.toFixed(2)}×</span>
            </div>
            {v && v.tts_voices.length > 1 && (
              <div className="mt-3 flex items-center gap-3 text-sm">
                <label htmlFor="voice" className="text-mute">
                  Voice
                </label>
                <select
                  id="voice"
                  value={prefs.voice ?? v.tts_default}
                  onChange={(e) => setPrefs({ voice: e.target.value })}
                  className="flex-1 rounded border border-line bg-deep px-2 py-1 text-sm"
                >
                  {v.tts_voices.map((n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
              </div>
            )}
          </section>
        </div>

        <FilesSection />
        <PermissionsSection />

        <section className="glass mt-4 rounded-xl p-5">
          <div className="flex items-center justify-between">
            <div className="label">Audit log</div>
            <span className="font-mono text-[10.5px] text-dim">records actions, never message content</span>
          </div>
          <table className="mt-3 w-full table-fixed text-left text-[12.5px] [&_td]:pr-4 [&_th]:pr-4">
            <thead className="label">
              <tr>
                <th className="w-[180px] py-1.5 font-normal">Time</th>
                <th className="w-[64px] font-normal">Actor</th>
                <th className="w-[170px] font-normal">Action</th>
                <th className="font-normal">Target</th>
                <th className="w-[96px] font-normal">Risk</th>
                <th className="w-[80px] font-normal">Outcome</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {audit.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-dim">
                    No actions recorded yet.
                  </td>
                </tr>
              )}
              {audit.map((a) => (
                <tr key={a.id} className="border-t border-line/40">
                  <td className="py-1.5 text-dim">{new Date(a.ts).toLocaleString()}</td>
                  <td>{a.actor}</td>
                  <td className="truncate text-ace-hi">{a.action}</td>
                  <td className="truncate text-mute" title={a.target ?? undefined}>{a.target ?? '-'}</td>
                  <td className={a.risk >= 3 ? 'text-warn' : 'text-mute'}>{RISK[a.risk] ?? a.risk}</td>
                  <td className={a.outcome === 'success' ? 'text-good' : 'text-bad'}>{a.outcome}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  )
}
