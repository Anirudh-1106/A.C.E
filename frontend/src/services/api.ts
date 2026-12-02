// Typed client for the local ACE backend. All calls are same-origin (/api).
// Auth is injected by Electron (or the Vite dev proxy), never by this code.

export type Role = 'user' | 'assistant' | 'system' | 'tool'
export type MessageStatus = 'complete' | 'interrupted' | 'error'
export type MemoryCategory = 'preference' | 'personal' | 'project' | 'fact' | 'other'

export interface Conversation {
  id: number
  title: string
  created_at: string
  updated_at: string
}
export interface Message {
  id: number
  role: Role
  content: string
  provider: string | null
  model: string | null
  status: MessageStatus
  created_at: string
}
export interface ConversationDetail extends Conversation {
  messages: Message[]
}
export interface Memory {
  id: number
  content: string
  category: MemoryCategory
  source: string
  importance: number
  created_at: string
  updated_at: string
  expires_at: string | null
}
export interface Provider {
  name: string
  model: string
  available: boolean
  detail: string
  models: string[]
  active: boolean
}
export interface Status {
  version: string
  provider: Provider
  voice: {
    stt_model: string
    stt_loaded: boolean
    stt_error: string | null
    tts_voices: string[]
    tts_default: string
    tts_ready: boolean
  }
  memory_count: number
  memory_index: { enabled: boolean; model: string | null; indexed: number; total: number; error: string | null }
  paused: boolean
  tools_enabled: boolean
  wake_model: string
  wake_loaded: boolean
}
export interface ToolInfo {
  name: string
  description: string
  risk: number
  risk_label: string
  always_confirm: boolean
  enabled: boolean
}
export interface PendingAction {
  id: string
  tool: string
  risk: number
  summary: string
  args: Record<string, unknown>
  reason: string
  conversation_id: number | null
  created_at: string
}
export interface FolderGrant {
  id: number
  path: string
  writable: boolean
  exists: boolean
}
export interface FileBatch {
  batch: string
  at: string
  status: string
  undoable: boolean
  ops: { op: string; src: string | null; dst: string | null; status: string }[]
}
export interface MemoryHit extends Memory {
  score: number
  similarity: number | null
  keyword: boolean
}
export interface AuditEntry {
  id: number
  ts: string
  actor: string
  action: string
  target: string | null
  risk: number
  outcome: string
}
export interface Transcript {
  text: string
  language: string | null
  duration_s: number
  processing_ms: number
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message)
  }
}

export async function toApiError(res: Response): Promise<ApiError> {
  let code = `http_${res.status}`
  let message = res.statusText || 'Request failed'
  try {
    const j = await res.json()
    code = j?.error?.code ?? code
    message = j?.error?.message ?? message
  } catch {
    /* non-JSON body */
  }
  return new ApiError(res.status, code, message)
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const isForm = init.body instanceof FormData
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      ...init,
      headers: isForm ? init.headers : { 'Content-Type': 'application/json', ...init.headers },
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'backend_unreachable', 'Cannot reach the ACE backend')
  }
  if (!res.ok) throw await toApiError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const json = (body: unknown) => JSON.stringify(body)

export const api = {
  health: () => request<{ status: string; version: string }>('/health'),
  status: () => request<Status>('/status'),
  providers: () => request<Provider[]>('/providers'),
  selectProvider: (provider: string, model?: string) =>
    request<Provider>('/providers/select', { method: 'POST', body: json({ provider, model }) }),

  conversations: () => request<Conversation[]>('/conversations'),
  conversation: (id: number) => request<ConversationDetail>(`/conversations/${id}`),
  renameConversation: (id: number, title: string) =>
    request<Conversation>(`/conversations/${id}`, { method: 'PATCH', body: json({ title }) }),
  deleteConversation: (id: number) => request<void>(`/conversations/${id}`, { method: 'DELETE' }),

  memories: (params: { category?: string; q?: string } = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][])
    return request<Memory[]>(`/memories${qs.size ? `?${qs}` : ''}`)
  },
  createMemory: (m: { content: string; category: MemoryCategory; importance: number }) =>
    request<Memory>('/memories', { method: 'POST', body: json(m) }),
  updateMemory: (id: number, m: Partial<Pick<Memory, 'content' | 'category' | 'importance'>>) =>
    request<Memory>(`/memories/${id}`, { method: 'PATCH', body: json(m) }),
  deleteMemory: (id: number) => request<void>(`/memories/${id}`, { method: 'DELETE' }),
  deleteAllMemories: () => request<{ deleted: number }>('/memories?confirm=DELETE_ALL', { method: 'DELETE' }),
  exportMemories: () => request<unknown>('/memories/export'),

  transcribe: (audio: Blob, signal?: AbortSignal) => {
    const fd = new FormData()
    const ext = audio.type.includes('ogg') ? 'ogg' : audio.type.includes('wav') ? 'wav' : 'webm'
    fd.append('audio', audio, `speech.${ext}`)
    return request<Transcript>('/voice/transcribe', { method: 'POST', body: fd, signal })
  },
  speak: async (text: string, opts: { voice?: string; speed?: number }, signal?: AbortSignal): Promise<Blob> => {
    const res = await fetch('/api/voice/speak', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: json({ text, ...opts }),
      signal,
    })
    if (!res.ok) throw await toApiError(res)
    return res.blob()
  },
  warmupStt: () => request<{ stt_loaded: boolean }>('/voice/warmup', { method: 'POST' }),
  warmupWake: () => request<{ loaded: boolean }>('/voice/wake/warmup', { method: 'POST' }),
  wake: (wav: Blob) => {
    const fd = new FormData()
    fd.append('audio', wav, 'clip.wav')
    return request<{ detected: boolean; command: string | null }>('/voice/wake', { method: 'POST', body: fd })
  },
  audit: (limit = 100) => request<AuditEntry[]>(`/audit?limit=${limit}`),

  searchMemories: (q: string, limit = 12) => request<MemoryHit[]>(`/memories/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  memoryIndex: () => request<Status['memory_index']>('/memories/index'),
  rebuildMemoryIndex: () => request<Status['memory_index'] & { indexed: number }>('/memories/index/rebuild', { method: 'POST' }),

  tools: () => request<ToolInfo[]>('/tools'),
  setTool: (name: string, enabled: boolean) =>
    request<{ name: string; enabled: boolean }>(`/tools/${encodeURIComponent(name)}`, { method: 'PUT', body: json({ enabled }) }),
  pendingActions: () => request<PendingAction[]>('/actions/pending'),
  decide: (id: string, approve: boolean) =>
    request<{ id: string; approved: boolean }>(`/actions/${encodeURIComponent(id)}`, { method: 'POST', body: json({ approve }) }),
  setPaused: (paused: boolean) => request<{ paused: boolean }>('/control/pause', { method: 'POST', body: json({ paused }) }),
  emergencyStop: () => request<{ cancelled_runs: number; denied_actions: number }>('/control/stop', { method: 'POST' }),
  grants: () => request<FolderGrant[]>('/files/grants'),
  addGrant: (path: string, writable = true) => request<FolderGrant>('/files/grants', { method: 'POST', body: json({ path, writable }) }),
  removeGrant: (id: number) => request<void>(`/files/grants/${id}`, { method: 'DELETE' }),
  fileHistory: () => request<FileBatch[]>('/files/history'),
  undoFiles: (batch: string) => request<{ notes: string[] }>(`/files/history/${encodeURIComponent(batch)}/undo`, { method: 'POST' }),
  apps: () => request<{ count: number; apps: string[] }>('/files/apps'),
  wsTicket: () => request<{ ticket: string; expires_in: number }>('/ws-ticket', { method: 'POST' }),
}
