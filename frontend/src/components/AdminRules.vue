<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { NDatePicker, NConfigProvider, zhCN, dateZhCN } from 'naive-ui'
import type { AdminVisit, ActivityConfig, RewardTier, Settings, TicketRewardTier, CheckinTicketType, RhythmConfig } from '../api'
import { DEFAULT_RHYTHM_CONFIG } from '../composables/rhythmScoring'
import type { ChallengeConfig } from '../composables/rhythmScoring'
import { fmtTime } from './adminFormat'

type BaseSettings = Pick<Settings, 'deadline' | 'min_step_seconds' | 'condition_url'>

const props = defineProps<{ settings: Settings; visits: AdminVisit[]; busy: boolean }>()
const emit = defineEmits<{
  saveBase: [value: BaseSettings]
  saveRewards: [tiers: RewardTier[]]
  saveTicketRewards: [tiers: TicketRewardTier[]]
  saveNoPayout: [ids: string[]]
  saveActivity: [value: ActivityConfig]
  saveRhythm: [value: RhythmConfig]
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
  resetRhythm()
}, { immediate: true })

// ── 节奏挑战 ──
// 奖励的 bp（万分比）在界面上以百分比编辑，保存时换回 bp。
type PairKey = 'hold_min' | 'hold_max' | 'gap' | 'tap_spacing' | 'tap_prob'
type NumKey = Exclude<{ [K in keyof ChallengeConfig]: ChallengeConfig[K] extends number ? K : never }[keyof ChallengeConfig], undefined>
interface RhythmForm {
  pass_score: number
  challenge: ChallengeConfig
  cap_pct: number
  tiers: Array<{ through: number; pct: number }>
  rest_pct: number
  week_multiplier: number
  month_multiplier: number
}
const RHYTHM_REWARD_DEFAULT = {
  cap_bp: 2500,
  attempt_tiers: [{ through: 5, bp: 10000 }, { through: 10, bp: 9000 }, { through: 20, bp: 8000 }],
  rest_bp: 5000,
  week_multiplier: 2,
  month_multiplier: 3,
}
const bpToPct = (bp: number): number => Math.round(bp) / 100
const pctToBp = (pct: number): number => Math.round(pct * 100)
function rhythmToForm(cfg: Partial<RhythmConfig> | null | undefined): RhythmForm {
  const ch = { ...DEFAULT_RHYTHM_CONFIG.challenge, ...(cfg?.challenge ?? {}) }
  const rw = { ...RHYTHM_REWARD_DEFAULT, ...(cfg?.reward ?? {}) }
  return {
    pass_score: cfg?.pass_score ?? DEFAULT_RHYTHM_CONFIG.pass_score,
    challenge: {
      ...ch,
      hold_min: [...ch.hold_min], hold_max: [...ch.hold_max], gap: [...ch.gap],
      tap_spacing: [...ch.tap_spacing], tap_prob: [...ch.tap_prob],
    },
    cap_pct: bpToPct(rw.cap_bp),
    tiers: rw.attempt_tiers.map((t) => ({ through: t.through, pct: bpToPct(t.bp) })),
    rest_pct: bpToPct(rw.rest_bp),
    week_multiplier: rw.week_multiplier,
    month_multiplier: rw.month_multiplier,
  }
}
const rf = reactive<RhythmForm>(rhythmToForm(null))
const rhythmPayload = computed<RhythmConfig>(() => ({
  pass_score: rf.pass_score,
  challenge: JSON.parse(JSON.stringify(rf.challenge)) as ChallengeConfig,
  reward: {
    cap_bp: pctToBp(rf.cap_pct),
    attempt_tiers: rf.tiers.map((t) => ({ through: t.through, bp: pctToBp(t.pct) })),
    rest_bp: pctToBp(rf.rest_pct),
    week_multiplier: rf.week_multiplier,
    month_multiplier: rf.month_multiplier,
  },
}))
const rhythmSaved = computed(() => {
  const f = rhythmToForm(props.settings.rhythm)
  return JSON.stringify({ ...f, tiers: f.tiers })
})
const rhythmDirty = computed(() => JSON.stringify({ ...rf, tiers: rf.tiers }) !== rhythmSaved.value)
const rhythmError = computed(() => {
  const c = rf.challenge
  const nums: number[] = [
    rf.pass_score, rf.cap_pct, rf.rest_pct, rf.week_multiplier, rf.month_multiplier,
    ...(Object.values(c).flat() as number[]), ...rf.tiers.flatMap((t) => [t.through, t.pct]),
  ]
  if (nums.some((n) => typeof n !== 'number' || !Number.isFinite(n))) return '所有字段都需要填写有效数字'
  if (rf.pass_score < 0 || rf.pass_score > 100) return '及格线需在 0 至 100 之间'
  if (c.start_threshold < 0 || c.end_threshold > 100) return '判定门槛需在 0 至 100 之间'
  if (c.end_threshold < c.start_threshold) return '后期门槛不能低于初始门槛'
  if (c.ramp_end <= c.ramp_start) return '门槛爬升结束秒数须大于开始秒数'
  if (c.ramp_start < 0) return '门槛爬升开始秒数不能为负'
  if (!Number.isInteger(c.lives) || c.lives < 1) return '容错次数须为不小于 1 的整数'
  if (c.perfect_ms < 0) return '满分误差不能为负'
  if (c.zero_ms <= c.perfect_ms) return '零分误差须大于满分误差'
  if (c.tap_max_hold_ms <= 0) return '点按最长按住时间须大于 0'
  if (c.hold_min.some((n) => n <= 0) || c.gap.some((n) => n <= 0) || c.tap_spacing.some((n) => n <= 0)) return '谱面时长 / 间隔须大于 0'
  if (c.hold_max.some((n, i) => n < c.hold_min[i]!)) return '长按最长时长不能小于最短时长（前期、后期都需满足）'
  if (c.tap_prob.some((n) => n < 0 || n > 1)) return '连点出现概率需在 0 至 1 之间'
  if (!Number.isInteger(c.tap_burst_min) || !Number.isInteger(c.tap_burst_max) || c.tap_burst_min < 1) return '连点个数须为不小于 1 的整数'
  if (c.tap_burst_max < c.tap_burst_min) return '连点个数上限不能小于下限'
  if ([c.base_tap, c.base_hold, c.base_hold_per_sec].some((n) => n < 0)) return '基础分不能为负'
  if (c.quality_pow <= 0) return '质量指数须大于 0'
  if (c.combo_cap < 0 || c.time_cap < 0) return '连击 / 时间加成上限不能为负'
  if (rf.cap_pct < 0 || rf.cap_pct > 100) return '每日奖励上限需在 0% 至 100% 之间'
  if (rf.tiers.length > 8) return '次数档位最多 8 档'
  if (rf.tiers.some((t, i) => !Number.isInteger(t.through) || t.through < 1 || (i > 0 && t.through <= rf.tiers[i - 1]!.through))) {
    return '档位的截止次数须为递增的正整数'
  }
  if (rf.tiers.some((t) => t.pct < 0 || t.pct > 100) || rf.rest_pct < 0 || rf.rest_pct > 100) return '系数需在 0% 至 100% 之间'
  if (rf.week_multiplier < 1 || rf.month_multiplier < 1) return '周 / 月冠军倍率不能小于 1'
  return ''
})
function resetRhythm(): void {
  Object.assign(rf, rhythmToForm(props.settings.rhythm))
}
function restoreRhythmDefaults(): void {
  Object.assign(rf, rhythmToForm({ pass_score: DEFAULT_RHYTHM_CONFIG.pass_score, challenge: DEFAULT_RHYTHM_CONFIG.challenge }))
}
function addRhythmTier(): void {
  const last = rf.tiers[rf.tiers.length - 1]
  rf.tiers.push({ through: (last?.through ?? 0) + 5, pct: 50 })
}
function tierFrom(index: number): number {
  return index === 0 ? 1 : rf.tiers[index - 1]!.through + 1
}
const RH_JUDGE: Array<{ key: NumKey; label: string; hint: string; step?: number }> = [
  { key: 'start_threshold', label: '初始门槛', hint: '挑战开始时单个音符的及格分（0–100）' },
  { key: 'end_threshold', label: '后期门槛', hint: '门槛爬升结束后的及格分，不低于初始门槛' },
  { key: 'ramp_start', label: '爬升开始（秒）', hint: '挑战进行到这一秒才开始提高门槛' },
  { key: 'ramp_end', label: '爬升结束（秒）', hint: '到这一秒门槛升到后期门槛，须晚于开始' },
  { key: 'lives', label: '容错次数', hint: '允许失误的音符数，用完即挑战结束' },
  { key: 'perfect_ms', label: '满分误差（毫秒）', hint: '起止偏差在此范围内算满分' },
  { key: 'zero_ms', label: '零分误差（毫秒）', hint: '偏差达到此值得 0 分，须大于满分误差' },
  { key: 'tap_max_hold_ms', label: '点按最长按住（毫秒）', hint: '点按音符按住超过该时长视为失误' },
]
const RH_PAIRS: Array<{ key: PairKey; label: string; hint: string; step: number }> = [
  { key: 'hold_min', label: '长按最短时长（秒）', hint: '长按音符的最短时长，随挑战进行由前期过渡到后期', step: 0.05 },
  { key: 'hold_max', label: '长按最长时长（秒）', hint: '长按音符的最长时长，不小于最短时长', step: 0.05 },
  { key: 'gap', label: '音符间隔（秒）', hint: '相邻音符之间的休息时间', step: 0.05 },
  { key: 'tap_spacing', label: '连点间隔（秒）', hint: '连点内相邻两下的间隔', step: 0.01 },
  { key: 'tap_prob', label: '连点出现概率', hint: '下一个音符是连点的概率（0–1）', step: 0.05 },
]
const RH_SCORE: Array<{ key: NumKey; label: string; hint: string; step?: number }> = [
  { key: 'base_tap', label: '点按基础分', hint: '每个点按音符的基础得分' },
  { key: 'base_hold', label: '长按基础分', hint: '每个长按音符的固定基础得分' },
  { key: 'base_hold_per_sec', label: '长按每秒加分', hint: '长按每持续一秒追加的基础分' },
  { key: 'quality_pow', label: '质量指数', hint: '音符质量的幂次，越大越惩罚不准确', step: 0.1 },
  { key: 'combo_cap', label: '连击加成上限', hint: '连击加成最多累计到此值' },
  { key: 'time_cap', label: '时间加成上限（秒）', hint: '时间推进加成在此秒数封顶' },
]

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

    <!-- 节奏挑战 -->
    <div class="adm-card" style="grid-column: 1 / -1">
      <div class="adm-card-head">
        <div><h3>节奏挑战</h3><p class="sub">「怡情」页的节奏玩法：及格线、判定与谱面难度、计分与每日奖励（保存需二级密码）</p></div>
        <span v-if="rhythmDirty" class="adm-tag warn">有未保存的更改</span>
      </div>
      <form class="adm-card-body adm-form" @submit.prevent="emit('saveRhythm', rhythmPayload)">
        <div class="rh-groups">
          <section class="rh-group">
            <h4>及格线</h4>
            <div class="adm-field">
              <label for="rh-pass">单轮及格分</label>
              <input id="rh-pass" v-model.number="rf.pass_score" class="adm-input" type="number" min="0" max="100" step="1" required>
              <span class="help">普通练习中，一轮得分达到此值才算通过（0–100）。</span>
            </div>
          </section>

          <section class="rh-group">
            <h4>挑战门槛与判定</h4>
            <div class="rh-fields">
              <div v-for="f in RH_JUDGE" :key="f.key" class="adm-field">
                <label :for="'rh-' + f.key">{{ f.label }}</label>
                <input :id="'rh-' + f.key" v-model.number="rf.challenge[f.key]" class="adm-input" type="number" :step="f.step ?? 1" required>
                <span class="help">{{ f.hint }}</span>
              </div>
            </div>
          </section>

          <section class="rh-group">
            <h4>谱面</h4>
            <div class="rh-fields">
              <div v-for="f in RH_PAIRS" :key="f.key" class="adm-field">
                <label>{{ f.label }}</label>
                <div class="adm-row2">
                  <input v-model.number="rf.challenge[f.key][0]" class="adm-input" type="number" :step="f.step" required :aria-label="f.label + ' 前期'" placeholder="前期">
                  <input v-model.number="rf.challenge[f.key][1]" class="adm-input" type="number" :step="f.step" required :aria-label="f.label + ' 后期'" placeholder="后期">
                </div>
                <span class="help">[前期, 后期] {{ f.hint }}</span>
              </div>
              <div class="adm-field">
                <label>连点个数范围</label>
                <div class="adm-row2">
                  <input v-model.number="rf.challenge.tap_burst_min" class="adm-input" type="number" min="1" step="1" required aria-label="连点个数下限" placeholder="下限">
                  <input v-model.number="rf.challenge.tap_burst_max" class="adm-input" type="number" min="1" step="1" required aria-label="连点个数上限" placeholder="上限">
                </div>
                <span class="help">一组连点包含的点按数，随机取下限至上限之间。</span>
              </div>
            </div>
          </section>

          <section class="rh-group">
            <h4>计分</h4>
            <div class="rh-fields">
              <div v-for="f in RH_SCORE" :key="f.key" class="adm-field">
                <label :for="'rh-' + f.key">{{ f.label }}</label>
                <input :id="'rh-' + f.key" v-model.number="rf.challenge[f.key]" class="adm-input" type="number" :step="f.step ?? 1" required>
                <span class="help">{{ f.hint }}</span>
              </div>
            </div>
          </section>

          <section class="rh-group">
            <h4>奖励</h4>
            <div class="rh-fields">
              <div class="adm-field">
                <label for="rh-cap">每日奖励上限（%）</label>
                <input id="rh-cap" v-model.number="rf.cap_pct" class="adm-input" type="number" min="0" max="100" step="0.5" required>
                <span class="help">不超过当日打卡积分的这个比例。</span>
              </div>
              <div class="adm-field">
                <label for="rh-rest">超出档位后的系数（%）</label>
                <input id="rh-rest" v-model.number="rf.rest_pct" class="adm-input" type="number" min="0" max="100" step="1" required>
                <span class="help">超过最后一档的挑战次数时，成绩按此系数折算。</span>
              </div>
              <div class="adm-field">
                <label for="rh-week">周冠军倍率</label>
                <input id="rh-week" v-model.number="rf.week_multiplier" class="adm-input" type="number" min="1" step="0.5" required>
                <span class="help">上周冠军在本周可领取日奖励金额的倍数。</span>
              </div>
              <div class="adm-field">
                <label for="rh-month">月冠军倍率</label>
                <input id="rh-month" v-model.number="rf.month_multiplier" class="adm-input" type="number" min="1" step="0.5" required>
                <span class="help">上月冠军在本月可领取日奖励金额的倍数。</span>
              </div>
            </div>
            <div class="adm-field" style="margin-top: 10px">
              <label>挑战次数系数档位（最多 8 档）</label>
              <div v-if="!rf.tiers.length" class="adm-empty" style="padding: 12px">暂无档位，所有次数都按「超出档位后的系数」折算</div>
              <div v-for="(tier, index) in rf.tiers" :key="index" class="adm-tier">
                <div class="adm-field">
                  <label class="range">第 {{ tierFrom(index) }} – {{ tier.through >= 1 ? tier.through : '?' }} 次</label>
                  <input v-model.number="tier.through" class="adm-input" type="number" min="1" step="1" required aria-label="截止次数">
                </div>
                <div class="adm-field">
                  <label>成绩系数（%）</label>
                  <input v-model.number="tier.pct" class="adm-input" type="number" min="0" max="100" step="1" required aria-label="成绩系数">
                </div>
                <button class="adm-btn danger sm" type="button" style="margin-bottom: 4px" aria-label="移除档位" @click="rf.tiers.splice(index, 1)">移除</button>
              </div>
              <span class="help">当天第 N 次挑战的成绩按所在档位的系数折算后参与每日奖励；截止次数须递增。</span>
              <div><button class="adm-btn sm" type="button" :disabled="rf.tiers.length >= 8" @click="addRhythmTier">+ 添加档位</button></div>
            </div>
          </section>
        </div>
        <p v-if="rhythmDirty && rhythmError" class="adm-err" role="alert">{{ rhythmError }}</p>
        <div class="adm-actions">
          <button class="adm-btn ghost" type="button" :disabled="busy" @click="restoreRhythmDefaults">恢复默认</button>
          <span style="flex: 1" />
          <button class="adm-btn ghost" type="button" :disabled="!rhythmDirty || busy" @click="resetRhythm">还原</button>
          <button class="adm-btn primary" type="submit" :disabled="!rhythmDirty || !!rhythmError || busy">保存</button>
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
.rh-groups { display: grid; gap: 12px; }
.rh-group {
  border: 1px solid var(--border, rgba(0, 0, 0, 0.1));
  border-radius: 10px;
  padding: 12px 14px;
  display: grid;
  gap: 6px;
}
.rh-group > h4 { margin: 0 0 4px; font-size: 14px; }
.rh-fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
</style>
