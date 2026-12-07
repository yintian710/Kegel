import { telemetry, type TelemetryEventInput, type TelemetryKind } from '../api'

// 前端埋点：采集页面进出、鼠标移动（节流采样）、操作行为、可见性/焦点变化，批量上报后端供风控分析。
// 设计上刻意轻量：内存缓冲 + 定时批量 flush，页面隐藏/卸载时用 sendBeacon 兜底，避免影响交互。

interface QueuedEvent extends TelemetryEventInput {
  ts: number
}

const FLUSH_INTERVAL_MS = 15_000      // 定时批量上报间隔
const POINTER_SAMPLE_MS = 500         // 鼠标移动采样最小间隔（节流）
const MAX_BUFFER = 300                 // 缓冲上限，超出丢弃最旧的，防止内存膨胀
const MAX_BATCH = 200                  // 单批上报上限（与后端一致）

const queue: QueuedEvent[] = []
let timer: number | undefined
let pointerLast = 0
let started = false
let currentPath = typeof location !== 'undefined' ? location.pathname : ''

function push(kind: TelemetryKind, event: string, detail?: TelemetryEventInput['detail']): void {
  const item: QueuedEvent = { kind, event, path: currentPath, detail: detail ?? null, ts: Date.now() }
  queue.push(item)
  if (queue.length > MAX_BUFFER) queue.splice(0, queue.length - MAX_BUFFER)
}

/** 手动记录一条操作行为事件（供各页面调用）。 */
export function trackAction(event: string, detail?: TelemetryEventInput['detail']): void {
  push('action', event, detail)
}

/** 更新当前路由路径（由 router.afterEach 调用），并记录一次页面浏览。 */
export function trackRoute(path: string, from?: string): void {
  currentPath = path
  push('enter', 'page_view', { from: from ?? null, title: document.title })
}

function flush(useBeacon = false): void {
  if (!queue.length) return
  const batch = queue.splice(0, MAX_BATCH)
  // 剩余仍留在缓冲，下次继续。
  const payload = JSON.stringify({ events: batch })
  if (useBeacon && typeof navigator !== 'undefined' && navigator.sendBeacon) {
    const base = (import.meta.env.VITE_API_BASE || '/api').replace(/\/$/, '')
    const blob = new Blob([payload], { type: 'application/json' })
    if (navigator.sendBeacon(`${base}/telemetry/events`, blob)) return
  }
  telemetry.report(batch).catch(() => {
    // 上报失败不打扰用户；把事件放回缓冲（不超过上限）等待下次重试。
    queue.unshift(...batch.slice(0, Math.max(0, MAX_BUFFER - queue.length)))
  })
  if (queue.length) scheduleFlush()
}

function scheduleFlush(): void {
  if (timer) return
  timer = window.setTimeout(() => {
    timer = undefined
    flush()
  }, FLUSH_INTERVAL_MS)
}

function onPointerMove(e: PointerEvent): void {
  const now = Date.now()
  if (now - pointerLast < POINTER_SAMPLE_MS) return
  pointerLast = now
  push('pointer', 'pointer_move', {
    x: Math.round(e.clientX),
    y: Math.round(e.clientY),
    button: e.buttons,
  })
}

function onVisibilityChange(): void {
  push('visibility', document.visibilityState === 'hidden' ? 'hidden' : 'visible', null)
  if (document.visibilityState === 'hidden') flush(true)  // 切后台立即上报，避免丢数据
}

function onFocus(): void { push('visibility', 'focus', null) }
function onBlur(): void { push('visibility', 'blur', null) }

/** 在应用启动时调用一次，注册全局监听与定时上报。幂等。 */
export function startTelemetry(): void {
  if (started || typeof window === 'undefined') return
  started = true

  document.addEventListener('pointermove', onPointerMove, { passive: true })
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('focus', onFocus)
  window.addEventListener('blur', onBlur)

  // 进入站点（首次加载）记录一次，含来源页面。
  push('enter', 'site_enter', {
    referrer: document.referrer || null,
    title: document.title,
  })
  scheduleFlush()

  // 离开站点：卸载前用 sendBeacon 上报。
  window.addEventListener('pagehide', () => {
    push('leave', 'site_leave', { duration_ms: performance.now() })
    flush(true)
  })
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flush(true)
  })
}
