<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { claim, loginUrl, rhythm as rhythmApi, session as sessionApi, status as getStatus, visit, type CheckinEntry, type Session, type StatusData } from '../api'
import { useBodyAttributes } from '../composables/useBodyAttributes'
import ActionGuide from '../components/ActionGuide.vue'
import PelvicMotion from '../components/PelvicMotion.vue'
import RhythmGame from '../components/RhythmGame.vue'
import { DEFAULT_RHYTHM_CONFIG, buildPracticeChart, normalizeRhythmConfig, type Note, type RhythmConfig, type RhythmNoteEvent, type TrackResult } from '../composables/rhythmScoring'
import { ft, preferences, playFeedbackSound, preferenceQuery, triggerHaptic } from '../composables/usePreferences'
import { useIdentity } from '../composables/useIdentity'
import { readPracticePreferences } from '../composables/useLocalPractice'
import { trackAction } from '../composables/useTelemetry'

useBodyAttributes({ class: 'stage-wrap', data: { step: '0' } })

type CompletionKind = 'server' | 'anonymous' | 'review' | 'closed' | null
const identity = useIdentity()
const started = ref(false)
const busy = ref(false)
const polling = ref(false)
const statusData = ref<StatusData | null>(null)
const activeSession = ref<Session | null>(null)
const entry = ref<CheckinEntry | null>(null)
const step = ref(0)
const readyAt = ref(0)
const expiresAt = ref(0)
const showResult = ref(false)
const completionKind = ref<CompletionKind>(null)
const anonNoticeShown = ref(false)
const notOpenNoticeShown = ref(false)
const notice = ref('')
const footerError = ref('')
const now = ref(Date.now())
const promptText = ref<string | null>(null)
const contentEl = ref<HTMLElement | null>(null)
let noticeTimer: number | undefined
let timer: number | undefined
let pollTimer: number | undefined
let rafId: number | undefined
let unmounted = false

// ---- 节奏模式：三次手动打卡各为一轮 3 秒收紧 + 2 秒放松 ----
const MODE_KEY = 'kegel_home_mode'
const rhythmOn = ref(readMode() === 'rhythm')
const rhythmConfig = ref<RhythmConfig>(DEFAULT_RHYTHM_CONFIG)
const rhythmRef = ref<{ playTrack: (notes: Note[], totalSeconds: number) => Promise<TrackResult> } | null>(null)
const rhythmPlaying = ref(false)
const rhythmPending = ref(false)
const lastRound = ref<{ index: number; score: number; passed: boolean } | null>(null)

function readMode(): 'classic' | 'rhythm' {
  try {
    return localStorage.getItem(MODE_KEY) === 'rhythm' ? 'rhythm' : 'classic'
  } catch {
    return 'classic'
  }
}

function setMode(mode: 'classic' | 'rhythm'): void {
  if (rhythmPlaying.value || busy.value) return
  rhythmOn.value = mode === 'rhythm'
  lastRound.value = null
  try {
    localStorage.setItem(MODE_KEY, mode)
  } catch {
    // 隐私模式下忽略
  }
}

const userPreferences = computed(() => readPracticePreferences())

const repetitions = computed(() => {
  const value = Number(activeSession.value?.repetitions)
  return Number.isInteger(value) && value >= 1 && value <= 20 ? value : 3
})

const completed = computed(() => {
  return showResult.value || Boolean(activeSession.value?.completed) || Boolean(activeSession.value && activeSession.value.step >= repetitions.value)
})

// 未登录（体验模式）：页面上方常驻提示，便于用户随时了解打卡不计排名/积分。
const isAnonymous = computed(() => !statusData.value?.user)

const remaining = computed(() => activeSession.value ? Math.max(0, Math.ceil((readyAt.value - now.value) / 1000)) : 0)

const totalStepDuration = computed(() => {
  return Number(activeSession.value?.interval_seconds ?? activeSession.value?.min_seconds ?? statusData.value?.min_step_seconds) || 5
})

// 连续平滑进度 (0 -> 1)
const stepStartsAt = computed(() => {
  return readyAt.value - totalStepDuration.value * 1000
})

const smoothProgress = computed(() => {
  if (!activeSession.value || remaining.value <= 0) return completed.value ? 1 : 0
  const duration = totalStepDuration.value * 1000
  const elapsed = Math.max(0, now.value - stepStartsAt.value)
  return Math.min(1, Math.max(0, elapsed / duration))
})

// 三阶段动态色彩及文案 (与练习中心一致)
const currentPhase = computed(() => {
  if (!activeSession.value || remaining.value <= 0) return null
  const percent = smoothProgress.value * 100
  const prefs = userPreferences.value
  const liftEnd = prefs.liftEnd ?? 45
  const relaxEnd = prefs.relaxEnd ?? 85
  const names = prefs.phaseNames || ['提～', '放松', '休息']
  if (percent < liftEnd) {
    return {
      index: 0,
      name: names[0] || '提～',
      color: '#10b981', // 翡翠绿
      glow: 'rgba(16, 185, 129, 0.45)',
      hint: '轻轻上提 · 自然呼吸',
    }
  } else if (percent < relaxEnd) {
    return {
      index: 1,
      name: names[1] || '放松',
      color: '#3b82f6', // 湛蓝
      glow: 'rgba(59, 130, 246, 0.45)',
      hint: '慢慢松开 · 自然呼吸',
    }
  } else {
    return {
      index: 2,
      name: names[2] || '休息',
      color: '#f59e0b', // 暖金
      glow: 'rgba(245, 158, 11, 0.45)',
      hint: '调息静心 · 准备下一组',
    }
  }
})

function stepHomeSmooth(): void {
  if (unmounted) return
  now.value = Date.now()
  if (activeSession.value && remaining.value > 0 && !completed.value) {
    rafId = requestAnimationFrame(stepHomeSmooth)
  }
}

function kickHomeRaf(): void {
  if (rafId) cancelAnimationFrame(rafId)
  rafId = requestAnimationFrame(stepHomeSmooth)
}

const currentStepText = computed(() => {
  if (completed.value) return '打卡完成'
  if (!activeSession.value) return 'Step 1 of 3'
  const phaseText = currentPhase.value ? ` · ${currentPhase.value.name}` : ''
  return `Step ${Math.min(step.value + 1, repetitions.value)} of ${repetitions.value}${phaseText}`
})

const breathingStateHint = computed(() => {
  if (completed.value) return '今日打卡已达成，身心舒畅'
  if (!started.value) return '点击任意位置或按 Space 开始'
  if (busy.value) return '正在记录，请稍候…'
  if (!activeSession.value) return '点击开始第 1 次提肛'
  if (remaining.value > 0) {
    return currentPhase.value ? currentPhase.value.hint : '轻轻上提 · 自然呼吸'
  }
  if (step.value < repetitions.value - 1) return `点击进入第 ${step.value + 2} 次`
  return `${repetitions.value} 次完成，正在确认记录…`
})

function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.round(totalSeconds))
  const mm = Math.floor(s / 60)
  const ss = s % 60
  return `${mm < 10 ? '0' : ''}${mm}:${ss < 10 ? '0' : ''}${ss}`
}

const countdownFormatted = computed(() => {
  // 未开始/未在倒计时时，展示当前设置的单次时长（后台「每次最短秒数」），而非固定 8 秒；无配置时默认 5 秒。
  if (!activeSession.value || remaining.value <= 0) return formatClock(totalStepDuration.value)
  return formatClock(remaining.value)
})

const rewardRules = computed(() => {
  let start = 1
  const rules = (statusData.value?.reward_tiers || []).map(tier => {
    const label = start === tier.through ? `第 ${start} 名` : `第 ${start}-${tier.through} 名`
    start = tier.through + 1
    return { label, value: `${tier.amount} 积分`, amount: tier.amount }
  })
  return rules
})

const topEntries = computed(() => {
  return statusData.value?.leaderboard || []
})

// 今日开放状态：未开放时展示待开放横幅，开放后改为标签文案（默认按未开放处理，避免闪出已开放）
const checkinOpen = computed(() => Boolean(statusData.value?.is_open))
const openTimeText = computed(() => statusData.value?.deadline ?? '22:00')

// 限时积分活动横幅：仅当活动生效（处于窗口内）时展示
const activityBanner = computed(() => {
  const act = statusData.value?.activity
  if (!act || !act.active) return null
  return {
    name: act.name,
    factor: Math.round((act.multiplier_bp / 10000) * 100) / 100,
    multiplierBp: act.multiplier_bp,
  }
})

// 排行榜奖励展示：活动生效时按当前倍率预估加成后金额（实际以领取时为准），并给出倍率用于标注
function rewardDisplay(amount: number): { amount: number; factor: number | null } {
  const banner = activityBanner.value
  if (!banner || amount <= 0) return { amount, factor: null }
  return { amount: Math.floor((amount * banner.multiplierBp) / 10000), factor: banner.factor }
}

// 打卡送抽卡券档位（后端 ticket_reward_tiers）
const ticketTypeLabel: Record<string, string> = { single: '单抽券', ten: '十连券', hundred: '百连券' }
const ticketRewardRules = computed(() => {
  let start = 1
  return (statusData.value?.ticket_reward_tiers || []).map((tier) => {
    const label = start === tier.through ? `第 ${start} 名` : `第 ${start}-${tier.through} 名`
    start = tier.through + 1
    return {
      label,
      text: `${tier.count} ${ticketTypeLabel[tier.ticket_type] || '抽卡券'}`,
      count: tier.count,
      type: tier.ticket_type,
    }
  })
})

// 当前用户持有的单抽券数量
const singleTickets = computed(() => statusData.value?.tickets?.single ?? 0)

// 完成打卡后本次赠送的单抽券数（按名次匹配送券档位）
const grantedSingleTickets = computed(() => {
  const rank = entry.value?.rank
  if (!rank) return 0
  const matched = (statusData.value?.ticket_reward_tiers || []).filter((t) => rank <= t.through)
  if (!matched.length) return 0
  const minThrough = Math.min(...matched.map((t) => t.through))
  const tier = matched.find((t) => t.through === minThrough)
  return tier && tier.ticket_type === 'single' ? tier.count : 0
})

function notify(message: string): void {
  notice.value = message
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { notice.value = '' }, 4000)
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function applyStatus(data: StatusData): void {
  statusData.value = data
  if (data.user && data.wallet) {
    identity.setWallet(data.wallet)
  }
  if (data.streak_days !== undefined) {
    identity.setStreak(data.streak_days)
  }
}

function applySession(item: Session): void {
  activeSession.value = item
  step.value = item.step
  if (item.wait_seconds > 0) {
    readyAt.value = Date.now() + item.wait_seconds * 1000
    kickHomeRaf()
  } else {
    readyAt.value = Date.now()
  }
  if (item.expires_in) {
    expiresAt.value = Date.now() + item.expires_in * 1000
  }
}

async function pollStatus(): Promise<void> {
  if (polling.value) return
  polling.value = true
  try {
    const data = await getStatus()
    applyStatus(data)
  } catch {
    // 忽略轮询偶发错误
  } finally {
    polling.value = false
  }
}

function entryNotices(): void {
  // 未开放时点击打卡：像「体验模式」一样只提示一次，不阻断流程（可正常体验，只是不计入排名与积分）
  if (!statusData.value?.is_open && !notOpenNoticeShown.value) {
    notOpenNoticeShown.value = true
    const openAt = statusData.value?.deadline ?? '22:00'
    notify(`今日打卡尚未开放（将于 ${openAt} 开放）：现在可以体验，但不会计入排名与领取积分。`)
    trackAction('checkin_not_open_notice')
  }
  // 打卡前先判断登录态：未登录时明确告知这是「体验模式」，不计排名与积分，并给出登录入口。
  // 保留匿名可走完流程，仅首次点击提示一次，不自动跳转、不阻断体验。
  if (!statusData.value?.user && !anonNoticeShown.value) {
    anonNoticeShown.value = true
    notify('当前为体验模式：登录 LINUX DO 账号后打卡才会计入排名并领取积分。')
    trackAction('checkin_anon_notice')
  }
}

async function advance(): Promise<void> {
  if (busy.value) return
  // 打卡完成后：点击任意位置或按空格即可领取赠礼
  if (completed.value) {
    if (entry.value && entry.value.reward_status === 'unclaimed') {
      await claimReward()
    }
    return
  }
  entryNotices()
  if (!started.value) {
    started.value = true
    await startSession()
    return
  }
  if (!activeSession.value) {
    await startSession()
    return
  }
  if (remaining.value > 0) return
  if (step.value < repetitions.value - 1) {
    await advanceStep()
  } else {
    await completeSession()
  }
}

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

function onRhythmNote(event: RhythmNoteEvent): void {
  trackAction('checkin_rhythm_note', {
    type: event.type,
    score: Math.round(event.score * 10) / 10,
    threshold: Math.round(event.threshold),
    ok: event.ok,
  })
}

// 整条节奏轨道均分达标后依次完成剩余步骤与打卡；服务端要求两次推进间隔 >= min_step_seconds，按 readyAt 等待后提交
async function rhythmCommit(): Promise<void> {
  rhythmPending.value = true
  try {
    while (!unmounted && activeSession.value && !completed.value) {
      let progressed = false
      for (let attempt = 0; attempt < 4 && !unmounted; attempt++) {
        while (!unmounted && activeSession.value && Date.now() < readyAt.value) await sleep(200)
        if (unmounted || !activeSession.value) break
        const before = step.value
        if (step.value < repetitions.value - 1) {
          await advanceStep()
          if (step.value > before) {
            progressed = true
            break
          }
        } else {
          await completeSession()
          if (completed.value) {
            rhythmPending.value = false
            return
          }
        }
        await sleep(1200)
      }
      if (!progressed && !completed.value) break
    }
    if (!activeSession.value || completed.value) rhythmPending.value = false
  } finally {
    if (unmounted) rhythmPending.value = false
  }
}

async function rhythmGo(): Promise<void> {
  if (busy.value || rhythmPlaying.value || completed.value || !rhythmRef.value) return
  entryNotices()
  if (rhythmPending.value) {
    await rhythmCommit()
    return
  }
  started.value = true
  if (!activeSession.value) {
    await startSession()
    if (!activeSession.value) {
      started.value = false
      return
    }
  }
  // 节奏模式固定完整打完一组连续轨道（共 repetitions 组 + 组间随机短按），均分达标才提交，否则全部不算
  const chart = buildPracticeChart(repetitions.value, 5, 60, ft('收紧'))
  let result: TrackResult
  rhythmPlaying.value = true
  try {
    result = await rhythmRef.value.playTrack(chart.notes, chart.totalSeconds)
  } catch {
    return // 取消 / 切换模式 / 卸载
  } finally {
    rhythmPlaying.value = false
  }
  if (unmounted) return
  const passScore = rhythmConfig.value.pass_score
  const passed = result.avgScore >= passScore
  lastRound.value = { index: 0, score: result.avgScore, passed }
  trackAction('checkin_rhythm_track', {
    avg_score: result.avgScore,
    passed_notes: result.passedNotes,
    total_notes: result.totalNotes,
    passed,
    repetitions: repetitions.value,
  })
  if (!passed) {
    notify(`均分 ${result.avgScore}，未达 ${passScore} 分，本次全部不算数，请重新开始`)
    return
  }
  notify(`均分 ${result.avgScore} 达标！正在自动提交打卡…`)
  playFeedbackSound('step')
  triggerHaptic(20)
  await rhythmCommit()
}

const rhythmButtonText = computed(() => {
  if (rhythmPending.value) return `提交打卡中（${Math.min(step.value + 1, repetitions.value)}/${repetitions.value}）`
  return lastRound.value && !lastRound.value.passed ? '重新开始节奏打卡' : '开始节奏打卡'
})

async function startSession(): Promise<void> {
  busy.value = true
  trackAction('checkin_start')
  try {
    const response = await sessionApi.start()
    applySession(response.session)
    playFeedbackSound('step')
    triggerHaptic(20)
  } catch (error) {
    notify(errorMessage(error))
  } finally {
    busy.value = false
  }
}

async function advanceStep(): Promise<void> {
  if (!activeSession.value) return
  busy.value = true
  trackAction('checkin_step', { step: step.value + 1, total: repetitions.value })
  try {
    const response = await sessionApi.step(activeSession.value.token)
    applySession(response.session)
    playFeedbackSound('step')
    triggerHaptic(30)
  } catch (error) {
    notify(errorMessage(error))
  } finally {
    busy.value = false
  }
}

async function completeSession(): Promise<void> {
  if (!activeSession.value) return
  busy.value = true
  trackAction('checkin_complete')
  try {
    const response = await sessionApi.complete(activeSession.value.token)
    applySession(response.session)
    if (response.entry) {
      entry.value = response.entry
      completionKind.value = 'server'
      if (response.entry.streak_days !== undefined) {
        identity.setStreak(response.entry.streak_days)
      }
    }
    showResult.value = true
    playFeedbackSound('complete')
    triggerHaptic([40, 50, 40])
    if (response.entry) {
      notify('🎉 恭喜！今日 3 组提肛打卡完成！')
    } else if (!statusData.value?.user) {
      notify('体验完成！登录 LINUX DO 账号后打卡才会计入排名并领取积分。')
    } else {
      notify('今日 3 组提肛练习已完成。')
    }
    await pollStatus()
  } catch (error) {
    notify(errorMessage(error))
  } finally {
    busy.value = false
  }
}

async function claimReward(): Promise<void> {
  if (!entry.value) {
    window.location.assign(loginUrl('/'))
    return
  }
  if (busy.value || entry.value.reward_status !== 'unclaimed') return
  busy.value = true
  trackAction('checkin_claim', { rank: entry.value.rank, amount: entry.value.amount })
  try {
    const response = await claim()
    entry.value = response.entry
    if (statusData.value) {
      statusData.value.entry = response.entry
      statusData.value.wallet = response.wallet
      statusData.value.quota = response.quota
    }
    identity.setWallet(response.wallet)
    const ticketPart = grantedSingleTickets.value > 0 ? `，并获赠 ${grantedSingleTickets.value} 张单抽券` : ''
    if (response.activity_applied) {
      const factor = Math.round(((response.activity_bp ?? 10000) / 10000) * 100) / 100
      const name = response.activity_name ? `「${response.activity_name}」` : ''
      notify(`🎉 限时活动${name} ×${factor} 加成生效，本次到账 ${response.credited_amount ?? response.entry.amount} 积分${ticketPart}！`)
    } else {
      notify(`🎉 赠礼领取成功，积分已存入您的钱包${ticketPart}！`)
    }
    playFeedbackSound('complete')
    triggerHaptic([30, 40, 30])
  } catch (error) {
    notify(errorMessage(error))
  } finally {
    busy.value = false
    await pollStatus()
  }
}

function stageClick(event: MouseEvent): void {
  if (rhythmOn.value && !completed.value) return
  if ((event.target as Element).closest('a, button, input, textarea, select, [contenteditable], [data-interactive], .toast-notice')) return
  void advance()
}

function stageKey(event: KeyboardEvent): void {
  if (rhythmOn.value && !completed.value) return
  if (event.repeat || event.isComposing || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || ['Tab', 'Escape'].includes(event.key) || (event.target as Element).closest('a, button, input, textarea, select, [contenteditable], [data-interactive]')) return
  if (event.code === 'Space' || event.key === 'Enter') {
    event.preventDefault()
    void advance()
  }
}

onMounted(async () => {
  void rhythmApi.overview().then((data) => { rhythmConfig.value = normalizeRhythmConfig(data.config) }).catch(() => {})
  try {
    const value = await visit()
    applyStatus(value)
    if (value.entry || (value.session?.completed || (value.session && value.session.step >= value.session.repetitions))) {
      started.value = true
      if (value.entry) {
        entry.value = value.entry
        completionKind.value = 'server'
      } else if (value.session) {
        applySession(value.session)
      }
      showResult.value = true
    }
  } catch (error) {
    notify(errorMessage(error))
  }

  timer = window.setInterval(() => {
    now.value = Date.now()
    if (!started.value || busy.value || polling.value || completed.value) return
    if (activeSession.value && expiresAt.value && Date.now() >= expiresAt.value) {
      notify('十分钟未进入下一次，本轮已失效，请重新开始。')
      activeSession.value = null
      started.value = false
      return
    }
    if (!rhythmOn.value && activeSession.value && !document.hidden && Date.now() >= readyAt.value && step.value === repetitions.value - 1) {
      void completeSession()
    }
  }, 250)
  pollTimer = window.setInterval(pollStatus, 20_000)
})

onBeforeUnmount(() => {
  unmounted = true
  if (timer) clearInterval(timer)
  if (pollTimer) clearInterval(pollTimer)
  if (noticeTimer) clearTimeout(noticeTimer)
  if (rafId) cancelAnimationFrame(rafId)
})
</script>

<template>
  <main
    class="home-stage-wrap"
    tabindex="0"
    role="button"
    aria-label="打卡中心，按空格键或点击操作"
    @click="stageClick"
    @keydown="stageKey"
  >
    <!-- 空灵禅意背景图腾 (远山、微雾、叠石与荷花枝) -->
    <div class="zen-background-layer" aria-hidden="true">
      <div class="zen-leaf-corner" />
      <div class="zen-mist-hills" />
      <div class="zen-stones-graphic" />
    </div>

    <div ref="contentEl" class="home-content-container">
      <!-- 未登录体验模式常驻提示 -->
      <div v-if="isAnonymous" class="anon-mode-banner" data-interactive>
        <span class="anon-mode-badge">体验</span>
        <span class="anon-mode-text">
          当前为体验模式，打卡<strong>不计排名、不发放积分</strong>
        </span>
        <RouterLink class="anon-mode-login" :to="loginUrl('/')">
          登录后正常打卡
        </RouterLink>
      </div>
      <!-- 未开放打卡横幅：开放后消失 -->
      <div v-if="statusData && !checkinOpen" class="not-open-banner" role="status" data-interactive>
        <span class="not-open-banner-badge">未开放</span>
        <span class="not-open-banner-text">
          今日打卡尚未开放，开放时间：<strong>{{ openTimeText }}</strong>。开放前可先体验练习（不计排名与积分）
        </span>
      </div>
      <!-- 限时积分活动横幅 -->
      <div v-if="activityBanner" class="activity-banner" data-interactive>
        <span class="activity-banner-badge">限时</span>
        <span class="activity-banner-text">
          {{ activityBanner.name || '积分加成活动' }}
          <strong>×{{ activityBanner.factor }}</strong>
          积分加成进行中，领取打卡奖励即可享受
        </span>
      </div>
      <!-- 居中核心打卡舞台 (Hero Stage) -->
      <section class="breathing-hero-stage">
        <div class="mode-switch" role="group" aria-label="打卡模式" data-interactive>
          <button type="button" :class="{ on: !rhythmOn }" :disabled="rhythmPlaying || busy" @click="setMode('classic')">经典</button>
          <button type="button" :class="{ on: rhythmOn }" :disabled="rhythmPlaying || busy" @click="setMode('rhythm')">节奏</button>
        </div>

        <div v-if="rhythmOn && !completed" class="rhythm-stage" data-interactive>
          <RhythmGame
            ref="rhythmRef"
            :config="rhythmConfig"
            compact
            no-practice
            :start-label="rhythmButtonText"
            :disabled="busy || (rhythmPending && !activeSession)"
            @start="rhythmGo"
            @note="onRhythmNote"
          />
          <div class="rhythm-bar">
            <div class="rhythm-info">
              共 {{ repetitions }} 组连续节奏 · 3 秒{{ ft('收紧') }} + 2 秒放松（组间随机短按）· 均分 {{ rhythmConfig.pass_score }} 分通过
              <span v-if="lastRound" :class="lastRound.passed ? 'rhythm-ok' : 'rhythm-bad'">
                上次均分 {{ lastRound.score }}{{ lastRound.passed ? ' ✓' : ' ✗ 未通过' }}
              </span>
            </div>
            <button v-if="rhythmPending && activeSession" type="button" class="btn-primary rhythm-go" :disabled="busy" @click="rhythmGo">
              {{ rhythmButtonText }}
            </button>
          </div>
        </div>

        <div
          v-else
          class="breathing-ring-card"
          :class="{
            'is-breathing': activeSession && remaining > 0,
            'is-completed': completed
          }"
        >
          <!-- 呼吸光晕与粒子 -->
          <div
            class="ring-glow-halo"
            :style="{
              background: 'radial-gradient(circle, ' + (currentPhase?.glow || (completed ? 'rgba(16, 185, 129, 0.3)' : 'rgba(13, 148, 136, 0.15)')) + ' 0%, transparent 75%)'
            }"
          />

          <!-- 发光 SVG 圆环进度条 -->
          <svg class="breathing-svg" viewBox="0 0 280 280">
            <!-- 背景外细轨道 -->
            <circle class="ring-track" cx="140" cy="140" r="124" />
            <!-- 动态环形进度条 (缓缓匀速旋转 + 随阶段变色) -->
            <circle
              v-if="activeSession && remaining > 0"
              class="ring-indicator"
              cx="140"
              cy="140"
              r="124"
              :stroke="currentPhase?.color || '#10b981'"
              :stroke-dasharray="779"
              :stroke-dashoffset="779 * (1 - smoothProgress)"
              :style="{ filter: 'drop-shadow(0 0 10px ' + (currentPhase?.color || '#10b981') + ')' }"
            />
            <!-- 完成状态下的高光环 -->
            <circle
              v-else-if="completed"
              class="ring-completed-glow"
              cx="140"
              cy="140"
              r="124"
            />
          </svg>

          <!-- 环内核心信息排版 -->
          <div class="ring-inner-box">
            <!-- 顶部动作/健康状态图标 -->
            <div class="ring-icon-box">
              <PelvicMotion
                v-if="preferences.showMotion && currentPhase && !completed"
                :progress="smoothProgress"
                :lift-end="userPreferences.liftEnd ?? 45"
                :relax-end="userPreferences.relaxEnd ?? 85"
                :style="{ color: currentPhase.color }"
              />
              <span v-else-if="completed">🎉</span>
              <span v-else-if="activeSession && remaining > 0">{{ currentPhase?.index === 0 ? '🫁' : currentPhase?.index === 1 ? '🌊' : '✨' }}</span>
              <span v-else>🌿</span>
            </div>

            <!-- 阶段组数徽章 -->
            <span
              class="ring-step-pill"
              :style="{
                color: currentPhase?.color || (completed ? 'var(--emerald)' : 'var(--primary)'),
                background: (currentPhase?.color || (completed ? '#10b981' : '#0d9488')) + '18',
                borderColor: (currentPhase?.color || (completed ? '#10b981' : '#0d9488')) + '35'
              }"
            >
              {{ currentStepText }}
            </span>

            <!-- 超大等宽倒计时数字 -->
            <div class="ring-timer-digits">
              {{ completed ? '00:00' : countdownFormatted }}
            </div>

            <!-- 呼吸动作指引文案 -->
            <div
              class="ring-instruction"
              :style="{ color: currentPhase?.color || (completed ? 'var(--emerald)' : 'var(--text-main)') }"
            >
              {{ breathingStateHint }}
            </div>
          </div>
        </div>

        <!-- 3步打卡步进小节点 -->
        <div class="step-progress-dots" aria-label="三步练习进程">
          <div
            v-for="idx in repetitions"
            :key="idx"
            class="progress-dot"
            :class="{
              done: completed || (activeSession && idx - 1 < step),
              active: activeSession && idx - 1 === step,
              idle: !activeSession && !completed
            }"
          >
            <span class="dot-num">{{ (completed || (activeSession && idx - 1 < step)) ? '✓' : idx }}</span>
            <span class="dot-text">第 {{ idx }} 组</span>
          </div>
        </div>

        <ActionGuide v-if="!activeSession || completed" />

        <!-- 快捷操作提示 -->
        <div class="stage-sub-hint">
          <span v-if="rhythmOn && !completed">按住 <kbd>Space</kbd> 或下方按钮收紧，松开放松，每次得分达标才算一次打卡</span>
          <span v-else-if="!completed">按 <kbd>Space</kbd> 空格键或点击屏幕任意位置进入下一步</span>
          <span v-else-if="entry && entry.reward_status === 'unclaimed'" class="text-success">
            🎉 今日打卡达成！按 <kbd>Space</kbd> 空格键或点击任意位置即可领取赠礼
          </span>
          <span v-else-if="entry" class="text-success">✓ 赠礼已到账，今日打卡任务完成！</span>
          <span v-else class="text-success">🎉 今日打卡任务已顺利达成！请在右侧赠礼栏领取赠礼。</span>
        </div>
      </section>

      <!-- 底部 Bento Grid 双栏展示 (今日排行榜 vs 今日打卡奖励) -->
      <section class="home-bento-grid" data-interactive>
        <!-- 左卡片: 今日排行榜 -->
        <div class="bento-card leaderboard-card">
          <div class="bento-card-header">
            <div class="bento-title-group">
              <span class="bento-icon">🏆</span>
              <h2 class="bento-title">今日排行榜</h2>
              <span class="live-update-badge">
                <span class="live-dot" /> 实时更新
              </span>
            </div>
            <RouterLink class="bento-more-link" to="/leaderboard">
              查看全部 ➔
            </RouterLink>
          </div>

          <div class="leaderboard-list">
            <div
              v-for="item in topEntries"
              :key="item.position"
              class="leaderboard-item"
              :class="{
                'is-skipped': item.skipped,
                'top-1': item.rank === 1,
                'top-2': item.rank === 2,
                'top-3': item.rank === 3,
                'is-self': item.username === statusData?.user?.username
              }"
            >
              <!-- 奖牌/名次 -->
              <div class="rank-medal-box">
                <span v-if="item.rank === 1" class="medal-gold">🥇</span>
                <span v-else-if="item.rank === 2" class="medal-silver">🥈</span>
                <span v-else-if="item.rank === 3" class="medal-bronze">🥉</span>
                <span v-else-if="item.skipped" class="medal-number" title="不计入排名">—</span>
                <span v-else class="medal-number">{{ item.rank }}</span>
              </div>

              <!-- 头像与用户名 -->
              <div class="user-meta">
                <div class="user-avatar-circle">
                  {{ item.username.slice(0, 1).toUpperCase() }}
                </div>
                <div class="user-details">
                  <span class="username-text">@{{ item.username }}</span>
                  <span v-if="item.username === statusData?.user?.username" class="self-tag">你</span>
                </div>
              </div>

              <!-- 连续打卡徽章 (假定默认展示或联动) -->
              <div v-if="item.skipped" class="skipped-tag">不计排名</div>
              <div v-else class="streak-tag">
                <span>🔥 连续打卡</span>
              </div>

              <!-- 奖励积分 -->
              <div class="reward-points" :class="{ 'is-boosted': rewardDisplay(item.amount).factor }">
                <span v-if="rewardDisplay(item.amount).factor" class="reward-boost-tag">×{{ rewardDisplay(item.amount).factor }}</span>
                +{{ rewardDisplay(item.amount).amount }} 分
              </div>

              <!-- 完成绿色对勾 -->
              <div class="check-mark">
                ✓
              </div>
            </div>

            <div v-if="!topEntries.length" class="empty-list-hint">
              <span>🌟 今日第一位登顶者虚位以待，快来打卡吧！</span>
            </div>
          </div>
        </div>

        <!-- 右卡片: 今日打卡奖励与领取 -->
        <div class="bento-card rewards-card">
          <div class="bento-card-header">
            <div class="bento-title-group">
              <span class="bento-icon">🎁</span>
              <h2 class="bento-title">今日打卡赠礼</h2>
            </div>
            <div class="deadline-pill" :class="{ 'is-open': checkinOpen }">
              🕒 {{ checkinOpen ? `打卡已开放，开放时间：${openTimeText}` : `开放打卡时间 ${openTimeText}` }}
            </div>
          </div>

          <!-- 打卡结算领奖区：未领取时置顶高亮，方便第一时间看到并领取 -->
          <div
            v-if="entry && entry.reward_status === 'unclaimed'"
            class="claim-action-panel is-unclaimed claim-action-panel--top"
          >
            <div class="claim-info">
              <div class="claim-rank">
                今日排名：<strong v-if="entry.skipped">不计入排名</strong><strong v-else>第 {{ entry.rank }} 位</strong>
              </div>
              <div class="claim-pts">赠礼积分：<strong>{{ entry.amount }} 积分</strong></div>
              <div v-if="grantedSingleTickets > 0" class="claim-pts claim-ticket">赠送抽卡券：<strong>{{ grantedSingleTickets }} 单抽券</strong></div>
            </div>
            <button
              class="btn-primary claim-submit-btn"
              type="button"
              :disabled="busy"
              @click="claimReward"
            >
              {{ busy ? '领取中…' : '立即领取赠礼' }}
            </button>
            <p class="claim-tap-hint">
              按 <kbd>Space</kbd> 或点击任意位置也可领取
            </p>
          </div>

          <!-- 阶梯奖励列表 -->
          <div class="rewards-tiers-list">
            <div
              v-for="tier in rewardRules"
              :key="tier.label"
              class="reward-tier-row"
            >
              <div class="tier-left">
                <span class="crown-icon">👑</span>
                <span class="tier-label">{{ tier.label }}</span>
              </div>
              <div class="tier-amount">
                <strong>{{ tier.amount }}</strong> 积分
              </div>
            </div>
            <div
              v-for="tier in ticketRewardRules"
              :key="'t-' + tier.label"
              class="reward-tier-row ticket-tier"
            >
              <div class="tier-left">
                <span class="crown-icon">🎟️</span>
                <span class="tier-label">{{ tier.label }}<span class="ticket-tag">送券</span></span>
              </div>
              <div class="tier-amount">
                <strong>{{ tier.count }}</strong> {{ ticketTypeLabel[tier.type] || '抽卡券' }}
              </div>
            </div>
          </div>

          <!-- 我的抽卡券 -->
          <div class="my-tickets-bar">
            <span class="my-tickets-label">🎟️ 我的抽卡券</span>
            <span class="my-tickets-value">{{ singleTickets }} 单抽券</span>
          </div>

          <!-- 打卡结算领奖区 (已领取时在下方展示到账状态) -->
          <div v-if="entry && entry.reward_status !== 'unclaimed'" class="claim-action-panel">
            <div class="claim-info">
              <div class="claim-rank">
                今日排名：<strong v-if="entry.skipped">不计入排名</strong><strong v-else>第 {{ entry.rank }} 位</strong>
              </div>
              <div class="claim-pts">赠礼积分：<strong>{{ entry.amount }} 积分</strong></div>
              <div v-if="grantedSingleTickets > 0" class="claim-pts claim-ticket">赠送抽卡券：<strong>{{ grantedSingleTickets }} 单抽券</strong></div>
            </div>
            <div class="claimed-badge">
              ✓ 赠礼已到账
            </div>
          </div>

          <div v-else-if="!statusData?.user" class="login-prompt-box">
            <p>登录 LINUX DO 账号后完成打卡，即可参与每日排位并赢取积分赠礼。</p>
            <RouterLink class="btn-primary btn-sm" :to="loginUrl('/')">
              立即登录
            </RouterLink>
          </div>

          <!-- 底部说明信息 -->
          <div class="card-footer-tip">
            <span>💡 提示：每日 {{ statusData?.deadline ?? '22:00' }} 开放打卡，开放后完成打卡即可参与每日积分瓜分。</span>
          </div>
        </div>
      </section>
    </div>

    <!-- 底部轻提示 -->
    <div v-if="notice" class="toast-notice" role="status" aria-live="polite">
      {{ notice }}
    </div>
  </main>
</template>

<style scoped>
.home-stage-wrap {
  position: relative;
  min-height: calc(100vh - 65px);
  padding: 30px 24px 60px;
  outline: none;
  overflow: hidden;
}

/* 禅意水墨意境装饰层 */
.zen-background-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 0;
  overflow: hidden;
}

.zen-leaf-corner {
  position: absolute;
  top: -20px;
  left: -20px;
  width: 260px;
  height: 260px;
  background: radial-gradient(circle at 20% 20%, rgba(13, 148, 136, 0.12) 0%, transparent 60%);
  border-radius: 50%;
  filter: blur(30px);
}

.zen-mist-hills {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  height: 240px;
  background: linear-gradient(180deg, transparent 0%, rgba(204, 251, 241, 0.25) 100%);
  pointer-events: none;
}

[data-theme="dark"] .zen-mist-hills {
  background: linear-gradient(180deg, transparent 0%, rgba(20, 184, 166, 0.05) 100%);
}

.home-content-container {
  position: relative;
  z-index: 1;
  max-width: 1180px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 36px;
}

/* ================= 未开放打卡横幅 ================= */
.not-open-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-radius: 12px;
  background: linear-gradient(90deg, rgba(148, 163, 184, 0.16), rgba(251, 191, 36, 0.16));
  border: 1px solid rgba(251, 191, 36, 0.45);
  color: #6b4a12;
  font-size: 14px;
  line-height: 1.4;
}
.not-open-banner-badge {
  flex: 0 0 auto;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f59e0b;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 1px;
}
.not-open-banner-text { flex: 1 1 auto; }
.not-open-banner-text strong { color: #b45309; font-size: 15px; margin: 0 2px; }
[data-theme="dark"] .not-open-banner { color: #fde68a; border-color: rgba(251, 191, 36, 0.35); }
[data-theme="dark"] .not-open-banner-text strong { color: #fbbf24; }

/* ================= 限时积分活动横幅 ================= */
.activity-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-radius: 12px;
  background: linear-gradient(90deg, rgba(255, 176, 88, 0.18), rgba(255, 108, 108, 0.16));
  border: 1px solid rgba(255, 152, 92, 0.5);
  color: #8a4a12;
  font-size: 14px;
  line-height: 1.4;
}
.activity-banner-badge {
  flex: 0 0 auto;
  padding: 2px 8px;
  border-radius: 999px;
  background: #ff8a3d;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 1px;
}
.activity-banner-text { flex: 1 1 auto; }
.activity-banner-text strong { color: #d9480f; font-size: 16px; margin: 0 2px; }

/* 未登录体验模式常驻横幅 */
.anon-mode-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-radius: 12px;
  background: linear-gradient(90deg, rgba(59, 130, 246, 0.12), rgba(13, 148, 136, 0.12));
  border: 1px solid rgba(59, 130, 246, 0.4);
  color: #1e4e79;
  font-size: 14px;
  line-height: 1.4;
}
.anon-mode-badge {
  flex: 0 0 auto;
  padding: 2px 8px;
  border-radius: 999px;
  background: #3b82f6;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 1px;
}
.anon-mode-text { flex: 1 1 auto; }
.anon-mode-text strong { color: #1d4ed8; }
.anon-mode-login {
  flex: 0 0 auto;
  padding: 4px 12px;
  border-radius: 8px;
  background: #2563eb;
  color: #fff;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  text-decoration: none;
  transition: background 0.2s;
}
.anon-mode-login:hover { background: #1d4ed8; }
@media (max-width: 560px) {
  .anon-mode-banner { flex-wrap: wrap; }
  .anon-mode-text { flex: 1 1 100%; order: 2; }
  .anon-mode-login { order: 3; }
}

/* ================= 核心呼吸舞台 ================= */
.breathing-hero-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 20px 0 10px;
}

.breathing-ring-card {
  position: relative;
  width: 280px;
  height: 280px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: transform 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
}

.breathing-ring-card:hover {
  transform: scale(1.02);
}

.ring-glow-halo {
  position: absolute;
  inset: 10px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(13, 148, 136, 0.15) 0%, rgba(45, 212, 191, 0.05) 60%, transparent 75%);
  filter: blur(16px);
  transition: all 0.5s ease;
}

.breathing-ring-card.is-breathing .ring-glow-halo {
  background: radial-gradient(circle, rgba(13, 148, 136, 0.28) 0%, rgba(45, 212, 191, 0.12) 60%, transparent 80%);
  animation: pulseAura 4s infinite ease-in-out;
}

@keyframes pulseAura {
  0%, 100% { transform: scale(0.96); opacity: 0.7; }
  50% { transform: scale(1.06); opacity: 1; }
}

.breathing-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  transform: rotate(-90deg);
}

.ring-track {
  fill: none;
  stroke: rgba(13, 148, 136, 0.15);
  stroke-width: 8;
}

[data-theme="dark"] .ring-track {
  stroke: rgba(20, 184, 166, 0.2);
}

.ring-indicator {
  fill: none;
  stroke: #10b981;
  stroke-width: 8;
  stroke-linecap: round;
  transition: stroke 0.35s ease, filter 0.35s ease;
}

.ring-completed-glow {
  fill: none;
  stroke: var(--emerald);
  stroke-width: 8;
  filter: drop-shadow(0 0 8px rgba(16, 185, 129, 0.6));
}

.ring-inner-box {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 20px;
}

.ring-icon-box {
  font-size: 26px;
  line-height: 1;
  margin-bottom: 6px;
}

.ring-step-pill {
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
  background: var(--primary-light);
  border: 1px solid var(--primary-border);
  padding: 2px 10px;
  border-radius: var(--radius-pill);
  margin-bottom: 6px;
}

.ring-timer-digits {
  font-size: 42px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--text-main);
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
  margin-bottom: 6px;
}

.ring-instruction {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
  max-width: 170px;
  line-height: 1.4;
}

/* 进度小节点 */
.step-progress-dots {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-top: 24px;
}

.progress-dot {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
}

.dot-num {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
  background: var(--bg-card);
  border: 1px solid var(--border);
  color: var(--text-dim);
  transition: all 0.2s ease;
}

.progress-dot.active .dot-num {
  background: var(--primary);
  border-color: var(--primary);
  color: #ffffff;
  box-shadow: 0 0 10px rgba(13, 148, 136, 0.4);
}

.progress-dot.done .dot-num {
  background: var(--emerald-light);
  border-color: var(--emerald);
  color: var(--emerald);
}

.progress-dot.active {
  color: var(--primary);
  font-weight: 600;
}

.progress-dot.done {
  color: var(--text-main);
}

.stage-sub-hint {
  margin-top: 14px;
  font-size: 13px;
  color: var(--text-muted);
}

/* 节奏模式 */
.mode-switch {
  display: inline-flex;
  margin-bottom: 14px;
  padding: 2px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
}

.mode-switch button {
  padding: 3px 14px;
  font: inherit;
  font-size: 12px;
  color: var(--text-muted);
  background: transparent;
  border: 0;
  border-radius: var(--radius-pill);
  cursor: pointer;
}

.mode-switch button.on {
  color: #fff;
  background: var(--primary);
}

.mode-switch button:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.rhythm-stage {
  width: min(760px, 100%);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.rhythm-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.rhythm-info {
  font-size: 13px;
  color: var(--text-muted);
  display: flex;
  flex-direction: column;
  gap: 2px;
  text-align: left;
}

.rhythm-ok {
  color: var(--emerald);
  font-weight: 600;
}

.rhythm-bad {
  color: #ef4444;
  font-weight: 600;
}

.stage-sub-hint kbd {
  display: inline-block;
  padding: 2px 6px;
  font-size: 11px;
  font-family: inherit;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 4px;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.05);
}

/* ================= 底部 Bento 双栏 ================= */
.home-bento-grid {
  display: grid;
  grid-template-columns: 1.15fr 0.85fr;
  gap: 24px;
  align-items: stretch;
}

.bento-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 22px 24px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
}

.bento-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 18px;
}

.bento-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.bento-icon {
  font-size: 18px;
}

.bento-title {
  font-size: 16px;
  font-weight: 700;
  margin: 0;
  color: var(--text-main);
}

.live-update-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  font-weight: 600;
  color: var(--emerald);
  background: var(--emerald-light);
  padding: 2px 8px;
  border-radius: var(--radius-pill);
}

.live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--emerald);
  animation: liveBlink 2s infinite ease-in-out;
}

@keyframes liveBlink {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}

.bento-more-link {
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
  text-decoration: none;
}

.bento-more-link:hover {
  text-decoration: underline;
}

/* 排行榜单项样式 */
.leaderboard-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 420px;
  overflow-y: auto;
  padding-right: 4px;
}

.leaderboard-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-card-subtle);
  border: 1px solid var(--border-light);
  transition: all 0.2s ease;
}

.leaderboard-item:hover {
  border-color: var(--primary-border);
  background: var(--bg-card);
  transform: translateX(2px);
}

.leaderboard-item.is-skipped {
  opacity: 0.5;
  filter: grayscale(1);
}

.skipped-tag {
  padding: 2px 8px;
  border-radius: 9999px;
  background: var(--bg-subtle);
  color: var(--text-dim);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.leaderboard-item.top-1 {
  background: linear-gradient(90deg, rgba(254, 243, 199, 0.35) 0%, var(--bg-card-subtle) 100%);
  border-color: rgba(245, 158, 11, 0.3);
}

.rank-medal-box {
  width: 24px;
  text-align: center;
  font-size: 16px;
  font-weight: 700;
}

.medal-number {
  font-size: 13px;
  color: var(--text-dim);
}

.user-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
}

.user-avatar-circle {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--primary) 0%, #065f46 100%);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
  flex-shrink: 0;
}

.username-text {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-main);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.self-tag {
  font-size: 10px;
  color: #ffffff;
  background: var(--primary);
  padding: 1px 4px;
  border-radius: 3px;
  margin-left: 4px;
}

.streak-tag {
  font-size: 11px;
  color: #b45309;
  background: var(--amber-light);
  padding: 2px 6px;
  border-radius: 4px;
  white-space: nowrap;
}

.reward-points {
  font-size: 13px;
  font-weight: 700;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.reward-points.is-boosted { color: #d9480f; }

.reward-boost-tag {
  display: inline-block;
  margin-right: 4px;
  padding: 0 5px;
  border-radius: 999px;
  background: #ff8a3d;
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  vertical-align: 1px;
}

.check-mark {
  color: var(--emerald);
  font-weight: 800;
  font-size: 14px;
}

.empty-list-hint {
  padding: 24px;
  text-align: center;
  font-size: 13px;
  color: var(--text-dim);
}

/* 奖励卡片 */
.deadline-pill {
  font-size: 12px;
  color: var(--text-muted);
  background: var(--bg-subtle);
  padding: 3px 8px;
  border-radius: var(--radius-pill);
}
.deadline-pill.is-open {
  color: var(--primary-hover);
  background: var(--primary-light);
  font-weight: 600;
}

.rewards-tiers-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 18px;
}

.reward-tier-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-light);
}

.tier-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-main);
}

.crown-icon {
  font-size: 15px;
}

.tier-amount {
  font-size: 13px;
  color: var(--text-muted);
  text-align: right;
  white-space: nowrap;
  min-width: 96px;
}

.tier-amount strong {
  font-size: 15px;
  font-weight: 800;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
}

.reward-tier-row.ticket-tier {
  background: var(--amber-light);
  border-color: var(--amber-border);
}

.reward-tier-row.ticket-tier .tier-amount strong {
  color: #d97706;
}

.ticket-tag {
  margin-left: 6px;
  font-size: 10px;
  font-weight: 700;
  color: #b45309;
  background: var(--bg-card);
  border: 1px solid var(--amber-border);
  padding: 1px 5px;
  border-radius: var(--radius-pill);
}

.my-tickets-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 12px;
  padding: 8px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  border: 1px dashed var(--border);
  font-size: 13px;
}

.my-tickets-label {
  color: var(--text-muted);
}

.my-tickets-value {
  font-weight: 700;
  color: var(--text-main);
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.claim-pts.claim-ticket strong {
  color: #d97706;
}

.claim-action-panel {
  margin-top: auto;
  padding: 14px;
  border-radius: var(--radius-sm);
  background: var(--primary-light);
  border: 1px solid var(--primary-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.claim-info {
  font-size: 13px;
  color: var(--text-main);
}

.claim-info strong {
  color: var(--primary);
  font-weight: 700;
}

.claim-submit-btn {
  padding: 8px 16px;
  font-size: 13px;
  white-space: nowrap;
}

.claim-action-panel.is-unclaimed {
  flex-wrap: wrap;
  border-color: var(--primary);
  box-shadow: 0 0 0 0 rgba(13, 148, 136, 0.45);
  animation: claim-pulse 1.8s ease-out infinite;
}

/* 未领取时置顶显示：取消底部吸底，与标题/列表保持自然间距 */
.claim-action-panel--top {
  margin-top: 12px;
  margin-bottom: 4px;
}

.claim-action-panel.is-unclaimed .claim-submit-btn {
  padding: 10px 20px;
  font-size: 14px;
  font-weight: 700;
}

.claim-tap-hint {
  flex-basis: 100%;
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--text-muted);
  text-align: center;
}

.claim-tap-hint kbd {
  display: inline-block;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-subtle);
  border: 1px solid var(--primary-border);
  font-size: 11px;
}

@keyframes claim-pulse {
  0% { box-shadow: 0 0 0 0 rgba(13, 148, 136, 0.45); }
  70% { box-shadow: 0 0 0 8px rgba(13, 148, 136, 0); }
  100% { box-shadow: 0 0 0 0 rgba(13, 148, 136, 0); }
}

.claimed-badge {
  font-size: 13px;
  font-weight: 700;
  color: var(--emerald);
}

.login-prompt-box {
  margin-top: auto;
  padding: 12px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
  font-size: 12px;
  color: var(--text-muted);
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.card-footer-tip {
  margin-top: 14px;
  font-size: 11px;
  color: var(--text-dim);
}

@media (max-width: 860px) {
  .home-bento-grid {
    grid-template-columns: 1fr;
  }
}
</style>
