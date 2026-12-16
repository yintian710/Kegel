<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ progress: number; liftEnd: number; relaxEnd: number }>()
const percent = computed(() => props.progress * 100)
const lifting = computed(() => percent.value < props.liftEnd)
const relaxing = computed(() => !lifting.value && percent.value < props.relaxEnd)
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
const height = computed(() => {
  if (reducedMotion.matches) return lifting.value ? 70 : 100
  const fraction = lifting.value ? percent.value / props.liftEnd
    : relaxing.value && props.liftEnd > 0 ? (props.relaxEnd - percent.value) / (props.relaxEnd - props.liftEnd) : 0
  return 100 - 34 * (1 - Math.cos(Math.PI * fraction)) / 2
})
</script>

<template>
  <svg viewBox="0 0 220 126" aria-hidden="true" class="pelvis">
    <g v-for="side in [1, -1]" :key="side" :transform="`translate(110 0) scale(${side} 1)`">
      <path d="M2 31 Q20 36 39 20 C72 -6 109 12 94 37 Q76 57 74 74 L65 76 Q62 110 32 111 Q12 111 4 100 L7 92 Q41 111 51 81 Q55 64 33 56 L13 51 Z" fill="var(--bg-card)" stroke="var(--text-muted)" stroke-width="2" opacity=".68" />
      <path d="M79 24 Q65 32 62 53 M51 81 Q37 65 14 88" fill="none" stroke="var(--text-muted)" stroke-width="4" opacity=".24" stroke-linecap="round" />
    </g>
    <path d="M94 32 Q110 28 126 32 L119 59 Q110 69 101 59 Z" fill="var(--bg-subtle)" stroke="var(--text-muted)" opacity=".75" />
    <path d="M48 68 Q110 132 172 68" fill="none" stroke="var(--text-muted)" stroke-dasharray="3 5" />
    <path :d="`M48 68 Q110 ${2 * height - 68} 172 68`" stroke="currentColor" stroke-width="13" stroke-linecap="round" fill="none" opacity=".28" />
    <path :d="`M48 68 Q110 ${2 * height - 68} 172 68`" stroke="currentColor" stroke-width="4" stroke-linecap="round" fill="none" />
    <g v-if="lifting || (relaxing && liftEnd)" :transform="`translate(110 ${height - 21}) scale(1 ${lifting ? 1 : -1})`" stroke="currentColor" stroke-linecap="round" fill="none" stroke-width="3.5">
      <path d="M0 10V-10 M-7 -3 L0 -10 L7 -3" />
    </g>
  </svg>
</template>

<style scoped>
.pelvis { display: block; width: 64px; margin: auto; }
</style>
