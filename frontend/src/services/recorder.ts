// Microphone capture with automatic end-of-speech detection.
// The mic is opened only on explicit user action and fully released afterwards
// (so the OS microphone indicator turns off too).

export type RecorderResult =
  | { kind: 'audio'; blob: Blob; durationMs: number }
  | { kind: 'no_speech' }
  | { kind: 'cancelled' }

export interface RecorderOptions {
  /** Silence after speech that ends the utterance. */
  silenceMs?: number
  /** Give up if nobody speaks within this time. */
  noSpeechTimeoutMs?: number
  /** Hard cap on utterance length. */
  maxMs?: number
  onLevel?: (level: number) => void
}

const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm']

/** Pure helper (unit-tested): voice-activity decision from RMS levels. */
export class SpeechGate {
  private floor = 0
  private samples = 0
  speechStartedAt: number | null = null
  lastVoiceAt = 0

  constructor(
    private minThreshold = 0.012,
    private calibrationSamples = 15,
  ) {}

  /** Returns true while the input is considered voice. */
  update(rms: number, now: number): boolean {
    if (this.samples < this.calibrationSamples) {
      this.floor = (this.floor * this.samples + rms) / (this.samples + 1)
      this.samples++
      return false
    }
    const voiced = rms > Math.max(this.minThreshold, this.floor * 2.8)
    if (voiced) {
      this.lastVoiceAt = now
      if (this.speechStartedAt === null) this.speechStartedAt = now
    } else {
      // slowly adapt to room noise when quiet
      this.floor = this.floor * 0.98 + rms * 0.02
    }
    return voiced
  }
}

export class VoiceRecorder {
  private stream: MediaStream | null = null
  private recorder: MediaRecorder | null = null
  private ctx: AudioContext | null = null
  private raf = 0
  private chunks: Blob[] = []
  private resolve: ((r: RecorderResult) => void) | null = null
  private outcome: 'audio' | 'no_speech' | 'cancelled' = 'audio'
  private startedAt = 0

  get active(): boolean {
    return this.recorder !== null
  }

  static supported(): boolean {
    return typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined'
  }

  async record(opts: RecorderOptions = {}): Promise<RecorderResult> {
    if (this.recorder) throw new Error('Already recording')
    const { silenceMs = 1100, noSpeechTimeoutMs = 7000, maxMs = 30000, onLevel } = opts

    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    })
    const mimeType = MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m)) ?? ''
    this.recorder = new MediaRecorder(this.stream, mimeType ? { mimeType } : undefined)
    this.chunks = []
    this.outcome = 'audio'
    this.recorder.ondataavailable = (e) => e.data.size && this.chunks.push(e.data)

    const done = new Promise<RecorderResult>((res) => (this.resolve = res))
    this.recorder.onstop = () => {
      const durationMs = performance.now() - this.startedAt
      const type = this.recorder?.mimeType || 'audio/webm'
      this.release()
      const r: RecorderResult =
        this.outcome === 'audio'
          ? { kind: 'audio', blob: new Blob(this.chunks, { type }), durationMs }
          : { kind: this.outcome }
      this.chunks = []
      this.resolve?.(r)
      this.resolve = null
    }

    // Level metering + end-of-speech detection
    this.ctx = new AudioContext()
    const src = this.ctx.createMediaStreamSource(this.stream)
    const analyser = this.ctx.createAnalyser()
    analyser.fftSize = 1024
    src.connect(analyser)
    const data = new Float32Array(analyser.fftSize)
    const gate = new SpeechGate()

    this.startedAt = performance.now()
    this.recorder.start(250)

    const tick = () => {
      if (!this.recorder) return
      analyser.getFloatTimeDomainData(data)
      let sum = 0
      for (const v of data) sum += v * v
      const rms = Math.sqrt(sum / data.length)
      const now = performance.now()
      gate.update(rms, now)
      onLevel?.(Math.min(1, rms * 12))

      const elapsed = now - this.startedAt
      if (gate.speechStartedAt === null && elapsed > noSpeechTimeoutMs) return this.finish('no_speech')
      if (gate.speechStartedAt !== null && now - gate.lastVoiceAt > silenceMs) return this.finish('audio')
      if (elapsed > maxMs) return this.finish('audio')
      this.raf = requestAnimationFrame(tick)
    }
    this.raf = requestAnimationFrame(tick)
    return done
  }

  /** Stop and keep the audio (user pressed the mic again). */
  stop(): void {
    this.finish('audio')
  }

  /** Stop and discard. */
  cancel(): void {
    this.finish('cancelled')
  }

  private finish(outcome: 'audio' | 'no_speech' | 'cancelled'): void {
    if (!this.recorder || this.recorder.state === 'inactive') return
    this.outcome = outcome
    cancelAnimationFrame(this.raf)
    this.recorder.stop()
  }

  private release(): void {
    cancelAnimationFrame(this.raf)
    this.stream?.getTracks().forEach((t) => t.stop())
    void this.ctx?.close()
    this.stream = null
    this.ctx = null
    this.recorder = null
  }
}
