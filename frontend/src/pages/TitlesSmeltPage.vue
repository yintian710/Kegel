<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, loginUrl, titles as titlesApi, type Rarity, type TitleData, type TitleItem } from '../api'
import { useBodyAttributes } from '../composables/useBodyAttributes'
import { useIdentity } from '../composables/useIdentity'
import { playFeedbackSound, triggerHaptic } from '../composables/usePreferences'

useBodyAttributes({})
const identity = useIdentity()
const data = ref<TitleData | null>(null)
const loading = ref(false)
const busy = ref(false)
const notice = ref('')
let noticeTimer: number | undefined

const rarityOrder: Rarity[] = ['UR', 'SSR', 'SR', 'R', 'N']
const rarityMeta: Record<Rarity, { label: string; color: string; bg: string }> = {
  UR: { label: '至尊', color: '#b45309', bg: '#fef3c7' },
  SSR: { label: '传说', color: '#7c3aed', bg: '#ede9fe' },
  SR: { label: '史诗', color: '#2563eb', bg: '#dbeafe' },
  R: { label: '稀有', color: '#059669', bg: '#d1fae5' },
  N: { label: '普通', color: '#6b7280', bg: '#f3f4f6' },
}

// 熔炼规则与后端 SMELT_COST / NEXT_RARITY 一致
const NEXT: Record<string, Rarity> = { N: 'R', R: 'SR', SR: 'SSR' }
const COST: Record<string, { random: number; target: number }> = {
  N: { random: 3, target: 6 }, R: { random: 3, target: 6 }, SR: { random: 5, target: 10 },
}

const inputRarity = ref<'N' | 'R' | 'SR'>('N')
const mode = ref<'random' | 'target'>('random')
const picked = ref<Record<string, number>>({}) // title_id -> 选中数量（熔炼材料）
const targetId = ref<string>('')

const owned = computed(() => (data.value?.collection ?? []).filter((c) => c.owned))
const outputRarity = computed<Rarity>(() => NEXT[inputRarity.value])
const needCount = computed(() => COST[inputRarity.value][mode.value])
const pickedCount = computed(() => Object.values(picked.value).reduce((sum, n) => sum + n, 0))

// 可作熔炼材料的称号：本人拥有、指定等级、可熔炼
const materialTitles = computed(() => owned.value.filter((c) => c.rarity === inputRarity.value && c.is_smeltable))
// 定向熔炼的目标：目标等级的全部可上架称号
const targetTitles = computed(() => (data.value?.collection ?? []).filter((c) => c.rarity === outputRarity.value))
const equippedId = computed(() => data.value?.equipped_title_id)
const keepOneOnFill = ref(false)
// 装备中的称号熔炼后至少保留 1 张，可用的最多个数要扣除
function maxPick(item: TitleItem): number {
  return Math.max(0, item.copies - (equippedId.value === item.id ? 1 : 0))
}

const canSubmit = computed(() => {
  if (pickedCount.value !== needCount.value) return false
  if (mode.value === 'target' && !targetId.value) return false
  return true
})

function notify(text: string): void {
  notice.value = text
  clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { notice.value = '' }, 4500)
}
function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

async function refresh(): Promise<void> {
  if (loading.value) return
  loading.value = true
  try {
    data.value = await titlesApi.get({ headers: { 'Cache-Control': 'no-cache' } })
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      window.location.assign(loginUrl('/titles/smelt'))
      return
    }
    notify(`读取称号数据失败：${messageOf(error)}`)
  } finally {
    loading.value = false
  }
}

function resetPick(): void {
  picked.value = {}
}
function changeInput(r: 'N' | 'R' | 'SR'): void {
  inputRarity.value = r
  targetId.value = ''
  resetPick()
}
function setPick(item: TitleItem, value: number): void {
  const clamped = Math.max(0, Math.min(Math.round(value) || 0, maxPick(item)))
  const next = { ...picked.value }
  if (clamped <= 0) delete next[item.id]
  else next[item.id] = clamped
  picked.value = next
}
function toggled(item: TitleItem): boolean {
  return (picked.value[item.id] ?? 0) > 0
}
// 一键选中：尽量补满所需张数
function quickFill(): void {
  const next: Record<string, number> = {}
  let left = needCount.value
  for (const item of materialTitles.value) {
    if (left <= 0) break
    const available = keepOneOnFill.value ? Math.max(0, item.copies - 1) : maxPick(item)
    const take = Math.min(available, left)
    if (take > 0) {
      next[item.id] = take
      left -= take
    }
  }
  picked.value = next
  if (left > 0) notify(`${keepOneOnFill.value ? '每种保留 1 张后，' : ''}材料不足，还差 ${left} 张 ${inputRarity.value}`)
}

async function submit(): Promise<void> {
  if (busy.value || !canSubmit.value) return
  const materials = Object.entries(picked.value).map(([title_id, count]) => ({ title_id, count }))
  busy.value = true
  try {
    const result = await titlesApi.smelt({
      mode: mode.value,
      input_rarity: inputRarity.value,
      target_title_id: mode.value === 'target' ? targetId.value : undefined,
      materials,
      request_id: crypto.randomUUID(),
    })
    const out = data.value?.collection.find((c) => String(c.id) === String(result.output.title_id))
    playFeedbackSound('complete')
    triggerHaptic([30, 60, 40])
    notify(`熔炼成功：获得${result.output.is_new ? '新 ' : ''}「${out?.name ?? '称号'}」（${result.output.rarity}）`)
    resetPick()
    targetId.value = ''
    await refresh()
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      window.location.assign(loginUrl('/titles/smelt'))
      return
    }
    notify(`熔炼失败：${messageOf(error)}`)
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  if (await identity.requireLogin('/titles/smelt')) await refresh()
})
</script>

<template>
  <main class="titles-page-wrapper">
    <header class="titles-hero-header">
      <div class="header-brand-info">
        <div class="titles-badge-icon"><span class="smelt-hero-emoji">⚗️</span></div>
        <div>
          <h1 class="titles-title">称号熔炼</h1>
          <p class="titles-subtitle">用多张低等级称号熔炼，随机或定向获得更高一级的称号</p>
        </div>
      </div>
      <RouterLink class="btn-secondary btn-sm" to="/titles">← 返回称号中心</RouterLink>
    </header>

    <section class="titles-master-detail-grid">
      <aside class="titles-menu-sidebar">
        <div class="titles-nav-list">
          <RouterLink class="title-nav-item" to="/titles"><span class="item-icon">🎰</span><span class="item-text">抽取称号</span></RouterLink>
          <RouterLink class="title-nav-item" to="/titles" :query="{ tab: 'owned' }"><span class="item-icon">👑</span><span class="item-text">我的称号</span></RouterLink>
          <RouterLink class="title-nav-item" to="/titles" :query="{ tab: 'gallery' }"><span class="item-icon">📖</span><span class="item-text">称号图鉴</span></RouterLink>
          <RouterLink class="title-nav-item active" to="/titles/smelt"><span class="item-icon">⚗️</span><span class="item-text">熔炼</span><span class="active-arrow">➔</span></RouterLink>
          <RouterLink class="title-nav-item" to="/titles/craft"><span class="item-icon">🧩</span><span class="item-text">合成</span></RouterLink>
        </div>
      </aside>

      <div class="titles-content-stage">
        <div class="smelt-panel">
          <div class="smelt-card">
            <h2 class="smelt-card-title">选择熔炼方式</h2>
            <div class="smelt-options">
              <div class="smelt-field">
                <span class="smelt-label">材料等级</span>
                <div class="smelt-seg">
                  <button
                    v-for="r in (['N', 'R', 'SR'] as const)"
                    :key="r"
                    type="button"
                    class="smelt-seg-btn"
                    :class="{ on: inputRarity === r }"
                    @click="changeInput(r)"
                  >
                    {{ r }} → 产出 {{ NEXT[r] }}
                  </button>
                </div>
              </div>
              <div class="smelt-field">
                <span class="smelt-label">熔炼模式</span>
                <div class="smelt-seg">
                  <button type="button" class="smelt-seg-btn" :class="{ on: mode === 'random' }" @click="mode = 'random'; resetPick()">
                    随机（{{ COST[inputRarity].random }} 张）
                  </button>
                  <button type="button" class="smelt-seg-btn" :class="{ on: mode === 'target' }" @click="mode = 'target'; resetPick()">
                    定向（{{ COST[inputRarity].target }} 张）
                  </button>
                </div>
              </div>
            </div>

            <div v-if="mode === 'target'" class="smelt-field" style="margin-top: 16px">
              <span class="smelt-label">定向目标（{{ outputRarity }}）</span>
              <select v-model="targetId" class="smelt-select">
                <option value="">请选择想要的称号</option>
                <option v-for="t in targetTitles" :key="t.id" :value="t.id">{{ t.name }}（{{ t.rarity }}）</option>
              </select>
              <p class="smelt-hint">定向熔炼消耗更多材料，但必定得到所选称号。</p>
            </div>
          </div>

          <div class="smelt-card">
            <div class="smelt-card-head">
              <h2 class="smelt-card-title">选择材料（需要 {{ needCount }} 张 {{ inputRarity }}）</h2>
              <div class="smelt-pick-actions">
                <span class="smelt-pick-count">已选 {{ pickedCount }} / {{ needCount }}</span>
                <label class="smelt-keep-one" title="自动补满时，每种称号至少保留 1 张。手动选择不受影响。">
                  <input v-model="keepOneOnFill" type="checkbox" :disabled="busy" />
                  每种保留 1 张
                </label>
                <button class="btn-secondary btn-sm" type="button" :disabled="busy" @click="quickFill">自动补满</button>
                <button class="btn-secondary btn-sm" type="button" :disabled="busy || !pickedCount" @click="resetPick">清空</button>
              </div>
            </div>

            <p v-if="!materialTitles.length" class="smelt-empty">
              你没有可熔炼的 {{ inputRarity }} 称号，去抽卡或换个等级试试。
            </p>
            <div v-else class="smelt-material-list">
              <div
                v-for="item in materialTitles"
                :key="item.id"
                class="smelt-material-item"
                :class="{ picked: toggled(item), full: (picked[item.id] ?? 0) >= maxPick(item) }"
              >
                <div class="smelt-material-info">
                  <span class="rarity-badge" :style="{ color: rarityMeta[item.rarity].color, background: rarityMeta[item.rarity].bg }">{{ item.rarity }}</span>
                  <span class="smelt-material-name">{{ item.name }}</span>
                  <span class="smelt-material-copies">拥有 {{ item.copies }} 张<template v-if="equippedId === item.id">（装备中，至少留 1）</template></span>
                </div>
                <div class="smelt-qty">
                  <button type="button" class="stepper-btn" :disabled="busy || !toggled(item)" @click="setPick(item, (picked[item.id] ?? 0) - 1)">-</button>
                  <input
                    class="smelt-qty-input"
                    type="number"
                    min="0"
                    :max="maxPick(item)"
                    :value="picked[item.id] ?? 0"
                    :disabled="busy || maxPick(item) === 0"
                    @input="setPick(item, Number(($event.target as HTMLInputElement).value))"
                  >
                  <button type="button" class="stepper-btn" :disabled="busy || (picked[item.id] ?? 0) >= maxPick(item)" @click="setPick(item, (picked[item.id] ?? 0) + 1)">+</button>
                </div>
              </div>
            </div>

            <div class="smelt-submit-row">
              <span class="smelt-preview">
                消耗 {{ pickedCount }} 张 {{ inputRarity }} → 获得 1 张 {{ outputRarity }}
              </span>
              <button class="btn-primary" type="button" :disabled="busy || !canSubmit" @click="submit">
                {{ busy ? '熔炼中…' : '确认熔炼' }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <div v-if="notice" class="toast-notice" role="status" aria-live="polite">{{ notice }}</div>
  </main>
</template>

<style scoped>
.smelt-hero-emoji { font-size: 24px; }
.smelt-panel { display: flex; flex-direction: column; gap: 18px; }
.smelt-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px 22px;
  box-shadow: var(--shadow-sm);
}
.smelt-card-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.smelt-card-title { margin: 0 0 14px; font-size: 16px; font-weight: 700; }
.smelt-card-head .smelt-card-title { margin: 0; }
.smelt-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; }
.smelt-field { display: flex; flex-direction: column; gap: 8px; }
.smelt-label { font-size: 12px; font-weight: 600; color: var(--text-muted); }
.smelt-seg { display: flex; gap: 6px; flex-wrap: wrap; }
.smelt-seg-btn {
  padding: 7px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  background: var(--bg-card);
  color: var(--text-muted);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s ease;
}
.smelt-seg-btn:not(.on):enabled:hover { border-color: var(--primary-border); color: var(--primary-hover); }
.smelt-seg-btn.on { background: var(--primary-hover); border-color: var(--primary-hover); color: var(--bg-card); }
.smelt-select {
  width: 100%;
  padding: 9px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg-card-subtle);
  color: var(--text-main);
  font: inherit;
  font-size: 14px;
}
.smelt-hint { margin: 0; font-size: 12px; color: var(--text-dim); }
.smelt-pick-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.smelt-keep-one { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; color: var(--text-main); cursor: pointer; }
.smelt-keep-one input { margin: 0; accent-color: var(--primary); cursor: inherit; }
@media (max-width: 460px) {
  .smelt-pick-actions { display: grid; grid-template-columns: auto auto; width: 100%; }
  .smelt-keep-one { justify-self: end; }
}
.smelt-pick-count { font-size: 12px; font-weight: 700; color: var(--primary); }
.smelt-empty { padding: 24px; text-align: center; color: var(--text-dim); font-size: 13px; }
.smelt-material-list { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; max-height: 340px; overflow-y: auto; scrollbar-width: thin; }
.smelt-material-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg-card-subtle);
  transition: border-color 0.15s ease, background 0.15s ease;
}
.smelt-material-item.picked { border-color: var(--primary); background: var(--primary-light); }
.smelt-material-info { display: flex; align-items: center; gap: 8px; min-width: 0; }
.smelt-material-name { font-weight: 600; font-size: 13px; color: var(--text-main); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.smelt-material-copies { font-size: 12px; color: var(--text-dim); white-space: nowrap; }
.smelt-qty { display: flex; align-items: center; gap: 4px; flex: none; }
.smelt-qty-input {
  width: 48px;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xs);
  background: var(--bg-card);
  color: var(--text-main);
  font: inherit;
  font-size: 13px;
  text-align: center;
}
.smelt-submit-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--border-light);
}
.smelt-preview { font-size: 13px; color: var(--text-muted); }
</style>
