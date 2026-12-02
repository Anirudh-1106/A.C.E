import type { Phase } from '../store/useAce'

const PHASE_LABEL: Record<Phase, string> = {
  idle: 'Standing by',
  listening: 'Listening',
  transcribing: 'Processing speech',
  thinking: 'Thinking',
  speaking: 'Speaking',
}

export function phaseLabel(p: Phase) {
  return PHASE_LABEL[p]
}

interface Props {
  phase: Phase
  level?: number
  size?: number
  onClick?: () => void
  title?: string
}

/** ACE's visual identity: concentric rings whose motion reflects the current phase. */
export function CoreOrb({ phase, level = 0, size = 220, onClick, title }: Props) {
  const active = phase !== 'idle'
  const glow = phase === 'listening' ? 0.35 + level * 0.9 : active ? 0.45 : 0.25
  const coreScale = phase === 'listening' ? 1 + level * 0.35 : 1

  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      aria-label={title ?? PHASE_LABEL[phase]}
      data-phase={phase}
      className="orb group relative grid shrink-0 cursor-pointer place-items-center rounded-full outline-offset-4 transition-transform duration-200 active:scale-95"
      style={{ width: size, height: size }}
    >
      <div
        className="pointer-events-none absolute inset-[12%] rounded-full transition-opacity duration-300"
        style={{
          background: 'radial-gradient(circle, rgb(34 211 238 / 0.55), rgb(34 211 238 / 0) 70%)',
          opacity: glow,
          filter: 'blur(18px)',
        }}
      />
      <svg viewBox="0 0 200 200" width={size} height={size} className="relative">
        <defs>
          <radialGradient id="core-g" cx="50%" cy="45%" r="55%">
            <stop offset="0%" stopColor="#ecfeff" />
            <stop offset="35%" stopColor="#67e8f9" />
            <stop offset="100%" stopColor="#0e7490" stopOpacity="0.2" />
          </radialGradient>
        </defs>
        {/* outer tick ring */}
        <g className="ring-a">
          <circle cx="100" cy="100" r="94" fill="none" stroke="#22d3ee" strokeOpacity="0.22" strokeWidth="1" />
          <circle
            cx="100"
            cy="100"
            r="88"
            fill="none"
            stroke="#22d3ee"
            strokeOpacity="0.45"
            strokeWidth="2.5"
            strokeDasharray="2 9"
          />
        </g>
        {/* segmented middle ring */}
        <g className="ring-b">
          <circle
            cx="100"
            cy="100"
            r="72"
            fill="none"
            stroke="#22d3ee"
            strokeOpacity="0.55"
            strokeWidth="1.5"
            strokeDasharray="60 22 8 22"
          />
        </g>
        {/* activity arc */}
        <g className="ring-c">
          <circle
            cx="100"
            cy="100"
            r="58"
            fill="none"
            stroke="#67e8f9"
            strokeWidth="2"
            strokeLinecap="round"
            strokeDasharray={phase === 'thinking' || phase === 'transcribing' ? '70 300' : '364 0'}
            strokeOpacity={phase === 'thinking' || phase === 'transcribing' ? 0.95 : 0.18}
          />
        </g>
        <g className="core" style={{ transform: `scale(${coreScale})`, transition: 'transform 90ms linear' }}>
          <circle cx="100" cy="100" r="34" fill="url(#core-g)" opacity={active ? 0.95 : 0.7} />
          <circle cx="100" cy="100" r="34" fill="none" stroke="#a5f3fc" strokeOpacity="0.6" strokeWidth="1" />
        </g>
      </svg>
    </button>
  )
}
