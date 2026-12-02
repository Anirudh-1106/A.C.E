// Ordered, interruptible playback of spoken reply chunks.
// Uses the local Piper voice through the backend. If no Piper voice is installed,
// it falls back to the OS voice through the browser's speechSynthesis.

import { ApiError, api } from './api'

type Item = { text: string; audio: Promise<Blob | null> }

export class SpeechQueue {
  private items: Item[] = []
  private playing = false
  private generation = 0
  private current: HTMLAudioElement | null = null
  private abort = new AbortController()
  private piperUnavailable = false

  voice: string | undefined
  speed = 1

  constructor(private onActiveChange: (speaking: boolean) => void) {}

  get speaking(): boolean {
    return this.playing
  }

  enqueue(text: string): void {
    const t = text.trim()
    if (!t) return
    // Start synthesis right away (the backend serialises it) so audio is ready in order.
    const audio = this.piperUnavailable ? Promise.resolve(null) : this.fetchAudio(t)
    this.items.push({ text: t, audio })
    if (!this.playing) void this.run(this.generation)
  }

  /** Stop immediately and drop everything queued (interruption). */
  stop(): void {
    this.generation++
    this.items = []
    this.abort.abort()
    this.abort = new AbortController()
    if (this.current) {
      this.current.pause()
      this.current.src = ''
      this.current = null
    }
    if (typeof speechSynthesis !== 'undefined') speechSynthesis.cancel()
    this.setPlaying(false)
  }

  /** Resolves when everything queued so far has been spoken (or stopped). */
  whenIdle(): Promise<void> {
    return new Promise((resolve) => {
      const check = () => (this.playing || this.items.length ? setTimeout(check, 120) : resolve())
      check()
    })
  }

  private async fetchAudio(text: string): Promise<Blob | null> {
    try {
      return await api.speak(text, { voice: this.voice, speed: this.speed }, this.abort.signal)
    } catch (e) {
      // Aborted by stop(): resolve quietly. The run loop sees the generation change and
      // drops the item, so no unhandled rejection is left behind.
      if ((e as Error).name === 'AbortError') return null
      if (e instanceof ApiError && e.code === 'provider_unavailable') this.piperUnavailable = true
      return null // fall back to browser voice for this chunk
    }
  }

  private setPlaying(v: boolean) {
    if (this.playing !== v) {
      this.playing = v
      this.onActiveChange(v)
    }
  }

  private async run(gen: number): Promise<void> {
    this.setPlaying(true)
    while (this.items.length && gen === this.generation) {
      const item = this.items.shift()!
      const blob = await item.audio
      if (gen !== this.generation) return
      if (blob) await this.playBlob(blob, gen)
      else await this.playFallback(item.text, gen)
    }
    if (gen === this.generation) this.setPlaying(false)
  }

  private playBlob(blob: Blob, gen: number): Promise<void> {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(blob)
      const el = new Audio(url)
      this.current = el
      const done = () => {
        URL.revokeObjectURL(url)
        if (this.current === el) this.current = null
        resolve()
      }
      el.onended = done
      el.onerror = done
      el.onpause = () => gen !== this.generation && done()
      el.play().catch(done)
    })
  }

  private playFallback(text: string, gen: number): Promise<void> {
    return new Promise((resolve) => {
      if (typeof speechSynthesis === 'undefined' || gen !== this.generation) return resolve()
      const u = new SpeechSynthesisUtterance(text)
      u.rate = this.speed
      u.onend = () => resolve()
      u.onerror = () => resolve()
      speechSynthesis.speak(u)
    })
  }
}
