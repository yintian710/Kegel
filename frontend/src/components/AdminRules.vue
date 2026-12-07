<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { NDatePicker, NConfigProvider, zhCN, dateZhCN } from 'naive-ui'
import type { AdminVisit, ActivityConfig, RewardTier, Settings, TicketRewardTier, CheckinTicketType } from '../api'
import { fmtTime } from './adminFormat'

type BaseSettings = Pick<Settings, 'deadline' | 'min_step_seconds' | 'condition_url'>

const props = defineProps<{ settings: Settings; visits: AdminVisit[]; busy: boolean }>()
const emit = defineEmits<{
  saveBase: [value: BaseSettings]
  saveRewards: [tiers: RewardTier[]]
  saveTicketRewards: [tiers: TicketRewardTier[]]
  saveNoPayout: [ids: string[]]
  saveActivity: [value: ActivityConfig]
  review: [visit: AdminVisit]
}>()

// ── 基础参数 ──
const base = reactive<BaseSettings>({ deadline: '', min_step_seconds: 5, condition_url: '' })
const baseDirty = computed(() =>
  base.deadline !== props.settings.deadline
  || base.min_step_seconds !== props.settings.min_step_seconds
  || (base.condition_url || '') !== (props.settings.condition_url || ''),
)
function resetBase(): void {
  Object.assign(base, {
    deadline: props.settings.deadline,
    min_step_seconds: props.settings.min_step_seconds,
    condition_url: props.settings.condition_url || '',
  })
}

// ── 奖励档位 ──
const tiers = ref<RewardTier[]>([])
const tiersDirty = computed(() => JSON.stringify(tiers.value) !== JSON.stringify(props.settings.reward_tiers))
const tierError = computed(() => {
  const list = tiers.value
  if (list.some((t, i) => !Number.isInteger(t.through) || t.through < 1 || (i > 0 && t.through <= list[i - 1]!.through))) {
    return '截止名次须为递增的正整数'
  }
  if (list.some((t) => !Number.isInteger(t.amount) || t.amount < 0 || t.amount > 100000000)) {
    return '每人积分须为 0 至 100000000 的整数'
  }
  return ''
})
function resetTiers(): void {
  tiers.value = props.settings.reward_tiers.map((t) => ({ ...t }))
}
function addTier(): void {
  const last = tiers.value[tiers.value.length - 1]
  tiers.value.push({ through: (last?.through ?? 0) + 10, amount: 0 })
}
function tierRange(index: number): string {
  const from = index === 0 ? 1 : tiers.value[index - 1]!.through + 1
  return `第 ${from} – ${tiers.value[index]!.through} 名`
}

// ── 打卡送抽卡券档位 ──
const TICKET_OPTIONS: Array<{ value: CheckinTicketType; label: string }> = [
  { value: 'single', label: '单抽券' },
  { value: 'ten', label: '十连券' },
  { value: 'hundred', label: '百连券' },
]
const ticketTiers = ref<TicketRewardTier[]>([])
const ticketTiersDirty = computed(() =>
  JSON.stringify(ticketTiers.value) !== JSON.stringify(props.settings.ticket_reward_tiers ?? []),
)
const ticketTierError = computed(() => {
  const list = ticketTiers.value
  if (list.some((t, i) => !Number.isInteger(t.through) || t.through < 1 || (i > 0 && t.through <= list[i - 1]!.through))) {
    return '截止名次须为递增的正整数'
  }
  if (list.some((t) => !TICKET_OPTIONS.some((o) => o.value === t.ticket_type))) {
    return '券类型须为单抽券 / 十连券 / 百连券'
  }
  if (list.some((t) => !Number.isInteger(t.count) || t.count < 1 || t.count > 1000)) {
    return '送券数量须为 1 至 1000 的整数'
  }
  return ''
})
function resetTicketTiers(): void {
  ticketTiers.value = (props.settings.ticket_reward_tiers ?? []).map((t) => ({ ...t }))
}
function addTicketTier(): void {
  const last = ticketTiers.value[ticketTiers.value.length - 1]
  ticketTiers.value.push({ through: (last?.through ?? 0) + 100, ticket_type: 'single', count: 1 })
}
function ticketTierRange(index: number): string {
  const from = index === 0 ? 1 : ticketTiers.value[index - 1]!.through + 1
  return `第 ${from} – ${ticketTiers.value[index]!.through} 名`
}

// ── 不发货名单 ──
const noPayoutText = ref('')
const parsedIds = computed(() => [...new Set(noPayoutText.value.split(/[\s,，]+/).filter(Boolean))])
const noPayoutDirty = computed(() => {
  const saved = [...(props.settings.no_payout_user_ids ?? [])].sort().join(',')
  return [...parsedIds.value].sort().join(',') !== saved
})
const noPayoutError = computed(() => {
  if (parsedIds.value.some((id) => !/^\d{1,20}$/.test(id))) return '名单只能填写纯数字的 LINUX DO 用户 ID'
  if (parsedIds.value.length > 200) return '名单最多 200 个用户'
  return ''
})
function resetNoPayout(): void {
  noPayoutText.value = (props.settings.no_payout_user_ids ?? []).join('\n')
}

// ── 限时积分活动 ──
// 倍率以万分比存储（10000=1倍），UI 用小数（1.2 表示 1.2 倍）输入；起止时间用 NDatePicker（datetime，毫秒时间戳）与 epoch 秒互转。
function bpToFactor(bp: number): number {
  return Math.round((bp / 10000) * 100) / 100
}
function factorToBp(factor: number): number {
  return Math.round(factor * 10000)
}
function epochToMs(seconds: number): number | null {
  return seconds ? seconds * 1000 : null
}
function msToEpoch(ms: number | null): number {
  return ms ? Math.floor(ms / 1000) : 0
}
const activityForm = reactive<{ enabled: boolean; factor: number; starts: number | null; ends: number | null; name: string }>({
  enabled: false, factor: 1, starts: null, ends: null, name: '',
})
const activityPayload = computed<ActivityConfig>(() => ({
  enabled: activityForm.enabled,
  multiplier_bp: factorToBp(activityForm.factor),
  starts_at: msToEpoch(activityForm.starts),
  ends_at: msToEpoch(activityForm.ends),
  name: activityForm.name.trim(),
}))
const activityDirty = computed(() => {
  const s = props.settings.activity
  return activityPayload.value.enabled !== s.enabled
    || activityPayload.value.multiplier_bp !== s.multiplier_bp
    || activityPayload.value.starts_at !== s.starts_at
    || activityPayload.value.ends_at !== s.ends_at
    || activityPayload.value.name !== (s.name ?? '')
})
const activityError = computed(() => {
  const p = activityPayload.value
  if (!(p.multiplier_bp >= 10000 && p.multiplier_bp <= 50000)) return '倍率需在 1.0 至 5.0 之间'
  if (p.name.length > 30) return '活动名称最多 30 字'
  if (!p.starts_at || !p.ends_at) return '请设置开始与结束时间'
  if (p.starts_at >= p.ends_at) return '结束时间需晚于开始时间'
  return ''
})
// 快捷：今日全天（今天 00:00 → 次日 00:00）
function setTodayAllDay(): void {
  const now = new Date()
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0)
  const end = new Date(start.getTime() + 24 * 60 * 60 * 1000)
  activityForm.starts = start.getTime()
  activityForm.ends = end.getTime()
}
function resetActivity(): void {
  const s = props.settings.activity
  Object.assign(activityForm, {
    enabled: s.enabled,
    factor: bpToFactor(s.multiplier_bp),
    starts: epochToMs(s.starts_at),
    ends: epochToMs(s.ends_at),
    name: s.name ?? '',
  })
}

watch(() => props.settings, () => {
  resetBase()
  resetTiers()
  resetTicketTiers()
  resetNoPayout()
  resetActivity()
}, { immediate: true })

// ── 访问审核 ──
const visitFilter = ref<'all' | 'flagged'>('flagged')
const flaggedCount = computed(() => props.visits.filter((v) => v.reason && !v.approved).length)
const shownVisits = computed(() =>
  visitFilter.value === 'flagged' ? props.visits.filter((v) => v.reason && !v.approved) : props.visits,
)
</script>

<template>
  <div class="adm-grid c2" style="align-items: start">
    <!-- 基础参数 -->
    <div class="adm-card">
      <div class="adm-card-head">
        <div><h3>基础参数</h3><p class="sub">控制每日开放时间与单次练习时长</p></div>
        <span v-if="baseDirty" class="adm-tag warn">有未保存的更改</span>
      </div>
      <form class="adm-card-body adm-form" @submit.prevent="emit('saveBase', { ...base })">
        <div class="adm-row2">
          <div class="adm-field">
            <label for="r-deadline">最晚开放时间</label>
            <input id="r-deadline" v-model="base.deadline" class="adm-input" type="time" required>
          </div>
          <div class="adm-field">
            <label for="r-step">每次最短秒数</label>
            <input id="r-step" v-model.number="base.min_step_seconds" class="adm-input" type="number" min="1" max="300" required>
          </div>
        </div>
        <div class="adm-field">
          <label for="r-url">提前开放条件 URL（可选）</label>
          <input id="r-url" v-model.trim="base.condition_url" class="adm-input" type="url" placeholder="https://example.com/checkin-condition">
          <span class="help">该地址返回 <code>{"open": true}</code> 时自动提前开放今日打卡。</span>
        </div>
        <div class="adm-actions">
          <button class="adm-btn ghost" type="button" :disabled="!baseDirty || busy" @click="resetBase">还原</button>
          <button class="adm-btn primary" type="submit" :disabled="!baseDirty || busy">保存</button>
        </div>
      </form>
    </div>

    <!-- 排名奖励 -->
    <div class="adm-card">
      <div class="adm-card-head">
        <div><h3>排名赠礼</h3><p class="sub">按截止名次递增，未覆盖的名次没有赠礼（保存需二级密码）</p></div>
        <span v-if="tiersDirty" class="adm-tag warn">有未保存的更改</span>
      </div>
      <form class="adm-card-body adm-form" @submit.prevent="emit('saveRewards', tiers.map((t) => ({ ...t })))">
        <div>
          <div v-if="!tiers.length" class="adm-empty" style="padding: 16px">暂无档位，所有名次都没有赠礼</div>
          <div v-for="(tier, index) in tiers" :key="index" class="adm-tier">
            <div class="adm-field">
              <label class="range">{{ tier.through >= 1 ? tierRange(index) : '截止名次' }}</label>
              <input v-model.number="tier.through" class="adm-input" type="number" min="1" required aria-label="截止名次">
            </div>
            <div class="adm-field">
              <label>每人积分</label>
              <input v-model.number="tier.amount" class="adm-input" type="number" min="0" max="100000000" required aria-label="赠礼积分">
            </div>
            <button class="adm-btn danger sm" type="button" style="margin-bottom: 4px" aria-label="移除档位" @click="tiers.splice(index, 1)">移除</button>
          </div>
        </div>
        <p v-if="tiersDirty && tierError" class="adm-err" role="alert">{{ tierError }}</p>
        <div class="adm-actions">
          <button class="adm-btn" type="button" @click="addTier">+ 添加档位</button>
          <span style="flex: 1" />
          <button class="adm-btn ghost" type="button" :disabled="!tiersDirty || busy" @click="resetTiers">还原</button>
          <button class="adm-btn primary" type="submit" :disabled="!tiersDirty || !!tierError || busy">保存</button>
        </div>
      </form>
    </div>

    <!-- 打卡送抽卡券 -->
    <div class="adm-card">
      <div class="adm-card-head">
        <div><h3>打卡送抽卡券</h3><p class="sub">按截止名次递增发放抽卡券，未覆盖的名次没有送券（保存需二级密码）</p></div>
        <span v-if="ticketTiersDirty" class="adm-tag warn">有未保存的更改</span>
      </div>
      <form class="adm-card-body adm-form" @submit.prevent="emit('saveTicketRewards', ticketTiers.map((t) => ({ ...t })))">
        <div>
          <div v-if="!ticketTiers.length" class="adm-empty" style="padding: 16px">暂无档位，完成打卡不会额外发放抽卡券</div>
          <div v-for="(tier, index) in ticketTiers" :key="index" class="adm-tier ticket">
            <div class="adm-field">
              <label class="range">{{ tier.through >= 1 ? ticketTierRange(index) : '截止名次' }}</label>
              <input v-model.number="tier.through" class="adm-input" type="number" min="1" required aria-label="截止名次">
            </div>
            <div class="adm-field">
              <label>券类型</label>
              <select v-model="tier.ticket_type" class="adm-input" aria-label="券类型">
                <option v-for="opt in TICKET_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
              </select>
            </div>
            <div class="adm-field">
              <label>数量</label>
              <input v-model.number="tier.count" class="adm-input" type="number" min="1" max="1000" required aria-label="送券数量">
            </div>
            <button class="adm-btn danger sm" type="button" style="margin-bottom: 4px" aria-label="移除档位" @click="ticketTiers.splice(index, 1)">移除</button>
          </div>
        </div>
        <p v-if="ticketTiersDirty && ticketTierError" class="adm-err" role="alert">{{ ticketTierError }}</p>
        <div class="adm-actions">
          <button class="adm-btn" type="button" @click="addTicketTier">+ 添加档位</button>
          <span style="flex: 1" />
          <button class="adm-btn ghost" type="button" :disabled="!ticketTiersDirty || busy" @click="resetTicketTiers">还原</button>
          <button class="adm-btn primary" type="submit" :disabled="!ticketTiersDirty || !!ticketTierError || busy">保存</button>
        </div>
      </form>
    </div>

    <!-- 限时积分活动 -->
    <div class="adm-card">
      <div class="adm-card-head">
        <div><h3>限时积分活动</h3><p class="sub">活动期间领取打卡奖励时，按倍率放大基础积分（含连续加成）；以「领取时」是否在窗口内判定（保存需二级密码）</p></div>
        <span v-if="activityDirty" class="adm-tag warn">有未保存的更改</span>
      </div>
      <form class="adm-card-body adm-form" @submit.prevent="emit('saveActivity', activityPayload)">
        <div class="adm-row2">
          <div class="adm-field">
            <label for="r-act-enabled">开启活动</label>
            <label class="adm-switch" style="display: flex; align-items: center; gap: 8px">
              <input id="r-act-enabled" v-model="activityForm.enabled" type="checkbox">
              <span>{{ activityForm.enabled ? '已开启' : '已关闭' }}</span>
            </label>
          </div>
          <div class="adm-field">
            <label for="r-act-factor">积分倍率</label>
            <input id="r-act-factor" v-model.number="activityForm.factor" class="adm-input" type="number" min="1" max="5" step="0.1" required>
            <span class="help">如 1.2 表示 1.2 倍（1.0 – 5.0）。</span>
          </div>
        </div>
        <div class="adm-field">
          <div class="adm-time-head">
            <label>活动时段</label>
            <button class="adm-btn ghost sm" type="button" @click="setTodayAllDay">今日全天</button>
          </div>
          <NConfigProvider :locale="zhCN" :date-locale="dateZhCN">
            <div class="adm-row2">
              <NDatePicker v-model:value="activityForm.starts" type="datetime" clearable placeholder="开始时间" :is-date-disabled="() => false" />
              <NDatePicker v-model:value="activityForm.ends" type="datetime" clearable placeholder="结束时间" :is-date-disabled="() => false" />
            </div>
          </NConfigProvider>
          <span class="help">点击「今日全天」一键设为今天 00:00 至次日 00:00；也可自定义精确起止。</span>
        </div>
        <div class="adm-field">
          <label for="r-act-name">活动名称（可选）</label>
          <input id="r-act-name" v-model.trim="activityForm.name" class="adm-input" type="text" maxlength="30" placeholder="如：周年庆积分翻倍">
        </div>
        <p v-if="activityDirty && activityError" class="adm-err" role="alert">{{ activityError }}</p>
        <div class="adm-actions">
          <button class="adm-btn ghost" type="button" :disabled="!activityDirty || busy" @click="resetActivity">还原</button>
          <button class="adm-btn primary" type="submit" :disabled="!activityDirty || !!activityError || busy">保存</button>
        </div>
      </form>
    </div>

    <!-- 访问审核 -->
    <div class="adm-card">
      <div class="adm-card-head">
        <div><h3>访问频率与异常审核</h3><p class="sub">周期性定时访问等模式会被自动标记，需人工确认</p></div>
        <div class="adm-seg">
          <button type="button" :class="{ on: visitFilter === 'flagged' }" @click="visitFilter = 'flagged'">待审核 <em>{{ flaggedCount }}</em></button>
          <button type="button" :class="{ on: visitFilter === 'all' }" @click="visitFilter = 'all'">全部 <em>{{ visits.length }}</em></button>
        </div>
      </div>
      <div class="adm-tablewrap" style="margin-top: 12px; max-height: 340px">
        <table class="adm-table">
          <thead><tr><th>用户</th><th>次数</th><th>原因</th><th class="r">操作</th></tr></thead>
          <tbody>
            <tr v-if="!shownVisits.length">
              <td colspan="4" class="adm-empty">{{ visitFilter === 'flagged' ? '没有待审核的访问' : '今日暂无访问记录' }}</td>
            </tr>
            <tr v-for="visit in shownVisits" :key="visit.user_id" :class="{ flag: visit.reason && !visit.approved }">
              <td>
                <b>{{ visit.username ? '@' + visit.username : '匿名访客' }}</b>
                <div class="muted" style="font-size: 12px">{{ fmtTime(visit.last_seen) }}</div>
              </td>
              <td class="nowrap">{{ visit.count }} 次</td>
              <td>{{ visit.reason || '正常访问' }}</td>
              <td class="r">
                <button v-if="visit.reason && !visit.approved" class="adm-btn sm" type="button" :disabled="busy" @click="emit('review', visit)">批准</button>
                <span v-else class="adm-tag" :class="visit.approved ? 'ok' : 'plain'">{{ visit.approved ? '已批准' : '正常' }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 不发货名单 -->
    <div class="adm-card">
      <div class="adm-card-head">
        <div><h3>不发货名单</h3><p class="sub">名单内用户的兑换订单显示成功但不调用 Credit 转账；每日打卡榜中置灰且不占名次，自己的积分赠礼不变（保存需二级密码）</p></div>
        <span v-if="noPayoutDirty" class="adm-tag warn">有未保存的更改</span>
      </div>
      <form class="adm-card-body adm-form" @submit.prevent="emit('saveNoPayout', parsedIds)">
        <div class="adm-field">
          <label for="r-nopay">用户 ID（每行一个，当前 {{ parsedIds.length }} / 200）</label>
          <textarea id="r-nopay" v-model="noPayoutText" class="adm-textarea mono" rows="6" spellcheck="false" placeholder="317545" />
        </div>
        <p v-if="noPayoutError" class="adm-err" role="alert">{{ noPayoutError }}</p>
        <div class="adm-actions">
          <button class="adm-btn ghost" type="button" :disabled="!noPayoutDirty || busy" @click="resetNoPayout">还原</button>
          <button class="adm-btn primary" type="submit" :disabled="!noPayoutDirty || !!noPayoutError || busy">保存名单</button>
        </div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.adm-time-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 28px;
}
.adm-time-head > label { font-size: 12px; font-weight: 600; color: var(--text-muted); }
</style>
