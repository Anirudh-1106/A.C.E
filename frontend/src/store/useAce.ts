import { create } from 'zustand'
import { ApiError, api, type Conversation, type Message, type MessageStatus, type PendingAction, type Status } from '../services/api'
import { streamChat, type ChatEvent } from '../services/chatStream'
import { EventChannel, type AceEvent } from '../services/events'
import { VoiceRecorder } from '../services/recorder'
import { SentenceChunker } from '../services/speech'
import { SpeechQueue } from '../services/speechQueue'
import { WakeListener, type WakeState, type WakeStats } from '../services/wake'

export type Phase = 'idle' | 'listening' | 'transcribing' | 'thinking' | 'speaking'
export type View = 'chat' | 'memory' | 'system'

export type StepState = 'running' | 'awaiting' | 'ok' | 'failed' | 'denied'
export interface ToolStep {
  callId: string
  tool: string
  summary: string
  riskLabel?: string
  state: StepState
  result?: string
  actionId?: string
}

export interface UiMessage {
  key: string
  role: 'user' | 'assistant'
  content: string
  status: MessageStatus | 'streaming'
  model?: string | null
  notice?: string
  steps?: ToolStep[]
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
  eventsOk: boolean
  status: Status | null
  conversations: Conversation[]
  activeId: number | null
  messages: UiMessage[]
  error: string | null
  micLevel: number
  prefs: Prefs
  pending: PendingAction[]
  paused: boolean
  wake: WakeState
  wakeEnabled: boolean
  wakeStats: WakeStats | null
  /** Bumped when memories/permissions change elsewhere so panels reload. */
  memoryRev: number
  toolsRev: number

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
  emergencyStop(): Promise<void>
  decide(actionId: string, approve: boolean): Promise<void>
  setPaused(paused: boolean): Promise<void>
  setWake(enabled: boolean): Promise<void>
  connectEvents(): void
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
let channel: EventChannel | null = null
let keySeq = 0
const newKey = () => `m${Date.now()}-${keySeq++}`
const errText = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e))

const wake = new WakeListener(
  // Wake phrase heard. With a command in the same breath, run it; otherwise
  // capture the follow-up request from the already-open microphone stream.
  (command) => {
    const st = useAce.getState()
    if (st.phase !== 'idle') return
    if (command) void st.send(command, { viaVoice: true })
    else {
      useAce.setState({ phase: 'listening', error: null })
      wake.captureCommand()
    }
  },
  (state, detail) => {
    useAce.setState({ wake: state })
    if (state === 'error') useAce.setState({ wakeEnabled: false, error: `Wake word: ${detail ?? 'unavailable'}` })
  },
  // Follow-up request captured (or null when nobody spoke).
  async (wav) => {
    const st = useAce.getState()
    if (st.phase !== 'listening') return // cancelled meanwhile
    if (!wav) {
      useAce.setState({ phase: 'idle', micLevel: 0 })
      return
    }
    useAce.setState({ phase: 'transcribing', micLevel: 0 })
    try {
      const t = await api.transcribe(wav)
      if (!t.text.trim()) {
        useAce.setState({ phase: 'idle', error: 'I did not catch that. Please try again.' })
        return
      }
      await useAce.getState().send(t.text, { viaVoice: true })
    } catch (e) {
      useAce.setState({ phase: 'idle', error: errText(e) })
    }
  },
  (wakeStats) => useAce.setState({ wakeStats }),
  (micLevel) => useAce.setState({ micLevel }),
)

/** Rebuild UI messages from stored history (tool rows attach to the next reply). */
export function toUiMessages(rows: Message[]): UiMessage[] {
  const out: UiMessage[] = []
  let steps: ToolStep[] = []
  for (const m of rows) {
    if (m.role === 'tool') {
      try {
        const r = JSON.parse(m.content) as { tool: string; summary: string; ok: boolean; outcome: string; result?: string; reason?: string }
        steps.push({
          callId: `db${m.id}`,
          tool: r.tool,
          summary: r.summary,
          state: r.outcome === 'denied' ? 'denied' : r.ok ? 'ok' : 'failed',
          result: r.result ?? r.reason,
        })
      } catch {
        /* ignore malformed */
      }
      continue
    }
    if (m.role !== 'user' && m.role !== 'assistant') continue
    out.push({
      key: `db${m.id}`,
      role: m.role,
      content: m.content,
      status: m.status,
      model: m.model,
      steps: m.role === 'assistant' && steps.length ? steps : undefined,
    })
    if (m.role === 'assistant') steps = []
  }
  return out
}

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
  const patchStep = (callId: string, fn: (st: ToolStep) => ToolStep) =>
    patchLast((m) => ({ ...m, steps: (m.steps ?? []).map((st) => (st.callId === callId ? fn(st) : st)) }))
  const addPending = (a: PendingAction) =>
    set((s) => (s.pending.some((p) => p.id === a.id) ? s : { pending: [...s.pending, a] }))
  const removePending = (id: string) => set((s) => ({ pending: s.pending.filter((p) => p.id !== id) }))

  const onServerEvent = (e: AceEvent) => {
    switch (e.type) {
      case 'hello':
        set({ pending: (e.pending as PendingAction[]) ?? [], paused: Boolean(e.paused) })
        break
      case 'action.pending':
        addPending(e.action as PendingAction)
        break
      case 'action.resolved':
        removePending(e.id as string)
        break
      case 'automation.paused':
        set({ paused: Boolean(e.paused) })
        break
      case 'memory.changed':
        set((s) => ({ memoryRev: s.memoryRev + 1 }))
        void get().refreshStatus()
        break
      case 'permissions.changed':
        set((s) => ({ toolsRev: s.toolsRev + 1 }))
        break
      case 'provider.changed':
        void get().refreshStatus()
        break
      case 'control.stopped':
        // Emergency stop from anywhere (button, Esc, global hotkey): silence everything locally too.
        get().stopAll()
        set({ pending: [] })
        break
    }
  }

  return {
    view: 'chat',
    phase: 'idle',
    backendOk: null,
    eventsOk: false,
    status: null,
    conversations: [],
    activeId: null,
    messages: [],
    error: null,
    micLevel: 0,
    prefs,
    pending: [],
    paused: false,
    wake: 'off',
    wakeEnabled: false,
    wakeStats: null,
    memoryRev: 0,
    toolsRev: 0,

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
        set({ status, backendOk: true, paused: status.paused })
      } catch (e) {
        set({ backendOk: false, status: null })
        if (!(e instanceof ApiError && e.code === 'backend_unreachable')) set({ error: errText(e) })
      }
    },

    connectEvents: () => {
      if (channel) return
      channel = new EventChannel(onServerEvent, (eventsOk) => {
        set({ eventsOk })
        if (eventsOk) {
          // (Re)connected, e.g. after a backend restart: resync immediately.
          set((s) => (s.backendOk === false ? { error: null } : s))
          void get().refreshStatus()
          void get().loadConversations()
        }
      })
      channel.start()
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
        set({ activeId: id, view: 'chat', messages: toUiMessages(c.messages) })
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
          { key: newKey(), role: 'assistant', content: '', status: 'streaming', steps: [] },
        ],
      }))

      const onEvent = (ev: ChatEvent) => {
        switch (ev.type) {
          case 'memory_saved':
            patchLast((m) => ({ ...m, notice: `Memory saved: “${ev.memory.content}”` }))
            break
          case 'start':
            if (get().activeId !== ev.conversation_id) {
              set({ activeId: ev.conversation_id })
              void get().loadConversations()
            }
            patchLast((m) => ({ ...m, model: ev.model }))
            break
          case 'notice':
            patchLast((m) => ({ ...m, notice: ev.message }))
            break
          case 'delta':
            patchLast((m) => ({ ...m, content: m.content + ev.text }))
            if (speak) chunker.push(ev.text).forEach((t) => speech.enqueue(t))
            break
          case 'tool_call':
            patchLast((m) => ({
              ...m,
              steps: [...(m.steps ?? []), { callId: ev.call_id, tool: ev.tool, summary: ev.summary, riskLabel: ev.risk_label, state: 'running' }],
            }))
            break
          case 'approval_required':
            patchStep(ev.call_id, (st) => ({ ...st, state: 'awaiting', actionId: ev.action.id }))
            addPending(ev.action)
            if (speak) speech.enqueue('I need your approval before I do that.')
            break
          case 'approval_resolved':
            removePending(ev.action_id)
            if (!ev.approved) patchStep(ev.call_id, (st) => ({ ...st, state: 'denied', result: ev.reason }))
            else patchStep(ev.call_id, (st) => ({ ...st, state: 'running' }))
            break
          case 'tool_result':
            patchStep(ev.call_id, (st) => ({
              ...st,
              state: ev.outcome === 'denied' ? 'denied' : ev.ok ? 'ok' : 'failed',
              result: ev.summary,
            }))
            // unknown/invalid calls have no preceding tool_call event
            patchLast((m) =>
              (m.steps ?? []).some((s) => s.callId === ev.call_id)
                ? m
                : { ...m, steps: [...(m.steps ?? []), { callId: ev.call_id, tool: ev.tool, summary: ev.tool, state: 'failed', result: ev.summary }] },
            )
            break
          case 'done':
            patchLast((m) => ({ ...m, status: ev.status === 'interrupted' ? 'interrupted' : 'complete' }))
            if (speak) chunker.flush().forEach((t) => speech.enqueue(t))
            break
          case 'error':
            patchLast((m) => ({ ...m, status: 'error' }))
            set({ error: ev.message })
            break
        }
      }

      try {
        await streamChat({ message, conversation_id: get().activeId }, onEvent, ctl.signal)
      } catch (e) {
        if ((e as Error).name === 'AbortError') {
          // Steps still in flight were cancelled server-side (emergency stop denies them).
          patchLast((m) => ({
            ...(m.status === 'streaming' ? { ...m, status: 'interrupted' as const } : m),
            steps: m.steps?.map((st) =>
              st.state === 'running' || st.state === 'awaiting' ? { ...st, state: 'denied' as const, result: 'stopped' } : st,
            ),
          }))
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
      void api.warmupStt().catch(() => undefined)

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
      wake.cancelCommand()
      speech.stop()
      if (abortCtl) {
        abortCtl.abort()
        abortCtl = null
      }
      set({ phase: 'idle', micLevel: 0 })
    },

    emergencyStop: async () => {
      get().stopAll()
      try {
        await api.emergencyStop()
        set({ pending: [] })
      } catch (e) {
        set({ error: errText(e) })
      }
    },

    decide: async (actionId, approve) => {
      try {
        await api.decide(actionId, approve)
      } catch (e) {
        set({ error: errText(e) })
      }
      removePending(actionId)
    },

    setPaused: async (paused) => {
      try {
        const r = await api.setPaused(paused)
        set({ paused: r.paused })
      } catch (e) {
        set({ error: errText(e) })
      }
    },

    setWake: async (enabled) => {
      set({ wakeEnabled: enabled })
      if (enabled) {
        await wake.start()
        wake.setPaused(get().phase !== 'idle')
      } else wake.stop()
    },
  }
})

// The wake listener only reacts while ACE is idle (never to its own voice).
useAce.subscribe((s, prev) => {
  if (s.phase !== prev.phase && s.wakeEnabled) wake.setPaused(s.phase !== 'idle')
})
