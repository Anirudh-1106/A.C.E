// Turning streamed Markdown into natural spoken sentences.

/** Strip Markdown so the TTS engine reads prose, not symbols. Code is never read aloud. */
export function toSpeakable(md: string): string {
  return md
    .replace(/```[\s\S]*?(```|$)/g, ' ') // fenced code (closed or still open)
    .replace(/`([^`]+)`/g, '$1') // inline code -> text
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ') // images
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1') // links -> label
    .replace(/https?:\/\/\S+/g, ' a link ')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '') // headings
    .replace(/^\s*>\s?/gm, '') // quotes
    .replace(/^\s*[-*+]\s+/gm, '') // bullets
    .replace(/^\s*\d+[.)]\s+/gm, '') // numbered lists
    .replace(/^\s*\|?[-:|\s]+\|[-:|\s]*$/gm, ' ') // table separators
    .replace(/\|/g, ', ')
    .replace(/(\*\*|__|\*|_|~~)(?=\S)([\s\S]*?\S)\1/g, '$2') // emphasis
    .replace(/[*#>]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

const MIN_CHUNK = 24

/**
 * Splits a growing Markdown stream into speakable chunks at sentence boundaries,
 * so speech can start before the whole reply has been generated.
 */
export class SentenceChunker {
  private buf = ''

  push(delta: string): string[] {
    this.buf += delta
    const out: string[] = []
    for (;;) {
      const cut = this.boundary()
      if (cut < 0) break
      const piece = toSpeakable(this.buf.slice(0, cut))
      this.buf = this.buf.slice(cut)
      if (piece) out.push(piece)
    }
    return out
  }

  flush(): string[] {
    const piece = toSpeakable(this.buf)
    this.buf = ''
    return piece ? [piece] : []
  }

  private boundary(): number {
    const fence = this.buf.indexOf('```')
    if (fence === 0) {
      const close = this.buf.indexOf('```', 3)
      return close < 0 ? -1 : close + 3 // drop the whole block once closed
    }
    const region = fence > 0 ? this.buf.slice(0, fence) : this.buf
    const re = /[.!?](?=\s)|\n\s*\n/g
    let m: RegExpExecArray | null
    while ((m = re.exec(region))) {
      const end = m.index + m[0].length
      if (end >= MIN_CHUNK) return end
    }
    return fence > 0 ? fence : -1
  }
}
