// Pure rhythm-game scoring and chart generation (no Vue / DOM dependency).
// All times are in seconds unless a name says otherwise.

export interface ChallengeConfig {
  start_threshold: number
  end_threshold: number
  ramp_start: number
  ramp_end: number
  lives: number
  perfect_ms: number
  zero_ms: number
  tap_max_hold_ms: number
  hold_min: [number, number]
  hold_max: [number, number]
  gap: [number, number]
  tap_burst_min: number
  tap_burst_max: number
  tap_spacing: [number, number]
  tap_prob: [number, number]
  base_tap: number
  base_hold: number
  base_hold_per_sec: number
  quality_pow: number
  combo_cap: number
  time_cap: number
}

export interface RhythmConfig {
  pass_score: number
  challenge: ChallengeConfig
}

export const DEFAULT_RHYTHM_CONFIG: RhythmConfig = {
  pass_score: 80,
  challenge: {
    start_threshold: 80,
    end_threshold: 92,
    ramp_start: 10,
    ramp_end: 120,
    lives: 3,
    perfect_ms: 45,
    zero_ms: 300,
    tap_max_hold_ms: 250,
    hold_min: [1.0, 0.8],
    hold_max: [1.8, 2.6],
    gap: [1.4, 0.95],
    tap_burst_min: 2,
    tap_burst_max: 4,
    tap_spacing: [0.5, 0.34],
    tap_prob: [0.3, 0.55],
    base_tap: 10,
    base_hold: 10,
    base_hold_per_sec: 8,
    quality_pow: 3,
    combo_cap: 40,
    time_cap: 120,
  },
}

/** Fills missing fields (e.g. from a partial backend response) with defaults. */
export function normalizeRhythmConfig(cfg?: Partial<RhythmConfig> | null): RhythmConfig {
  return {
    pass_score: cfg?.pass_score ?? DEFAULT_RHYTHM_CONFIG.pass_score,
    challenge: { ...DEFAULT_RHYTHM_CONFIG.challenge, ...(cfg?.challenge ?? {}) },
  }
}

/** One pointer/key press; times are seconds on the game clock. */
export interface Press {
  down: number
  up: number | null
  used?: boolean
}

export interface Note {
  type: 'tap' | 'hold'
  t: number
  /** Hold length in seconds (hold only). */
  d?: number
  text?: string
  done?: boolean
  result?: { ok: boolean; score: number }
}

export interface RoundPhase {
  kind: 'hold' | 'release'
  seconds: number
  label: string
}

export interface RoundPlan {
  phases: RoundPhase[]
}

export interface RoundResult {
  score: number
  passed: boolean
  passScore: number
}

export interface TrackResult {
  avgScore: number
  passedNotes: number
  totalNotes: number
}

export interface ChallengeResult {
  score: number
  durationMs: number
  passedNotes: number
  avgScore: number
  tier: number
  clientId: string
}

export interface Judgement {
  score: number
  detail: string
}

export const TIER_NAMES = ['提肛萌新', '提肛学徒', '提肛能手', '提肛大师', '提肛宗师']
export const HOLD_TEXTS = ['收紧', '稳住别抖', '核心提拉', '提住', '保持']

const TIER_SECONDS = 24
const DIFFICULTY_SPAN = 120
const HOLD_WINDOW = 0.34
const HOLD_EDGE_TOLERANCE = 0.1
const TAP_MATCH = 0.25
const SAMPLE_STEP = 0.01

const clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x))
const lerp = (a: number, b: number, t: number) => a + (b - a) * t

export function tierIndex(t: number): number {
  return clamp(Math.floor(t / TIER_SECONDS), 0, TIER_NAMES.length - 1)
}

/** Pass threshold for a note starting at game time t. */
export function threshold(t: number, cfg: RhythmConfig): number {
  const c = cfg.challenge
  const span = Math.max(0.001, c.ramp_end - c.ramp_start)
  return lerp(c.start_threshold, c.end_threshold, clamp((t - c.ramp_start) / span, 0, 1))
}

/** 0..100 accuracy of an edge that is dt seconds off. High scores are stricter while low scores taper smoothly. */
export function edgeScore(dt: number, cfg: RhythmConfig): number {
  const { perfect_ms: perfect, zero_ms: zero } = cfg.challenge
  const a = Math.abs(dt) * 1000
  if (a <= perfect) return 100
  if (a >= zero) return 0
  const u = (a - perfect) / (zero - perfect)
  return 100 * Math.pow(1 - u, 1.15)
}

function pressedAt(presses: Press[], x: number, tNow: number): boolean {
  for (const p of presses) if (p.down <= x && x < (p.up === null ? tNow : p.up)) return true
  return false
}

const fmtDt = (v: number | null) => (v === null ? '—' : `${v >= 0 ? '+' : ''}${Math.round(v * 1000)}ms`)

/** Hold note: 50% coverage, 25% start accuracy, 25% release accuracy. Marks the matched press as used. */
export function judgeHold(note: Note, presses: Press[], tNow: number, cfg: RhythmConfig): Judgement {
  const s = note.t
  const e = note.t + (note.d ?? 0)
  let ok = 0
  let tot = 0
  for (let x = s - HOLD_WINDOW; x <= e + HOLD_WINDOW; x += SAMPLE_STEP) {
    if (Math.abs(x - s) <= HOLD_EDGE_TOLERANCE || Math.abs(x - e) <= HOLD_EDGE_TOLERANCE) continue
    tot++
    if (pressedAt(presses, x, tNow) === (x > s && x < e)) ok++
  }
  const cover = tot ? (ok / tot) * 100 : 0

  let best: Press | null = null
  for (const p of presses) {
    if (!p.used && p.down >= s - HOLD_WINDOW && p.down <= s + 0.6 && (!best || Math.abs(p.down - s) < Math.abs(best.down - s))) best = p
  }
  let sS = 0
  let eS = 0
  let sDt: number | null = null
  let eDt: number | null = null
  if (best) {
    best.used = true
    sDt = best.down - s
    sS = edgeScore(sDt, cfg)
    if (best.up !== null) {
      eDt = best.up - e
      eS = edgeScore(eDt, cfg)
    }
  }
  const score = 0.5 * cover + 0.25 * sS + 0.25 * eS
  return { score, detail: `覆盖 ${cover.toFixed(0)} · 起手 ${fmtDt(sDt)}(${sS.toFixed(0)}) · 松手 ${fmtDt(eDt)}(${eS.toFixed(0)})` }
}

/** Tap note: timing accuracy, penalised when the key is held longer than allowed. */
export function judgeTap(note: Note, presses: Press[], tNow: number, cfg: RhythmConfig): Judgement {
  let best: Press | null = null
  for (const p of presses) {
    if (!p.used && Math.abs(p.down - note.t) <= TAP_MATCH && (!best || Math.abs(p.down - note.t) < Math.abs(best.down - note.t))) best = p
  }
  if (!best) return { score: 0, detail: '漏按' }
  best.used = true
  const dt = best.down - note.t
  const timing = edgeScore(dt, cfg)
  const dur = ((best.up === null ? tNow : best.up) - best.down) * 1000
  const maxHold = cfg.challenge.tap_max_hold_ms
  const factor = dur <= maxHold ? 1 : clamp(1 - (dur - maxHold) / 400, 0, 1)
  return {
    score: timing * factor,
    detail: `时间 ${fmtDt(dt)}(${timing.toFixed(0)}) · 按住 ${Math.round(dur)}ms ×${factor.toFixed(2)}`,
  }
}

/** Points for a passed note. `combo` is the streak length including this note. */
export function notePoints(type: 'tap' | 'hold', duration: number, score: number, combo: number, t: number, cfg: RhythmConfig): number {
  const c = cfg.challenge
  const base = type === 'tap' ? c.base_tap : c.base_hold + c.base_hold_per_sec * duration
  const quality = Math.pow(score / 100, c.quality_pow)
  const comboMul = 1 + Math.min(combo, c.combo_cap) / c.combo_cap
  const timeMul = 1 + clamp(t, 0, c.time_cap) / c.time_cap
  return Math.round(base * quality * comboMul * timeMul)
}

/**
 * Generates notes from `cursor` until it passes `upTo`. Difficulty grows with chart time.
 * Returns the new notes and the advanced cursor.
 */
export function generateNotes(cursor: number, upTo: number, cfg: RhythmConfig, rng: () => number = Math.random): { notes: Note[]; cursor: number } {
  const c = cfg.challenge
  const notes: Note[] = []
  while (cursor < upTo) {
    const d = clamp(cursor / DIFFICULTY_SPAN, 0, 1)
    const gap = lerp(c.gap[0], c.gap[1], d) + rng() * 0.3
    if (rng() < lerp(c.tap_prob[0], c.tap_prob[1], d)) {
      const n = c.tap_burst_min + Math.floor(rng() * (c.tap_burst_max - c.tap_burst_min + 1))
      const sp = lerp(c.tap_spacing[0], c.tap_spacing[1], d)
      for (let i = 0; i < n; i++) notes.push({ type: 'tap', t: cursor + i * sp })
      cursor += (n - 1) * sp + gap
    } else {
      const lo = lerp(c.hold_min[0], c.hold_min[1], d)
      const hi = lerp(c.hold_max[0], c.hold_max[1], d)
      const dur = lo + rng() * (hi - lo)
      notes.push({ type: 'hold', t: cursor, d: dur, text: HOLD_TEXTS[Math.floor(rng() * HOLD_TEXTS.length)] })
      cursor += dur + gap
    }
  }
  return { notes, cursor }
}

/** Practice rhythm multiplier based on whole-track average score. */
export function practiceScoreMultiplier(avgScore: number): number {
  if (avgScore >= 99) return 2
  if (avgScore >= 98) return 1.8
  if (avgScore >= 90) return 1.5
  if (avgScore >= 80) return 1
  return 0
}

/**
 * Generates one continuous practice rhythm chart for `repetitions` cycles,
 * randomly sprinkling short tap notes inside safe release/rest gaps.
 */
export function buildPracticeChart(
  repetitions: number,
  intervalSeconds: number,
  liftPercent: number,
  liftLabel: string,
  rng: () => number = Math.random,
): { notes: Note[]; totalSeconds: number } {
  const notes: Note[] = []
  const safeLift = Number.isFinite(liftPercent) && liftPercent > 0 ? Math.min(90, liftPercent) : 45
  const holdDur = Math.max(0.8, Math.round(intervalSeconds * (safeLift / 100) * 10) / 10)
  const restDur = Math.max(0.4, intervalSeconds - holdDur)
  let cursor = 0
  for (let i = 0; i < repetitions; i++) {
    // 完整保留每一轮长按训练（收紧 + 原有放松/休息）；最后一组结束不再附加空白休息等待
    notes.push({ type: 'hold', t: Math.round(cursor * 100) / 100, d: holdDur, text: liftLabel || '收紧' })
    cursor += i < repetitions - 1 ? holdDur + restDur : holdDur
    // 仅在两次长按训练之间，随机插入一段独立的短按小节（前后各留缓冲，不占用休息时间）
    if (i < repetitions - 1 && rng() < 0.5) {
      const count = rng() < 0.45 ? 2 : 1
      const step = 0.65
      cursor += 0.4
      for (let j = 0; j < count; j++) {
        notes.push({ type: 'tap', t: Math.round((cursor + j * step) * 100) / 100, text: '快点' })
      }
      cursor += (count - 1) * step + 0.7
    }
  }
  return { notes, totalSeconds: Math.round(cursor * 100) / 100 }
}

/**
 * Fixed-round score 0..100: the plan is sampled every 10 ms and compared with what the
 * player was doing. ±150 ms around each phase boundary (and the plan start/end) is neutral.
 */
export function scoreRound(plan: RoundPlan, presses: Press[], _cfg?: RhythmConfig, neutralMs = 150): number {
  const total = plan.phases.reduce((sum, p) => sum + p.seconds, 0)
  if (total <= 0) return 0
  const bounds: number[] = [0]
  const starts: number[] = []
  let acc = 0
  for (const p of plan.phases) {
    starts.push(acc)
    acc += p.seconds
    bounds.push(acc)
  }
  const neutral = neutralMs / 1000
  const samples = Math.max(1, Math.round(total / SAMPLE_STEP))
  let match = 0
  let phase = 0
  for (let i = 0; i < samples; i++) {
    const x = (i + 0.5) * SAMPLE_STEP
    while (phase < plan.phases.length - 1 && x >= (bounds[phase + 1] ?? Infinity)) phase++
    let near = false
    for (const b of bounds) {
      if (Math.abs(x - b) <= neutral) {
        near = true
        break
      }
    }
    if (near) {
      match++
      continue
    }
    const want = plan.phases[phase]?.kind === 'hold'
    if (pressedAt(presses, x, total) === want) match++
  }
  return (match / samples) * 100
}

export interface RhythmPhaseEvent {
  kind: 'hold' | 'release' | 'idle'
  label: string
  /** Overall round progress 0..1 at the moment of the event. */
  progress: number
}

export interface RhythmNoteEvent {
  type: 'tap' | 'hold'
  score: number
  threshold: number
  ok: boolean
  points: number
}
