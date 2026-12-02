import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { protectBackslashes } from '../services/markdown'
import { useAce, type UiMessage } from '../store/useAce'
import { ApprovalTray } from './ApprovalTray'
import { CoreOrb, phaseLabel } from './CoreOrb'
import { Mic, Send, Stop } from './Icons'
import { ToolSteps } from './ToolSteps'

const SUGGESTIONS = [
  'Introduce yourself and tell me what you can do right now.',
  'Explain how a transformer neural network works, briefly.',
  'Remember that I prefer concise answers.',
  'What is 48271 multiplied by 9137?',
  'Organise my Downloads folder',
]

function MessageView({ m }: { m: UiMessage }) {
  if (m.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[78%] rounded-2xl rounded-br-sm border border-ace/15 bg-ace/[0.07] px-4 py-2.5 text-[15px] whitespace-pre-wrap">
          {m.content}
        </div>
      </div>
    )
  }
  return (
    <div className="flex gap-3">
      <div className="mt-1 h-6 w-6 shrink-0 rounded-full border border-ace/40 bg-[radial-gradient(circle,#67e8f9_0%,#0e7490_55%,transparent_70%)]" />
      <div className="min-w-0 flex-1">
        {m.notice && (
          <div className="mb-1.5 inline-flex items-center gap-1.5 rounded border border-good/25 bg-good/[0.06] px-2 py-0.5 font-mono text-[11px] text-good">
            ✓ {m.notice}
          </div>
        )}
        {m.steps && <ToolSteps steps={m.steps} />}
        <div className="md text-[15px] text-ink">
          {m.content ? (
            <Markdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ href, children }) => (
                  <a href={href} target="_blank" rel="noopener noreferrer">
                    {children}
                  </a>
                ),
              }}
            >
              {protectBackslashes(m.content)}
            </Markdown>
          ) : m.status === 'streaming' && !(m.steps ?? []).length ? (
            <span className="label animate-pulse">Thinking…</span>
          ) : null}
        </div>
        <div className="mt-1 flex gap-3 font-mono text-[10.5px] text-dim">
          {m.model && <span>{m.model}</span>}
          {m.status === 'interrupted' && <span className="text-warn">interrupted</span>}
          {m.status === 'error' && <span className="text-bad">failed - no reply was generated</span>}
        </div>
      </div>
    </div>
  )
}

export function ChatView() {
  const { messages, phase, micLevel, send, toggleListening, stopAll, status } = useAce()
  const [draft, setDraft] = useState('')
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const busy = phase === 'thinking' || phase === 'speaking' || phase === 'transcribing'

  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTo({ top: el.scrollHeight })
  }, [messages])

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  const submit = () => {
    const text = draft.trim()
    if (!text) return
    setDraft('')
    void send(text)
  }

  const micTitle =
    phase === 'listening' ? 'Stop listening and send' : busy ? 'Interrupt ACE and speak' : 'Talk to ACE (Ctrl+Space)'

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-6 px-6 pb-10">
            <CoreOrb phase={phase} level={micLevel} size={230} onClick={() => void toggleListening()} title={micTitle} />
            <div className="text-center">
              <div className="label !text-ace">{phaseLabel(phase)}</div>
              <h1 className="mt-2 text-2xl font-light tracking-wide text-ink">How can I assist you?</h1>
              <p className="mt-1 text-sm text-mute">
                Type below, or tap the core and speak.
                {status?.provider && !status.provider.available && (
                  <span className="mt-2 block text-warn">Model offline: {status.provider.detail}</span>
                )}
              </p>
            </div>
            <div className="grid w-full max-w-2xl grid-cols-1 gap-2 sm:grid-cols-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => void send(s)}
                  className="glass rounded-lg px-4 py-3 text-left text-[13px] text-mute transition-colors hover:border-ace/30 hover:text-ink"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-3xl space-y-6 px-6 py-8">
            {messages.map((m) => (
              <MessageView key={m.key} m={m} />
            ))}
          </div>
        )}
      </div>

      <ApprovalTray />
      <div className="mx-auto w-full max-w-3xl px-6 pb-5">
        <div className="glass flex items-end gap-2 rounded-2xl p-2 focus-within:border-ace/35">
          {messages.length > 0 && (
            <CoreOrb phase={phase} level={micLevel} size={44} onClick={() => void toggleListening()} title={micTitle} />
          )}
          <textarea
            ref={inputRef}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                submit()
              }
            }}
            rows={1}
            maxLength={8000}
            placeholder={phase === 'listening' ? 'Listening…' : 'Message ACE…'}
            aria-label="Message ACE"
            className="max-h-48 min-h-[44px] flex-1 resize-none bg-transparent px-3 py-2.5 text-[15px] text-ink outline-none placeholder:text-dim focus-visible:outline-none [field-sizing:content]"
          />
          {messages.length === 0 && (
            <button
              onClick={() => void toggleListening()}
              title={micTitle}
              aria-label={micTitle}
              className={`grid h-11 w-11 place-items-center rounded-xl transition-colors ${
                phase === 'listening' ? 'bg-bad/15 text-bad' : 'text-mute hover:bg-white/[0.05] hover:text-ace-hi'
              }`}
            >
              <Mic />
            </button>
          )}
          {busy || phase === 'listening' ? (
            <button
              onClick={stopAll}
              title="Stop (Esc)"
              aria-label="Stop"
              className="grid h-11 w-11 place-items-center rounded-xl bg-white/[0.06] text-ink hover:bg-bad/20 hover:text-bad"
            >
              <Stop />
            </button>
          ) : (
            <button
              onClick={submit}
              disabled={!draft.trim()}
              title="Send (Enter)"
              aria-label="Send"
              className="grid h-11 w-11 place-items-center rounded-xl bg-ace/15 text-ace-hi transition-colors hover:bg-ace/25 disabled:bg-transparent disabled:text-dim"
            >
              <Send />
            </button>
          )}
        </div>
        <div className="mt-2 flex justify-center gap-4 font-mono text-[10.5px] text-dim">
          <span>Enter send · Shift+Enter newline</span>
          <span>Ctrl+Space talk</span>
          <span>Esc stop{typeof window !== 'undefined' && window.aceDesktop ? ` · ${window.aceDesktop.emergencyStopHotkey} anywhere` : ''}</span>
        </div>
      </div>
    </div>
  )
}
