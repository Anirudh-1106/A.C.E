import { describe, expect, it } from 'vitest'
import { NdjsonParser } from './chatStream'
import { SpeechGate } from './recorder'
import { SentenceChunker, toSpeakable } from './speech'

describe('toSpeakable', () => {
  it('strips markdown and never reads code', () => {
    const md = '## Result\n**Bold** and `x = 1`. See [docs](https://x.y).\n```py\nprint(1)\n```\n- item one'
    const s = toSpeakable(md)
    expect(s).not.toMatch(/[#*`]/)
    expect(s).not.toContain('print(1)')
    expect(s).toContain('Bold and x = 1')
    expect(s).toContain('See docs')
    expect(s).toContain('item one')
  })
})

describe('SentenceChunker', () => {
  it('emits complete sentences as they stream in', () => {
    const c = new SentenceChunker()
    expect(c.push('Good morning. All systems')).toEqual([])
    expect(c.push(' are operational. Shall')).toEqual(['Good morning. All systems are operational.'])
    expect(c.flush()).toEqual(['Shall'])
  })

  it('does not split decimals and skips code blocks', () => {
    const c = new SentenceChunker()
    const out = [...c.push('The value is 3.14159 exactly here. '), ...c.push('```js\nlet a = 1. b\n```\nDone now, that is all.'), ...c.flush()]
    expect(out[0]).toBe('The value is 3.14159 exactly here.')
    expect(out.join(' ')).not.toContain('let a')
    expect(out.join(' ')).toContain('Done now, that is all.')
  })
})

describe('NdjsonParser', () => {
  it('handles events split across chunks', () => {
    const p = new NdjsonParser()
    expect(p.push('{"type":"delta","te')).toEqual([])
    expect(p.push('xt":"hi"}\n{"type":"done","message_id":1,"status":"complete","conversation_id":2}\n')).toHaveLength(2)
    expect(p.flush()).toEqual([])
  })
})

describe('SpeechGate', () => {
  it('detects speech above the calibrated noise floor', () => {
    const g = new SpeechGate(0.01, 5)
    let t = 0
    for (let i = 0; i < 5; i++) g.update(0.004, (t += 16)) // calibration on room noise
    expect(g.update(0.005, (t += 16))).toBe(false)
    expect(g.speechStartedAt).toBeNull()
    expect(g.update(0.08, (t += 16))).toBe(true)
    expect(g.speechStartedAt).not.toBeNull()
  })
})
