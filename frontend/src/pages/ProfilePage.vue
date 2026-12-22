<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { checkinCalendar, status as getStatus, titles as titlesApi, type CalendarDay, type StatusData, type TitleData } from '../api'
import { useBodyAttributes } from '../composables/useBodyAttributes'

useBodyAttributes({})
const statusData = ref<StatusData | null>(null)
const titlesData = ref<TitleData | null>(null)
const loading = ref(false)
const profileTab = ref<'assets' | 'checkin' | 'orders' | 'titles' | 'settings'>('assets')

async function loadData(): Promise<void> {
  loading.value = true
  try {
    const [sData, tData] = await Promise.all([
      getStatus(),
      titlesApi.get().catch(() => null),
    ])
    statusData.value = sData
    titlesData.value = tData
  } finally {
    loading.value = false
  }
}

const user = computed(() => statusData.value?.user)
const entry = computed(() => statusData.value?.entry)
const walletBalance = computed(() => statusData.value?.wallet?.balance ?? 0)
const streakDays = computed(() => statusData.value?.streak_days ?? entry.value?.streak_days ?? 0)
const quotaRemaining = computed(() => statusData.value?.quota?.remaining ?? '0.00')
// 累计打卡天数与总练习时长（后端 status 返回真实值）。
const totalCheckinDays = computed(() => statusData.value?.total_checkin_days ?? 0)
const practiceDurationText = computed(() => {
  const totalSeconds = Math.max(0, Number(statusData.value?.practice_total_seconds ?? 0))
  if (totalSeconds <= 0) return '—'
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) return minutes > 0 ? `${hours} 时 ${minutes} 分` : `${hours} 时`
  if (minutes > 0) return seconds > 0 ? `${minutes} 分 ${seconds} 秒` : `${minutes} 分`
  return `${seconds} 秒`
})

const weekDays = [
  { name: '一', done: true },
  { name: '二', done: true },
  { name: '三', done: true },
  { name: '四', done: true },
  { name: '五', done: Boolean(entry.value) },
  { name: '六', done: false },
  { name: '日', done: false },
]

// ── 打卡与日历：按月翻页 ──────────────────────────────────────────────
const calendarMonth = ref(new Date().toISOString().slice(0, 7))
const calendarDays = ref<CalendarDay[]>([])
const calendarLoading = ref(false)

const monthLabel = computed(() => {
  const [y, m] = calendarMonth.value.split('-')
  return `${y} 年 ${Number(m)} 月`
})

const WEEKDAY_HEAD = ['一', '二', '三', '四', '五', '六', '日']
// 计算首日前的留空格数（周一为一周起点）
const calendarLeading = computed(() => {
  const first = calendarDays.value[0]
  if (!first) return 0
  return first.weekday - 1
})

async function loadCalendar(): Promise<void> {
  calendarLoading.value = true
  try {
    const res = await checkinCalendar(calendarMonth.value)
    calendarDays.value = res.days
  } catch {
    calendarDays.value = []
  } finally {
    calendarLoading.value = false
  }
}

function shiftMonth(delta: number): void {
  const parts = calendarMonth.value.split('-')
  const y = Number(parts[0])
  const m = Number(parts[1])
  const d = new Date(y, m - 1 + delta, 1)
  calendarMonth.value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

watch(calendarMonth, () => { if (profileTab.value === 'checkin') void loadCalendar() })
watch(profileTab, (tab) => { if (tab === 'checkin' && !calendarDays.value.length) void loadCalendar() })

function openSettingsModal(): void {
  const el = document.getElementById('practicePreferences') as HTMLDetailsElement | null
  if (el) el.open = !el.open
}

onMounted(() => {
  void loadData()
})
</script>

<template>
  <main class="profile-page-wrap">
    <!-- 顶部用户信息与资产总览横幅 (Screen 6 Header) -->
    <header class="profile-hero-card">
      <div class="user-profile-header-left">
        <!-- 头像与徽章 -->
        <div class="avatar-box">
          <div class="avatar-circle">
            {{ user?.username.slice(0, 1).toUpperCase() ?? 'U' }}
          </div>
          <span class="ur-crown-tag">UR</span>
        </div>

        <!-- 昵称与 UID -->
        <div class="user-text-info">
          <div class="user-name-line">
            <h1 class="user-display-name">{{ user?.name || user?.username || '访客用户' }}</h1>
            <span class="user-handle">@{{ user?.username }}</span>
          </div>
          <div class="user-uid-pill">
            UID: {{ user?.id ?? '10086' }} · Linux DO 认证
          </div>
        </div>
      </div>

      <!-- 右侧三大指标胶囊 -->
      <div class="profile-metrics-bar">
        <div class="p-metric-card points">
          <span class="m-lbl">我的积分</span>
          <span class="m-val">{{ walletBalance.toLocaleString() }}</span>
        </div>
        <div class="p-metric-card discount">
          <span class="m-lbl">UR 特权</span>
          <span class="m-val">95 折</span>
        </div>
        <div class="p-metric-card quota">
          <span class="m-lbl">LDC 额度池</span>
          <span class="m-val">{{ quotaRemaining }}</span>
        </div>
      </div>
    </header>

    <!-- 主体分栏 (左侧快捷导航 + 右侧仪表盘) -->
    <section class="profile-main-grid">
      <!-- 左侧菜单侧边栏 -->
      <aside class="profile-sidebar-menu">
        <button
          type="button"
          class="p-menu-btn"
          :class="{ active: profileTab === 'assets' }"
          @click="profileTab = 'assets'"
        >
          <span>💼</span> 我的资产与概览
        </button>
        <button
          type="button"
          class="p-menu-btn"
          :class="{ active: profileTab === 'checkin' }"
          @click="profileTab = 'checkin'"
        >
          <span>📋</span> 打卡与日历
        </button>
        <RouterLink class="p-menu-btn" to="/shop">
          <span>📦</span> 兑换记录 (商城)
        </RouterLink>
        <RouterLink class="p-menu-btn" to="/titles">
          <span>👑</span> 称号背包 (称号)
        </RouterLink>
        <button
          type="button"
          class="p-menu-btn"
          @click="openSettingsModal"
        >
          <span>⚙️</span> 偏好设置
        </button>
      </aside>

      <!-- 右侧内容面板 (Screen 6 右侧) -->
      <div class="profile-content-panel">
        <template v-if="profileTab === 'assets'">
        <!-- 打卡概览 -->
        <div class="profile-card checkin-overview-card">
          <div class="p-card-header">
            <h2 class="p-card-title">打卡概览</h2>
            <span class="p-card-subtitle">本周打卡进程与累计健康习惯</span>
          </div>

          <!-- 本周打卡日历圆点板 -->
          <div class="week-punch-board">
            <div
              v-for="day in weekDays"
              :key="day.name"
              class="punch-day-item"
              :class="{ 'is-checked': day.done }"
            >
              <span class="day-label">{{ day.name }}</span>
              <div class="punch-circle">
                <span v-if="day.done">✓</span>
              </div>
            </div>
          </div>

          <!-- 汇总三大药丸指标 -->
          <div class="punch-stats-summary-row">
            <div class="summary-pill">
              <span class="pill-icon">🔥</span>
              <div class="pill-info">
                <span class="p-label">连续打卡</span>
                <span class="p-val">{{ streakDays }} 天</span>
              </div>
            </div>
            <div class="summary-pill">
              <span class="pill-icon">📅</span>
              <div class="pill-info">
                <span class="p-label">累计打卡</span>
                <span class="p-val">{{ totalCheckinDays }} 天</span>
              </div>
            </div>
            <div class="summary-pill">
              <span class="pill-icon">⏱️</span>
              <div class="pill-info">
                <span class="p-label">总练习时长</span>
                <span class="p-val">{{ practiceDurationText }}</span>
              </div>
            </div>
          </div>
        </div>

        <!-- 今日任务卡片 -->
        <div class="profile-card today-task-card">
          <div class="p-card-header">
            <h2 class="p-card-title">今日任务</h2>
            <span class="p-card-subtitle">坚持每一天，给自己向上的力量</span>
          </div>

          <div class="task-action-box">
            <div class="task-info-left">
              <span class="task-status-icon">{{ entry ? '🎉' : '🎯' }}</span>
              <div>
                <h3 class="task-name">每日提肛打卡（3组）</h3>
                <p class="task-desc">
                  {{ entry ? `今日已达成打卡！排名第 ${entry.rank} 位，获得 ${entry.amount} 积分。` : '完成呼吸提肛打卡即可领取今日积分与荣耀排名。' }}
                </p>
              </div>
            </div>

            <RouterLink
              v-if="!entry"
              class="btn-primary task-btn"
              to="/"
            >
              去打卡 ➔
            </RouterLink>
            <div v-else class="task-done-badge">
              已完成 ✓
            </div>
          </div>
        </div>

        <!-- 快捷资产入口卡片 -->
        <div class="profile-card quick-links-card">
          <div class="p-card-header">
            <h2 class="p-card-title">快捷通道</h2>
          </div>
          <div class="quick-nav-grid">
            <RouterLink class="quick-nav-item" to="/shop">
              <span class="quick-icon">🛍️</span>
              <div>
                <div class="quick-title">积分商城</div>
                <div class="quick-sub">兑换 LDC 与抽卡券</div>
              </div>
            </RouterLink>
            <RouterLink class="quick-nav-item" to="/titles">
              <span class="quick-icon">👑</span>
              <div>
                <div class="quick-title">称号中心</div>
                <div class="quick-sub">3D抽卡与图鉴展示</div>
              </div>
            </RouterLink>
            <RouterLink class="quick-nav-item" to="/practice">
              <span class="quick-icon">⚡</span>
              <div>
                <div class="quick-title">练习中心</div>
                <div class="quick-sub">多模式自主训练</div>
              </div>
            </RouterLink>
            <RouterLink class="quick-nav-item" to="/leaderboard">
              <span class="quick-icon">🏆</span>
              <div>
                <div class="quick-title">荣誉排行榜</div>
                <div class="quick-sub">查看全站坚持达人</div>
              </div>
            </RouterLink>
          </div>
        </div>
        </template>

        <!-- 打卡与日历：按月翻页 -->
        <template v-else-if="profileTab === 'checkin'">
          <div class="profile-card calendar-card">
            <div class="cal-main">
              <div class="p-card-header calendar-header">
                <h2 class="p-card-title">打卡与日历</h2>
              </div>

              <div class="cal-legend">
                <span class="legend-item"><i class="dot dot-done"></i>已打卡</span>
                <span class="legend-item"><i class="dot dot-work"></i>工作日</span>
                <span class="legend-item"><i class="dot dot-holiday"></i>休息/节假日</span>
              </div>

              <div class="cal-grid">
                <div v-for="w in WEEKDAY_HEAD" :key="'h' + w" class="cal-weekday">{{ w }}</div>
                <div v-for="n in calendarLeading" :key="'pad' + n" class="cal-cell is-empty"></div>
                <div
                  v-for="d in calendarDays"
                  :key="d.day"
                  class="cal-cell"
                  :class="{
                    'is-today': d.is_today,
                    'is-checked': d.checked,
                    'is-rest': !d.is_workday,
                  }"
                  :title="d.holiday_name || (d.is_workday ? '工作日' : '休息')"
                >
                  <span class="cal-daynum">{{ Number(d.day.slice(8)) }}</span>
                  <span v-if="d.checked" class="cal-check">✓</span>
                  <span v-else-if="d.holiday_name" class="cal-holiday">{{ d.holiday_name }}</span>
                </div>
              </div>
              <div v-if="calendarLoading" class="cal-loading">加载中…</div>
            </div>

            <div class="calendar-nav">
              <button type="button" class="cal-nav-btn" @click="shiftMonth(-1)">‹</button>
              <span class="cal-month-label">{{ monthLabel }}</span>
              <button type="button" class="cal-nav-btn" @click="shiftMonth(1)">›</button>
            </div>
          </div>
        </template>
      </div>
    </section>
  </main>
</template>

<style scoped>
.profile-page-wrap {
  max-width: 1280px;
  margin: 0 auto;
  padding: 24px 24px 80px;
  display: flex;
  flex-direction: column;
  gap: 24px;
}

/* 顶部用户看板 */
.profile-hero-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
  padding: 24px 28px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-sm);
}

.user-profile-header-left {
  display: flex;
  align-items: center;
  gap: 18px;
}

.avatar-box {
  position: relative;
}

.avatar-circle {
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--primary) 0%, #065f46 100%);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 800;
  box-shadow: 0 4px 14px rgba(13, 148, 136, 0.25);
}

.ur-crown-tag {
  position: absolute;
  bottom: -4px;
  right: -4px;
  font-size: 10px;
  font-weight: 800;
  color: #ffffff;
  background: linear-gradient(135deg, #f59e0b 0%, #b45309 100%);
  padding: 2px 6px;
  border-radius: var(--radius-pill);
  border: 2px solid var(--bg-card);
}

.user-text-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.user-name-line {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.user-display-name {
  font-size: 20px;
  font-weight: 800;
  margin: 0;
  color: var(--text-main);
}

.user-handle {
  font-size: 13px;
  color: var(--text-muted);
}

.user-uid-pill {
  font-size: 12px;
  color: var(--text-dim);
}

.profile-metrics-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.p-metric-card {
  padding: 8px 16px;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  min-width: 100px;
  display: flex;
  flex-direction: column;
}

.m-lbl {
  font-size: 11px;
  color: var(--text-muted);
}

.m-val {
  font-size: 16px;
  font-weight: 800;
  color: var(--text-main);
  font-variant-numeric: tabular-nums;
}

.p-metric-card.points .m-val {
  color: var(--primary);
}

.p-metric-card.discount {
  background: var(--amber-light);
  border-color: var(--amber-border);
}

.p-metric-card.discount .m-val {
  color: #d97706;
}

[data-theme="dark"] .p-metric-card.discount .m-val {
  color: #fbbf24;
}

.p-metric-card.quota .m-val {
  color: var(--emerald);
}

/* 分栏 Grid */
.profile-main-grid {
  display: grid;
  grid-template-columns: 240px 1fr;
  gap: 24px;
  align-items: start;
}

/* 侧边菜单 */
.profile-sidebar-menu {
  display: flex;
  flex-direction: column;
  gap: 6px;
  position: sticky;
  top: 76px;
}

.p-menu-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-radius: var(--radius);
  background: var(--bg-card);
  border: 1px solid var(--border);
  color: var(--text-main);
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  text-align: left;
  transition: all 0.2s ease;
  box-shadow: var(--shadow-sm);
}

.p-menu-btn:hover {
  background: var(--bg-card-subtle);
  border-color: var(--primary-border);
}

.p-menu-btn.active {
  background: var(--primary-light);
  color: var(--primary);
  border-color: var(--primary);
}

/* 右侧内容卡片 */
.profile-content-panel {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.profile-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 24px;
  box-shadow: var(--shadow-card);
}

.p-card-header {
  margin-bottom: 20px;
}

.p-card-title {
  font-size: 16px;
  font-weight: 700;
  margin: 0;
  color: var(--text-main);
}

.p-card-subtitle {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 2px;
}

/* 打卡日历圆点板 */
.week-punch-board {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 16px 20px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
  margin-bottom: 20px;
}

.punch-day-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.day-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
}

.punch-circle {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--bg-card);
  border: 2px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  color: var(--text-dim);
  transition: all 0.2s ease;
}

.punch-day-item.is-checked .punch-circle {
  background: var(--emerald-light);
  border-color: var(--emerald);
  color: var(--emerald);
  font-weight: 800;
}

.punch-stats-summary-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}

.summary-pill {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.pill-icon {
  font-size: 20px;
}

.pill-info {
  display: flex;
  flex-direction: column;
}

.p-label {
  font-size: 11px;
  color: var(--text-muted);
}

.p-val {
  font-size: 15px;
  font-weight: 800;
  color: var(--text-main);
  font-variant-numeric: tabular-nums;
}

/* 今日任务卡片 */
.task-action-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px;
  background: var(--primary-light);
  border: 1px solid var(--primary-border);
  border-radius: var(--radius-sm);
}

.task-info-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.task-status-icon {
  font-size: 28px;
}

.task-name {
  font-size: 15px;
  font-weight: 700;
  margin: 0 0 4px;
  color: var(--text-main);
}

.task-desc {
  font-size: 13px;
  color: var(--text-muted);
  margin: 0;
}

.task-btn {
  padding: 8px 18px;
  font-size: 13px;
  white-space: nowrap;
}

.task-done-badge {
  font-size: 13px;
  font-weight: 700;
  color: var(--emerald);
  background: var(--emerald-light);
  padding: 6px 14px;
  border-radius: var(--radius-pill);
}

/* 快捷入口 */
.quick-nav-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 14px;
}

.quick-nav-item {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 14px 18px;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
  text-decoration: none;
  transition: all 0.2s ease;
  border: 1px solid var(--border-light);
}

.quick-nav-item:hover {
  border-color: var(--primary-border);
  background: var(--primary-light);
  transform: translateY(-1px);
}

.quick-icon {
  font-size: 24px;
}

.quick-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--text-main);
}

.quick-sub {
  font-size: 11px;
  color: var(--text-muted);
}

@media (max-width: 900px) {
  .profile-main-grid {
    grid-template-columns: 1fr;
  }
  .profile-sidebar-menu {
    position: static;
  }
  .punch-stats-summary-row {
    grid-template-columns: 1fr;
  }
}

/* ── 打卡与日历年历 ─────────────────────────────────────────── */
.calendar-card { padding: 20px 22px; display: flex; align-items: center; gap: 24px; }
.cal-main { flex: 1 1 auto; min-width: 0; }
.calendar-header { display: flex; align-items: center; justify-content: space-between; }
.calendar-nav { display: flex; align-items: center; gap: 10px; flex: 0 0 auto; align-self: center; }
.cal-nav-btn {
  width: 32px; height: 32px; border-radius: 8px; border: 1px solid #e2ecea;
  background: #f8fbfa; color: #0f766e; font-size: 18px; line-height: 1; cursor: pointer;
  transition: all .15s;
}
.cal-nav-btn:hover { background: #e6f6f3; border-color: #99f6e4; }
.cal-month-label { font-size: 15px; font-weight: 700; color: #134e4a; min-width: 110px; text-align: center; }
.cal-legend { display: flex; gap: 16px; margin: 6px 0 16px; flex-wrap: wrap; }
.legend-item { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: #6b7c7a; }
.dot { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
.dot-done { background: #14b8a6; }
.dot-work { background: #e2ecea; }
.dot-holiday { background: #fde8e8; }
.cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; max-width: 560px; }
.cal-weekday { text-align: center; font-size: 12px; color: #9aa8a6; padding-bottom: 4px; font-weight: 600; }
.cal-cell {
  min-height: 42px; border-radius: 8px; border: 1px solid #eef4f3;
  background: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 1px; position: relative; padding: 4px;
}
.cal-cell.is-empty { border: none; background: transparent; }
.cal-cell.is-rest { background: #fbf7f7; }
.cal-cell.is-checked { background: rgba(20, 184, 166, 0.12); border-color: #5eead4; }
.cal-cell.is-today { box-shadow: 0 0 0 2px #0d9488 inset; }
.cal-daynum { font-size: 14px; font-weight: 600; color: #374151; font-variant-numeric: tabular-nums; }
.cal-cell.is-rest .cal-daynum { color: #b3b3b3; }
.cal-check { font-size: 12px; color: #0d9488; font-weight: 800; }
.cal-holiday { font-size: 9px; color: #ef6461; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cal-loading { text-align: center; color: #9aa8a6; font-size: 13px; padding: 12px; }
@media (max-width: 560px) {
  .calendar-card { flex-direction: column; align-items: stretch; gap: 12px; }
  .calendar-nav { align-self: flex-start; }
  .cal-cell { min-height: 38px; }
  .cal-daynum { font-size: 12px; }
}
</style>
