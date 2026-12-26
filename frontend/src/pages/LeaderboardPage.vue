<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { status as getStatus, practice as practiceApi, leaderboard as leaderboardApi, titles as titlesApi, rhythm as rhythmApi, type DayBoardData, type PracticeData, type RhythmBoardRow, type RhythmData, type StatusData, type StreakBoardData, type TitleLeaderboardData, type UserCheckinRecordsData } from '../api'
import ScrollTable from '../components/ScrollTable.vue'
import { TIER_NAMES, tierIndex } from '../composables/rhythmScoring'
import { useBodyAttributes } from '../composables/useBodyAttributes'
import { useIdentity } from '../composables/useIdentity'
import { ft } from '../composables/usePreferences'

useBodyAttributes({})
const identity = useIdentity()
const statusData = ref<StatusData | null>(null)
const practiceData = ref<PracticeData | null>(null)
const streakData = ref<StreakBoardData | null>(null)
const loading = ref(false)
type LbTab = 'rhythm' | 'today' | 'streak' | 'total' | 'titles'
const activeTab = ref<LbTab>('today')
// 总练习榜排序模式：按次数 / 按时长；记住用户上次选择（localStorage）。
const RANK_MODE_KEY = 'kegel.practiceRankMode'
function readRankMode(): 'count' | 'duration' {
  try { return localStorage.getItem(RANK_MODE_KEY) === 'duration' ? 'duration' : 'count' } catch { return 'count' }
}
const practiceRankMode = ref<'count' | 'duration'>(readRankMode())
function setPracticeRankMode(mode: 'count' | 'duration'): void {
  practiceRankMode.value = mode
  try { localStorage.setItem(RANK_MODE_KEY, mode) } catch { /* 忽略存储异常 */ }
}
const titleBoard = ref<TitleLeaderboardData | null>(null)
const titleLoading = ref(false)

// 节奏挑战榜：打开页签时刷新一次
type RhythmScope = 'day' | 'week' | 'month'
const rhythmScopes: { key: RhythmScope; label: string }[] = [
  { key: 'day', label: '今日' },
  { key: 'week', label: '本周' },
  { key: 'month', label: '本月' },
]
const rhythmData = ref<RhythmData | null>(null)
const rhythmLoading = ref(false)
const rhythmError = ref('')
const rhythmScope = ref<RhythmScope>('day')
const rhythmBoard = computed(() => rhythmData.value?.board[rhythmScope.value] ?? null)
const myId = computed(() => identity.user.value?.id ?? '')
const rhythmRows = computed(() => rhythmBoard.value?.rows ?? [])
const rhythmMine = computed(() => rhythmBoard.value?.mine ?? null)
// 我不在展示行内时，追加在「…」之后
const rhythmMineOutside = computed(() => !!rhythmMine.value && !rhythmRows.value.some((r) => r.user_id === rhythmMine.value?.user_id))

async function loadRhythm(): Promise<void> {
  if (rhythmLoading.value) return
  rhythmLoading.value = true
  rhythmError.value = ''
  try {
    rhythmData.value = await rhythmApi.overview()
  } catch (err) {
    rhythmError.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    rhythmLoading.value = false
  }
}

function mmss(ms: number): string {
  const s = Math.max(0, Math.round((ms || 0) / 1000))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}
const tierName = (row: RhythmBoardRow): string => ft(TIER_NAMES[tierIndex(row.tier)] ?? '—')
const earnedText = (row: RhythmBoardRow): string => (row.earned > 0 ? `+${row.earned.toLocaleString()} 积分` : '—')
const isMyRow = (row: RhythmBoardRow): boolean => !!myId.value && row.user_id === myId.value
const titleRarities = ['UR', 'SSR', 'SR', 'R', 'N'] as const
const rarityStyle: Record<string, { color: string; bg: string }> = {
  UR: { color: '#b45309', bg: '#fef3c7' },
  SSR: { color: '#7c3aed', bg: '#ede9fe' },
  SR: { color: '#2563eb', bg: '#dbeafe' },
  R: { color: '#059669', bg: '#d1fae5' },
  N: { color: '#6b7280', bg: '#f3f4f6' },
}

// 今日打卡榜：支持按日期查看
const dayBoard = ref<DayBoardData | null>(null)
const dayLoading = ref(false)
const selectedDay = ref('')  // 空 = 今天（服务端默认）

// 点击用户名的打卡记录弹窗
const userDialogOpen = ref(false)
const userDialogName = ref('')
const userRecords = ref<UserCheckinRecordsData | null>(null)
const userRecordsLoading = ref(false)
const userRecordsError = ref('')
const expandedDay = ref<string | null>(null)

function toggleRecordDay(day: string): void {
  expandedDay.value = expandedDay.value === day ? null : day
}

async function loadTitles(): Promise<void> {
  if (titleLoading.value) return
  titleLoading.value = true
  try {
    titleBoard.value = await titlesApi.leaderboard()
  } finally {
    titleLoading.value = false
  }
}

async function loadDay(day?: string): Promise<void> {
  dayLoading.value = true
  try {
    dayBoard.value = await leaderboardApi.day(day || undefined)
  } finally {
    dayLoading.value = false
  }
}

function onDayChange(event: Event): void {
  const value = (event.target as HTMLInputElement).value
  selectedDay.value = value
  void loadDay(value)
}

function resetToToday(): void {
  selectedDay.value = ''
  void loadDay()
}

function selectTab(tab: LbTab): void {
  activeTab.value = tab
  if (tab === 'titles' && !titleBoard.value) void loadTitles()
  if (tab === 'rhythm') void loadRhythm()
}

async function openUser(userId: string, username: string): Promise<void> {
  if (!userId) return
  userDialogOpen.value = true
  userDialogName.value = username
  userRecords.value = null
  userRecordsError.value = ''
  expandedDay.value = null
  userRecordsLoading.value = true
  try {
    userRecords.value = await leaderboardApi.userRecords(userId)
  } catch (err) {
    userRecordsError.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    userRecordsLoading.value = false
  }
}

function closeUser(): void {
  userDialogOpen.value = false
}

async function loadData(): Promise<void> {
  loading.value = true
  try {
    const [sData, pData, kData, dData] = await Promise.all([
      getStatus(),
      practiceApi.get().catch(() => null),
      leaderboardApi.streak().catch(() => null),
      leaderboardApi.day().catch(() => null),
    ])
    statusData.value = sData
    practiceData.value = pData
    streakData.value = kData
    dayBoard.value = dData
  } finally {
    loading.value = false
  }
}

const myEntry = computed(() => statusData.value?.entry)
const myRank = computed(() => {
  if (!myEntry.value) return statusData.value?.user ? '未上榜' : '—'
  return myEntry.value.skipped ? '不计排名' : myEntry.value.rank
})
const streakDays = computed(() => statusData.value?.streak_days ?? myEntry.value?.streak_days ?? 0)
const walletBalance = computed(() => statusData.value?.wallet?.balance ?? 0)
const myName = computed(() => statusData.value?.user?.username)

const todayList = computed(() => dayBoard.value?.leaderboard || [])
const viewingToday = computed(() => !selectedDay.value || selectedDay.value === dayBoard.value?.day)
const streakList = computed(() => streakData.value?.items || [])
const totalListCount = computed(() => practiceData.value?.total_leaderboard || [])
const totalListDuration = computed(() => practiceData.value?.total_leaderboard_duration || [])
// 依据排序模式选用按次数 / 按时长的总练习榜。
const totalList = computed(() => practiceRankMode.value === 'duration' ? totalListDuration.value : totalListCount.value)
// 今日榜的「连续打卡」列取自连续榜的真实天数；不在连续榜（前 50）内的显示 —
const streakByName = computed(() => new Map(streakList.value.map((item) => [item.username, item.streak_days])))

// 训练时长（毫秒）可读化：不足 1 分钟显示 x.x 秒，否则 x 时 x 分 / x 分 x 秒。
function formatDuration(ms: number): string {
  const totalSeconds = Math.max(0, Math.round((ms || 0) / 1000))
  if (totalSeconds < 60) return `${totalSeconds} 秒`
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) return minutes > 0 ? `${hours} 时 ${minutes} 分` : `${hours} 时`
  return seconds > 0 ? `${minutes} 分 ${seconds} 秒` : `${minutes} 分`
}

// 总练习榜每行展示：排名指标在前，另一指标括号在后。
// 按次数：`N 次（时长）`；按时长：`时长（N 次）`。
function practiceCellText(item: { count: number; duration_ms: number }): string {
  const dur = formatDuration(item.duration_ms)
  return practiceRankMode.value === 'duration'
    ? `${dur}（${item.count} 次）`
    : `${item.count} 次（${dur}）`
}

function formatTime(isoStr: string | null | undefined): string {
  if (!isoStr) return '—'
  const date = new Date(isoStr)
  return Number.isNaN(date.getTime()) ? '—' : date.toTimeString().slice(0, 8)
}

function formatDateTime(isoStr: string | null | undefined): string {
  if (!isoStr) return '—'
  const date = new Date(isoStr)
  return Number.isNaN(date.getTime()) ? isoStr : date.toLocaleString('zh-CN', { hour12: false })
}

const today = new Date().toISOString().slice(0, 10)

onMounted(() => {
  void loadData()
})
</script>


<template>
  <main class="leaderboard-page-wrap">
    <!-- 顶部横幅 -->
    <header class="leaderboard-header">
      <div class="header-left">
        <div class="lb-badge-icon">🏆</div>
        <div>
          <h1 class="lb-title">排行榜</h1>
          <p class="lb-subtitle">每日打卡榜、连续打卡榜与总练习榜，见证你的健康成长</p>
        </div>
      </div>

      <!-- 分类 Tabs -->
      <div class="lb-tabs-row">
        <button
          type="button"
          class="lb-tab-pill"
          :class="{ active: activeTab === 'rhythm' }"
          @click="selectTab('rhythm')"
        >
          节奏挑战榜
        </button>
        <button
          type="button"
          class="lb-tab-pill"
          :class="{ active: activeTab === 'today' }"
          @click="activeTab = 'today'"
        >
          今日打卡榜
        </button>
        <button
          type="button"
          class="lb-tab-pill"
          :class="{ active: activeTab === 'streak' }"
          @click="activeTab = 'streak'"
        >
          连续打卡榜
        </button>
        <button
          type="button"
          class="lb-tab-pill"
          :class="{ active: activeTab === 'total' }"
          @click="selectTab('total')"
        >
          总练习榜
        </button>
        <button
          type="button"
          class="lb-tab-pill"
          :class="{ active: activeTab === 'titles' }"
          @click="selectTab('titles')"
        >
          称号排行榜
        </button>
      </div>
    </header>

    <!-- 主体双栏 (左侧大表 70% + 右侧我的排名 30%) -->
    <section class="lb-content-grid">
      <!-- 左侧数据表格 -->
      <div class="lb-table-card">
        <!-- 今日打卡榜：日期选择 -->
        <div v-if="activeTab === 'today'" class="lb-day-toolbar">
          <span class="lb-day-label">选择日期</span>
          <input type="date" class="lb-date-input" :value="selectedDay || dayBoard?.day || today" :max="today" @change="onDayChange" />
          <button v-if="selectedDay" type="button" class="lb-back-today" @click="resetToToday">回到今天</button>
          <span v-if="dayLoading" class="lb-day-loading">加载中…</span>
          <span v-else-if="!viewingToday" class="lb-day-note">正在查看 {{ dayBoard?.day }} 的历史榜单</span>
        </div>
        <!-- 总练习榜：排序模式切换（按次数 / 按时长，记住选择） -->
        <div v-if="activeTab === 'total'" class="lb-day-toolbar">
          <span class="lb-day-label">排序方式</span>
          <div class="rank-mode-switch" role="group" aria-label="总练习榜排序方式">
            <button
              type="button"
              class="rank-mode-btn"
              :class="{ active: practiceRankMode === 'count' }"
              @click="setPracticeRankMode('count')"
            >
              🧮 按次数
            </button>
            <button
              type="button"
              class="rank-mode-btn"
              :class="{ active: practiceRankMode === 'duration' }"
              @click="setPracticeRankMode('duration')"
            >
              ⏱️ 按时长
            </button>
          </div>
        </div>
        <!-- 节奏挑战榜：周期切换 + 说明 -->
        <div v-if="activeTab === 'rhythm'" class="lb-day-toolbar">
          <span class="lb-day-label">统计周期</span>
          <div class="rank-mode-switch" role="group" aria-label="节奏挑战榜周期">
            <button
              v-for="s in rhythmScopes"
              :key="s.key"
              type="button"
              class="rank-mode-btn"
              :class="{ active: rhythmScope === s.key }"
              @click="rhythmScope = s.key"
            >
              {{ s.label }}
            </button>
          </div>
          <span v-if="rhythmLoading" class="lb-day-loading">加载中…</span>
          <span v-else-if="rhythmBoard" class="lb-day-note">{{ rhythmBoard.period }}</span>
        </div>
        <p v-if="activeTab === 'rhythm'" class="rhythm-note">
          只统计工作日；奖金为该周期内已领取的挑战奖励
          <template v-if="rhythmBoard && !rhythmBoard.ranked"> · <b>休息日不参与排名</b></template>
        </p>
        <p v-if="activeTab === 'titles' || activeTab === 'rhythm'" class="lb-scroll-hint">← 左右滑动查看完整列 →</p>
        <ScrollTable :min-rows="6" :max-rows="10" :row-height="60">
          <!-- 节奏挑战榜 -->
          <table v-if="activeTab === 'rhythm'" class="lb-table lb-rhythm-table">
            <thead>
              <tr>
                <th style="width:70px">排名</th>
                <th>用户</th>
                <th>最高分</th>
                <th>段位</th>
                <th>坚持时长</th>
                <th style="text-align:right">已获得奖金</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!rhythmRows.length">
                <td colspan="6" class="table-empty">
                  {{ rhythmLoading ? '正在加载节奏挑战榜…' : rhythmError || (rhythmBoard && !rhythmBoard.ranked ? '休息日不参与排名' : '该周期暂无挑战记录') }}
                </td>
              </tr>
              <tr
                v-for="row in rhythmRows"
                :key="row.user_id"
                :class="{ 'top-1': row.rank === 1, 'top-2': row.rank === 2, 'top-3': row.rank === 3, 'is-me': isMyRow(row) }"
              >
                <td>
                  <span v-if="row.rank === 1" class="rank-medal">🥇</span>
                  <span v-else-if="row.rank === 2" class="rank-medal">🥈</span>
                  <span v-else-if="row.rank === 3" class="rank-medal">🥉</span>
                  <span v-else class="rank-num">{{ row.rank }}</span>
                </td>
                <td>
                  <div class="user-cell">
                    <div class="user-avatar-sm">{{ row.username.slice(0, 1).toUpperCase() }}</div>
                    <span class="user-name">@{{ row.username }}</span>
                    <span v-if="isMyRow(row)" class="me-badge">你</span>
                  </div>
                </td>
                <td><span class="reward-pts">{{ row.score }}</span></td>
                <td>{{ tierName(row) }}</td>
                <td class="text-dim">{{ mmss(row.duration_ms) }}</td>
                <td style="text-align:right" :class="row.earned > 0 ? 'reward-pts' : 'text-dim'">{{ earnedText(row) }}</td>
              </tr>
              <template v-if="rhythmMine && rhythmMineOutside">
                <tr class="rhythm-gap"><td colspan="6">…</td></tr>
                <tr class="is-me">
                  <td><span class="rank-num">{{ rhythmMine.rank }}</span></td>
                  <td>
                    <div class="user-cell">
                      <div class="user-avatar-sm">{{ rhythmMine.username.slice(0, 1).toUpperCase() }}</div>
                      <span class="user-name">@{{ rhythmMine.username }}</span>
                      <span class="me-badge">你</span>
                    </div>
                  </td>
                  <td><span class="reward-pts">{{ rhythmMine.score }}</span></td>
                  <td>{{ tierName(rhythmMine) }}</td>
                  <td class="text-dim">{{ mmss(rhythmMine.duration_ms) }}</td>
                  <td style="text-align:right" :class="rhythmMine.earned > 0 ? 'reward-pts' : 'text-dim'">{{ earnedText(rhythmMine) }}</td>
                </tr>
              </template>
            </tbody>
          </table>

          <!-- 今日打卡榜 -->
          <table v-else-if="activeTab === 'today'" class="lb-table">
            <thead>
              <tr>
                <th style="width:70px">排名</th>
                <th>用户</th>
                <th>连续打卡</th>
                <th>完成时间</th>
                <th style="text-align:right">积分赠礼</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!todayList.length">
                <td colspan="5" class="table-empty">{{ viewingToday ? '今日打卡榜暂无数据，快来做第一个打卡登顶的人吧！' : '该日期暂无打卡记录。' }}</td>
              </tr>
              <tr
                v-for="item in todayList"
                :key="item.position"
                :class="{
                  'is-skipped': item.skipped,
                  'top-1': item.rank === 1,
                  'top-2': item.rank === 2,
                  'top-3': item.rank === 3,
                  'is-me': item.username === myName
                }"
              >
                <td>
                  <span v-if="item.rank === 1" class="rank-medal">🥇</span>
                  <span v-else-if="item.rank === 2" class="rank-medal">🥈</span>
                  <span v-else-if="item.rank === 3" class="rank-medal">🥉</span>
                  <span v-else-if="item.skipped" class="rank-num" title="不计入排名">—</span>
                  <span v-else class="rank-num">{{ item.rank }}</span>
                </td>
                <td>
                  <div class="user-cell">
                    <button type="button" class="user-name-btn" :title="`查看 @${item.username} 的打卡记录`" @click="openUser(item.user_id, item.username)">
                      <div class="user-avatar-sm">{{ item.username.slice(0, 1).toUpperCase() }}</div>
                      <span class="user-name">@{{ item.username }}</span>
                    </button>
                    <span v-if="item.username === myName" class="me-badge">你</span>
                    <span v-if="item.skipped" class="skipped-badge">不计排名</span>
                  </div>
                </td>
                <td>
                  <span v-if="streakByName.get(item.username)" class="streak-pill">🔥 {{ streakByName.get(item.username) }} 天</span>
                  <span v-else class="text-dim">—</span>
                </td>
                <td class="text-dim">{{ formatTime(item.completed_at) }}</td>
                <td style="text-align:right">
                  <span class="reward-pts">+{{ item.amount }}</span>
                </td>
              </tr>
            </tbody>
          </table>

          <!-- 连续打卡榜 -->
          <table v-else-if="activeTab === 'streak'" class="lb-table">
            <thead>
              <tr>
                <th style="width:70px">排名</th>
                <th>用户</th>
                <th>连续打卡</th>
                <th style="text-align:right">今日状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!streakList.length">
                <td colspan="4" class="table-empty">暂无连续打卡记录。</td>
              </tr>
              <tr
                v-for="item in streakList"
                :key="item.position"
                :class="{
                  'is-skipped': item.skipped,
                  'top-1': item.rank === 1,
                  'top-2': item.rank === 2,
                  'top-3': item.rank === 3,
                  'is-me': item.username === myName
                }"
              >
                <td>
                  <span v-if="item.rank === 1" class="rank-medal">🥇</span>
                  <span v-else-if="item.rank === 2" class="rank-medal">🥈</span>
                  <span v-else-if="item.rank === 3" class="rank-medal">🥉</span>
                  <span v-else-if="item.skipped" class="rank-num" title="不计入排名">—</span>
                  <span v-else class="rank-num">{{ item.rank }}</span>
                </td>
                <td>
                  <div class="user-cell">
                    <div class="user-avatar-sm">{{ item.username.slice(0, 1).toUpperCase() }}</div>
                    <span class="user-name">@{{ item.username }}</span>
                    <span v-if="item.username === myName" class="me-badge">你</span>
                    <span v-if="item.skipped" class="skipped-badge">不计排名</span>
                  </div>
                </td>
                <td><span class="streak-pill">🔥 {{ item.streak_days }} 天</span></td>
                <td style="text-align:right" :class="item.done_today ? 'reward-pts' : 'text-dim'">
                  {{ item.done_today ? '今日已打卡' : '今日待打卡' }}
                </td>
              </tr>
            </tbody>
          </table>

          <!-- 称号排行榜 -->
          <table v-else-if="activeTab === 'titles'" class="lb-table lb-titles-table">
            <thead>
              <tr>
                <th style="width:64px">排名</th>
                <th>用户</th>
                <th style="width:80px">最高</th>
                <th v-for="r in titleRarities" :key="r">{{ r }}</th>
                <th style="text-align:right">总数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!titleBoard?.items.length">
                <td colspan="9" class="table-empty">{{ titleLoading ? '正在加载称号排行…' : '暂无称号排行数据' }}</td>
              </tr>
              <tr
                v-for="row in titleBoard?.items ?? []"
                :key="row.rank"
                :class="{
                  'top-1': row.rank === 1,
                  'top-2': row.rank === 2,
                  'top-3': row.rank === 3,
                  'is-me': row.username === myName
                }"
              >
                <td>
                  <span v-if="row.rank === 1" class="rank-medal">🥇</span>
                  <span v-else-if="row.rank === 2" class="rank-medal">🥈</span>
                  <span v-else-if="row.rank === 3" class="rank-medal">🥉</span>
                  <span v-else class="rank-num">{{ row.rank }}</span>
                </td>
                <td>
                  <div class="user-cell">
                    <div class="user-avatar-sm">{{ row.username.slice(0, 1).toUpperCase() }}</div>
                    <span class="user-name">@{{ row.username }}</span>
                    <span v-if="row.username === myName" class="me-badge">你</span>
                  </div>
                </td>
                <td>
                  <span
                    v-if="row.best_rarity"
                    class="tier-badge"
                    :style="rarityStyle[row.best_rarity ?? 'N'] ?? rarityStyle.N"
                  >{{ row.best_rarity }}</span>
                  <span v-else class="text-dim">—</span>
                </td>
                <td v-for="r in titleRarities" :key="r" class="text-dim" style="font-size:12px;white-space:nowrap">
                  <template v-if="row.by_rarity[r].kinds">
                    <b style="color:var(--text-main)">{{ row.by_rarity[r].kinds }}</b>种/{{ row.by_rarity[r].total }}张
                  </template>
                  <template v-else>—</template>
                </td>
                <td style="text-align:right"><span class="reward-pts">{{ row.title_total }}</span></td>
              </tr>
            </tbody>
          </table>

          <!-- 总练习榜 -->
          <table v-else class="lb-table">
            <thead>
              <tr>
                <th style="width:70px">排名</th>
                <th>用户</th>
                <th style="text-align:right">{{ practiceRankMode === 'duration' ? '累计练习时长（次数）' : '累计练习次数（时长）' }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!totalList.length">
                <td colspan="3" class="table-empty">暂无累计练习记录。</td>
              </tr>
              <tr
                v-for="item in totalList"
                :key="item.rank"
                :class="{
                  'top-1': item.rank === 1,
                  'top-2': item.rank === 2,
                  'top-3': item.rank === 3,
                  'is-me': item.username === myName
                }"
              >
                <td>
                  <span v-if="item.rank === 1" class="rank-medal">🥇</span>
                  <span v-else-if="item.rank === 2" class="rank-medal">🥈</span>
                  <span v-else-if="item.rank === 3" class="rank-medal">🥉</span>
                  <span v-else class="rank-num">{{ item.rank }}</span>
                </td>
                <td>
                  <div class="user-cell">
                    <div class="user-avatar-sm">{{ item.username.slice(0, 1).toUpperCase() }}</div>
                    <span class="user-name">@{{ item.username }}</span>
                    <span v-if="item.username === myName" class="me-badge">你</span>
                  </div>
                </td>
                <td style="text-align:right">
                  <span class="reward-pts">{{ practiceCellText(item) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </ScrollTable>
      </div>

      <!-- 右侧侧边卡片: 我的排名 (Screen 5 核心) -->
      <aside class="my-rank-sidebar-card">
        <div class="my-rank-header">
          <span class="my-rank-title-icon">🏆</span>
          <h2 class="my-rank-title">我的排名</h2>
        </div>

        <div class="my-rank-hero-display">
          <div class="rank-number-big">
            {{ myRank }}
          </div>
        </div>

        <div class="my-rank-stats-grid">
          <div class="rank-stat-item">
            <span class="stat-lbl">🔥 连续打卡</span>
            <span class="stat-v">{{ streakDays }} 天</span>
          </div>
          <div class="rank-stat-item">
            <span class="stat-lbl">🪙 站内积分</span>
            <span class="stat-v">{{ walletBalance.toLocaleString() }} 分</span>
          </div>
          <div class="rank-stat-item">
            <span class="stat-lbl">⏱️ 今日打卡</span>
            <span class="stat-v" :class="{ 'text-primary': myEntry }">
              {{ myEntry ? '已完成 ✓' : '尚未打卡' }}
            </span>
          </div>
        </div>

        <div class="my-rank-action">
          <RouterLink v-if="!myEntry" class="btn-primary btn-block" to="/">
            前往今日打卡 ➔
          </RouterLink>
          <RouterLink v-else class="btn-secondary btn-block" to="/shop">
            前往积分商城 ➔
          </RouterLink>
        </div>
      </aside>
    </section>

    <!-- 用户打卡记录弹窗 -->
    <div v-if="userDialogOpen" class="lb-modal-mask" @click.self="closeUser">
      <div class="lb-modal" role="dialog" aria-modal="true">
        <div class="lb-modal-head">
          <div class="lb-modal-title-group">
            <h2 class="lb-modal-title">打卡记录</h2>
            <p class="lb-modal-sub">
              <b>@{{ userRecords?.user.username || userDialogName }}</b>
              <span v-if="userRecords?.user.user_id" class="lb-modal-id">ID {{ userRecords.user.user_id }}</span>
            </p>
          </div>
          <button type="button" class="lb-modal-close" aria-label="关闭" @click="closeUser">✕</button>
        </div>
        <div class="lb-modal-body">
          <p v-if="userRecordsLoading" class="lb-modal-empty">加载中…</p>
          <p v-else-if="userRecordsError" class="lb-modal-error">{{ userRecordsError }}</p>
          <p v-else-if="!userRecords?.records.length" class="lb-modal-empty">该用户暂无打卡记录。</p>
          <div v-else class="lb-modal-tablewrap">
            <table class="lb-table lb-record-table">
              <thead>
                <tr>
                  <th>日期</th>
                  <th style="width:90px">名次</th>
                  <th style="text-align:right">打卡时间</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="rec in userRecords.records" :key="rec.day">
                  <tr class="lb-record-row" @click="toggleRecordDay(rec.day)">
                    <td class="nowrap">
                      <span class="lb-rec-chevron" :class="{ on: expandedDay === rec.day }">›</span>
                      {{ rec.day }}
                    </td>
                    <td>
                      <span class="rank-num">#{{ rec.rank }}</span>
                    </td>
                    <td style="text-align:right" class="text-dim">{{ formatDateTime(rec.completed_at) }}</td>
                  </tr>
                  <tr v-if="expandedDay === rec.day" :key="`${rec.day}-x`" class="lb-record-sub">
                    <td colspan="3">
                      <div v-if="rec.steps.length" class="lb-steps">
                        <span v-for="(s, i) in rec.steps" :key="i" class="lb-step-pill">第 {{ i + 1 }} 次 · {{ formatTime(s) }}</span>
                      </div>
                      <p v-else class="text-dim" style="margin: 0">该日未记录逐次时间，完成时间：{{ formatDateTime(rec.completed_at) }}</p>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
        </div>
        <div class="lb-modal-foot">
          <button type="button" class="lb-modal-btn" @click="closeUser">关闭</button>
        </div>
      </div>
    </div>
  </main>
</template>

<style scoped>
.leaderboard-page-wrap {
  max-width: 1280px;
  margin: 0 auto;
  padding: 24px 24px 80px;
  display: flex;
  flex-direction: column;
  gap: 24px;
}

/* 顶部横幅 */
.leaderboard-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
  padding: 18px 24px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-sm);
}

.header-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.lb-badge-icon {
  width: 42px;
  height: 42px;
  border-radius: var(--radius-sm);
  background: var(--primary-light);
  border: 1px solid var(--primary-border);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
}

.lb-title {
  font-size: 20px;
  font-weight: 700;
  margin: 0;
  color: var(--text-main);
}

.lb-subtitle {
  font-size: 13px;
  color: var(--text-muted);
  margin: 2px 0 0;
}

.lb-tabs-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.lb-tab-pill {
  padding: 7px 16px;
  border-radius: var(--radius-pill);
  font-size: 13px;
  font-weight: 600;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  color: var(--text-muted);
  cursor: pointer;
  transition: all 0.2s ease;
}

.lb-tab-pill:hover {
  color: var(--text-main);
}

.lb-tab-pill.active {
  background: var(--primary);
  color: #ffffff;
  border-color: var(--primary);
  box-shadow: 0 2px 8px rgba(13, 148, 136, 0.25);
}

/* 双栏 Grid */
.lb-content-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 24px;
  align-items: start;
}

/* 左侧表格卡片 */
.lb-table-card {
  min-width: 0;
  overflow: hidden;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
  box-shadow: var(--shadow-card);
}

.table-scroll {
  overflow-x: auto;
}

.lb-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.lb-table th {
  text-align: left;
  padding: 10px 14px;
  font-size: 12px;
  color: var(--text-dim);
  border-bottom: 1px solid var(--border);
}

.lb-table td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-light);
  color: var(--text-main);
}

.lb-table tr.is-skipped {
  opacity: 0.5;
  filter: grayscale(1);
}

.skipped-badge {
  padding: 1px 8px;
  border-radius: 9999px;
  background: var(--bg-subtle);
  color: var(--text-dim);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.lb-table tr.top-1 {
  background: linear-gradient(90deg, rgba(254, 243, 199, 0.3) 0%, transparent 100%);
}

.rank-medal {
  font-size: 18px;
}

.rank-num {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-dim);
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.user-avatar-sm {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--primary) 0%, #065f46 100%);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 700;
}

.user-name {
  font-weight: 600;
}

.me-badge {
  font-size: 10px;
  background: var(--primary);
  color: #ffffff;
  padding: 1px 4px;
  border-radius: 3px;
}

.streak-pill {
  font-size: 11px;
  font-weight: 600;
  color: #b45309;
  background: var(--amber-light);
  padding: 3px 8px;
  border-radius: 4px;
  white-space: nowrap;
}

.reward-pts {
  font-weight: 800;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
  font-size: 14px;
}

.table-empty {
  text-align: center;
  padding: 40px;
  color: var(--text-dim);
}

/* 右侧我的排名卡片 */
.my-rank-sidebar-card {
  position: sticky;
  top: 76px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 24px;
  box-shadow: var(--shadow-card);
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.my-rank-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.my-rank-title-icon {
  font-size: 18px;
}

.my-rank-title {
  font-size: 16px;
  font-weight: 700;
  margin: 0;
}

.my-rank-hero-display {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 14px 0 6px;
}

.rank-number-big {
  font-size: 48px;
  font-weight: 800;
  color: var(--primary);
  line-height: 1;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
}

.trend-pill {
  font-size: 12px;
  font-weight: 700;
  color: var(--emerald);
  background: var(--emerald-light);
  padding: 3px 8px;
  border-radius: var(--radius-pill);
}

.my-rank-stats-grid {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.rank-stat-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
  font-size: 13px;
}

.stat-lbl {
  color: var(--text-muted);
}

.stat-v {
  font-weight: 700;
  color: var(--text-main);
}

.btn-block {
  width: 100%;
  text-align: center;
  padding: 10px;
  font-size: 13px;
}

.lb-scroll-hint {
  display: none;
  margin: 0 0 8px;
  font-size: 11px;
  color: var(--text-dim);
  text-align: right;
}

@media (max-width: 900px) {
  .lb-content-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }
  .my-rank-sidebar-card {
    position: static;
  }
}

@media (max-width: 768px) {
  .leaderboard-page-wrap {
    padding: 16px 12px 92px;
    gap: 16px;
  }
  .leaderboard-header {
    padding: 14px 16px;
    gap: 12px;
  }
  .lb-title {
    font-size: 18px;
  }
  .lb-tabs-row {
    width: 100%;
    flex-wrap: nowrap;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    padding-bottom: 2px;
  }
  .lb-tabs-row::-webkit-scrollbar {
    display: none;
  }
  .lb-tab-pill {
    flex-shrink: 0;
    padding: 6px 14px;
    font-size: 12.5px;
    white-space: nowrap;
  }
  .lb-table-card {
    padding: 14px 12px;
  }
  .lb-table th,
  .lb-table td {
    padding: 10px 8px;
    font-size: 12.5px;
  }
  .lb-scroll-hint {
    display: block;
  }
  .my-rank-sidebar-card {
    padding: 18px 16px;
  }
}

.tier-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  font-size: 11px;
  font-weight: 700;
}

.lb-titles-table th,
.lb-titles-table td {
  white-space: nowrap;
}

.lb-rhythm-table th,
.lb-rhythm-table td {
  white-space: nowrap;
}

.rhythm-note {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--text-dim);
}

.lb-table tr.is-me {
  background: var(--primary-light);
}

.rhythm-gap td {
  text-align: center;
  color: var(--text-dim);
  padding: 4px;
}

/* 今日打卡榜日期工具栏 */
.lb-day-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border-light);
}

.lb-day-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-muted);
}

.lb-date-input {
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-subtle);
  color: var(--text-main);
  font-size: 13px;
  font-family: inherit;
  cursor: pointer;
}

.lb-date-input:focus {
  outline: none;
  border-color: var(--primary);
}

.lb-back-today {
  padding: 6px 12px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--primary-border);
  background: var(--primary-light);
  color: var(--primary);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
}

.lb-back-today:hover {
  background: var(--primary);
  color: #ffffff;
}

.rank-mode-switch {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
}

.rank-mode-btn {
  padding: 5px 14px;
  font-size: 12px;
  font-weight: 600;
  border-radius: var(--radius-pill);
  border: none;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  transition: all 0.18s ease;
  white-space: nowrap;
}

.rank-mode-btn:hover {
  color: var(--text-main);
}

.rank-mode-btn.active {
  background: var(--bg-card);
  color: var(--primary);
  box-shadow: var(--shadow-sm);
}

.lb-day-loading {
  font-size: 12px;
  color: var(--text-dim);
}

.lb-day-note {
  font-size: 12px;
  color: var(--text-dim);
}

/* 可点击用户名 */
.user-name-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0;
  border: none;
  background: transparent;
  cursor: pointer;
  font: inherit;
  color: inherit;
  border-radius: var(--radius-sm);
  transition: opacity 0.15s ease;
}

.user-name-btn:hover .user-name {
  color: var(--primary);
  text-decoration: underline;
}

/* 用户打卡记录弹窗 */
.lb-modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  z-index: 1000;
}

.lb-modal {
  width: 100%;
  max-width: 480px;
  max-height: 82vh;
  display: flex;
  flex-direction: column;
  background: var(--bg-card);
  border-radius: var(--radius);
  border: 1px solid var(--border);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.lb-modal-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 20px;
  border-bottom: 1px solid var(--border-light);
}

.lb-modal-title {
  font-size: 17px;
  font-weight: 700;
  margin: 0;
  color: var(--text-main);
}

.lb-modal-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-muted);
}

.lb-modal-id {
  margin-left: 6px;
  color: var(--text-dim);
  font-size: 12px;
}

.lb-modal-close {
  border: none;
  background: var(--bg-subtle);
  color: var(--text-muted);
  width: 28px;
  height: 28px;
  border-radius: 50%;
  cursor: pointer;
  font-size: 13px;
  line-height: 1;
  flex-shrink: 0;
}

.lb-modal-close:hover {
  background: var(--border);
  color: var(--text-main);
}

.lb-modal-body {
  padding: 8px 20px;
  overflow-y: auto;
}

.lb-modal-empty,
.lb-modal-error {
  padding: 32px 0;
  text-align: center;
  color: var(--text-dim);
  font-size: 13px;
}

.lb-modal-error {
  color: var(--danger, #dc2626);
}

.lb-modal-tablewrap {
  overflow-x: auto;
}

.lb-record-table th,
.lb-record-table td {
  white-space: nowrap;
}

.lb-record-table td {
  padding: 10px 8px;
}

/* 可展开的打卡记录行 */
.lb-record-row {
  cursor: pointer;
}

.lb-record-row:hover {
  background: var(--bg-subtle);
}

.lb-rec-chevron {
  display: inline-block;
  margin-right: 6px;
  color: var(--text-dim);
  transition: transform 0.15s ease;
}

.lb-rec-chevron.on {
  transform: rotate(90deg);
  color: var(--primary);
}

.lb-record-sub > td {
  background: var(--bg-subtle);
  padding: 10px 14px;
}

.lb-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.lb-step-pill {
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  background: var(--primary-light);
  color: var(--primary);
  font-size: 12px;
  font-weight: 600;
}

.lb-modal-foot {
  display: flex;
  justify-content: flex-end;
  padding: 14px 20px;
  border-top: 1px solid var(--border-light);
}

.lb-modal-btn {
  padding: 8px 20px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-subtle);
  color: var(--text-main);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.lb-modal-btn:hover {
  background: var(--border);
}
</style>
