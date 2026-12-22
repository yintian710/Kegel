<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { bets as betsApi, type BetItem, type BetBoardData, type BetsData } from '../api'
import RhythmChallenge from '../components/RhythmChallenge.vue'
import { useBodyAttributes } from '../composables/useBodyAttributes'
import { useIdentity } from '../composables/useIdentity'

useBodyAttributes({})
const identity = useIdentity()
const data = ref<BetsData | null>(null)
const boardData = ref<BetBoardData | null>(null)
const loading = ref(false)
const busy = ref(false)
const notice = ref('')
const noticeError = ref(false)
let noticeTimer: number | undefined

// 「怡情」模块下的子功能（master-detail，左侧导航切换）。当前实现「打卡杠杆」，可继续扩展。
type SubKey = 'leverage' | 'challenge'
const subs: Array<{ key: SubKey; icon: string; label: string }> = [
  { key: 'leverage', icon: '🎲', label: '打卡杠杆' },
  { key: 'challenge', icon: '🥁', label: '节奏挑战' },
]
const route = useRoute()
const activeSub = ref<SubKey>(route.query.sub === 'challenge' ? 'challenge' : 'leverage')

const selectedDays = ref<number | null>(null)
const stakeInput = ref<number>(100)
const mottoInput = ref('')
const optInBoard = ref(false)
const MOTTO_MAX = 30

const myUsername = computed(() => identity.user.value?.username ?? '')

// 补写决心弹窗
const mottoDialog = ref<HTMLDialogElement | null>(null)
const mottoTarget = ref<BetItem | null>(null)
const publishDialog = ref<HTMLDialogElement | null>(null)
const publishTarget = ref<BetItem | null>(null)
const mottoEdit = ref('')

function openMottoEditor(bet: BetItem): void {
  mottoTarget.value = bet
  mottoEdit.value = bet.motto || ''
  mottoDialog.value?.showModal()
}

async function publishBet(bet: BetItem): Promise<void> {
  publishTarget.value = bet
  publishDialog.value?.showModal()
}

async function confirmPublish(): Promise<void> {
  const bet = publishTarget.value
  if (!bet) return
  busy.value = true
  try {
    await betsApi.publish(bet.id)
    notify('已公开到线上赌局')
    publishDialog.value?.close()
    publishTarget.value = null
    await refresh()
  } catch (error) {
    notify(messageOf(error), true)
  } finally {
    busy.value = false
  }
}

async function confirmMotto(): Promise<void> {
  const bet = mottoTarget.value
  if (!bet) return
  busy.value = true
  try {
    await betsApi.setMotto(bet.id, mottoEdit.value.trim())
    notify('决心已更新')
    mottoDialog.value?.close()
    mottoTarget.value = null
    await refresh()
  } catch (error) {
    notify(messageOf(error), true)
  } finally {
    busy.value = false
  }
}

function notify(message: string, isError = false): void {
  notice.value = message
  noticeError.value = isError
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { notice.value = '' }, 4000)
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

const tiers = computed(() => data.value?.tiers ?? [])
const pool = computed(() => data.value?.pool ?? 0)
const active = computed(() => data.value?.active ?? null)
const stakeMax = computed(() => data.value?.stake_max ?? 10000)

const pendingClaims = computed(() => (data.value?.items ?? []).filter(
  (b) => b.status === 'won' && b.claim_status === 'unclaimed'))

// 线上赌局按状态分组
type BoardCat = 'active' | 'won' | 'lost' | 'cancelled' | 'all'
const boardSections = computed(() => {
  const g = boardData.value?.groups
  return [
    { key: 'active', label: '🔥 进行中', items: g?.active ?? [] },
    { key: 'won', label: '🏆 已获胜', items: g?.won ?? [] },
    { key: 'lost', label: '💤 未达成', items: g?.lost ?? [] },
    { key: 'cancelled', label: '🚩 已取消', items: g?.cancelled ?? [] },
  ] as Array<{ key: Exclude<BoardCat, 'all'>; label: string; items: BetItem[] }>
})

// 顶部胶囊分类标签：全部 + 各状态（带数量）
const boardTab = ref<BoardCat>('all')
const boardTabs = computed(() => {
  const total = boardSections.value.reduce((n, s) => n + s.items.length, 0)
  return [
    { key: 'all' as BoardCat, label: '📋 全部', count: total },
    ...boardSections.value.map((s) => ({ key: s.key as BoardCat, label: s.label, count: s.items.length })),
  ]
})

// 当前选中分类下的赌局行（全部则合并四类，按状态顺序）
const boardRows = computed(() => {
  if (boardTab.value === 'all') {
    return boardSections.value.flatMap((s) => s.items.map((b) => ({ bet: b, cat: s.key })))
  }
  const sec = boardSections.value.find((s) => s.key === boardTab.value)
  return (sec?.items ?? []).map((b) => ({ bet: b, cat: sec!.key }))
})

function boardProgressText(b: BetItem): string {
  const done = b.progress?.done ?? 0
  const total = b.progress?.total ?? b.target_n
  if (b.status === 'won') return '已完成'
  if (b.status === 'lost') return `${done}/${total} 断卡`
  if (b.status === 'cancelled') return `${done}/${total} 取消`
  return `${done}/${total}`
}

// 选中的档位（默认第一个）
const selectedTier = computed(() => {
  if (selectedDays.value != null) {
    return tiers.value.find((t) => t.days === selectedDays.value) ?? tiers.value[0] ?? null
  }
  return tiers.value[0] ?? null
})

function multiplierLabel(bp: number): string {
  return `×${(bp / 10000).toFixed(bp % 10000 === 0 ? 0 : 1)}`
}

const projectPayout = computed(() => {
  const tier = selectedTier.value
  const stake = Number(stakeInput.value) || 0
  if (!tier || stake <= 0) return 0
  return Math.floor(stake * tier.multiplier_bp / 10000)
})

async function refresh(): Promise<void> {
  loading.value = true
  try {
    const [main, board] = await Promise.all([
      betsApi.get(),
      betsApi.board().catch(() => null),
    ])
    data.value = main
    boardData.value = board
    const firstTier = tiers.value[0]
    if (selectedDays.value == null && firstTier) selectedDays.value = firstTier.days
  } finally {
    loading.value = false
  }
}

async function openBet(): Promise<void> {
  if (!selectedTier.value) return
  const stake = Number(stakeInput.value)
  if (!Number.isInteger(stake) || stake < 1 || stake > stakeMax.value) {
    notify(`本金需为 1–${stakeMax.value} 的整数`, true)
    return
  }
  busy.value = true
  try {
    await betsApi.open({ target_n: selectedTier.value.days, stake, motto: mottoInput.value.trim(), board_opt_in: optInBoard.value })
    notify(`押注成功，赌接下来 ${selectedTier.value.days} 个工作日连续打卡！`)
    selectedDays.value = null
    mottoInput.value = ''
    optInBoard.value = false
    await refresh()
  } catch (error) {
    notify(messageOf(error), true)
  } finally {
    busy.value = false
  }
}

async function claim(bet: BetItem): Promise<void> {
  busy.value = true
  try {
    const res = await betsApi.claim(bet.id)
    notify(res.claimed > 0 ? `已领取 ${res.claimed} 积分` : '已领取过')
    await refresh()
  } catch (error) {
    notify(messageOf(error), true)
  } finally {
    busy.value = false
  }
}

const cancelDialog = ref<HTMLDialogElement | null>(null)
const cancelTarget = ref<BetItem | null>(null)

const cancelPreview = computed(() => {
  const bet = cancelTarget.value
  if (!bet) return { refund: 0, fund: 0 }
  const refund = Math.floor(bet.stake / 2)
  return { refund, fund: bet.stake - refund }
})

function askCancel(bet: BetItem): void {
  cancelTarget.value = bet
  cancelDialog.value?.showModal()
}

async function confirmCancel(): Promise<void> {
  const bet = cancelTarget.value
  if (!bet) return
  busy.value = true
  try {
    const res = await betsApi.cancel(bet.id)
    notify(`已取消：返还 ${res.refund} 积分，${res.pool_add} 积分进入杠杆基金`)
    cancelDialog.value?.close()
    cancelTarget.value = null
    await refresh()
  } catch (error) {
    notify(messageOf(error), true)
  } finally {
    busy.value = false
  }
}

function statusLabel(bet: BetItem): { text: string; tone: string } {
  if (bet.status === 'active') return { text: '进行中', tone: 'active' }
  if (bet.status === 'won') {
    return bet.claim_status === 'claimed' ? { text: '已领取', tone: 'won' } : { text: '待领取', tone: 'pending' }
  }
  if (bet.status === 'cancelled') return { text: '已取消', tone: 'cancelled' }
  return { text: '已失败', tone: 'lost' }
}

function progressPercent(bet: BetItem): string {
  const done = bet.progress?.done ?? 0
  const total = bet.progress?.total ?? bet.target_n
  if (!total) return '0%'
  return `${Math.min(100, Math.round((done / total) * 100))}%`
}

async function loadLeverage(): Promise<void> {
  if (data.value) return
  if (await identity.requireLogin('/bet')) {
    await refresh()
  }
}

function selectSub(key: SubKey): void {
  activeSub.value = key
  if (key === 'leverage') void loadLeverage()
}

onMounted(() => {
  if (activeSub.value === 'leverage') void loadLeverage()
})

onBeforeUnmount(() => {
  window.clearTimeout(noticeTimer)
})
</script>

<template>
  <main class="bet-page-wrapper">
    <header class="bet-hero-header">
      <div class="bet-brand-info">
        <div class="bet-badge-icon">🎲</div>
        <div>
          <h1 class="bet-title">怡情</h1>
          <p class="bet-subtitle">以积分怡情，用坚持下注 · 选择一个功能开始</p>
        </div>
      </div>
    </header>

    <div v-if="notice" class="bet-notice" :class="{ 'is-error': noticeError }">{{ notice }}</div>

    <!-- Master-Detail：左侧子功能导航 + 右侧内容 -->
    <section class="bet-master-detail">
      <aside class="bet-sidebar">
        <div class="bet-nav-list">
          <button
            v-for="s in subs"
            :key="s.key"
            type="button"
            class="bet-nav-item"
            :class="{ active: activeSub === s.key }"
            @click="selectSub(s.key)"
          >
            <span class="bet-nav-icon">{{ s.icon }}</span>
            <span class="bet-nav-text">{{ s.label }}</span>
            <span v-if="activeSub === s.key" class="bet-nav-arrow">➔</span>
          </button>
        </div>
      </aside>

      <div class="bet-detail-panel">
        <RhythmChallenge v-if="activeSub === 'challenge'" />
        <template v-if="activeSub === 'leverage'">
          <!-- 杠杆基金 -->
          <section class="bet-section bet-fund-card">
            <div class="bet-fund-info">
              <span class="bet-fund-label">杠杆基金</span>
              <span class="bet-fund-value">{{ pool }}</span>
            </div>
            <span class="bet-fund-hint">失败本金的一半会进入杠杆基金，下次赢时按本次赢利额返还，直到取完</span>
          </section>

          <!-- 待领取 -->
          <section v-if="pendingClaims.length" class="bet-section bet-claim-section">
            <h2 class="bet-section-title">🎉 可领取的奖金</h2>
            <div v-for="b in pendingClaims" :key="b.id" class="bet-claim-row">
              <div class="bet-claim-info">
                <span>赌 {{ b.target_n }} 个工作日 · 本金 {{ b.stake }}</span>
                <strong>本金×{{ multiplierLabel(b.multiplier_bp) }}，领取时额外按赢利返还奖池</strong>
              </div>
              <button class="bet-btn bet-btn-primary" :disabled="busy" @click="claim(b)">领取</button>
            </div>
          </section>

          <!-- 当前赌局 -->
          <section v-if="active" class="bet-section">
            <h2 class="bet-section-title">🎯 进行中的赌局</h2>
            <div class="bet-active-card">
              <div class="bet-active-head">
                <span class="bet-tag">{{ multiplierLabel(active.multiplier_bp) }} · 本金 {{ active.stake }}</span>
                <span class="bet-active-deadline">截止 {{ active.deadline_day }}</span>
              </div>
              <div class="bet-progress-bar">
                <div class="bet-progress-fill" :style="{ width: progressPercent(active) }"></div>
              </div>
              <div class="bet-progress-text">
                已完成 {{ active.progress?.done ?? 0 }} / {{ active.progress?.total ?? active.target_n }} 个工作日
                <span v-if="active.progress?.remaining">· 还剩 {{ active.progress.remaining }} 天</span>
              </div>
              <div class="bet-active-actions">
                <button class="bet-btn bet-btn-ghost" :disabled="busy" @click="askCancel(active)">取消赌局（返还一半本金）</button>
              </div>
            </div>
          </section>

          <!-- 开赌 -->
          <section v-else class="bet-section">
            <h2 class="bet-section-title">开一局</h2>
            <p class="bet-section-tip">⚠️ 同一时间只能进行一个杠杆，正在进行中的赌局需等待结算或取消后才能开新的。</p>
            <div class="bet-tiers">
              <button
                v-for="t in tiers"
                :key="t.days"
                type="button"
                class="bet-tier-card"
                :class="{ 'is-selected': selectedTier?.days === t.days }"
                @click="selectedDays = t.days"
              >
                <span class="bet-tier-days">{{ t.days }} 天</span>
                <span class="bet-tier-multi">{{ multiplierLabel(t.multiplier_bp) }}</span>
                <span class="bet-tier-hint">连续 {{ t.days }} 个工作日打卡</span>
              </button>
            </div>

            <div class="bet-stake-row">
              <label class="bet-stake-label">押注本金</label>
              <input v-model.number="stakeInput" type="number" min="1" :max="stakeMax" class="bet-stake-input" />
              <span class="bet-stake-max">上限 {{ stakeMax }}</span>
            </div>

            <div class="bet-motto-row">
              <label class="bet-stake-label">立下决心<span class="bet-motto-optional">（可选，会展示在线上赌局）</span></label>
              <div class="bet-motto-input-wrap">
                <input
                  v-model="mottoInput"
                  type="text"
                  :maxlength="MOTTO_MAX"
                  placeholder="写一句宣言，让大家看到你的决心"
                  class="bet-motto-input"
                />
                <span class="bet-motto-count">{{ mottoInput.length }}/{{ MOTTO_MAX }}</span>
              </div>
            </div>

            <label class="bet-optin-row">
              <input v-model="optInBoard" type="checkbox" class="bet-optin-check" />
              <span>参与线上赌局（勾选后本局会展示在「线上赌局」，即使失败/取消也保留）</span>
            </label>

            <div class="bet-preview">
              赢了可领 <strong>{{ projectPayout }}</strong> 积分
              <span class="bet-preview-hint">（本金×倍率，另有杠杆基金返还）</span>
            </div>

            <button class="bet-btn bet-btn-primary bet-btn-lg" :disabled="busy || loading" @click="openBet">
              押注开提
            </button>
          </section>

          <!-- 历史 -->
          <section class="bet-section">
            <h2 class="bet-section-title">历史赌局</h2>
            <div v-if="!data?.items?.length" class="bet-empty">还没有赌局记录，开一局试试吧。</div>
            <div v-else class="bet-history">
              <div v-for="b in data.items" :key="b.id" class="bet-history-row">
                <div class="bet-history-main">
                  <span class="bet-status" :class="'tone-' + statusLabel(b).tone">{{ statusLabel(b).text }}</span>
                  <span class="bet-history-desc">赌 {{ b.target_n }} 个工作日 · {{ multiplierLabel(b.multiplier_bp) }}</span>
                </div>
                <div class="bet-history-nums">
                  <span class="bet-num">本金 {{ b.stake }}</span>
                  <span v-if="b.status === 'won'" class="bet-num bet-num-win">+{{ b.payout || b.pending_payout }}</span>
                  <span v-else-if="b.status === 'lost'" class="bet-num bet-num-lost">杠杆基金 +{{ b.payout }}</span>
                  <span v-else-if="b.status === 'cancelled'" class="bet-num bet-num-lost">返还 {{ b.payout }}</span>
                  <span v-if="b.board_opt_in" class="bet-pub-tag">已公开</span>
                  <button
                    v-else-if="b.status === 'active'"
                    class="bet-pub-btn"
                    type="button"
                    :disabled="busy"
                    @click="publishBet(b)"
                  >公开到线上赌局</button>
                </div>
              </div>
            </div>
          </section>

          <!-- 线上赌局：勾选参与的赌局，按状态分组展示 -->
          <section class="bet-section">
            <h2 class="bet-section-title">🌐 线上赌局
              <span class="bet-board-count">{{ boardData?.total ?? 0 }} 人立下决心</span>
            </h2>
            <div v-if="!boardData?.total" class="bet-empty">还没有人公开挑战，勾选「参与线上赌局」来当第一个吧。</div>
            <template v-else>
              <div class="bet-board-tabs">
                <button
                  v-for="t in boardTabs"
                  :key="t.key"
                  type="button"
                  class="bet-board-tab"
                  :class="{ active: boardTab === t.key }"
                  @click="boardTab = t.key"
                >{{ t.label }} ({{ t.count }})</button>
              </div>
              <div v-if="!boardRows.length" class="bet-empty">该分类暂无赌局。</div>
              <div v-else class="bet-board">
                <div v-for="(row, idx) in boardRows" :key="row.bet.id" class="bet-board-row">
                  <span class="bet-board-rank" :class="'rank-' + row.cat">{{ idx + 1 }}</span>
                  <div class="bet-board-main">
                    <div class="bet-board-top">
                      <span class="bet-board-name">{{ row.bet.username }}</span>
                      <span class="bet-board-meta">{{ multiplierLabel(row.bet.multiplier_bp) }} · 本金 {{ row.bet.stake }}</span>
                    </div>
                    <div v-if="row.bet.motto" class="bet-board-motto">「{{ row.bet.motto }}」</div>
                    <div class="bet-board-bar">
                      <div class="bet-board-fill" :class="'fill-' + row.cat" :style="{ width: progressPercent(row.bet) }"></div>
                    </div>
                  </div>
                  <div class="bet-board-right">
                    <span class="bet-board-progress" :class="'prog-' + row.cat">{{ boardProgressText(row.bet) }}</span>
                    <button
                      v-if="row.bet.username === myUsername && !row.bet.motto"
                      class="bet-board-motto-btn"
                      type="button"
                      @click="openMottoEditor(row.bet)"
                    >添加决心</button>
                  </div>
                </div>
              </div>
            </template>
          </section>
        </template>
      </div>
    </section>
    <dialog ref="cancelDialog" class="bet-dialog-modal">
      <div class="bet-dialog-box">
        <div class="bet-dialog-hero">
          <div class="bet-dialog-icon">⚠️</div>
          <h2 class="bet-dialog-title">确认取消这局？</h2>
          <p class="bet-dialog-sub">取消后不可恢复，本金将按以下方式拆分：</p>
        </div>
        <div class="bet-dialog-info">
          <div class="bet-dialog-row">
            <span class="bet-dialog-label">返还本金</span>
            <span class="bet-dialog-val bet-dialog-refund">{{ cancelPreview.refund }} 积分</span>
          </div>
          <div class="bet-dialog-row">
            <span class="bet-dialog-label">进入杠杆基金</span>
            <span class="bet-dialog-val bet-dialog-fund">{{ cancelPreview.fund }} 积分</span>
          </div>
          <div class="bet-dialog-row">
            <span class="bet-dialog-label">本次本金</span>
            <span class="bet-dialog-val">{{ cancelTarget?.stake ?? 0 }} 积分</span>
          </div>
        </div>
        <div class="bet-dialog-actions">
          <button class="bet-dialog-cancel" type="button" :disabled="busy" @click="cancelDialog?.close()">再想想</button>
          <button class="bet-dialog-confirm" type="button" :disabled="busy" @click="confirmCancel">
            {{ busy ? '处理中…' : '确认取消' }}
          </button>
        </div>
      </div>
    </dialog>

    <!-- 补写/修改决心弹窗 -->
    <dialog ref="mottoDialog" class="bet-dialog-modal">
      <div class="bet-dialog-box">
        <div class="bet-dialog-hero">
          <div class="bet-dialog-icon motto">✍️</div>
          <h2 class="bet-dialog-title">立下决心</h2>
          <p class="bet-dialog-sub">写一句话，让大家看到你的决心（最多 {{ MOTTO_MAX }} 字，立下后不可修改）。</p>
        </div>
        <div class="bet-motto-input-wrap">
          <input v-model="mottoEdit" type="text" :maxlength="MOTTO_MAX" placeholder="写一句宣言…" class="bet-motto-input" />
          <span class="bet-motto-count">{{ mottoEdit.length }}/{{ MOTTO_MAX }}</span>
        </div>
        <div class="bet-dialog-actions">
          <button class="bet-dialog-cancel" type="button" :disabled="busy" @click="mottoDialog?.close()">取消</button>
          <button class="bet-dialog-confirm mint" type="button" :disabled="busy" @click="confirmMotto">
            {{ busy ? '保存中…' : '保存决心' }}
          </button>
        </div>
      </div>
    </dialog>

    <!-- 公开到线上赌局确认弹窗（不可撤销） -->
    <dialog ref="publishDialog" class="bet-dialog-modal">
      <div class="bet-dialog-box">
        <div class="bet-dialog-hero">
          <div class="bet-dialog-icon motto">📢</div>
          <h2 class="bet-dialog-title">公开到线上赌局？</h2>
          <p class="bet-dialog-sub">公开后所有人可在「线上赌局」看到这局及其进度，<strong>此操作不可撤销</strong>。</p>
        </div>
        <div class="bet-dialog-actions">
          <button class="bet-dialog-cancel" type="button" :disabled="busy" @click="publishDialog?.close()">再想想</button>
          <button class="bet-dialog-confirm mint" type="button" :disabled="busy" @click="confirmPublish">
            {{ busy ? '处理中…' : '确认公开' }}
          </button>
        </div>
      </div>
    </dialog>
  </main>
</template>

<style scoped>
.bet-page-wrapper {
  max-width: 1080px;
  margin: 0 auto;
  padding: 24px 16px 64px;
}
.bet-master-detail {
  display: grid;
  grid-template-columns: 240px 1fr;
  gap: 24px;
  align-items: start;
}
.bet-sidebar { display: flex; flex-direction: column; gap: 20px; position: sticky; top: 76px; }
.bet-nav-list { display: flex; flex-direction: column; gap: 8px; }
.bet-nav-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 18px;
  border-radius: var(--radius, 12px);
  background: var(--bg-card, #fff);
  border: 1px solid var(--border, #e6eeed);
  color: var(--text-main, #1f2937);
  cursor: pointer;
  text-align: left;
  transition: all 0.2s ease;
  box-shadow: var(--shadow-sm, 0 1px 3px rgba(0, 0, 0, 0.04));
  font-size: 14px;
  font-weight: 600;
}
.bet-nav-item:hover { background: var(--bg-card-subtle, #f8fbfa); border-color: var(--primary-border, #99f6e4); }
.bet-nav-item.active {
  background: var(--primary-light, rgba(20, 184, 166, 0.1));
  border-color: var(--primary, #0d9488);
  color: var(--primary, #0d9488);
  box-shadow: 0 4px 14px rgba(13, 148, 136, 0.15);
}
.bet-nav-icon { font-size: 16px; }
.bet-nav-text { flex: 1; }
.bet-nav-arrow { font-size: 13px; }
.bet-detail-panel { min-width: 0; }
@media (max-width: 720px) {
  .bet-master-detail { grid-template-columns: 1fr; }
  .bet-sidebar { position: static; }
  .bet-nav-list { flex-direction: row; flex-wrap: wrap; }
  .bet-nav-item { flex: 1 1 auto; }
  .bet-nav-arrow { display: none; }
}
.bet-hero-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
  padding: 18px 24px;
  background: var(--bg-card, #fff);
  border: 1px solid var(--border, #e6eeed);
  border-radius: var(--radius, 12px);
  box-shadow: var(--shadow-sm, 0 1px 3px rgba(0,0,0,0.04));
  margin-bottom: 20px;
}
.bet-brand-info { display: flex; align-items: center; gap: 14px; }
.bet-badge-icon {
  width: 42px; height: 42px; border-radius: 10px;
  background: var(--primary-light, rgba(20,184,166,0.1));
  border: 1px solid var(--primary-border, #99f6e4);
  display: flex; align-items: center; justify-content: center;
  font-size: 22px; flex-shrink: 0;
}
.bet-title {
  font-size: 20px; font-weight: 700; margin: 0;
  color: var(--text-main, #1f2937); letter-spacing: -0.01em;
}
.bet-subtitle { font-size: 13px; color: var(--text-muted, #5b6b6a); margin: 2px 0 0; }
.bet-fund-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  background: linear-gradient(135deg, #0f766e, #14b8a6) !important;
  border: none !important;
}
.bet-fund-info { display: flex; align-items: baseline; gap: 12px; color: #f0fdfa; }
.bet-fund-label { font-size: 14px; font-weight: 600; opacity: 0.9; }
.bet-fund-value { font-size: 30px; font-weight: 800; font-variant-numeric: tabular-nums; }
.bet-fund-hint { font-size: 12px; color: #f0fdfa; opacity: 0.82; max-width: 320px; line-height: 1.4; }
.bet-notice {
  padding: 10px 14px;
  border-radius: 10px;
  background: rgba(13, 148, 136, 0.12);
  color: #0f766e;
  font-size: 14px;
  margin-bottom: 16px;
}
.bet-notice.is-error { background: rgba(220, 38, 38, 0.1); color: #b91c1c; }
.bet-section {
  background: #fff;
  border: 1px solid #e6eeed;
  border-radius: 16px;
  padding: 20px;
  margin-bottom: 18px;
}
.bet-section-title { font-size: 16px; font-weight: 700; margin: 0 0 14px; color: #1f2937; }
.bet-section-tip {
  font-size: 13px;
  color: #b45309;
  background: rgba(217, 119, 6, 0.08);
  border: 1px solid rgba(217, 119, 6, 0.2);
  border-radius: 10px;
  padding: 9px 12px;
  margin: 0 0 16px;
  line-height: 1.5;
}
.bet-tiers { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }
.bet-tier-card {
  flex: 1 1 140px;
  border: 2px solid #e6eeed;
  background: #f8fafb;
  border-radius: 14px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  cursor: pointer;
  transition: all 0.15s;
  text-align: left;
}
.bet-tier-card:hover { border-color: #99f6e4; }
.bet-tier-card.is-selected {
  border-color: #14b8a6;
  background: rgba(20, 184, 166, 0.08);
  box-shadow: 0 0 0 3px rgba(20, 184, 166, 0.12);
}
.bet-tier-days { font-size: 17px; font-weight: 700; color: #134e4a; }
.bet-tier-multi { font-size: 22px; font-weight: 800; color: #0d9488; }
.bet-tier-hint { font-size: 11px; color: #7a8a89; }
.bet-stake-row { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; flex-wrap: wrap; }
.bet-motto-row { margin-bottom: 12px; }
.bet-motto-optional { font-size: 12px; color: #9aa8a6; margin-left: 6px; }
.bet-motto-input-wrap { position: relative; margin-top: 6px; }
.bet-motto-input {
  width: 100%;
  box-sizing: border-box;
  padding: 9px 68px 9px 12px;
  border: 1px solid #d1dbd9;
  border-radius: 10px;
  font-size: 14px;
}
.bet-motto-count { position: absolute; right: 12px; top: 50%; transform: translateY(-50%); font-size: 12px; color: #9aa8a6; }
.bet-stake-label { font-size: 14px; color: #374151; }
.bet-stake-input {
  width: 140px;
  padding: 9px 12px;
  border: 1px solid #d1dbd9;
  border-radius: 10px;
  font-size: 16px;
  font-variant-numeric: tabular-nums;
}
.bet-stake-max { font-size: 12px; color: #9aa8a6; }
.bet-preview { font-size: 14px; color: #374151; margin-bottom: 16px; }
.bet-preview strong { color: #0d9488; font-size: 18px; }
.bet-preview-hint { color: #9aa8a6; font-size: 12px; }
.bet-btn {
  border: none;
  border-radius: 10px;
  padding: 10px 18px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.15s;
}
.bet-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.bet-btn-primary { background: #0d9488; color: #fff; }
.bet-btn-primary:hover:not(:disabled) { background: #0f766e; }
.bet-btn-lg { width: 100%; padding: 14px; font-size: 16px; }
.bet-claim-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px;
  border-radius: 12px;
  background: rgba(20, 184, 166, 0.07);
  margin-bottom: 10px;
}
.bet-claim-info { display: flex; flex-direction: column; gap: 3px; font-size: 13px; color: #374151; }
.bet-claim-info strong { color: #0d9488; font-size: 13px; }
.bet-active-card { padding: 4px 0; }
.bet-active-actions { margin-top: 14px; }
.bet-btn-ghost {
  background: transparent;
  color: #6b7c7a;
  border: 1px solid #d1dbd9;
}
.bet-btn-ghost:hover:not(:disabled) { border-color: #f0a3a3; color: #dc2626; }
.bet-active-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.bet-tag {
  background: rgba(20, 184, 166, 0.12);
  color: #0f766e;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
}
.bet-active-deadline { font-size: 12px; color: #9aa8a6; }
.bet-progress-bar {
  height: 12px;
  background: #eef4f3;
  border-radius: 999px;
  overflow: hidden;
}
.bet-progress-fill {
  height: 100%;
  background: linear-gradient(90deg, #14b8a6, #0d9488);
  border-radius: 999px;
  transition: width 0.4s ease;
}
.bet-progress-text { margin-top: 8px; font-size: 13px; color: #5b6b6a; }
.bet-empty { font-size: 13px; color: #9aa8a6; padding: 8px 0; }
.bet-board-count { font-size: 12px; font-weight: 500; color: #7a8a89; margin-left: 8px; }
.bet-optin-row { display: flex; align-items: flex-start; gap: 8px; margin-bottom: 14px; font-size: 13px; color: #374151; cursor: pointer; line-height: 1.5; }
.bet-optin-check { margin-top: 2px; width: 16px; height: 16px; accent-color: #0d9488; flex-shrink: 0; cursor: pointer; }
.bet-board-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 4px 0 14px;
}
.bet-board-tab {
  display: inline-flex;
  align-items: center;
  height: 30px;
  padding: 0 14px;
  border-radius: 999px;
  border: 1px solid #d7e3e1;
  background: #ffffff;
  color: #374151;
  font-size: 13px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.18s ease, color 0.18s ease, border-color 0.18s ease;
}
.bet-board-tab:hover { border-color: #0d9488; color: #0f766e; }
.bet-board-tab.active {
  background: #0d9488;
  border-color: #0d9488;
  color: #ffffff;
}
.bet-board-tab.active:hover { color: #ffffff; }
.rank-active { background: rgba(20, 184, 166, 0.14); color: #0f766e; }
.rank-won { background: rgba(13, 148, 136, 0.14); color: #0d9488; }
.rank-lost { background: rgba(107, 114, 128, 0.12); color: #6b7280; }
.rank-cancelled { background: rgba(107, 114, 128, 0.12); color: #9aa8a6; }
.fill-won { background: linear-gradient(90deg, #34d399, #0d9488); }
.fill-lost { background: linear-gradient(90deg, #d1d5db, #9ca3af); }
.fill-cancelled { background: linear-gradient(90deg, #e5e7eb, #d1d5db); }
.prog-active { color: #0d9488; }
.prog-won { color: #0d9488; }
.prog-lost { color: #6b7280; }
.prog-cancelled { color: #9aa8a6; }
.bet-board { display: flex; flex-direction: column; gap: 10px; }
.bet-board-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--bg-subtle, #f8fafb);
  border: 1px solid var(--border, #eef4f3);
}
.bet-board-rank {
  flex: 0 0 24px;
  height: 24px;
  border-radius: 50%;
  background: rgba(20, 184, 166, 0.12);
  color: #0f766e;
  font-size: 12px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}
.bet-board-main { flex: 1; min-width: 0; }
.bet-board-top { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
.bet-board-name { font-size: 14px; font-weight: 600; color: var(--text-main, #1f2937); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bet-board-meta { font-size: 12px; color: #7a8a89; flex-shrink: 0; }
.bet-board-motto { font-size: 12px; color: #0f766e; margin-bottom: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bet-board-bar { height: 8px; background: #eef4f3; border-radius: 999px; overflow: hidden; }
.bet-board-fill { height: 100%; background: linear-gradient(90deg, #14b8a6, #0d9488); border-radius: 999px; transition: width 0.4s ease; }
.bet-board-progress { flex: 0 0 auto; font-size: 13px; font-weight: 700; color: #0d9488; font-variant-numeric: tabular-nums; }
.bet-board-right { display: flex; flex-direction: column; align-items: flex-end; gap: 6px; flex: 0 0 auto; }
.bet-board-motto-btn {
  font-size: 11px; padding: 3px 10px; border-radius: 999px;
  background: rgba(20, 184, 166, 0.1); color: #0f766e;
  border: 1px solid rgba(20, 184, 166, 0.25); cursor: pointer; white-space: nowrap;
}
.bet-board-motto-btn:hover { background: rgba(20, 184, 166, 0.18); }
.bet-history-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 0;
  border-bottom: 1px solid #f0f4f3;
}
.bet-history-row:last-child { border-bottom: none; }
.bet-history-main { display: flex; align-items: center; gap: 10px; }
.bet-status {
  font-size: 12px;
  padding: 2px 10px;
  border-radius: 999px;
  font-weight: 600;
}
.tone-active { background: rgba(59, 130, 246, 0.12); color: #2563eb; }
.tone-won { background: rgba(13, 148, 136, 0.12); color: #0d9488; }
.tone-pending { background: rgba(217, 119, 6, 0.12); color: #d97706; }
.tone-lost { background: rgba(220, 38, 38, 0.1); color: #dc2626; }
.tone-cancelled { background: rgba(107, 114, 128, 0.12); color: #6b7280; }
.bet-history-desc { font-size: 13px; color: #5b6b6a; }
.bet-history-nums { display: flex; gap: 14px; font-size: 13px; font-variant-numeric: tabular-nums; align-items: center; }
.bet-pub-tag { font-size: 11px; color: #0d9488; background: rgba(13, 148, 136, 0.1); padding: 2px 8px; border-radius: 999px; }
.bet-pub-btn {
  font-size: 12px; padding: 3px 10px; border-radius: 999px;
  background: rgba(37, 99, 235, 0.1); color: #2563eb;
  border: 1px solid rgba(37, 99, 235, 0.25); cursor: pointer; white-space: nowrap;
}
.bet-pub-btn:hover { background: rgba(37, 99, 235, 0.18); }
.bet-num { color: #7a8a89; }
.bet-num-win { color: #0d9488; font-weight: 700; }
.bet-num-lost { color: #d97706; }
@media (max-width: 560px) {
  .bet-hero-header { padding: 14px 16px; }
  .bet-fund-card { flex-direction: column; align-items: flex-start; }
}
/* 取消赌局确认弹窗 */
.bet-dialog-modal {
  border: none;
  background: transparent;
  padding: 0;
  border-radius: 20px;
  box-shadow: 0 20px 48px rgba(0, 0, 0, 0.25);
  max-width: 420px;
  width: 90vw;
}
.bet-dialog-modal::backdrop {
  background: rgba(15, 23, 42, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}
.bet-dialog-box {
  background: var(--bg-card, #fff);
  padding: 30px 26px 22px;
  border-radius: 20px;
  border: 1px solid var(--border, #e6eeed);
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.bet-dialog-hero { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 6px; }
.bet-dialog-icon {
  width: 60px; height: 60px; border-radius: 50%;
  background: rgba(217, 119, 6, 0.12);
  border: 2px solid rgba(217, 119, 6, 0.3);
  display: flex; align-items: center; justify-content: center; font-size: 30px;
}
.bet-dialog-title { font-size: 19px; font-weight: 800; color: var(--text-main, #1f2937); margin: 0; }
.bet-dialog-icon.motto { background: rgba(20, 184, 166, 0.12); border-color: rgba(20, 184, 166, 0.3); }
.bet-dialog-sub { font-size: 13px; color: var(--text-muted, #6b7c7a); margin: 0; }
.bet-dialog-info {
  background: var(--bg-subtle, #f8fafb);
  border: 1px solid var(--border, #e6eeed);
  border-radius: 12px;
  padding: 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.bet-dialog-row { display: flex; align-items: center; justify-content: space-between; font-size: 13px; }
.bet-dialog-label { color: var(--text-muted, #6b7c7a); }
.bet-dialog-val { font-weight: 700; color: var(--text-main, #1f2937); font-variant-numeric: tabular-nums; }
.bet-dialog-refund { color: #0d9488; }
.bet-dialog-fund { color: #d97706; }
.bet-dialog-actions { display: flex; gap: 12px; margin-top: 4px; }
.bet-dialog-cancel {
  flex: 1; padding: 10px 0; font-size: 14px; font-weight: 600;
  border-radius: 999px; background: var(--bg-subtle, #f1f5f4);
  color: var(--text-main, #1f2937); border: 1px solid var(--border, #e6eeed); cursor: pointer;
}
.bet-dialog-confirm {
  flex: 1.4; padding: 10px 0; font-size: 14px; font-weight: 700;
  border-radius: 999px; color: #fff; border: none; cursor: pointer;
  background: linear-gradient(135deg, #b45309 0%, #d97706 100%);
  box-shadow: 0 4px 14px rgba(217, 119, 6, 0.28);
}
.bet-dialog-confirm:disabled, .bet-dialog-cancel:disabled { opacity: 0.6; cursor: not-allowed; }
.bet-dialog-confirm.mint {
  background: linear-gradient(135deg, #0d9488 0%, #10b981 100%);
  box-shadow: 0 4px 14px rgba(13, 148, 136, 0.28);
}
</style>
