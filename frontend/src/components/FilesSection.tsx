import { useCallback, useEffect, useState } from 'react'
import { api, type FileBatch, type FolderGrant } from '../services/api'
import { useAce } from '../store/useAce'
import { Plus, Trash } from './Icons'

const OP_LABEL: Record<string, string> = { move: 'moved', mkdir: 'created folder', write: 'created file', copy: 'copied', trash: 'recycled' }
const base = (p: string | null) => (p ? p.split(/[\\/]/).pop() : '')

function describe(b: FileBatch): string {
  const moves = b.ops.filter((o) => o.op === 'move')
  if (moves.length > 1) return `Moved ${moves.length} items into ${base(moves[0].dst?.replace(/[\\/][^\\/]+$/, '') ?? '')}`
  const o = b.ops.find((x) => x.op !== 'mkdir') ?? b.ops[0]
  return `${OP_LABEL[o.op] ?? o.op} ${base(o.src) || base(o.dst)}${o.op === 'move' ? ` → ${o.dst}` : ''}`
}

/** Folder grants (what ACE may touch) and file activity with undo. */
export function FilesSection() {
  const toolsRev = useAce((s) => s.toolsRev)
  const [grants, setGrants] = useState<FolderGrant[]>([])
  const [history, setHistory] = useState<FileBatch[]>([])
  const [manual, setManual] = useState('')
  const [readOnly, setReadOnly] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const desktop = typeof window !== 'undefined' ? window.aceDesktop : undefined

  const load = useCallback(async () => {
    try {
      const [g, h] = await Promise.all([api.grants(), api.fileHistory()])
      setGrants(g)
      setHistory(h)
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message })
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load, toolsRev])

  const grant = async (path: string) => {
    try {
      const g = await api.addGrant(path, !readOnly)
      setMsg({ ok: true, text: `ACE can now access ${g.path}${g.writable ? '' : ' (read-only)'}` })
      setManual('')
      await load()
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message })
    }
  }

  const pick = async () => {
    const path = await desktop?.pickFolder()
    if (path) await grant(path)
  }

  const undo = async (b: FileBatch) => {
    try {
      const r = await api.undoFiles(b.batch)
      setMsg({ ok: true, text: `Undone: ${r.notes.join('; ') || 'nothing to reverse'}` })
      await load()
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message })
    }
  }

  return (
    <section className="glass mt-4 rounded-xl p-5">
      <div className="label">Files &amp; folders</div>
      <p className="mt-1 text-xs text-mute">
        ACE's file tools work only inside folders you grant here. Nothing is overwritten, deletions go to the Recycle Bin, and
        every change can be undone below.
      </p>

      <ul className="mt-4 space-y-1.5">
        {grants.length === 0 && <li className="text-sm text-dim">No folders granted. ACE cannot see any of your files.</li>}
        {grants.map((g) => (
          <li key={g.id} className="flex items-center gap-3 rounded-md border border-line/60 bg-deep/50 px-3 py-2">
            <span className={`min-w-0 flex-1 truncate font-mono text-[12.5px] ${g.exists ? 'text-ink' : 'text-bad line-through'}`} title={g.path}>
              {g.path}
            </span>
            <span className={`font-mono text-[10.5px] ${g.writable ? 'text-ace-hi' : 'text-mute'}`}>{g.writable ? 'read/write' : 'read-only'}</span>
            <button
              onClick={() => void api.removeGrant(g.id).then(load)}
              className="rounded p-1 text-dim hover:text-bad"
              aria-label={`Revoke access to ${g.path}`}
              title="Revoke access"
            >
              <Trash width={15} height={15} />
            </button>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {desktop && (
          <button onClick={() => void pick()} className="flex items-center gap-1.5 rounded-md bg-ace/15 px-3 py-1.5 text-sm text-ace-hi hover:bg-ace/25">
            <Plus width={15} height={15} /> Grant a folder…
          </button>
        )}
        <form
          className="flex min-w-[280px] flex-1 gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (manual.trim()) void grant(manual.trim())
          }}
        >
          <input
            value={manual}
            onChange={(e) => setManual(e.target.value)}
            placeholder={desktop ? 'or type a path, e.g. E:\\Downloads' : 'Folder path, e.g. C:\\Users\\you\\Downloads'}
            aria-label="Folder path to grant"
            className="min-w-0 flex-1 rounded-md border border-line bg-deep px-3 py-1.5 font-mono text-xs outline-none focus:border-ace/50"
          />
          {!desktop && (
            <button className="rounded-md bg-ace/15 px-3 text-sm text-ace-hi hover:bg-ace/25" type="submit">
              Grant
            </button>
          )}
        </form>
        <label className="flex items-center gap-1.5 text-xs text-mute">
          <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} className="accent-cyan-400" />
          read-only
        </label>
      </div>
      {msg && <div className={`mt-2 text-sm ${msg.ok ? 'text-good' : 'text-bad'}`}>{msg.text}</div>}

      <div className="label mt-6">File activity</div>
      <ul className="mt-2 divide-y divide-line/40">
        {history.length === 0 && <li className="py-3 text-sm text-dim">ACE has not changed any files yet.</li>}
        {history.map((b) => (
          <li key={b.batch} className="flex items-center gap-3 py-2 text-[12.5px]">
            <span className="w-[150px] shrink-0 font-mono text-dim">{new Date(b.at).toLocaleString()}</span>
            <span className={`min-w-0 flex-1 truncate ${b.status === 'undone' ? 'text-dim line-through' : 'text-ink'}`} title={describe(b)}>
              {describe(b)}
            </span>
            {b.status === 'undone' ? (
              <span className="font-mono text-[10.5px] text-dim">undone</span>
            ) : b.undoable ? (
              <button onClick={() => void undo(b)} className="rounded border border-line px-2 py-0.5 text-xs text-mute hover:border-ace/40 hover:text-ace-hi">
                Undo
              </button>
            ) : (
              <span className="font-mono text-[10.5px] text-dim">restore from Recycle Bin</span>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
