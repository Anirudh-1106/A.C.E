import { describe, expect, it } from 'vitest'
import type { Message } from './api'
import { toUiMessages } from '../store/useAce'
import { Segmenter, encodeWav, resample } from './wake'

const RATE = 16000
const tone = (ms: number, amp: number) => {
  const n = (RATE * ms) / 1000
  const a = new Float32Array(n)
  for (let i = 0; i < n; i++) a[i] = amp * Math.sin((2 * Math.PI * 220 * i) / RATE)
  return a
}
const noise = (ms: number, amp = 0.002) => {
  const a = new Float32Array((RATE * ms) / 1000)
  for (let i = 0; i < a.length; i++) a[i] = (Math.random() * 2 - 1) * amp
  return a
}

describe('wake Segmenter', () => {
  it('cuts one speech segment with pre-roll and ignores silence', () => {
    const seg = Segmenter.create({ rate: RATE })
    const out = [...seg.push(noise(800)), ...seg.push(tone(700, 0.3)), ...seg.push(noise(900))]
    expect(out).toHaveLength(1)
    const ms = (out[0].length / RATE) * 1000
    expect(ms).toBeGreaterThan(700 + 400) // speech + most of the pre-roll + trailing silence
    expect(ms).toBeLessThan(700 + 500 + 700)
  })

  it('catches a short, quiet one-syllable "Ace"', () => {
    const seg = Segmenter.create({ rate: RATE })
    const out = [...seg.push(noise(800)), ...seg.push(tone(260, 0.04)), ...seg.push(noise(900))]
    expect(out).toHaveLength(1)
  })

  it('drops clicks shorter than the minimum voiced time', () => {
    const seg = Segmenter.create({ rate: RATE })
    const out = [...seg.push(noise(800)), ...seg.push(tone(60, 0.4)), ...seg.push(noise(900))]
    expect(out).toHaveLength(0)
  })

  it('caps very long segments', () => {
    const seg = Segmenter.create({ rate: RATE, maxMs: 2000 })
    const out = [...seg.push(noise(600)), ...seg.push(tone(5000, 0.3))]
    expect(out.length).toBeGreaterThanOrEqual(1)
    expect((out[0].length / RATE) * 1000).toBeLessThanOrEqual(2100)
  })
})

describe('audio encoding', () => {
  it('resamples 48k to 16k and encodes a valid WAV header', async () => {
    const r = resample(new Float32Array(48000), 48000)
    expect(r.length).toBe(16000)
    const wav = encodeWav(r)
    const head = new Uint8Array(await wav.arrayBuffer()).slice(0, 12)
    expect(String.fromCharCode(...head.slice(0, 4))).toBe('RIFF')
    expect(String.fromCharCode(...head.slice(8, 12))).toBe('WAVE')
    expect(wav.size).toBe(44 + 16000 * 2)
  })
})

describe('toUiMessages', () => {
  it('attaches stored tool records to the following reply', () => {
    const base = { provider: null, model: null, status: 'complete' as const, created_at: '' }
    const rows: Message[] = [
      { ...base, id: 1, role: 'user', content: '2+2?' },
      { ...base, id: 2, role: 'tool', content: JSON.stringify({ tool: 'calculate', summary: 'calc', ok: true, outcome: 'executed', result: '2+2 = 4' }) },
      { ...base, id: 3, role: 'assistant', content: 'It is 4.' },
      { ...base, id: 4, role: 'user', content: 'thanks' },
      { ...base, id: 5, role: 'assistant', content: 'Welcome.' },
    ]
    const ui = toUiMessages(rows)
    expect(ui.map((m) => m.role)).toEqual(['user', 'assistant', 'user', 'assistant'])
    expect(ui[1].steps?.[0]).toMatchObject({ tool: 'calculate', state: 'ok', result: '2+2 = 4' })
    expect(ui[3].steps).toBeUndefined()
  })
})

describe('Segmenter.configure', () => {
  it('keeps calibration so speech right after a mode switch is captured from its start', () => {
    const seg = Segmenter.create({ rate: RATE })
    seg.push(noise(800)) // calibrated on room noise
    seg.configure({ endSilenceMs: 1000, maxMs: 15000, minVoicedMs: 200 })
    const out = [...seg.push(tone(900, 0.2)), ...seg.push(noise(1300))]
    expect(out).toHaveLength(1)
    expect((out[0].length / RATE) * 1000).toBeGreaterThan(900) // whole utterance, not clipped
  })

  it('keeps an utterance already in progress when switching to command mode', () => {
    const seg = Segmenter.create({ rate: RATE })
    seg.push(noise(800))
    seg.push(tone(300, 0.2)) // user already started speaking
    seg.configure({ endSilenceMs: 1000 })
    const out = [...seg.push(tone(500, 0.2)), ...seg.push(noise(1300))]
    expect(out).toHaveLength(1)
    expect((out[0].length / RATE) * 1000).toBeGreaterThan(800)
  })
})

describe('protectBackslashes', () => {
  it('keeps Windows paths intact outside code, leaves code untouched', async () => {
    const { protectBackslashes } = await import('./markdown')
    const raw = String.raw
    expect(protectBackslashes(raw`Saved to E:\PROJECTS\A.C.E\.data`)).toBe(raw`Saved to E:\\PROJECTS\\A.C.E\\.data`)
    expect(protectBackslashes(raw`run ${'`'}C:\x\y${'`'} now`)).toBe(raw`run ${'`'}C:\x\y${'`'} now`)
    const block = '```\n' + raw`C:\a\b` + '\n```'
    expect(protectBackslashes(block)).toBe(block)
  })
})
