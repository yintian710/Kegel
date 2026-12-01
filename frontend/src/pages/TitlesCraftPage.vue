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
const activeRecipe = ref<string>('')
let noticeTimer: number | undefined

const rarityMeta: Record<Rarity, { label: string; color: string; bg: string }> = {
  UR: { label: '至尊', color: '#b45309', bg: '#fef3c7' },
  SSR: { label: '传说', color: '#7c3aed', bg: '#ede9fe' },
  SR: { label: '史诗', color: '#2563eb', bg: '#dbeafe' },
  R: { label: '稀有', color: '#059669', bg: '#d1fae5' },
  N: { label: '普通', color: '#6b7280', bg: '#f3f4f6' },
}

const byCode = computed(() => new Map((data.value?.collection ?? []).map((c) => [c.code, c])))
const ownedMap = computed(() => new Map((data.value?.collection ?? []).map((c) => [String(c.id), c])))
const equippedId = computed(() => data.value?.equipped_title_id)

interface RecipeView {
  id: string
  output: TitleItem | undefined
  owned: boolean
  materials: Array<{ code: string; title: TitleItem | undefined; have: number; need: number; enough: boolean }>
  ready: boolean
}

// 把服务端配方（output_code + materials 的 code 列表）展开成展示所需的数据
const recipes = computed<RecipeView[]>(() => {
  return (data.value?.recipes ?? []).map((recipe) => {
    const output = byCode.value.get(recipe.output_code)
    const needByCode = new Map<string, number>()
    for (const code of recipe.materials) needByCode.set(code, (needByCode.get(code) ?? 0) + 1)
    const materials = [...needByCode.entries()].map(([code, need]) => {
      const title = byCode.value.get(code)
      // 装备中的材料最多只能用「拥有 - 1」
      const usable = title ? title.copies - (title && equippedId.value === title.id ? 1 : 0) : 0
      return { code, title, have: Math.max(0, usable), need, enough: !!title && usable >= need }
    })
    const owned = !!output?.owned
    return {
      id: recipe.id,
      output,
      owned,
      materials,
      ready: !owned && materials.every((m) => m.enough),
    }
  })
})

const active = computed(() => recipes.value.find((r) => r.id === activeRecipe.value) ?? null)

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
      window.location.assign(loginUrl('/titles/craft'))
      return
    }
    notify(`读取称号数据失败：${messageOf(error)}`)
  } finally {
    loading.value = false
  }
}

async function craft(recipe: RecipeView): Promise<void> {
  if (busy.value || !recipe.ready) return
  const materials = recipe.materials.map((m) => ({ title_id: String(m.title!.id), count: m.need }))
  busy.value = true
  try {
    const result = await titlesApi.craft({ recipe_id: recipe.id, materials, request_id: crypto.randomUUID() })
    const out = ownedMap.value.get(String(result.output.title_id))
    playFeedbackSound('complete')
    triggerHaptic([30, 60, 40])
    notify(`合成成功：获得至尊 UR「${out?.name ?? recipe.output?.name ?? '称号'}」`)
    await refresh()
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      window.location.assign(loginUrl('/titles/craft'))
      return
    }
    notify(`合成失败：${messageOf(error)}`)
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  if (await identity.requireLogin('/titles/craft')) await refresh()
})
</script>

<template>
  <main class="titles-page-wrapper">
    <header class="titles-hero-header">
      <div class="header-brand-info">
        <div class="titles-badge-icon"><span class="craft-hero-emoji">🧩</span></div>
        <div>
          <h1 class="titles-title">称号合成</h1>
          <p class="titles-subtitle">集齐配方上的 SSR 称号，合成稀有的至尊 UR 称号</p>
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
          <RouterLink class="title-nav-item" to="/titles/smelt"><span class="item-icon">⚗️</span><span class="item-text">熔炼</span></RouterLink>
          <RouterLink class="title-nav-item active" to="/titles/craft"><span class="item-icon">🧩</span><span class="item-text">合成</span><span class="active-arrow">➔</span></RouterLink>
        </div>
      </aside>

      <div class="titles-content-stage">
        <div class="craft-panel">
          <p v-if="!recipes.length" class="craft-empty">暂无 UR 合成配方，管理员配置后即可在此合成。</p>

          <div v-else class="craft-grid">
            <div
              v-for="recipe in recipes"
              :key="recipe.id"
              class="craft-card"
              :class="{ owned: recipe.owned, ready: recipe.ready }"
            >
              <div class="craft-output">
                <div class="craft-output-badge">
                  <span v-if="recipe.owned" class="craft-output-icon">🏅</span>
                  <span v-else class="craft-output-icon">👑</span>
                </div>
                <div>
                  <span class="rarity-badge" :style="{ color: rarityMeta.UR.color, background: rarityMeta.UR.bg }">UR · 至尊</span>
                  <h3 class="craft-output-name">{{ recipe.output?.name ?? '未命名 UR' }}</h3>
                  <p class="craft-output-desc">{{ recipe.output?.description || '集齐下列 SSR 称号即可合成' }}</p>
                </div>
              </div>

              <div class="craft-materials">
                <div
                  v-for="m in recipe.materials"
                  :key="m.code"
                  class="craft-material"
                  :class="{ ok: m.enough, missing: !m.enough }"
                >
                  <span class="craft-material-name">{{ m.title?.name ?? m.code }}</span>
                  <span class="craft-material-count" :class="{ 'is-missing': !m.enough }">
                    我的 {{ m.have }} / 需要 {{ m.need }}
                  </span>
                  <span v-if="!m.enough" class="craft-material-tip">缺 {{ m.need - m.have }}</span>
                </div>
              </div>

              <div class="craft-footer">
                <span v-if="recipe.owned" class="craft-status owned">✓ 已拥有</span>
                <span v-else-if="recipe.ready" class="craft-status ready">材料齐备，可合成</span>
                <span v-else class="craft-status missing">材料不足</span>
                <button
                  class="btn-primary"
                  type="button"
                  :disabled="busy || recipe.owned || !recipe.ready"
                  @click="craft(recipe)"
                >
                  {{ recipe.owned ? '已拥有' : busy && activeRecipe === recipe.id ? '合成中…' : '合成 UR' }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <div v-if="notice" class="toast-notice" role="status" aria-live="polite">{{ notice }}</div>
  </main>
</template>

<style scoped>
.craft-hero-emoji { font-size: 24px; }
.craft-panel { display: flex; flex-direction: column; gap: 16px; }
.craft-empty { padding: 32px; text-align: center; color: var(--text-dim); font-size: 13px; }
.craft-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 16px; }
.craft-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-sm);
  transition: border-color 0.15s ease;
}
.craft-card.ready { border-color: var(--primary-border); }
.craft-card.owned { opacity: 0.75; }
.craft-output { display: flex; gap: 12px; align-items: flex-start; }
.craft-output-badge {
  flex: none;
  width: 52px;
  height: 52px;
  border-radius: var(--radius-sm);
  display: grid;
  place-items: center;
  background: var(--primary-light);
  border: 1px solid var(--primary-border);
}
.craft-output-icon { font-size: 26px; }
.craft-output-name { margin: 6px 0 2px; font-size: 15px; font-weight: 800; color: var(--text-main); }
.craft-output-desc { margin: 0; font-size: 12px; color: var(--text-muted); line-height: 1.5; }
.craft-materials { display: flex; flex-direction: column; gap: 6px; }
.craft-material {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  background: var(--bg-card-subtle);
  font-size: 12px;
}
.craft-material-name { flex: 1; min-width: 0; font-weight: 600; color: var(--text-main); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.craft-material-count { color: var(--text-dim); font-variant-numeric: tabular-nums; white-space: nowrap; }
.craft-material-count.is-missing { color: #dc2626; font-weight: 600; }
.craft-material-tip { font-size: 11px; color: #dc2626; white-space: nowrap; }
.craft-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: auto; }
.craft-status { font-size: 12px; font-weight: 600; }
.craft-status.owned { color: var(--text-dim); }
.craft-status.ready { color: var(--primary); }
.craft-status.missing { color: var(--text-dim); }
</style>
