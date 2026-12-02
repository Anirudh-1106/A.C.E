import { useAce, type View } from '../store/useAce'
import { Brain, Chat, Gauge, Plus, Trash } from './Icons'

const NAV: { id: View; label: string; Icon: typeof Chat }[] = [
  { id: 'chat', label: 'Conversation', Icon: Chat },
  { id: 'memory', label: 'Memory', Icon: Brain },
  { id: 'system', label: 'System', Icon: Gauge },
]

export function Sidebar() {
  const { view, setView, conversations, activeId, openConversation, newConversation, deleteConversation, status } =
    useAce()

  return (
    <aside className="glass flex h-full w-[264px] shrink-0 flex-col border-y-0 border-l-0">
      <div className="px-5 pt-5 pb-4">
        <div className="flex items-baseline gap-2">
          <span className="text-[22px] font-semibold tracking-[0.32em] text-ace-hi">A.C.E</span>
          <span className="font-mono text-[10px] text-dim">v{status?.version ?? '-'}</span>
        </div>
        <div className="label mt-0.5 !text-[9.5px]">Advanced Cognitive Entity</div>
      </div>

      <nav className="px-3" aria-label="Modules">
        {NAV.map(({ id, label, Icon }) => (
          <button
            key={id}
            onClick={() => setView(id)}
            aria-current={view === id ? 'page' : undefined}
            className={`mb-0.5 flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm transition-colors ${
              view === id ? 'bg-ace/10 text-ace-hi' : 'text-mute hover:bg-white/[0.03] hover:text-ink'
            }`}
          >
            <Icon />
            <span className="flex-1">{label}</span>
            {id === 'memory' && status ? (
              <span className="font-mono text-[11px] text-dim">{status.memory_count}</span>
            ) : null}
          </button>
        ))}
      </nav>

      <div className="mt-5 flex items-center justify-between px-5">
        <span className="label">Sessions</span>
        <button
          onClick={newConversation}
          className="flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-ace hover:bg-ace/10"
          title="New session"
        >
          <Plus width={14} height={14} /> New
        </button>
      </div>

      <ul className="mt-2 flex-1 space-y-px overflow-y-auto px-3 pb-4">
        {conversations.length === 0 && <li className="px-3 py-2 text-xs text-dim">No sessions yet</li>}
        {conversations.map((c) => (
          <li key={c.id} className="group relative">
            <button
              onClick={() => void openConversation(c.id)}
              className={`w-full truncate rounded-md py-1.5 pr-8 pl-3 text-left text-[13px] transition-colors ${
                activeId === c.id && view === 'chat'
                  ? 'bg-white/[0.05] text-ink'
                  : 'text-mute hover:bg-white/[0.03] hover:text-ink'
              }`}
              title={c.title}
            >
              {c.title}
            </button>
            <button
              onClick={() => {
                if (confirm(`Delete session “${c.title}”? This cannot be undone.`)) void deleteConversation(c.id)
              }}
              className="absolute top-1/2 right-1.5 -translate-y-1/2 rounded p-1 text-dim opacity-0 group-hover:opacity-100 hover:text-bad focus:opacity-100"
              aria-label={`Delete session ${c.title}`}
            >
              <Trash width={14} height={14} />
            </button>
          </li>
        ))}
      </ul>
    </aside>
  )
}
