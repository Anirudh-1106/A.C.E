import { useEffect } from 'react'
import { ChatView } from './components/ChatView'
import { X } from './components/Icons'
import { MemoryPanel } from './components/MemoryPanel'
import { Sidebar } from './components/Sidebar'
import { SystemPanel } from './components/SystemPanel'
import { TopBar } from './components/TopBar'
import { useAce } from './store/useAce'

export default function App() {
  const { view, error, dismissError, refreshStatus, loadConversations, emergencyStop, toggleListening, connectEvents } = useAce()

  useEffect(() => {
    void refreshStatus()
    void loadConversations()
    connectEvents()
    const t = setInterval(() => void refreshStatus(), 15000)
    return () => clearInterval(t)
  }, [refreshStatus, loadConversations, connectEvents])

  // Global keys: Esc = emergency stop (mic, speech, generation, pending actions); Ctrl+Space = talk.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') void emergencyStop()
      else if (e.code === 'Space' && e.ctrlKey) {
        e.preventDefault()
        void toggleListening()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [emergencyStop, toggleListening])

  return (
    <div className="relative flex h-full">
      <Sidebar />
      <main className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        {error && (
          <div role="alert" className="mx-6 mt-3 flex items-start gap-3 rounded-lg border border-bad/30 bg-bad/10 px-4 py-2.5 text-sm text-bad">
            <span className="flex-1">{error}</span>
            <button onClick={dismissError} aria-label="Dismiss" className="text-bad/70 hover:text-bad">
              <X width={16} height={16} />
            </button>
          </div>
        )}
        <div className="min-h-0 flex-1">
          {view === 'chat' && <ChatView />}
          {view === 'memory' && <MemoryPanel />}
          {view === 'system' && <SystemPanel />}
        </div>
      </main>
    </div>
  )
}
