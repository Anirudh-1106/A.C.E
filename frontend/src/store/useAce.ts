import { create } from 'zustand'
import { ApiError, api, type Conversation, type MessageStatus, type Status } from '../services/api'
import { streamChat, type ChatEvent } from '../services/chatStream'
import { VoiceRecorder } from '../services/recorder'
import { SentenceChunker } from '../services/speech'
import { SpeechQueue } from '../services/speechQueue'

export type Phase = 'idle' | 'listening' | 'transcribing' | 'thinking' | 'speaking'
export type View = 'chat' | 'memory' | 'system'

export interface UiMessage {
  key: string
  role: 'user' | 'assistant'
  content: string
  status: MessageStatus | 'streaming'
  model?: string | null
  notice?: string
}

export interface Prefs {
  voiceOut: boolean
  handsFree: boolean
  speed: number
  voice?: string
}

interface AceState {
  view: View
  phase: Phase
  backendOk: boolean | null
  status: Status | null
  conversations: Conversation[]
  activeId: number | null
  messages: UiMessage[]
  error: string | null
  micLevel: number
  prefs: Prefs

  setView(v: View): void
  setPrefs(p: Partial<Prefs>): void
  dismissError(): void
  refreshStatus(): Promise<void>
  loadConversations(): Promise<void>
  openConversation(id: number): Promise<void>
  newConversation(): void
  deleteConversation(id: number): Promise<void>
  send(text: string, opts?: { viaVoice?: boolean }): Promise<void>
  toggleListening(): Promise<void>
  stopAll(): void
}

const PREFS_KEY = 'ace.prefs.v1'
const loadPrefs = (): Prefs => {
  const base: Prefs = { voiceOut: true, handsFree: false, speed: 1 }
  try {
    return { ...base, ...JSON.parse(localStorage.getItem(PREFS_KEY) ?? '{}') }
  } catch {
    return base
  }
}

const recorder = new VoiceRecorder()
let abortCtl: AbortController | null = null
let keySeq = 0
const newKey = () => `m${Date.now()}-${keySeq++}`
const errText = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e))

export const useAce = create<AceState>((set, get) => {
  const speech = new SpeechQueue((speaking) => {
    const { phase } = get()
    if (speaking && phase !== 'listening') set({ phase: 'speaking' })
    if (!speaking && phase === 'speaking') set({ phase: abortCtl ? 'thinking' : 'idle' })
  })
  const prefs = loadPrefs()
  speech.speed = prefs.speed
  speech.voice = prefs.voice

  const patchLast = (fn: (m: UiMessage) => UiMessage) =>
    set((s) => ({ messages: s.messages.map((m, i) => (i === s.messages.length - 1 ? fn(m) : m)) }))

  return {
    view: 'chat',
    phase: 'idle',
    backendOk: null,
    status: null,
    conversations: [],
    activeId: null,
    messages: [],
    error: null,
    micLevel: 0,
    prefs,

    setView: (view) => set({ view }),
    setPrefs: (p) => {
      const next = { ...get().prefs, ...p }
      localStorage.setItem(PREFS_KEY, JSON.stringify(next))
      speech.speed = next.speed
      speech.voice = next.voice
      if (p.voiceOut === false) speech.stop()
      set({ prefs: next })
    },
    dismissError: () => set({ error: null }),

    refreshStatus: async () => {
      try {
        const status = await api.status()
        set({ status, backendOk: true })
      } catch (e) {
        set({ backendOk: false, status: null })
        if (!(e instanceof ApiError && e.code === 'backend_unreachable')) set({ error: errText(e) })
      }
    },

    loadConversations: async () => {
      try {
        set({ conversations: await api.conversations() })
      } catch {
        /* status bar shows backend state */
      }
    },

    openConversation: async (id) => {
      get().stopAll()
      try {
        const c = await api.conversation(id)
        set({
          activeId: id,
          view: 'chat',
          messages: c.messages
            .filter((m) => m.role !== 'system')
            .map((m) => ({
              key: `db${m.id}`,
              role: m.role as 'user' | 'assistant',
              content: m.content,
              status: m.status,
              model: m.model,
            })),
        })
      } catch (e) {
        set({ error: errText(e) })
      }
    },

    newConversation: () => {
      get().stopAll()
      set({ activeId: null, messages: [], view: 'chat' })
    },

    deleteConversation: async (id) => {
      try {
        await api.deleteConversation(id)
        if (get().activeId === id) set({ activeId: null, messages: [] })
        await get().loadConversations()
      } catch (e) {
        set({ error: errText(e) })
      }
    },

    send: async (text, opts = {}) => {
      const message = text.trim()
      if (!message) return
      if (abortCtl) get().stopAll()
      speech.stop()

      const ctl = new AbortController()
      abortCtl = ctl
      const chunker = new SentenceChunker()
      const speak = get().prefs.voiceOut
      set((s) => ({
        phase: 'thinking',
        error: null,
        view: 'chat',
        messages: [
          ...s.messages,
          { key: newKey(), role: 'user', content: message, status: 'complete' },
          { key: newKey(), role: 'assistant', content: '', status: 'streaming' },
        ],
      }))

      const onEvent = (ev: ChatEvent) => {
        switch (ev.type) {
          case 'memory_saved':
            patchLast((m) => ({ ...m, notice: `Memory saved: “${ev.memory.content}”` }))
            void get().refreshStatus()
            break
          case 'start':
            if (get().activeId !== ev.conversation_id) {
              set({ activeId: ev.conversation_id })
              void get().loadConversations()
            }
            patchLast((m) => ({ ...m, model: ev.model }))
            break
          case 'delta':
            patchLast((m) => ({ ...m, content: m.content + ev.text }))
            if (speak) chunker.push(ev.text).forEach((t) => speech.enqueue(t))
            break
          case 'done':
            patchLast((m) => ({ ...m, status: 'complete' }))
            if (speak) chunker.flush().forEach((t) => speech.enqueue(t))
            break
          case 'error':
            patchLast((m) => ({ ...m, status: 'error', content: m.content || '' }))
            set({ error: ev.message })
            break
        }
      }

      try {
        await streamChat({ message, conversation_id: get().activeId }, onEvent, ctl.signal)
      } catch (e) {
        if ((e as Error).name === 'AbortError') {
          patchLast((m) => (m.status === 'streaming' ? { ...m, status: 'interrupted' } : m))
        } else {
          patchLast((m) => ({ ...m, status: 'error' }))
          set({ error: errText(e) })
        }
      } finally {
        if (abortCtl === ctl) abortCtl = null
      }

      if (ctl.signal.aborted) return
      if (!speech.speaking && get().phase !== 'listening') set({ phase: 'idle' })
      void get().loadConversations()

      // Hands-free: once ACE finishes speaking, listen again.
      if (opts.viaVoice && get().prefs.handsFree && speak) {
        await speech.whenIdle()
        if (!ctl.signal.aborted && get().phase === 'idle' && !abortCtl) void get().toggleListening()
      }
    },

    toggleListening: async () => {
      // Pressing the mic while ACE talks or thinks interrupts it.
      if (recorder.active) {
        recorder.stop()
        return
      }
      if (!VoiceRecorder.supported()) {
        set({ error: 'Microphone capture is not supported in this environment' })
        return
      }
      speech.stop()
      if (abortCtl) {
        abortCtl.abort()
        abortCtl = null
      }
      set({ phase: 'listening', error: null })
      void api.warmupStt().catch(() => undefined) // load Whisper while the user speaks

      let result
      try {
        result = await recorder.record({ onLevel: (micLevel) => set({ micLevel }) })
      } catch (e) {
        const name = (e as Error).name
        set({
          phase: 'idle',
          micLevel: 0,
          error:
            name === 'NotAllowedError'
              ? 'Microphone permission was denied'
              : name === 'NotFoundError'
                ? 'No microphone found'
                : `Microphone error: ${errText(e)}`,
        })
        return
      }
      set({ micLevel: 0 })
      if (result.kind !== 'audio') {
        set({ phase: 'idle' })
        return
      }
      set({ phase: 'transcribing' })
      try {
        const t = await api.transcribe(result.blob)
        if (!t.text.trim()) {
          set({ phase: 'idle', error: 'I did not catch that. Please try again.' })
          return
        }
        await get().send(t.text, { viaVoice: true })
      } catch (e) {
        set({ phase: 'idle', error: errText(e) })
      }
    },

    stopAll: () => {
      recorder.cancel()
      speech.stop()
      if (abortCtl) {
        abortCtl.abort()
        abortCtl = null
      }
      set({ phase: 'idle', micLevel: 0 })
    },
  }
})
