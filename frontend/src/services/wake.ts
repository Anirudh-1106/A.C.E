// "Hey ACE" wake-word listener.
//
// Captures PCM continuously (only while enabled), and uses voice-activity
// detection to cut short speech segments, which are sent to the backend for local
// keyword spotting. Silence is never sent. A 0.5 s pre-roll keeps the start of
// "Hey" from being clipped. Nothing is stored anywhere.

import { api } from './api'
import { SpeechGate } from './recorder'

export const TARGET_RATE = 16000

/** Linear-interpolation resampler to 16 kHz mono. */
export function resample(input: Float32Array, fromRate: number, toRate = TARGET_RATE): Float32Array {
  if (fromRate === toRate) return input
  const ratio = fromRate / toRate
  const out = new Float32Array(Math.floor(input.length / ratio))
  for (let i = 0; i < out.length; i++) {
    const pos = i * ratio
    const i0 = Math.floor(pos)
    const i1 = Math.min(i0 + 1, input.length - 1)
    const t = pos - i0
    out[i] = input[i0] * (1 - t) + input[i1] * t
  }
  return out
}

/** 16-bit PCM WAV encoder. */
export function encodeWav(samples: Float32Array, rate = TARGET_RATE): Blob {
  const buf = new ArrayBuffer(44 + samples.length * 2)
  const v = new DataView(buf)
  const str = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)))
  str(0, 'RIFF')
  v.setUint32(4, 36 + samples.length * 2, true)
  str(8, 'WAVE')
  str(12, 'fmt ')
  v.setUint32(16, 16, true)
  v.setUint16(20, 1, true) // PCM
  v.setUint16(22, 1, true) // mono
  v.setUint32(24, rate, true)
  v.setUint32(28, rate * 2, true)
  v.setUint16(32, 2, true)
  v.setUint16(34, 16, true)
  str(36, 'data')
  v.setUint32(40, samples.length * 2, true)
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  return new Blob([buf], { type: 'audio/wav' })
}

export interface SegmenterOptions {
  rate: number
  windowMs?: number
  prerollMs?: number
  endSilenceMs?: number
  maxMs?: number
  minVoicedMs?: number
}

/**
 * Pure VAD segmenter (unit-tested). Feed PCM chunks, get complete speech
 * segments (with pre-roll) back.
 */
export class Segmenter {
  private gate = new SpeechGate(0.008, 20)
  private win: number
  private acc: number[] = []
  private preroll: Float32Array[] = []
  private prerollLen = 0
  private seg: Float32Array[] | null = null
  private segLen = 0
  private voicedMs = 0
  private silentMs = 0
  private t = 0

  constructor(private o: Required<SegmenterOptions>) {
    this.win = Math.round((o.rate * o.windowMs) / 1000)
  }

  /**
   * Change timing options without losing the calibrated noise floor or the
   * pre-roll buffer, so speech that begins right away is captured intact.
   */
  configure(opts: Partial<SegmenterOptions>, { discard = false } = {}): void {
    this.o = { ...this.o, ...opts }
    this.win = Math.round((this.o.rate * this.o.windowMs) / 1000)
    if (discard) {
      this.seg = null
      this.segLen = 0
    }
  }

  static create(opts: SegmenterOptions): Segmenter {
    return new Segmenter({ windowMs: 20, prerollMs: 500, endSilenceMs: 600, maxMs: 6000, minVoicedMs: 140, ...opts })
  }

  push(chunk: Float32Array): Float32Array[] {
    const out: Float32Array[] = []
    for (const s of chunk) {
      this.acc.push(s)
      if (this.acc.length >= this.win) {
        const frame = Float32Array.from(this.acc)
        this.acc = []
        const seg = this.frame(frame)
        if (seg) out.push(seg)
      }
    }
    return out
  }

  private frame(frame: Float32Array): Float32Array | null {
    let sum = 0
    for (const v of frame) sum += v * v
    const rms = Math.sqrt(sum / frame.length)
    this.t += this.o.windowMs
    const voiced = this.gate.update(rms, this.t)

    if (!this.seg) {
      this.preroll.push(frame)
      this.prerollLen += frame.length
      const maxPre = (this.o.rate * this.o.prerollMs) / 1000
      while (this.prerollLen > maxPre && this.preroll.length) this.prerollLen -= this.preroll.shift()!.length
      if (voiced) {
        this.seg = [...this.preroll]
        this.segLen = this.prerollLen
        this.preroll = []
        this.prerollLen = 0
        this.voicedMs = this.o.windowMs
        this.silentMs = 0
      }
      return null
    }

    this.seg.push(frame)
    this.segLen += frame.length
    if (voiced) {
      this.voicedMs += this.o.windowMs
      this.silentMs = 0
    } else {
      this.silentMs += this.o.windowMs
    }
    const durMs = (this.segLen / this.o.rate) * 1000
    if (this.silentMs >= this.o.endSilenceMs || durMs >= this.o.maxMs) {
      const parts = this.seg
      const keep = this.voicedMs >= this.o.minVoicedMs
      this.seg = null
      this.segLen = 0
      if (!keep) return null
      const all = new Float32Array(parts.reduce((n, p) => n + p.length, 0))
      let o = 0
      for (const p of parts) {
        all.set(p, o)
        o += p.length
      }
      return all
    }
    return null
  }
}

export type WakeState = 'off' | 'starting' | 'listening' | 'paused' | 'command' | 'error'

export interface WakeStats {
  clips: number // speech segments sent for checking
  detections: number
  dropped: number // skipped because the previous check was still running
  lastMs: number | null // round-trip time of the last check
  lastResult: 'detected' | 'no match' | 'error' | null
}

/** Follow-up capture settings: after "Ace" the user speaks the actual request. */
const COMMAND_OPTS = { endSilenceMs: 1000, maxMs: 15000, minVoicedMs: 200 }
const WAKE_OPTS = { endSilenceMs: 600, maxMs: 6000, minVoicedMs: 140 }
const COMMAND_NO_SPEECH_MS = 6000

export class WakeListener {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private node: AudioWorkletNode | null = null
  private sink: GainNode | null = null
  private segmenter: Segmenter | null = null
  private mode: 'wake' | 'command' | 'paused' = 'wake'
  private inflight = false
  private commandTimer: ReturnType<typeof setTimeout> | null = null
  stats: WakeStats = { clips: 0, detections: 0, dropped: 0, lastMs: null, lastResult: null }

  constructor(
    private onWake: (command: string | null) => void,
    private onState: (s: WakeState, detail?: string) => void,
    private onCommandAudio: (wav: Blob | null) => void,
    private onStats: (s: WakeStats) => void = () => undefined,
    private onLevel: (level: number) => void = () => undefined,
  ) {}

  get running(): boolean {
    return this.ctx !== null
  }

  get capturingCommand(): boolean {
    return this.mode === 'command'
  }

  async start(): Promise<void> {
    if (this.ctx) return
    this.onState('starting')
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      })
      this.ctx = new AudioContext()
      if (this.ctx.state === 'suspended') await this.ctx.resume()
      await this.ctx.audioWorklet.addModule('/pcm-capture.worklet.js')
      const src = this.ctx.createMediaStreamSource(this.stream)
      this.node = new AudioWorkletNode(this.ctx, 'pcm-capture')
      // Keep the node in a rendered graph (Chromium may not pull unconnected nodes),
      // via a muted gain so nothing is audible.
      this.sink = this.ctx.createGain()
      this.sink.gain.value = 0
      src.connect(this.node)
      this.node.connect(this.sink).connect(this.ctx.destination)
      this.segmenter = Segmenter.create({ rate: this.ctx.sampleRate })
      const rate = this.ctx.sampleRate
      this.node.port.onmessage = (e: MessageEvent<Float32Array>) => this.onPcm(e.data, rate)
      void api.warmupWake().catch(() => undefined)
      this.onState(this.mode === 'paused' ? 'paused' : 'listening')
    } catch (e) {
      this.stop()
      const name = (e as Error).name
      this.onState('error', name === 'NotAllowedError' ? 'Microphone permission denied' : (e as Error).message)
    }
  }

  private onPcm(chunk: Float32Array, rate: number): void {
    if (this.mode === 'paused' || !this.segmenter) return
    if (this.mode === 'command') {
      let sum = 0
      for (const v of chunk) sum += v * v
      this.onLevel(Math.min(1, Math.sqrt(sum / chunk.length) * 12))
    }
    for (const seg of this.segmenter.push(chunk)) {
      if (this.mode === 'command') {
        this.finishCommand(encodeWav(resample(seg, rate)))
        return
      }
      void this.check(seg, rate)
    }
  }

  /** After a bare "Ace": capture the request from the already-open stream (no mic re-open, no lost words). */
  captureCommand(): void {
    if (!this.ctx) return
    this.mode = 'command'
    this.segmenter?.configure(COMMAND_OPTS) // keep calibration + pre-roll: no lost first words
    this.onState('command')
    this.commandTimer = setTimeout(() => this.finishCommand(null), COMMAND_NO_SPEECH_MS)
  }

  /** Abandon a command capture (e.g. emergency stop). */
  cancelCommand(): void {
    if (this.mode !== 'command') return
    if (this.commandTimer) clearTimeout(this.commandTimer)
    this.commandTimer = null
    this.mode = 'paused'
    this.onLevel(0)
  }

  private finishCommand(wav: Blob | null): void {
    if (this.mode !== 'command') return
    if (this.commandTimer) clearTimeout(this.commandTimer)
    this.commandTimer = null
    this.mode = 'paused' // the store resumes wake listening when ACE is idle again
    this.onLevel(0)
    this.onCommandAudio(wav)
  }

  /** Ignore audio while ACE is busy (never wakes on its own voice). Command capture is not interrupted. */
  setPaused(p: boolean): void {
    if (this.mode === 'command') return
    const next = p ? 'paused' : 'wake'
    if (next === this.mode) return
    this.mode = next
    if (this.ctx) {
      this.segmenter?.configure(WAKE_OPTS, { discard: true })
      this.onState(p ? 'paused' : 'listening')
    }
  }

  stop(): void {
    if (this.commandTimer) clearTimeout(this.commandTimer)
    this.commandTimer = null
    this.node?.disconnect()
    this.sink?.disconnect()
    this.stream?.getTracks().forEach((t) => t.stop())
    void this.ctx?.close()
    this.ctx = null
    this.stream = null
    this.node = null
    this.sink = null
    this.segmenter = null
    this.mode = 'wake'
    this.onState('off')
  }

  private async check(seg: Float32Array, rate: number): Promise<void> {
    if (this.inflight) {
      this.stats = { ...this.stats, dropped: this.stats.dropped + 1 }
      this.onStats(this.stats)
      return
    }
    this.inflight = true
    const t0 = performance.now()
    try {
      const r = await api.wake(encodeWav(resample(seg, rate)))
      this.stats = {
        ...this.stats,
        clips: this.stats.clips + 1,
        detections: this.stats.detections + (r.detected ? 1 : 0),
        lastMs: Math.round(performance.now() - t0),
        lastResult: r.detected ? 'detected' : 'no match',
      }
      if (r.detected && this.mode === 'wake') {
        this.chime()
        this.onWake(r.command)
      }
    } catch {
      this.stats = { ...this.stats, clips: this.stats.clips + 1, lastResult: 'error' }
    } finally {
      this.inflight = false
      this.onStats(this.stats)
    }
  }

  /** Two-tone acknowledgement through the listener's own (already running) AudioContext. */
  chime(): void {
    const ctx = this.ctx
    if (!ctx) return
    const now = ctx.currentTime
    ;[880, 1320].forEach((f, i) => {
      const o = ctx.createOscillator()
      const g = ctx.createGain()
      o.frequency.value = f
      g.gain.setValueAtTime(0.0001, now + i * 0.09)
      g.gain.exponentialRampToValueAtTime(0.18, now + i * 0.09 + 0.02)
      g.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.09 + 0.16)
      o.connect(g).connect(ctx.destination)
      o.start(now + i * 0.09)
      o.stop(now + i * 0.09 + 0.18)
    })
  }
}
