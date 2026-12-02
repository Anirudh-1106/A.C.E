// Live event channel from the backend (/api/ws).
// Authenticates with a single-use ticket fetched over the authenticated HTTP API,
// so the API token never appears in a URL. Reconnects with backoff.

import { api } from './api'

export type AceEvent = { type: string; ts?: string; [k: string]: unknown }

export class EventChannel {
  private ws: WebSocket | null = null
  private stopped = false
  private attempt = 0
  private pingTimer: ReturnType<typeof setInterval> | null = null

  constructor(
    private onEvent: (e: AceEvent) => void,
    private onState: (connected: boolean) => void,
  ) {}

  start(): void {
    this.stopped = false
    void this.connect()
  }

  stop(): void {
    this.stopped = true
    if (this.pingTimer) clearInterval(this.pingTimer)
    this.ws?.close()
    this.ws = null
  }

  private async connect(): Promise<void> {
    if (this.stopped) return
    let ticket: string
    try {
      ticket = (await api.wsTicket()).ticket
    } catch {
      return this.retry()
    }
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${proto}://${location.host}/api/ws?ticket=${encodeURIComponent(ticket)}`)
    this.ws = ws
    ws.onopen = () => {
      this.attempt = 0
      this.onState(true)
      this.pingTimer = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send('ping'), 25000)
    }
    ws.onmessage = (m) => {
      try {
        this.onEvent(JSON.parse(m.data as string) as AceEvent)
      } catch {
        /* ignore malformed */
      }
    }
    ws.onclose = () => {
      if (this.pingTimer) clearInterval(this.pingTimer)
      this.onState(false)
      if (this.ws === ws) this.ws = null
      this.retry()
    }
  }

  private retry(): void {
    if (this.stopped) return
    const delay = Math.min(15000, 500 * 2 ** this.attempt++)
    setTimeout(() => void this.connect(), delay)
  }
}
