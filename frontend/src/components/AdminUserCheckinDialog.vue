<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { AdminCheckinDay, AdminUser, AdminUserCheckinsData, AdminWallet } from '../api'
import AdminModal from './AdminModal.vue'

const props = defineProps<{
  user: AdminUser | AdminWallet | null
  data: AdminUserCheckinsData | null
  loading: boolean
  error: string
}>()
const emit = defineEmits<{ close: [] }>()

const expanded = ref<string | null>(null)
const STATUS: Record<string, { text: string; tone: string }> = {
  credited: { text: '已记入钱包', tone: 'ok' },
  unclaimed: { text: '未领取', tone: 'warn' },
  none: { text: '无积分赠礼', tone: 'plain' },
}

watch(() => props.user, () => { expanded.value = null })

const title = computed(() => props.data?.user.username || props.user?.username || '')
const summary = computed(() => props.data?.summary ?? null)
const giftsText = (d: AdminCheckinDay): string =>
  d.gifts.length ? d.gifts.map((g) => `${g.label}×${g.count}`).join('、') : '—'
const ticketTotal = computed(() => {
  const t = summary.value?.tickets_from_checkin
  return t ? t.single * 1 + t.ten * 10 + t.hundred * 100 : 0
})

function toggle(day: string): void {
  expanded.value = expanded.value === day ? null : day
}
function shortTime(value: string | null): string {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString('zh-CN', { hour12: false })
}
function stepTime(value: string): string {
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : d.toLocaleTimeString('zh-CN', { hour12: false })
}
</script>

<template>
  <AdminModal :open="!!user" label="打卡明细" wide @close="emit('close')">
    <div class="adm-dialog-head">
      <h2>打卡明细</h2>
      <p>
        <b>@{{ title }}</b>
        <span v-if="user" class="mono" style="margin-left: 6px; color: var(--text-dim)">ID {{ user.user_id }}</span>
      </p>
    </div>
    <div class="adm-dialog-body" style="min-height: 200px">
      <p v-if="loading" class="adm-empty" style="padding: 24px 0">加载中…</p>
      <p v-else-if="error" class="adm-err" role="alert">{{ error }}</p>
      <template v-else-if="data && summary">
        <div class="adm-grid c3" style="gap: 10px">
          <div class="adm-stat" style="padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--radius)">
            <span class="label">累计兑换 LDC</span>
            <span class="value" style="font-size: 20px">{{ summary.ldc_total }}</span>
            <span class="hint">{{ summary.ldc_count }} 笔订单</span>
          </div>
          <div class="adm-stat" style="padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--radius)">
            <span class="label">抽卡券兑换</span>
            <span class="value" style="font-size: 20px">{{ summary.ticket_draws }}</span>
            <span class="hint">{{ summary.ticket_orders }} 笔订单 · 共 {{ summary.ticket_draws }} 抽</span>
          </div>
          <div class="adm-stat" style="padding: 12px 14px; border: 1px solid var(--border); border-radius: var(--radius)">
            <span class="label">打卡与获券</span>
            <span class="value" style="font-size: 20px">{{ summary.checkin_days }} 天</span>
            <span class="hint">累计获券 {{ ticketTotal }} 抽 · 积分 {{ summary.points_earned.toLocaleString() }}</span>
          </div>
        </div>

        <div v-if="!data.days.length" class="adm-empty">该用户暂无打卡记录。</div>
        <div v-else class="adm-tablewrap" style="max-height: 52vh; margin-top: 2px">
          <table class="adm-table">
            <thead>
              <tr><th>日期 / 名次</th><th>当日赠礼</th><th>赠礼券</th><th>领取状态</th><th class="r">打卡时间</th></tr>
            </thead>
            <tbody>
              <template v-for="d in data.days" :key="d.day">
                <tr class="detail-row" @click="toggle(d.day)">
                  <td class="nowrap">
                    <span class="chevron" :class="{ on: expanded === d.day }">›</span>
                    {{ d.day }} · #{{ d.rank }}
                  </td>
                  <td>{{ d.amount > 0 ? `+${d.amount.toLocaleString()} 分` : '—' }}</td>
                  <td>{{ giftsText(d) }}</td>
                  <td>
                    <span class="adm-tag" :class="STATUS[d.reward_status]?.tone || 'plain'">
                      {{ STATUS[d.reward_status]?.text || d.reward_status }}
                    </span>
                  </td>
                  <td class="r muted nowrap">{{ d.step_count ? `${d.step_count} 次` : '查看' }}</td>
                </tr>
                <tr v-if="expanded === d.day" :key="`${d.day}-x`" class="detail-sub">
                  <td colspan="5">
                    <div v-if="d.steps.length" class="step-list">
                      <span v-for="(s, i) in d.steps" :key="i" class="step-pill">第 {{ i + 1 }} 次 {{ stepTime(s) }}</span>
                    </div>
                    <p v-else class="muted" style="margin: 0">
                      该日未记录逐次明细，完成时间：{{ shortTime(d.completed_at) }}
                    </p>
                    <p v-if="d.claimed_at" class="muted" style="margin: 6px 0 0">
                      赠礼领取时间：{{ shortTime(d.claimed_at) }}
                    </p>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </template>
    </div>
    <div class="adm-dialog-foot">
      <button class="adm-btn" type="button" @click="emit('close')">关闭</button>
    </div>
  </AdminModal>
</template>

<style scoped>
.detail-row { cursor: pointer; }
.chevron { display: inline-block; margin-right: 4px; color: var(--text-dim); transition: transform 0.15s ease; }
.chevron.on { transform: rotate(90deg); color: var(--primary); }
.detail-sub > td { background: var(--bg-card-subtle); padding: 10px 16px; }
.step-list { display: flex; flex-wrap: wrap; gap: 8px; }
.step-pill { padding: 3px 10px; border-radius: var(--radius-pill); background: var(--primary-light); color: var(--primary); font-size: 12px; font-weight: 600; }
</style>
