<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  rhythm as rhythmApi,
  type RhythmAttempt,
  type RhythmAttemptInput,
  type RhythmBoardRow,
  type RhythmData,
  type RhythmPeriodReward,
  type RhythmRewardKind,
  type RhythmRewards,
  type RhythmTicketReward,
} from '../api'
import RhythmGame from './RhythmGame.vue'
import ScrollTable from './ScrollTable.vue'
import { useIdentity } from '../composables/useIdentity'
import { ft } from '../composables/usePreferences'
import { DEFAULT_RHYTHM_CONFIG, TIER_NAMES } from '../composables/rhythmScoring'

const identity = useIdentity()
const data = ref<RhythmData | null>(null)
const game = ref<InstanceType<typeof RhythmGame> | null>(null)
const playing = ref(false)
const submitting = ref(false)
const claiming = ref<string>('')
const result = ref<{ attempt: RhythmAttempt; duration_ms: number } | null>(null)
const notice = ref('')
const noticeError = ref(false)
const showCoef = ref(false)
const showRules = ref(false)
const PENDING_KEY = 'kegel.rhythm.pending'
const pending = ref<RhythmAttemptInput | null>(null)
let noticeTimer: number | undefined

function loadPending(): void {
  try {
    const raw = localStorage.getItem(PENDING_KEY)
    pending.value = raw ? (JSON.parse(raw) as RhythmAttemptInput) : null
  } catch {
    pending.value = null
  }
}
function savePending(item: RhythmAttemptInput | null): void {
  pending.value = item
  try {
    if (item) localStorage.setItem(PENDING_KEY, JSON.stringify(item))
    else localStorage.removeItem(PENDING_KEY)
  } catch { /* ignore storage errors */ }
}

const viewTabs = [
  { key: 'play', label: '🎮 挑战' },
  { key: 'board', label: '🏆 排行榜' },
  { key: 'rewards', label: '🎁 奖励' },
] as const
const viewKey = ref<(typeof viewTabs)[number]['key']>('play')
const claimableCount = computed(() => {
  const rw = rewards.value
  if (!rw) return 0
  return [rw.day.claimable, rw.next.claimable, rw.week.claimable, rw.month.claimable].filter(Boolean).length
})

const boardTabs = [
  { key: 'day', label: '今日' },
  { key: 'week', label: '本周' },
  { key: 'month', label: '本月' },
] as const
const boardKey = ref<(typeof boardTabs)[number]['key']>('day')

const loggedIn = computed(() => !!identity.user.value)
const config = computed(() => data.value?.config ?? DEFAULT_RHYTHM_CONFIG)
const rewards = computed<RhythmRewards | null>(() => data.value?.rewards ?? null)
const board = computed(() => data.value?.board[boardKey.value] ?? null)
const mineOutside = computed(() => {
  const b = board.value
  if (!b?.mine) return false
  return !b.rows.some((r) => r.user_id === b.mine!.user_id)
})
const ch = computed(() => config.value.challenge)

function notify(message: string, isError = false): void {
  notice.value = message
  noticeError.value = isError
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { notice.value = '' }, 5000)
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

const tierName = (i: number) => ft(TIER_NAMES[i] ?? TIER_NAMES[0] ?? '')
const coefText = (bp: number) => `×${(bp / 10000).toFixed(2).replace(/\.?0+$/, '')}`
const durationText = (ms: number) => `${(ms / 1000).toFixed(1)}s`

// 次数档位 → 系数说明
const coefLines = computed(() => {
  const rw = (config.value as { reward?: { attempt_tiers: Array<{ through: number; bp: number }>; rest_bp: number } }).reward
  if (!rw) return []
  const lines: string[] = []
  let prev = 0
  for (const t of rw.attempt_tiers) {
    lines.push(`第 ${prev + 1}–${t.through} 次：${coefText(t.bp)}`)
    prev = t.through
  }
  lines.push(`第 ${prev + 1} 次起：${coefText(rw.rest_bp)}`)
  return lines
})

const TICKET_LABEL: Record<string, string> = { single: '单抽券', ten: '十连券', hundred: '百连券' }
const rankTicketLines = computed(() => {
  const rw = (config.value as { reward?: { rank_ticket_tiers?: Array<{ through: number; ticket_type: string; count: number }> } }).reward
  const tiers = rw?.rank_ticket_tiers ?? []
  const lines: string[] = []
  let prev = 0
  for (const t of tiers) {
    const range = prev + 1 === t.through ? `第 ${t.through} 名` : `第 ${prev + 1}–${t.through} 名`
    lines.push(`${range}：${t.count} 张${TICKET_LABEL[t.ticket_type] ?? t.ticket_type}`)
    prev = t.through
  }
  return lines
})

const capPercent = computed(() => {
  const d = rewards.value?.day
  if (!d || d.cap <= 0) return 0
  return Math.min(100, Math.round((d.amount / d.cap) * 100))
})

const dayGapText = computed(() => {
  const d = data.value?.board.day
  if (!d || !d.ranked || !d.mine) return ''
  if (d.mine.rank === 1) return '当前日榜第 1 名！'
  const top = d.rows[0]
  if (!top) return ''
  const diff = top.score - d.mine.score
  return `当前第 ${d.mine.rank} 名，距榜首差 ${diff} 分`
})

const ticketText = (t?: RhythmTicketReward | null) => (t ? `${t.count} 张${t.label}` : '')

async function load(): Promise<void> {
  try {
    data.value = await rhythmApi.overview()
  } catch (error) {
    notify(messageOf(error), true)
  }
}

const entryCost = computed(() => {
  const rw = (config.value as { reward?: { entry_cost?: number } }).reward
  return rewards.value?.day.entry_cost ?? rw?.entry_cost ?? 50
})

function newClientId(): string {
  const bytes = new Uint8Array(12)
  crypto.getRandomValues(bytes)
  return `rhythm-${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
}

async function start(): Promise<void> {
  if (playing.value || submitting.value) return
  if (!(await identity.requireLogin('/bet?sub=challenge'))) return
  if (!loggedIn.value) {
    notify('请先登录后再挑战', true)
    return
  }
  const clientId = newClientId()
  if (entryCost.value > 0) {
    try {
      const started = await rhythmApi.start(clientId)
      identity.setBalance(started.balance)
      notify(`已消耗 ${started.entry_cost} 积分开始挑战`)
    } catch (error) {
      notify(messageOf(error), true)
      return
    }
  }
  result.value = null
  playing.value = true
  let res
  try {
    res = await game.value!.startChallenge(clientId)
  } catch {
    return // cancelled / unmounted
  } finally {
    playing.value = false
  }
  const payload: RhythmAttemptInput = {
    client_id: res.clientId,
    duration_ms: res.durationMs,
    passed_notes: res.passedNotes,
    score: res.score,
    tier: res.tier,
    avg_score: res.avgScore,
  }
  await submitPayload(payload)
}

async function submitPayload(payload: RhythmAttemptInput): Promise<void> {
  submitting.value = true
  try {
    const out = await rhythmApi.submit(payload)
    savePending(null)
    result.value = { attempt: out.attempt, duration_ms: payload.duration_ms }
    if (out.balance !== undefined) identity.setBalance(out.balance)
    if (data.value) data.value.rewards = out.rewards
    await load()
  } catch (error) {
    savePending(payload)
    notify(`成绩提交失败（已暂存本地，可点击重试）：${messageOf(error)}`, true)
  } finally {
    submitting.value = false
  }
}

async function retryPending(): Promise<void> {
  if (!pending.value || submitting.value) return
  await submitPayload(pending.value)
}

function giveUp(): void {
  game.value?.giveUp()
}

const KIND_LABEL: Record<RhythmRewardKind, string> = { day: '今日奖励', next: '次日补领', week: '周奖励', month: '月奖励' }

async function claim(kind: RhythmRewardKind, period: string): Promise<void> {
  claiming.value = kind
  try {
    const res = await rhythmApi.claim({ kind, period })
    identity.setBalance(res.balance)
    if (data.value) data.value.rewards = res.rewards
    const parts: string[] = []
    if (res.credited > 0) parts.push(`${res.credited} 积分`)
    if (res.tickets_granted) parts.push(ticketText(res.tickets_granted))
    notify(`${KIND_LABEL[kind]}已领取 ${parts.join(' + ')}，当前余额 ${res.balance}`)
    await load()
  } catch (error) {
    notify(messageOf(error), true)
  } finally {
    claiming.value = ''
  }
}

interface PeriodRow { kind: RhythmRewardKind; label: string; hint: string; r: RhythmPeriodReward }
const periodRows = computed<PeriodRow[]>(() => {
  const rw = rewards.value
  if (!rw) return []
  const c = config.value as { reward?: { week_multiplier: number; month_multiplier: number } }
  return [
    { kind: 'next', label: '次日奖励', hint: '上一工作日冠军再领一份积分；前 10 名额外领抽卡券', r: rw.next },
    { kind: 'week', label: `周奖励 ×${c.reward?.week_multiplier ?? 2}`, hint: '上周（周一至周五）榜首，本周内领取', r: rw.week },
    { kind: 'month', label: `月奖励 ×${c.reward?.month_multiplier ?? 3}`, hint: '上月榜首，本月内领取', r: rw.month },
  ]
})

function periodState(r: RhythmPeriodReward): string {
  const hasTickets = !!r.tickets
  if (r.claimable) return '可领取'
  if (hasTickets && r.tickets_claimed && (!r.is_champion || r.claimed)) return '已领取'
  if (r.claimed && !r.tickets_claimable) return '已领取'
  if (!r.champion) return '暂无冠军'
  if (r.is_champion && r.amount === 0 && !r.tickets_claimable) return '冠军当日未打卡，积分不可领'
  return r.is_champion || hasTickets ? '暂不可领' : '仅冠军/前十可领'
}

const isMine = (row: RhythmBoardRow) => !!board.value?.mine && row.user_id === board.value.mine.user_id

onMounted(async () => {
  loadPending()
  await identity.refresh().catch(() => undefined)
  await load()
})
</script>

<template>
  <div class="rc">
    <div v-if="notice" class="rc-notice" :class="{ 'is-error': noticeError }">{{ notice }}</div>

    <div class="rc-view-tabs" role="tablist" aria-label="节奏挑战视图">
      <button
        v-for="t in viewTabs"
        :key="t.key"
        type="button"
        role="tab"
        :aria-selected="viewKey === t.key"
        class="rc-view-tab"
        :class="{ active: viewKey === t.key }"
        @click="viewKey = t.key"
      >
        {{ t.label }}
        <span v-if="t.key === 'rewards' && claimableCount > 0" class="rc-badge">{{ claimableCount }}</span>
      </button>
    </div>

    <section v-show="viewKey === 'play'" class="rc-section">
      <h2 class="rc-title">🥁 节奏挑战</h2>
      <p class="rc-rules">
        每次挑战消耗 <strong>{{ entryCost }} 积分</strong>（得分 1:1 计入奖励分）。按住空格或大按钮跟<strong>长条</strong>收紧、<strong>短块</strong>快点。共 {{ ch.lives }} 条命，通过线随时间从 {{ ch.start_threshold }} 升至 {{ ch.end_threshold }} 分。
        <button class="rc-link" type="button" @click="showRules = !showRules">{{ showRules ? '收起规则' : '规则与奖励说明' }}</button>
      </p>
      <div v-if="showRules" class="rc-rules-box">
        <p>每次挑战开局扣取 {{ entryCost }} 积分，取消了次数倍率，最高分直接按 1:1 计入奖励分。</p>
        <p>休息日（周末/节假日）也能挑战并领取每日奖励，但不参与排名。</p>
        <p>每日奖励 = 当天最高得分，封顶为当日打卡积分的 25%（须完成当日打卡才能解锁）。</p>
        <div v-if="rankTicketLines.length">
          <strong>工作日日榜抽卡券（次日领取）：</strong>
          <span v-for="(line, i) in rankTicketLines" :key="line">{{ i ? ' · ' : '' }}{{ line }}</span>
        </div>
      </div>
      <div v-if="rewards" class="rc-play-stats">
        <div class="rc-reward-nums">
          <div><small>今日次数</small><b>{{ rewards.day.attempts }}</b></div>
          <div><small>最高原始分</small><b>{{ rewards.day.best_score }}</b></div>
          <div><small>最高计入分</small><b>{{ rewards.day.best_eligible }}</b></div>
          <div><small>今日打卡积分</small><b>{{ rewards.day.checkin_points }}</b></div>
          <div><small>上限（打卡 25%）</small><b>{{ rewards.day.cap }}</b></div>
          <div><small>每次消耗</small><b>{{ entryCost }} 分</b></div>
        </div>
        <div v-if="rewards.day.cap > 0" class="rc-progress-wrap">
          <div class="rc-progress-head">
            <span>今日封顶进度</span>
            <span>{{ rewards.day.amount }} / {{ rewards.day.cap }} 积分（{{ capPercent }}%）</span>
          </div>
          <div class="rc-progress-bar"><div class="rc-progress-fill" :style="{ width: `${capPercent}%` }"></div></div>
        </div>
        <p v-else-if="rewards.day.has_checkin === false" class="rc-tip">
          今日尚未完成打卡：先回首页打卡后即可解锁今日奖励积分（以及作为冠军时的周/月/次日积分）。
        </p>
      </div>
      <RhythmGame ref="game" :config="config" :show-figure="true" :disabled="submitting" :no-practice="true" :start-label="entryCost > 0 ? `开始挑战（-${entryCost} 积分）` : '开始挑战'" @start="start" />
      <div class="rc-actions">
        <button v-if="playing" class="rc-btn rc-btn-ghost" type="button" @click="giveUp">放弃 / 结束</button>
        <span v-else-if="submitting" class="rc-guest">提交成绩中…</span>
        <button v-if="pending && !playing" class="rc-btn rc-btn-warn" type="button" :disabled="submitting" @click="retryPending">
          重试提交上次成绩（{{ pending.score }} 分）
        </button>
        <span v-if="!loggedIn" class="rc-guest">登录后才能挑战并领取奖励，目前仅可查看规则与榜单。</span>
      </div>

      <div v-if="result" class="rc-result">
        <div class="rc-result-head">
          🎉 本次成绩
          <span v-if="dayGapText" class="rc-result-rank">{{ dayGapText }}</span>
        </div>
        <div class="rc-result-grid">
          <div><small>得分</small><b>{{ result.attempt.score }}</b></div>
          <div><small>用时</small><b>{{ durationText(result.duration_ms) }}</b></div>
          <div><small>段位</small><b>{{ tierName(result.attempt.tier) }}</b></div>
          <div><small>今日第几次</small><b>{{ result.attempt.attempt_no }}</b></div>
          <div><small>计入奖励分</small><b>{{ result.attempt.eligible_points }}</b></div>
        </div>
      </div>
    </section>

    <section v-if="rewards && viewKey === 'rewards'" class="rc-section">
      <h2 class="rc-title">🎁 奖励</h2>
      <div class="rc-reward-main">
        <div class="rc-claim-row">
          <div class="rc-claim-info">
            <span class="rc-claim-label">今日奖励</span>
            <strong>{{ rewards.day.amount }} 积分</strong>
            <span class="rc-claim-state">{{ rewards.day.claimed ? '已领取' : rewards.day.claimable ? '可领取' : '暂不可领' }}</span>
          </div>
          <button
            class="rc-btn rc-btn-primary"
            type="button"
            :disabled="!rewards.day.claimable || !!claiming"
            @click="claim('day', rewards.day.period)"
          >{{ claiming === 'day' ? '领取中…' : '领取' }}</button>
        </div>
        <p class="rc-tip">
          奖励 = 当日最高得分，且不超过今日打卡积分的 25%。{{ rewards.day.ranked ? '' : '今天是休息日：可以挑战并领取每日奖励，但不参与排名。' }}
        </p>
      </div>

      <div v-for="p in periodRows" :key="p.kind" class="rc-claim-row">
        <div class="rc-claim-info">
          <span class="rc-claim-label">{{ p.label }}</span>
          <span class="rc-claim-hint">{{ p.hint }}</span>
          <span class="rc-claim-hint">冠军：{{ p.r.champion ? '@' + p.r.champion : '—' }}<template v-if="p.r.is_champion">（就是你）</template></span>
          <span v-if="p.kind === 'next' && p.r.rank" class="rc-claim-hint">你的上工作日名次：第 {{ p.r.rank }} 名</span>
          <strong>
            {{ p.r.amount }} 积分
            <template v-if="p.r.tickets"> + {{ ticketText(p.r.tickets) }}</template>
            <em>{{ periodState(p.r) }}</em>
          </strong>
        </div>
        <button
          class="rc-btn rc-btn-primary"
          type="button"
          :disabled="!p.r.claimable || !!claiming"
          @click="claim(p.kind, p.r.period)"
        >{{ claiming === p.kind ? '领取中…' : '领取' }}</button>
      </div>
    </section>

    <section v-show="viewKey === 'board'" class="rc-section">
      <h2 class="rc-title">🏆 排行榜</h2>
      <div class="rc-tabs">
        <button
          v-for="t in boardTabs"
          :key="t.key"
          type="button"
          class="rc-tab"
          :class="{ active: boardKey === t.key }"
          @click="boardKey = t.key"
        >{{ t.label }}</button>
      </div>
      <p v-if="board && !board.ranked" class="rc-tip">休息日不参与排名，此榜仅展示最近一个工作日区间的成绩。</p>
      <ScrollTable :min-rows="4" :max-rows="10" :row-height="48">
        <table class="rank-table">
          <thead>
            <tr><th>排名</th><th>用户名</th><th>得分</th><th>用时</th><th>段位</th></tr>
          </thead>
          <tbody>
            <tr v-if="!data"><td colspan="5" class="rc-empty">正在读取榜单…</td></tr>
            <tr v-else-if="!board?.rows.length"><td colspan="5" class="rc-empty">还没有成绩，来当第一个吧。</td></tr>
            <tr v-for="row in board?.rows ?? []" :key="row.user_id" :class="{ 'current-user': isMine(row) }">
              <td>
                <span v-if="row.rank <= 3" class="rank-badge" :class="`rank-${row.rank}`">{{ row.rank }}</span>
                <template v-else>{{ row.rank }}</template>
              </td>
              <td>@{{ row.username }}</td>
              <td>{{ row.score }}</td>
              <td>{{ durationText(row.duration_ms) }}</td>
              <td>{{ tierName(row.tier) }}</td>
            </tr>
            <template v-if="mineOutside && board?.mine">
              <tr><td colspan="5" class="rc-empty">…</td></tr>
              <tr class="current-user">
                <td>{{ board.mine.rank }}</td>
                <td>@{{ board.mine.username }}（我）</td>
                <td>{{ board.mine.score }}</td>
                <td>{{ durationText(board.mine.duration_ms) }}</td>
                <td>{{ tierName(board.mine.tier) }}</td>
              </tr>
            </template>
          </tbody>
        </table>
      </ScrollTable>
    </section>
  </div>
</template>

<style scoped>
.rc-notice {
  padding: 10px 14px;
  border-radius: 10px;
  background: rgba(13, 148, 136, 0.12);
  color: #0f766e;
  font-size: 14px;
  margin-bottom: 16px;
}
.rc-notice.is-error { background: rgba(220, 38, 38, 0.1); color: #b91c1c; }
.rc-view-tabs {
  display: inline-flex;
  gap: 6px;
  padding: 4px;
  margin-bottom: 14px;
  border-radius: 12px;
  background: #edf4f3;
  border: 1px solid #d7e3e1;
}
.rc-view-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 16px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: #4b5c5b;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s, color 0.15s, box-shadow 0.15s;
}
.rc-view-tab:hover { color: #0f766e; }
.rc-view-tab.active {
  background: #fff;
  color: #0f766e;
  box-shadow: 0 1px 4px rgba(15, 118, 110, 0.12);
}
.rc-badge {
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: #ef4444;
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  line-height: 18px;
  text-align: center;
}
.rc-section {
  background: #fff;
  border: 1px solid #e6eeed;
  border-radius: 16px;
  padding: 20px;
  margin-bottom: 18px;
}
.rc-title { font-size: 16px; font-weight: 700; margin: 0 0 14px; color: #1f2937; }
.rc-rules { font-size: 13px; line-height: 1.7; color: #5b6b6a; margin: 0 0 14px; }
.rc-rules strong { color: #0f766e; }
.rc-tip {
  font-size: 12px;
  color: #b45309;
  background: rgba(217, 119, 6, 0.08);
  border: 1px solid rgba(217, 119, 6, 0.2);
  border-radius: 10px;
  padding: 8px 12px;
  margin: 10px 0;
  line-height: 1.5;
}
.rc-actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 14px; }
.rc-guest { font-size: 12px; color: #9aa8a6; }
.rc-btn {
  border: none;
  border-radius: 10px;
  padding: 10px 18px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.15s;
}
.rc-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.rc-btn-primary { background: #0d9488; color: #fff; }
.rc-btn-primary:hover:not(:disabled) { background: #0f766e; }
.rc-btn-ghost { background: transparent; color: #6b7c7a; border: 1px solid #d1dbd9; }
.rc-btn-ghost:hover:not(:disabled) { border-color: #f0a3a3; color: #dc2626; }
.rc-btn-warn { background: #d97706; color: #fff; }
.rc-btn-warn:hover:not(:disabled) { background: #b45309; }
.rc-rules-box {
  background: #f5f9f8;
  border: 1px solid #d7e3e1;
  border-radius: 10px;
  padding: 10px 14px;
  margin: -6px 0 14px;
  font-size: 12px;
  color: #4b5c5b;
  line-height: 1.7;
}
.rc-rules-box p { margin: 0 0 4px; }
.rc-play-stats { margin-bottom: 14px; }
.rc-progress-wrap { margin-top: 10px; }
.rc-progress-head { display: flex; justify-content: space-between; font-size: 12px; color: #5b6b6a; margin-bottom: 4px; }
.rc-progress-bar { height: 8px; border-radius: 999px; background: #e6eeed; overflow: hidden; }
.rc-progress-fill { height: 100%; background: linear-gradient(90deg, #14b8a6, #0d9488); transition: width 0.25s ease; }
.rc-result {
  margin-top: 16px;
  padding: 14px;
  border-radius: 12px;
  background: rgba(20, 184, 166, 0.07);
  border: 1px solid rgba(20, 184, 166, 0.2);
}
.rc-result-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-size: 14px; font-weight: 700; color: #0f766e; margin-bottom: 10px; }
.rc-result-rank { font-size: 12px; font-weight: 600; color: #0d9488; }
.rc-result-grid, .rc-reward-nums {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 8px;
}
.rc-result-grid > div, .rc-reward-nums > div {
  padding: 8px 10px;
  background: #fff;
  border: 1px solid #e6eeed;
  border-radius: 10px;
  text-align: center;
}
.rc-result-grid small, .rc-reward-nums small { display: block; font-size: 11px; color: #7a8a89; }
.rc-result-grid b, .rc-reward-nums b { font-size: 16px; color: #134e4a; font-variant-numeric: tabular-nums; }
.rc-reward-main { margin-bottom: 14px; }
.rc-claim-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px;
  border-radius: 12px;
  background: rgba(20, 184, 166, 0.07);
  margin-top: 10px;
}
.rc-claim-info { display: flex; flex-direction: column; gap: 3px; font-size: 13px; color: #374151; min-width: 0; }
.rc-claim-label { font-weight: 700; }
.rc-claim-hint { font-size: 12px; color: #7a8a89; }
.rc-claim-info strong { color: #0d9488; }
.rc-claim-info em { font-style: normal; font-size: 12px; font-weight: 500; color: #7a8a89; margin-left: 6px; }
.rc-claim-state { font-size: 12px; color: #7a8a89; }
.rc-link {
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  color: #0d9488;
  cursor: pointer;
  text-decoration: underline;
}
.rc-coef { margin: 8px 0 0; padding-left: 20px; font-size: 12px; color: #5b6b6a; line-height: 1.7; }
.rc-tabs { display: flex; gap: 8px; margin-bottom: 12px; }
.rc-tab {
  height: 30px;
  padding: 0 14px;
  border-radius: 999px;
  border: 1px solid #d7e3e1;
  background: #fff;
  color: #374151;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.rc-tab:hover { border-color: #0d9488; color: #0f766e; }
.rc-tab.active { background: #0d9488; border-color: #0d9488; color: #fff; }
.rc-empty { text-align: center !important; color: #9aa8a6 !important; font-weight: 400 !important; }
</style>
