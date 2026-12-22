<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import PelvicMotion from './PelvicMotion.vue'
import { ft, preferences } from '../composables/usePreferences'
import {
  TIER_NAMES,
  generateNotes,
  judgeHold,
  judgeTap,
  normalizeRhythmConfig,
  notePoints,
  scoreRound,
  threshold,
  tierIndex,
} from '../composables/rhythmScoring'
import type {
  ChallengeResult,
  Note,
  Press,
  RhythmConfig,
  RhythmNoteEvent,
  RhythmPhaseEvent,
  RoundPlan,
  RoundResult,
  TrackResult,
} from '../composables/rhythmScoring'

const props = withDefaults(defineProps<{
  config: RhythmConfig
  showFigure?: boolean
  compact?: boolean
  disabled?: boolean
  noPractice?: boolean
  startLabel?: string
}>(), { showFigure: true, compact: false, disabled: false, noPractice: false, startLabel: '开始挑战' })

const emit = defineEmits<{
  phase: [event: RhythmPhaseEvent]
  note: [event: RhythmNoteEvent]
  tier: [index: number]
  start: []
}>()

const ROUND_LEAD = 0.8
const CHALLENGE_LEAD = 3
const LOOKAHEAD = 2.2 // seconds of chart visible above the judge line
const STRIP_SPAN = 30 // seconds shown in the upcoming strip
const STRIP_W = 16
const STRIP_R = 10
const TIER_COLORS = ['#0d9488', '#2563eb', '#7c3aed', '#e11d48', '#d97706']
const TIER_HINTS = ['热身阶段，先稳住节奏', '节奏开始加快，保持专注', '难度上来了，别松懈', '高手区间，门槛已很高', '传说领域，坚持到底']
const BAD_COLOR = '#ef4444'
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

type Mode = 'idle' | 'round' | 'track' | 'challenge'
interface Job { reject: (e: Error) => void }
interface Feedback { text: string; ok: boolean; born: number }
interface LogEntry { id: number; ok: boolean; text: string }

const cfg = computed(() => normalizeRhythmConfig(props.config))

// ---------- reactive view state ----------
const mode = ref<Mode>('idle')
const held = ref(false)
const expectHold = ref(false)
const showHud = ref(false)
const hudScore = ref(0)
const hudLives = ref(0)
const hudCombo = ref(0)
const hudThr = ref(0)
const hudTime = ref(0)
const tier = ref(0)
const log = ref<LogEntry[]>([])
const flash = ref<{ text: string; ok: boolean; key: number } | null>(null)
const banner = ref('')
const phaseText = ref('')
const paused = ref(false)
const figProgress = ref(1)

const laneRef = ref<HTMLDivElement>()
const canvasRef = ref<HTMLCanvasElement>()

// ---------- game state (non-reactive) ----------
let T0 = 0 // performance seconds at game time 0; negative game time = lead-in
let pausedAt = 0
let presses: Press[] = []
let curPress: Press | null = null
let demoPress: { down: number; downWall: number } | null = null
let active: Job | null = null
let feedbacks: Feedback[] = []
let notes: Note[] = []
let stripNotes: Note[] = []
let cursor = 0
let lives = 0
let combo = 0
let score = 0
let passed = 0
let sumScore = 0
let finalTime = 0
let tierSeen = 0
let logId = 0
let flashTimer = 0
let bannerTimer = 0
let rafId = 0
let lastFrame = 0
let paletteAge = 0
let round: { plan: RoundPlan; total: number; phaseIdx: number; resolve: (r: RoundResult) => void } | null = null
let track: { total: number; sum: number; count: number; passed: number; phaseText: string; resolve: (r: TrackResult) => void } | null = null
let challenge: { resolve: (r: ChallengeResult) => void; clientId?: string } | null = null

// ---------- canvas ----------
interface Palette { primary: string; muted: string; dim: string; card: string; sub: string; border: string; text: string; font: string }
let pal: Palette = { primary: '#0d9488', muted: '#64748b', dim: '#94a3b8', card: '#ffffff', sub: '#f8fafc', border: '#e2e8f0', text: '#0f172a', font: 'sans-serif' }
let W = 320
let H = 400
let ctx: CanvasRenderingContext2D | null = null
let resizeObserver: ResizeObserver | undefined

const laneHeight = computed(() => (props.compact ? 300 : 420))

function readPalette() {
  const style = getComputedStyle(laneRef.value ?? document.documentElement)
  const get = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback
  pal = {
    primary: get('--primary', pal.primary),
    muted: get('--text-muted', pal.muted),
    dim: get('--text-dim', pal.dim),
    card: get('--bg-card', pal.card),
    sub: get('--bg-card-subtle', pal.sub),
    border: get('--border', pal.border),
    text: get('--text-main', pal.text),
    font: get('--font-sans', pal.font),
  }
}

function resizeCanvas() {
  const canvas = canvasRef.value
  const wrap = laneRef.value
  if (!canvas || !wrap) return
  const dpr = window.devicePixelRatio || 1
  W = Math.max(160, wrap.clientWidth)
  H = laneHeight.value
  canvas.width = Math.round(W * dpr)
  canvas.height = Math.round(H * dpr)
  ctx = canvas.getContext('2d')
  ctx?.setTransform(dpr, 0, 0, dpr, 0, 0)
}

const tierColor = computed(() => (showHud.value && mode.value === 'challenge' ? (TIER_COLORS[tier.value] ?? 'var(--primary)') : 'var(--primary)'))
const gameColor = () => (mode.value === 'challenge' ? (TIER_COLORS[tierIndex(Math.max(0, gameTime()))] ?? pal.primary) : pal.primary)

function roundRect(x: number, y: number, w: number, h: number, r: number) {
  ctx!.beginPath()
  ctx!.roundRect(x, y, w, h, r)
}

const DEMO_NOTES: Note[] = [
  { type: 'hold', t: 1.2, d: 1.1, text: '收紧' },
  { type: 'tap', t: 2.9 },
  { type: 'tap', t: 3.3 },
]

function drawNote(n: Note, t: number, lx: number, lw: number, lineY: number, speed: number, col: string, alpha: number) {
  const c = ctx!
  const end = n.t + (n.d ?? 0)
  if (end - t < -0.6 || n.t - t > LOOKAHEAD + 0.2) return
  const yBot = lineY - (n.t - t) * speed
  const a = n.done ? (n.result?.ok ? 0.35 : 0.2) : alpha
  const bx = lx + 16
  const bw = lw - 32
  c.textAlign = 'center'
  const block = (y: number, h: number, r: number) => {
    c.globalAlpha = a
    c.fillStyle = col
    roundRect(bx, y, bw, h, r)
    c.fill()
    const g = c.createLinearGradient(0, y, 0, y + h)
    g.addColorStop(0, 'rgba(255,255,255,0.38)')
    g.addColorStop(1, 'rgba(255,255,255,0)')
    c.fillStyle = g
    roundRect(bx, y, bw, h, r)
    c.fill()
  }
  if (n.type === 'hold') {
    const yTop = lineY - (end - t) * speed
    c.globalAlpha = a * 0.16
    c.fillStyle = col
    roundRect(bx + 6, yTop, bw - 12, yBot - yTop, 12)
    c.fill()
    block(yBot - 34, 34, 12)
    c.globalAlpha = a
    c.fillStyle = '#fff'
    c.font = `700 15px ${pal.font}`
    c.fillText(ft(n.text ?? ''), lx + lw / 2, yBot - 12)
  } else {
    c.shadowColor = col
    c.shadowBlur = n.done ? 0 : 10
    block(yBot - 38, 38, 19)
    c.shadowBlur = 0
    c.globalAlpha = a
    c.fillStyle = '#fff'
    c.font = `700 16px ${pal.font}`
    c.fillText('快收', lx + lw / 2, yBot - 13)
  }
  c.globalAlpha = 1
}

function drawStrip(t: number, col: string, x: number, top: number, bot: number) {
  const c = ctx!
  const h = bot - top
  const list = mode.value === 'round' || mode.value === 'track' ? stripNotes : mode.value === 'challenge' ? notes : []
  c.fillStyle = pal.sub
  roundRect(x, top, STRIP_W, h, STRIP_W / 2)
  c.fill()
  c.strokeStyle = pal.border
  c.stroke()
  c.save()
  roundRect(x, top, STRIP_W, h, STRIP_W / 2)
  c.clip()
  c.globalAlpha = 0.5
  c.fillStyle = pal.dim
  for (let s = 5; s < STRIP_SPAN; s += 5) c.fillRect(x + 4, bot - (s / STRIP_SPAN) * h, STRIP_W - 8, 1)
  c.globalAlpha = 1
  const k = h / STRIP_SPAN
  for (const n of list) {
    const end = n.t + (n.d ?? 0)
    if (end < t || n.t > t + STRIP_SPAN) continue
    const y0 = bot - (Math.max(n.t, t) - t) * k
    c.fillStyle = col
    if (n.type === 'hold') {
      const y1 = bot - (Math.min(end, t + STRIP_SPAN) - t) * k
      c.globalAlpha = n.done ? 0.35 : 0.95
      roundRect(x + 3, y1, STRIP_W - 6, Math.max(3, y0 - y1), 3)
      c.fill()
    } else {
      c.globalAlpha = n.done ? 0.35 : 0.95
      c.beginPath()
      c.arc(x + STRIP_W / 2, y0, 2.6, 0, Math.PI * 2)
      c.fill()
    }
  }
  c.globalAlpha = 1
  c.restore()
  c.strokeStyle = col
  c.lineWidth = 2
  c.shadowColor = col
  c.shadowBlur = 6
  c.beginPath()
  c.moveTo(x - 3, bot)
  c.lineTo(x + STRIP_W + 3, bot)
  c.stroke()
  c.shadowBlur = 0
  c.lineWidth = 1
  c.fillStyle = pal.dim
  c.textAlign = 'right'
  c.font = `600 10px ${pal.font}`
  c.fillText('未来 30s', x + STRIP_W, top - 8)
  c.textAlign = 'center'
}

function draw(t: number) {
  if (!ctx) return
  const c = ctx
  const col = gameColor()
  const stripX = W - STRIP_R - STRIP_W
  const stripTop = 30
  const stripBot = H - 14
  const lw = Math.max(140, Math.min(300, W - 2 * (STRIP_W + STRIP_R + 14)))
  const lx = (W - lw) / 2
  const laneTop = 12
  const laneBot = H - 12
  const lineY = H - 58
  const speed = lineY / LOOKAHEAD
  const idle = mode.value === 'idle' && !finalTime
  c.clearRect(0, 0, W, H)

  // stage backdrop
  const bg = c.createLinearGradient(0, 0, 0, H)
  bg.addColorStop(0, pal.card)
  bg.addColorStop(1, pal.sub)
  c.fillStyle = bg
  roundRect(0, 0, W, H, 14)
  c.fill()
  c.save()
  roundRect(0, 0, W, H, 14)
  c.clip()
  const glow = c.createRadialGradient(W / 2, lineY, 10, W / 2, lineY, Math.max(W, H) * 0.7)
  glow.addColorStop(0, col)
  glow.addColorStop(1, 'rgba(0,0,0,0)')
  c.globalAlpha = held.value ? 0.2 : 0.1
  c.fillStyle = glow
  c.fillRect(0, 0, W, H)
  c.globalAlpha = 1
  c.restore()

  // lane
  const lane = c.createLinearGradient(0, laneTop, 0, laneBot)
  lane.addColorStop(0, pal.card)
  lane.addColorStop(1, pal.sub)
  c.fillStyle = lane
  roundRect(lx, laneTop, lw, laneBot - laneTop, 16)
  c.fill()
  c.save()
  roundRect(lx, laneTop, lw, laneBot - laneTop, 16)
  c.clip()
  const tint = c.createLinearGradient(0, laneTop, 0, laneBot)
  tint.addColorStop(0, 'rgba(0,0,0,0)')
  tint.addColorStop(1, col)
  c.globalAlpha = 0.14
  c.fillStyle = tint
  c.fillRect(lx, laneTop, lw, laneBot - laneTop)
  // beat ticks scroll with the clock
  c.globalAlpha = 0.5
  c.fillStyle = pal.dim
  const step = 0.5 * speed
  const off = ((t * speed) % step + step) % step
  for (let y = lineY + off; y > laneTop; y -= step) c.fillRect(lx + 10, y, 6, 1)
  for (let y = lineY + off; y > laneTop; y -= step) c.fillRect(lx + lw - 16, y, 6, 1)
  c.globalAlpha = 1

  // hit zone
  const zone = c.createLinearGradient(0, lineY - 44, 0, lineY + 26)
  zone.addColorStop(0, 'rgba(0,0,0,0)')
  zone.addColorStop(0.65, col)
  zone.addColorStop(1, 'rgba(0,0,0,0)')
  c.globalAlpha = held.value ? 0.38 : 0.2
  c.fillStyle = zone
  c.fillRect(lx, lineY - 44, lw, 70)
  c.globalAlpha = 1

  if (idle) {
    if (!props.noPractice) {
      const dt = reducedMotion.matches ? 0.4 : (performance.now() / 1000) % 6 - 1.5
      for (const n of DEMO_NOTES) drawNote(n, dt, lx, lw, lineY, speed, col, 0.28)
    }
  } else {
    for (const n of notes) drawNote(n, t, lx, lw, lineY, speed, col, 1)
  }
  c.restore()

  // lane rails
  c.strokeStyle = col
  c.globalAlpha = 0.45
  c.lineWidth = 1.5
  roundRect(lx, laneTop, lw, laneBot - laneTop, 16)
  c.stroke()
  c.globalAlpha = 1
  c.lineWidth = 1

  // judge line
  c.save()
  c.strokeStyle = col
  c.lineWidth = held.value ? 4 : 3
  c.lineCap = 'round'
  c.shadowColor = col
  c.shadowBlur = held.value ? 22 : 12
  c.beginPath()
  c.moveTo(lx + 6, lineY)
  c.lineTo(lx + lw - 6, lineY)
  c.stroke()
  c.restore()

  c.textAlign = 'center'
  for (const f of feedbacks) {
    const age = t - f.born
    if (age < 0 || age > 0.9) continue
    c.globalAlpha = 1 - age / 0.9
    c.fillStyle = f.ok ? '#10b981' : BAD_COLOR
    c.font = `800 24px ${pal.font}`
    c.fillText(`${f.text}${f.ok ? ' ✓' : ' ✗'}`, lx + lw / 2, lineY - 62 - (reducedMotion.matches ? 0 : age * 50))
    c.globalAlpha = 1
  }

  if (mode.value !== 'idle' && t < 0) {
    c.fillStyle = pal.text
    c.font = `800 ${mode.value === 'challenge' ? 64 : 28}px ${pal.font}`
    c.fillText(mode.value === 'challenge' ? String(Math.ceil(-t)) : '准备', lx + lw / 2, H * 0.4)
  }

  drawStrip(mode.value === 'idle' ? 0 : t, col, stripX, stripTop, stripBot)
}

// ---------- clock / input ----------
const nowSec = () => performance.now() / 1000
function gameTime(): number {
  if (mode.value === 'idle') return 0
  return (paused.value ? pausedAt : nowSec()) - T0
}
// event.timeStamp shares performance.now()'s base; fall back if a browser disagrees.
function stampSec(ts: number): number {
  const now = performance.now()
  return (Math.abs(ts - now) > 5000 ? now : ts) / 1000
}

function press(ts: number) {
  if (props.disabled || paused.value || held.value) return
  if (props.noPractice && mode.value === 'idle') return
  held.value = true
  if (mode.value !== 'idle') {
    curPress = { down: stampSec(ts) - T0, up: null }
    presses.push(curPress)
  } else {
    const dt = reducedMotion.matches ? 0.4 : (performance.now() / 1000) % 6 - 1.5
    demoPress = { down: dt, downWall: performance.now() / 1000 }
  }
}

function release(ts: number) {
  if (!held.value) return
  held.value = false
  if (curPress) {
    curPress.up = stampSec(ts) - T0
    curPress = null
  } else if (demoPress && !props.noPractice && mode.value === 'idle') {
    const elapsed = Math.max(0, performance.now() / 1000 - demoPress.downWall)
    const p: Press = { down: demoPress.down, up: demoPress.down + elapsed }
    const c = cfg.value
    let bestNote: Note | null = null
    let bestDist = Infinity
    for (const n of DEMO_NOTES) {
      const dist = Math.abs(p.down - n.t)
      if (dist < bestDist) {
        bestDist = dist
        bestNote = n
      }
    }
    let scored = 0
    let label = '练习'
    if (bestNote) {
      label = bestNote.type === 'hold' ? '长按' : '点按'
      const r = bestNote.type === 'hold'
        ? judgeHold(bestNote, [{ ...p }], p.up ?? p.down, c)
        : judgeTap(bestNote, [{ ...p }], p.up ?? p.down, c)
      scored = Math.round(r.score)
    }
    const ok = scored >= c.pass_score
    showFlash(`${label} ${scored} 分${ok ? ' ✓' : ''}`, ok, 1200)
    log.value = [
      { id: ++logId, ok, text: `试练${label} ${scored} / ${c.pass_score}${ok ? ' ✓' : ' ✗'}` },
      ...log.value,
    ].slice(0, 4)
    demoPress = null
  }
}

function isEditable(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || !el.tagName) return false
  return el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)
}

function onKeyDown(e: KeyboardEvent) {
  if (e.code !== 'Space' || e.ctrlKey || e.metaKey || e.altKey || isEditable(e.target) || props.disabled) return
  e.preventDefault()
  if (!e.repeat) press(e.timeStamp)
}

function onKeyUp(e: KeyboardEvent) {
  if (e.code !== 'Space' || isEditable(e.target)) return
  e.preventDefault()
  release(e.timeStamp)
}

const releaseNow = () => release(performance.now())
function onVisibility() {
  if (document.hidden) releaseNow()
}

function onPadDown(e: PointerEvent) {
  e.preventDefault()
  if (props.disabled) return
  if (props.noPractice && mode.value === 'idle') {
    emit('start')
    return
  }
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  press(e.timeStamp)
}
const onPadUp = (e: PointerEvent) => release(e.timeStamp)

// ---------- flow helpers ----------
function beginPlay(next: Mode, lead: number) {
  abortActive()
  presses = []
  curPress = null
  feedbacks = []
  notes = []
  stripNotes = []
  paused.value = false
  T0 = nowSec() + lead
  mode.value = next
  if (held.value) {
    curPress = { down: nowSec() - T0, up: null }
    presses.push(curPress)
  }
}

function abortActive() {
  const job = active
  active = null
  round = null
  track = null
  challenge = null
  mode.value = 'idle'
  expectHold.value = false
  phaseText.value = ''
  job?.reject(new Error('cancelled'))
}

function endPlay() {
  active = null
  round = null
  track = null
  challenge = null
  mode.value = 'idle'
  expectHold.value = false
  curPress = null
  notes = []
  stripNotes = []
  feedbacks = []
  finalTime = 0
  phaseText.value = ''
}

function showFlash(text: string, ok: boolean, ms: number) {
  window.clearTimeout(flashTimer)
  flash.value = { text, ok, key: Date.now() }
  flashTimer = window.setTimeout(() => { flash.value = null }, ms)
}

// ---------- fixed round ----------
function playRound(plan: RoundPlan, upcoming: RoundPlan[] = []): Promise<RoundResult> {
  return new Promise<RoundResult>((resolve, reject) => {
    beginPlay('round', ROUND_LEAD)
    window.clearTimeout(flashTimer)
    flash.value = null
    showHud.value = false
    let at = 0
    for (const p of plan.phases) {
      if (p.kind === 'hold') notes.push({ type: 'hold', t: at, d: p.seconds, text: p.label })
      at += p.seconds
    }
    const total = at
    for (const next of upcoming) {
      at += ROUND_LEAD
      for (const p of next.phases) {
        if (p.kind === 'hold') stripNotes.push({ type: 'hold', t: at, d: p.seconds })
        at += p.seconds
      }
    }
    stripNotes.unshift(...notes)
    round = { plan, total, phaseIdx: -2, resolve }
    active = { reject }
  })
}

function stepRound(t: number) {
  const r = round!
  let idx = -1
  let start = 0
  if (t >= 0) {
    idx = r.plan.phases.length
    for (let i = 0; i < r.plan.phases.length; i++) {
      const seconds = r.plan.phases[i]?.seconds ?? 0
      if (t < start + seconds) { idx = i; break }
      start += seconds
    }
  }
  const phase = r.plan.phases[idx]
  expectHold.value = phase?.kind === 'hold'
  if (idx !== r.phaseIdx) {
    r.phaseIdx = idx
    phaseText.value = phase ? ft(phase.label) : ''
    emit('phase', {
      kind: phase ? phase.kind : 'idle',
      label: phase ? ft(phase.label) : '',
      progress: Math.min(1, Math.max(0, t / r.total)),
    })
  }
  if (t < r.total + 0.2) return
  const done = r
  const result = Math.round(scoreRound(done.plan, presses, cfg.value) * 10) / 10
  const ok = result >= cfg.value.pass_score
  endPlay()
  emit('phase', { kind: 'idle', label: '', progress: 1 })
  showFlash(ok ? `${result} ✓` : `${result} ✗ 需要重试`, ok, 2200)
  done.resolve({ score: result, passed: ok, passScore: cfg.value.pass_score })
}

function playTrack(chartNotes: Note[], totalSeconds: number): Promise<TrackResult> {
  return new Promise<TrackResult>((resolve, reject) => {
    beginPlay('track', ROUND_LEAD)
    window.clearTimeout(flashTimer)
    flash.value = null
    showHud.value = false
    notes = chartNotes.map((n) => ({ ...n, done: false, result: undefined }))
    stripNotes = notes.slice()
    log.value = []
    track = { total: totalSeconds, sum: 0, count: notes.length, passed: 0, phaseText: '', resolve }
    active = { reject }
  })
}

function stepTrack(t: number) {
  const tr = track!
  const c = cfg.value
  let curLabel = ''
  let holding = false
  const lastIdx = notes.length - 1
  for (let i = 0; i < notes.length; i++) {
    const n = notes[i]!
    const end = n.t + (n.d ?? 0)
    if (n.type === 'hold' && t >= n.t && t < end) {
      holding = true
      curLabel = n.text || '收紧'
    } else if (n.type === 'tap' && Math.abs(t - n.t) <= 0.25) {
      curLabel = n.text || '快点'
    }
    const isLastReleased = i === lastIdx && n.type === 'hold' && !held.value && t >= end - 0.15 && presses.some((p) => p.up !== null && p.up >= end - 0.28)
    const settleAt = isLastReleased ? t : (n.type === 'hold' ? end + 0.3 : n.t + 0.25)
    if (!n.done && t >= settleAt) {
      n.done = true
      const r = n.type === 'hold' ? judgeHold(n, presses, t, c) : judgeTap(n, presses, t, c)
      const ok = r.score >= c.pass_score
      tr.sum += r.score
      if (ok) tr.passed++
      n.result = { ok, score: r.score }
      feedbacks.push({ text: String(Math.round(r.score)), ok, born: t })
      log.value = [
        { id: ++logId, ok, text: `${n.t.toFixed(1)}s ${n.type === 'hold' ? '长按' : '点按'} ${Math.round(r.score)} / ${c.pass_score}${ok ? ' ✓' : ' ✗'}` },
        ...log.value,
      ].slice(0, 4)
      emit('note', { type: n.type, score: r.score, threshold: c.pass_score, ok, points: 0 })
    }
  }
  expectHold.value = holding
  if (curLabel !== tr.phaseText) {
    tr.phaseText = curLabel
    phaseText.value = curLabel ? ft(curLabel) : ''
    emit('phase', {
      kind: holding ? 'hold' : 'release',
      label: curLabel ? ft(curLabel) : '',
      progress: Math.min(1, Math.max(0, t / Math.max(1, tr.total))),
    })
  }
  if (!notes.every((n) => n.done)) return
  const avgScore = tr.count ? Math.round((tr.sum / tr.count) * 10) / 10 : 0
  const done = tr
  endPlay()
  emit('phase', { kind: 'idle', label: '', progress: 1 })
  showFlash(`均分 ${avgScore}`, avgScore >= 80, 2200)
  done.resolve({ avgScore, passedNotes: done.passed, totalNotes: done.count })
}

// ---------- endless challenge ----------
function startChallenge(clientId?: string): Promise<ChallengeResult> {
  return new Promise<ChallengeResult>((resolve, reject) => {
    beginPlay('challenge', CHALLENGE_LEAD)
    const c = cfg.value
    window.clearTimeout(flashTimer)
    window.clearTimeout(bannerTimer)
    flash.value = null
    banner.value = ''
    score = 0
    combo = 0
    passed = 0
    sumScore = 0
    finalTime = 0
    tierSeen = 0
    tier.value = 0
    lives = c.challenge.lives
    cursor = 1.0
    log.value = []
    hudScore.value = 0
    hudLives.value = lives
    hudCombo.value = 0
    hudThr.value = threshold(0, c)
    hudTime.value = 0
    showHud.value = true
    extendChart(STRIP_SPAN)
    challenge = { resolve, clientId }
    active = { reject }
  })
}

function extendChart(upTo: number) {
  const g = generateNotes(cursor, upTo, cfg.value, Math.random)
  notes.push(...g.notes)
  cursor = g.cursor
}

function settle(n: Note, t: number) {
  const c = cfg.value
  n.done = true
  const r = n.type === 'hold' ? judgeHold(n, presses, t, c) : judgeTap(n, presses, t, c)
  const thr = threshold(n.t, c)
  const ok = r.score >= thr
  let gained = 0
  if (ok) {
    combo++
    passed++
    sumScore += r.score
    gained = notePoints(n.type, n.d ?? 0, r.score, combo, n.t, c)
    score += gained
  } else {
    combo = 0
    lives--
  }
  n.result = { ok, score: r.score }
  feedbacks.push({ text: String(Math.round(r.score)), ok, born: t })
  log.value = [
    { id: ++logId, ok, text: `${n.t.toFixed(1)}s ${n.type === 'hold' ? '长按' : '点按'} ${r.score.toFixed(0)} / ${thr.toFixed(0)} ${ok ? `✓ +${gained}` : '✗'}` },
    ...log.value,
  ].slice(0, 4)
  emit('note', { type: n.type, score: r.score, threshold: thr, ok, points: gained })
}

function finishChallenge(t: number) {
  const job = challenge
  if (!job) return
  const tNow = Math.max(0, t)
  finalTime = tNow
  const result: ChallengeResult = {
    score,
    durationMs: Math.round(tNow * 1000),
    passedNotes: passed,
    avgScore: passed ? Math.round((sumScore / passed) * 10) / 10 : 0,
    tier: tierIndex(tNow),
    clientId: job.clientId || newClientId(),
  }
  hudScore.value = score
  hudLives.value = Math.max(0, lives)
  endPlay()
  showFlash(`挑战结束 · ${score} 分`, true, 3000)
  job.resolve(result)
}

function newClientId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}-${Math.random().toString(16).slice(2)}`
}

function stepChallenge(t: number) {
  extendChart(t + STRIP_SPAN)
  let exp = false
  for (const n of notes) {
    if (n.done) continue
    const end = n.type === 'hold' ? n.t + (n.d ?? 0) : n.t
    if (t > end + (n.type === 'hold' ? 0.45 : 0.3)) {
      settle(n, t)
      if (lives <= 0) {
        finishChallenge(t)
        return
      }
    } else if (t >= n.t - 0.1 && t <= end + (n.type === 'hold' ? 0.1 : 0.15)) {
      exp = true
    }
  }
  expectHold.value = exp

  const ti = tierIndex(Math.max(0, t))
  tier.value = ti
  if (ti > tierSeen) {
    tierSeen = ti
    banner.value = `晋级 · ${ft(TIER_NAMES[ti] ?? '')}`
    window.clearTimeout(bannerTimer)
    bannerTimer = window.setTimeout(() => { banner.value = '' }, 2000)
    emit('tier', ti)
  }
  hudScore.value = score
  hudLives.value = lives
  hudCombo.value = combo
  hudThr.value = threshold(Math.max(0, t), cfg.value)
  hudTime.value = Math.max(0, t)

  while (notes[0]?.done && notes[0].t < t - 5) notes.shift()
  while (presses.length > 40 && (presses[0]?.up ?? Infinity) < t - 8) presses.shift()
}

// ---------- public control ----------
function pause() {
  if (mode.value === 'idle' || paused.value) return
  releaseNow()
  paused.value = true
  pausedAt = nowSec()
}

function resume() {
  if (!paused.value) return
  T0 += nowSec() - pausedAt
  paused.value = false
}

function cancel(finish = false) {
  if (finish && mode.value === 'challenge') {
    const t = gameTime()
    paused.value = false
    finishChallenge(t)
    return
  }
  paused.value = false
  abortActive()
}

const giveUp = () => cancel(true)

// ---------- frame loop ----------
function loop(ts: number) {
  rafId = requestAnimationFrame(loop)
  const dt = Math.min(0.1, Math.max(0, (ts - lastFrame) / 1000))
  lastFrame = ts

  const target = held.value ? 0.45 : 1
  const next = reducedMotion.matches ? target : figProgress.value + (target - figProgress.value) * (1 - Math.exp(-dt * 14))
  figProgress.value = Math.abs(next - target) < 0.002 ? target : Math.round(next * 1000) / 1000

  if (++paletteAge > 45) {
    paletteAge = 0
    readPalette()
  }
  if (mode.value !== 'idle' && !paused.value) {
    const t = gameTime()
    if (mode.value === 'round' && round) stepRound(t)
    else if (mode.value === 'track' && track) stepTrack(t)
    else if (mode.value === 'challenge' && challenge) stepChallenge(t)
  }
  draw(mode.value === 'idle' ? finalTime : gameTime())
}

onMounted(() => {
  readPalette()
  resizeCanvas()
  resizeObserver = new ResizeObserver(resizeCanvas)
  if (laneRef.value) resizeObserver.observe(laneRef.value)
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('keyup', onKeyUp)
  window.addEventListener('blur', releaseNow)
  document.addEventListener('visibilitychange', onVisibility)
  lastFrame = performance.now()
  rafId = requestAnimationFrame(loop)
})

onBeforeUnmount(() => {
  cancelAnimationFrame(rafId)
  resizeObserver?.disconnect()
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('keyup', onKeyUp)
  window.removeEventListener('blur', releaseNow)
  document.removeEventListener('visibilitychange', onVisibility)
  window.clearTimeout(flashTimer)
  window.clearTimeout(bannerTimer)
  releaseNow()
  abortActive()
})

watch(laneHeight, resizeCanvas)
watch(() => props.disabled, (v) => { if (v) releaseNow() })

// ---------- template helpers ----------
const phaseLabel = computed(() => {
  if ((mode.value === 'round' || mode.value === 'track') && phaseText.value) return phaseText.value
  return held.value ? ft('收紧') : '放松'
})
const hintText = computed(() => {
  if (mode.value === 'round' || mode.value === 'track') return '跟着音符收紧、放松，中途留意短按提示'
  if (mode.value === 'challenge') return TIER_HINTS[tier.value]
  if (props.noPractice) return `点击下方「${props.startLabel}」直接开局`
  return '按住空格 / 点击下方按钮练习手感'
})
const padActive = computed(() => held.value || expectHold.value)
const padLabel = computed(() => {
  if (mode.value === 'idle') {
    if (props.noPractice) return props.startLabel
    return held.value ? ft('收紧提拉') : '按住练习'
  }
  return padActive.value ? ft('收紧提拉') : '放松'
})
const simpleCircleScale = computed(() => 0.56 + 0.44 * figProgress.value)
const elapsedText = computed(() => `${hudTime.value.toFixed(1)}s`)

defineExpose({ playRound, playTrack, startChallenge, pause, resume, cancel, giveUp })
</script>

<template>
  <div class="rg" :class="{ 'rg-compact': compact, 'rg-disabled': disabled }" :style="{ '--rg-col': tierColor }">
    <section v-if="showFigure" class="rg-card rg-figure" aria-label="动作示意">
      <div class="rg-fig-svg" :style="{ color: tierColor }">
        <PelvicMotion v-if="!preferences.hideTigang" :progress="figProgress" :lift-end="45" :relax-end="85" />
        <svg v-else class="rg-simple-fig" viewBox="0 0 120 120" aria-hidden="true">
          <circle cx="60" cy="60" r="46" fill="none" stroke="currentColor" stroke-width="2" opacity="0.2" />
          <circle
            cx="60"
            cy="60"
            r="36"
            fill="currentColor"
            :opacity="held ? 0.24 : 0.1"
            :style="{ transform: `scale(${simpleCircleScale})`, transformOrigin: '60px 60px' }"
          />
          <circle
            cx="60"
            cy="60"
            r="18"
            fill="currentColor"
            :opacity="held ? 0.85 : 0.45"
            :style="{ transform: `scale(${0.8 + (1 - figProgress) * 0.55})`, transformOrigin: '60px 60px' }"
          />
        </svg>
      </div>
      <div class="rg-fig-text">
        <div class="rg-phase" :class="{ on: held }">{{ phaseLabel }}</div>
        <div v-if="showHud" class="rg-tier"><i class="rg-dot" />{{ ft(TIER_NAMES[tier] ?? '') }}</div>
        <p class="rg-hint">{{ hintText }}</p>
      </div>
    </section>

    <section class="rg-card rg-play" aria-label="节奏判定区">
      <div v-if="showHud" class="rg-hud">
        <div><small>得分</small><b>{{ hudScore }}</b></div>
        <div><small>生命</small><b class="rg-lives">{{ '♥'.repeat(Math.max(0, hudLives)) || '–' }}</b></div>
        <div><small>连击</small><b>{{ hudCombo }}</b></div>
        <div><small>门槛</small><b>{{ hudThr.toFixed(0) }}</b></div>
        <div><small>用时</small><b>{{ elapsedText }}</b></div>
      </div>

      <div ref="laneRef" class="rg-lane" :style="{ height: laneHeight + 'px' }">
        <canvas ref="canvasRef" :style="{ height: laneHeight + 'px' }" />
        <div v-if="banner" class="rg-banner">{{ banner }}</div>
        <div v-if="mode === 'idle' && !flash" class="rg-idle"><span>{{ hintText }}</span></div>
        <div v-if="flash" :key="flash.key" class="rg-flash" :class="flash.ok ? 'ok' : 'bad'">{{ flash.text }}</div>
        <div v-if="paused" class="rg-paused">已暂停</div>
      </div>

      <ul v-if="log.length" class="rg-log">
        <li v-for="item in log" :key="item.id" :class="item.ok ? 'ok' : 'bad'">{{ item.text }}</li>
      </ul>

      <button
        type="button"
        class="rg-pad"
        :class="{ down: held, expect: padActive, idle: mode === 'idle' }"
        :disabled="disabled"
        aria-label="按住收紧，松开放松"
        @pointerdown="onPadDown"
        @pointerup="onPadUp"
        @pointercancel="onPadUp"
        @lostpointercapture="onPadUp"
        @contextmenu.prevent
      >
        {{ padLabel }}
      </button>
    </section>
  </div>
</template>

<style scoped>
.rg {
  --rg-col: var(--primary);
  display: flex;
  gap: 16px;
  align-items: stretch;
  width: 100%;
}

.rg-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  padding: 16px;
  min-width: 0;
}

.rg-figure {
  flex: 0 0 240px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  text-align: center;
  background: linear-gradient(180deg, var(--primary-light), var(--bg-card) 62%);
  border-color: var(--primary-border);
}

.rg-fig-svg {
  width: 100%;
  transition: color 0.4s;
}
.rg-simple-fig {
  display: block;
  width: 120px;
  height: 120px;
  margin: 0 auto;
}

.rg-fig-svg :deep(.pelvis) {
  width: min(160px, 100%);
}

.rg-fig-text {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}

.rg-phase {
  font-size: 32px;
  font-weight: 800;
  letter-spacing: 0.1em;
  color: var(--text-muted);
  transition: color 0.15s;
}

.rg-phase.on {
  color: var(--rg-col);
  text-shadow: 0 0 18px var(--primary-border);
}

.rg-tier {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 12px;
  font-size: 13px;
  font-weight: 700;
  color: var(--rg-col);
  background: var(--bg-card-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
}

.rg-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--rg-col);
}

.rg-hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-muted);
}

.rg-play {
  flex: 1 1 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.rg-hud {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 6px;
}

.rg-hud > div {
  padding: 4px 8px;
  background: var(--bg-card-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  text-align: center;
}

.rg-hud small {
  display: block;
  font-size: 11px;
  color: var(--text-muted);
}

.rg-hud b {
  font-size: 15px;
  font-variant-numeric: tabular-nums;
  color: var(--text-main);
}

.rg-lives {
  color: #ef4444 !important;
  letter-spacing: 1px;
}

.rg-lane {
  position: relative;
  width: 100%;
  overflow: hidden;
  border: 1px solid var(--primary-border);
  border-radius: var(--radius-lg);
  box-shadow: inset 0 0 40px var(--primary-light);
}

.rg-lane canvas {
  display: block;
  width: 100%;
}

.rg-idle,
.rg-paused {
  position: absolute;
  left: 0;
  right: 0;
  top: 30%;
  padding: 0 24px;
  text-align: center;
  pointer-events: none;
}

.rg-idle span {
  display: inline-block;
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 600;
  color: var(--primary);
  background: var(--glass-bg);
  border: 1px solid var(--primary-border);
  border-radius: var(--radius-pill);
  box-shadow: var(--shadow-card);
}

.rg-paused {
  top: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 700;
  color: var(--text-main);
  background: var(--glass-bg);
}

.rg-flash {
  position: absolute;
  left: 0;
  right: 0;
  top: 26%;
  width: max-content;
  max-width: 90%;
  margin: 0 auto;
  padding: 6px 22px;
  text-align: center;
  font-size: 30px;
  font-weight: 800;
  pointer-events: none;
  background: var(--glass-bg);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-pill);
  box-shadow: var(--shadow-card);
}

.rg-flash.ok {
  color: var(--emerald);
}

.rg-flash.bad {
  color: #ef4444;
}

.rg-banner {
  position: absolute;
  top: 14px;
  left: 50%;
  transform: translateX(-50%);
  padding: 4px 16px;
  font-size: 14px;
  font-weight: 700;
  color: #fff;
  background: var(--rg-col);
  border-radius: var(--radius-pill);
  box-shadow: var(--shadow-card);
  white-space: nowrap;
  pointer-events: none;
}

@media (prefers-reduced-motion: no-preference) {
  .rg-flash {
    animation: rg-pop 0.35s ease-out;
  }

  .rg-banner {
    animation: rg-drop 0.35s ease-out;
  }
}

@keyframes rg-pop {
  from { transform: scale(0.7); opacity: 0; }
  to { transform: scale(1); opacity: 1; }
}

@keyframes rg-drop {
  from { transform: translate(-50%, -12px); opacity: 0; }
  to { transform: translate(-50%, 0); opacity: 1; }
}

.rg-log {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.rg-log li {
  color: var(--text-muted);
}

.rg-log li.ok {
  color: var(--emerald);
}

.rg-log li.bad {
  color: #ef4444;
}

.rg-pad {
  width: 100%;
  min-height: 68px;
  padding: 14px;
  font: inherit;
  font-size: 20px;
  font-weight: 800;
  letter-spacing: 0.12em;
  color: var(--primary);
  background: var(--bg-card);
  border: 2px solid var(--primary);
  border-radius: var(--radius-pill);
  box-shadow: 0 6px 0 var(--primary-border), var(--shadow-card);
  cursor: pointer;
  user-select: none;
  -webkit-user-select: none;
  -webkit-touch-callout: none;
  touch-action: none;
  transition: background 0.12s, color 0.12s, transform 0.08s, box-shadow 0.08s;
}

.rg-pad.expect {
  color: #fff;
  background: linear-gradient(180deg, var(--rg-col), var(--primary-hover));
  border-color: transparent;
  box-shadow: 0 6px 0 var(--primary-active), var(--glow-primary);
}

.rg-pad.down {
  color: #fff;
  background: linear-gradient(180deg, var(--primary-hover), var(--rg-col));
  border-color: transparent;
  transform: translateY(5px);
  box-shadow: 0 1px 0 var(--primary-active), var(--glow-primary);
}

.rg-pad:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.rg-compact .rg-card {
  padding: 12px;
}

.rg-compact .rg-figure {
  flex-basis: 190px;
}

.rg-compact .rg-pad {
  min-height: 60px;
  font-size: 18px;
}

@media (max-width: 640px) {
  .rg {
    flex-direction: column;
  }

  .rg-figure {
    flex: 0 0 auto;
    flex-direction: row;
    justify-content: space-around;
    gap: 12px;
  }

  .rg-fig-svg {
    width: auto;
    flex: 0 0 96px;
  }

  .rg-fig-svg :deep(.pelvis) {
    width: 96px;
  }

  .rg-hud {
    gap: 4px;
  }

  .rg-hud > div {
    padding: 4px;
  }
}
</style>
