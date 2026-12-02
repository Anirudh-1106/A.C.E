import { toApiError } from './api'

export type ChatEvent =
  | { type: 'memory_saved'; memory: { id: number; content: string; category: string } }
  | {
      type: 'start'
      conversation_id: number
      user_message_id: number
      provider: string
      model: string
      recalled_memory_ids: number[]
    }
  | { type: 'delta'; text: string }
  | { type: 'done'; message_id: number | null; status: string; conversation_id: number }
  | { type: 'error'; code: string; message: string; message_id: number | null }

/** Parse a stream of newline-delimited JSON chunks into events. */
export class NdjsonParser {
  private buf = ''
  push(chunk: string): ChatEvent[] {
    this.buf += chunk
    const out: ChatEvent[] = []
    let i: number
    while ((i = this.buf.indexOf('\n')) >= 0) {
      const line = this.buf.slice(0, i).trim()
      this.buf = this.buf.slice(i + 1)
      if (line) out.push(JSON.parse(line) as ChatEvent)
    }
    return out
  }
  flush(): ChatEvent[] {
    const rest = this.buf.trim()
    this.buf = ''
    return rest ? [JSON.parse(rest) as ChatEvent] : []
  }
}

/** POST /api/chat/stream and dispatch events. Abort the signal to cancel generation. */
export async function streamChat(
  body: { message: string; conversation_id?: number | null },
  onEvent: (e: ChatEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok || !res.body) throw await toApiError(res)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  const parser = new NdjsonParser()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    for (const ev of parser.push(decoder.decode(value, { stream: true }))) onEvent(ev)
  }
  for (const ev of parser.flush()) onEvent(ev)
}
