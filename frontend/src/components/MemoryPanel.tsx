import { useCallback, useEffect, useState } from 'react'
import { api, type Memory, type MemoryCategory, type MemoryHit } from '../services/api'
import { useAce } from '../store/useAce'
import { Download, Edit, Plus, Trash, X } from './Icons'

const CATEGORIES: MemoryCategory[] = ['preference', 'personal', 'project', 'fact', 'other']

function Importance({ value, onChange }: { value: number; onChange?: (v: number) => void }) {
  return (
    <span className="inline-flex gap-0.5" aria-label={`Importance ${value} of 5`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <button
          key={i}
          type="button"
          disabled={!onChange}
          onClick={() => onChange?.(i)}
          className={`h-2 w-3 rounded-sm ${i <= value ? 'bg-ace' : 'bg-line'} ${onChange ? 'cursor-pointer' : 'cursor-default'}`}
          aria-label={onChange ? `Set importance ${i}` : undefined}
        />
      ))}
    </span>
  )
}

export function MemoryPanel() {
  const refreshStatus = useAce((s) => s.refreshStatus)
  const memoryRev = useAce((s) => s.memoryRev)
  const [items, setItems] = useState<(Memory | MemoryHit)[]>([])
  const [filter, setFilter] = useState<MemoryCategory | ''>('')
  const [q, setQ] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [draft, setDraft] = useState({ content: '', category: 'preference' as MemoryCategory, importance: 3 })
  const [editing, setEditing] = useState<{ id: number; content: string } | null>(null)

  const load = useCallback(async () => {
    try {
      // With a query, use the same hybrid (semantic + keyword) recall ACE uses in conversation.
      const list = q.trim()
        ? (await api.searchMemories(q.trim())).filter((m) => !filter || m.category === filter)
        : await api.memories({ category: filter || undefined })
      setItems(list)
      setError(null)
    } catch (e) {
      setError((e as Error).message)
    }
    // memoryRev: reload when memories change anywhere (chat, tools, other windows)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter, q, memoryRev])

  useEffect(() => {
    const t = setTimeout(() => void load(), 150)
    return () => clearTimeout(t)
  }, [load])

  const run = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
      await load()
      void refreshStatus()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const exportAll = async () => {
    try {
      const data = await api.exportMemories()
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
      const a = document.createElement('a')
      a.href = url
      a.download = `ace-memories-${new Date().toISOString().slice(0, 10)}.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-4xl px-6 py-8">
        <div className="flex items-end justify-between gap-4">
          <div>
            <div className="label !text-ace">Memory engine</div>
            <h1 className="mt-1 text-2xl font-light">What ACE remembers about you</h1>
            <p className="mt-1 max-w-xl text-sm text-mute">
              ACE stores only what you add here or explicitly ask it to remember (“remember that…”). Relevant memories
              are recalled into conversations. Importance 5 memories are always included.
            </p>
          </div>
          <div className="flex shrink-0 gap-2">
            <button onClick={() => void exportAll()} className="flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 text-xs text-mute hover:text-ink">
              <Download width={14} height={14} /> Export
            </button>
            <button
              onClick={() => {
                const typed = prompt('This permanently deletes ALL memories. Type DELETE to confirm.')
                if (typed === 'DELETE') void run(() => api.deleteAllMemories())
              }}
              className="flex items-center gap-1.5 rounded-md border border-bad/30 px-3 py-1.5 text-xs text-bad/80 hover:bg-bad/10 hover:text-bad"
            >
              <Trash width={14} height={14} /> Delete all
            </button>
          </div>
        </div>

        <form
          className="glass mt-6 rounded-xl p-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (!draft.content.trim()) return
            void run(async () => {
              await api.createMemory({ ...draft, content: draft.content.trim() })
              setDraft((d) => ({ ...d, content: '' }))
            })
          }}
        >
          <div className="label mb-2">Add a memory</div>
          <div className="flex gap-2">
            <input
              value={draft.content}
              onChange={(e) => setDraft({ ...draft, content: e.target.value })}
              maxLength={2000}
              placeholder="e.g. I am studying for my embedded systems exam in March"
              className="min-w-0 flex-1 rounded-md border border-line bg-deep px-3 py-2 text-sm outline-none focus:border-ace/50"
              aria-label="Memory content"
            />
            <select
              value={draft.category}
              onChange={(e) => setDraft({ ...draft, category: e.target.value as MemoryCategory })}
              className="rounded-md border border-line bg-deep px-2 text-sm"
              aria-label="Category"
            >
              {CATEGORIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
            <button type="submit" className="flex items-center gap-1 rounded-md bg-ace/15 px-3 text-sm text-ace-hi hover:bg-ace/25">
              <Plus width={15} height={15} /> Save
            </button>
          </div>
          <div className="mt-2 flex items-center gap-2 text-xs text-mute">
            Importance <Importance value={draft.importance} onChange={(importance) => setDraft({ ...draft, importance })} />
          </div>
        </form>

        <div className="mt-6 flex flex-wrap items-center gap-2">
          {(['', ...CATEGORIES] as const).map((c) => (
            <button
              key={c || 'all'}
              onClick={() => setFilter(c)}
              className={`rounded-full border px-3 py-1 text-xs ${
                filter === c ? 'border-ace/50 bg-ace/10 text-ace-hi' : 'border-line text-mute hover:text-ink'
              }`}
            >
              {c || 'all'}
            </button>
          ))}
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by meaning…"
            className="ml-auto w-56 rounded-md border border-line bg-deep px-3 py-1 text-xs outline-none focus:border-ace/50"
            aria-label="Search memories"
          />
        </div>

        {error && <div className="mt-4 rounded-md border border-bad/30 bg-bad/10 px-3 py-2 text-sm text-bad">{error}</div>}

        <ul className="mt-4 space-y-2">
          {items.length === 0 && <li className="py-10 text-center text-sm text-dim">No memories stored.</li>}
          {items.map((m) => (
            <li key={m.id} className="glass group rounded-lg px-4 py-3">
              {editing?.id === m.id ? (
                <form
                  className="flex gap-2"
                  onSubmit={(e) => {
                    e.preventDefault()
                    void run(async () => {
                      await api.updateMemory(m.id, { content: editing.content })
                      setEditing(null)
                    })
                  }}
                >
                  <input
                    autoFocus
                    value={editing.content}
                    onChange={(e) => setEditing({ ...editing, content: e.target.value })}
                    className="min-w-0 flex-1 rounded border border-ace/40 bg-deep px-2 py-1 text-sm outline-none"
                    aria-label="Edit memory"
                  />
                  <button className="rounded bg-ace/15 px-3 text-xs text-ace-hi">Save</button>
                  <button type="button" onClick={() => setEditing(null)} className="text-dim hover:text-ink" aria-label="Cancel edit">
                    <X width={16} height={16} />
                  </button>
                </form>
              ) : (
                <div className="flex items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="text-sm text-ink">{m.content}</div>
                    <div className="mt-1.5 flex items-center gap-3 font-mono text-[10.5px] text-dim">
                      <span className="text-ace-lo">{m.category}</span>
                      <Importance value={m.importance} onChange={(importance) => void run(() => api.updateMemory(m.id, { importance }))} />
                      <span>{m.source === 'chat_explicit' ? 'from chat' : m.source === 'ace_suggested' ? 'suggested by ACE · approved' : 'added manually'}</span>
                      {'score' in m && (
                        <span className="text-ace-lo">
                          {m.similarity !== null ? `match ${(m.similarity * 100).toFixed(0)}%` : ''}
                          {m.keyword ? ' · keyword' : ''}
                        </span>
                      )}
                      <span>{new Date(m.updated_at).toLocaleDateString()}</span>
                    </div>
                  </div>
                  <button onClick={() => setEditing({ id: m.id, content: m.content })} className="rounded p-1 text-dim opacity-0 group-hover:opacity-100 hover:text-ink focus:opacity-100" aria-label="Edit memory">
                    <Edit width={15} height={15} />
                  </button>
                  <button
                    onClick={() => confirm('Delete this memory?') && void run(() => api.deleteMemory(m.id))}
                    className="rounded p-1 text-dim opacity-0 group-hover:opacity-100 hover:text-bad focus:opacity-100"
                    aria-label="Delete memory"
                  >
                    <Trash width={15} height={15} />
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
