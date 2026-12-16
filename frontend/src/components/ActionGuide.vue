<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import PelvicMotion from './PelvicMotion.vue'

const props = defineProps<{
  settings?: { intervalSeconds: number; liftEnd: number; relaxEnd: number }
}>()
const dialog = ref<HTMLDialogElement>()
const seenKey = 'kegel.action-guide.seen'
const seen = ref(false)
try { seen.value = localStorage.getItem(seenKey) === '1' } catch { /* Private browsing */ }
const steps = ['找准肌肉', '动作演示', '常见误区']
const checks = [
  ['夹紧臀部或大腿', '让双腿自然分开，放松臀部，试着把力气减半。'],
  ['屏住呼吸', '轻轻数出声，确认收紧时也能自然呼吸。'],
  ['用力向下推', '先放松，再找一找向内、向上提的感觉。'],
  ['连续用力不松开', '等肌肉完全放松，再开始下一次。'],
  ['用中断排尿来练习', '请在排尿以外的时间练习。'],
]
const phases = [
  { name: '轻轻提起', hint: '向内、向上轻收，保持自然呼吸', color: '#10b981' },
  { name: '慢慢放松', hint: '慢慢松开，让肌肉回到原位', color: '#3b82f6' },
  { name: '充分休息', hint: '保持放松，感受呼吸', color: '#f59e0b' },
] as const
const step = ref(0)
const trial = ref(false)
const done = ref(false)
const slow = ref(false)
const custom = ref(false)
const paused = ref(false)
const elapsed = ref(0)
const rhythm = computed(() => custom.value && props.settings ? props.settings : { intervalSeconds: 8, liftEnd: 45, relaxEnd: 85 })
const duration = computed(() => rhythm.value.intervalSeconds * 1000)
const progress = computed(() => Math.max(0, elapsed.value) / duration.value)
const phase = computed(() => progress.value * 100 < rhythm.value.liftEnd ? phases[0]
  : progress.value * 100 < rhythm.value.relaxEnd ? phases[1] : phases[2])
let frame = 0
let last = 0
function tick(now: number) {
  const delta = Math.max(0, now - last)
  elapsed.value += elapsed.value < 0 || !slow.value ? delta : delta / 2
  last = now
  if (elapsed.value >= duration.value) {
    if (trial.value) {
      done.value = true
      return
    }
    elapsed.value %= duration.value
  }
  frame = requestAnimationFrame(tick)
}
function play() {
  cancelAnimationFrame(frame)
  paused.value = false
  last = performance.now()
  frame = requestAnimationFrame(tick)
}
function togglePause() {
  if (paused.value) play()
  else {
    paused.value = true
    cancelAnimationFrame(frame)
  }
}
function show(index: number, follow = false) {
  cancelAnimationFrame(frame)
  step.value = index
  trial.value = follow
  done.value = false
  elapsed.value = follow ? -3000 : 0
  if (index === 1) play()
}
function open() {
  show(0)
  slow.value = custom.value = false
  dialog.value?.showModal()
  seen.value = true
  try { localStorage.setItem(seenKey, '1') } catch { /* Keep the in-memory flag */ }
}
function stop() { cancelAnimationFrame(frame) }
onBeforeUnmount(stop)
</script>

<template>
  <button class="guide-entry" type="button" aria-haspopup="dialog" @click.stop="open">
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true">
      <path d="M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20" />
    </svg>
    {{ !settings && !seen ? '第一次做？查看动作教程' : '动作教程' }}
  </button>
  <Teleport to="body">
    <dialog ref="dialog" aria-label="动作教程" class="guide" @close="stop" @keydown.stop @click.stop>
      <header>
        <strong>{{ trial ? '跟着做一次' : '动作教程' }}</strong>
        <button type="button" aria-label="关闭教程" autofocus @click="dialog?.close()">×</button>
      </header>
      <nav v-if="!trial" aria-label="教程步骤">
        <button v-for="(label, i) in steps" :key="label" :aria-current="step === i ? 'step' : undefined" @click="show(i)">{{ label }}</button>
      </nav>
      <section v-if="step === 0">
        <div class="scene">
          <PelvicMotion :progress="1" :lift-end="45" :relax-end="85" />
          <small>绿色弧线代表骨盆底部的肌肉</small>
        </div>
        <h3>先找一找向上提的感觉</h3>
        <p>坐稳或平躺，放松腹部、臀部和大腿。想象自己要忍住排气，轻轻收紧肛门周围的肌肉，感受它向内、向上提起。</p>
        <p>保持自然呼吸，再慢慢松开。能感觉到收紧和放松的区别就好。</p>
        <footer><button class="primary" @click="show(1)">看动作演示 →</button></footer>
      </section>
      <section v-else-if="step === 2">
        <dl>
          <template v-for="[mistake, tip] in checks" :key="mistake">
            <dt>{{ mistake }}</dt><dd>{{ tip }}</dd>
          </template>
        </dl>
        <footer><button @click="show(1)">回看演示</button><button class="primary" @click="show(1, true)">跟着做一次</button></footer>
      </section>
      <section v-else-if="done">
        <div class="scene" role="status"><h3>体验完成</h3>放松一下，准备好再继续。</div>
        <footer><button @click="show(1, true)">再来一次</button><button class="primary" @click="dialog?.close()">返回{{ settings ? '练习' : '打卡' }}</button></footer>
      </section>
      <section v-else>
        <div class="scene" :style="{ '--phase': elapsed < 0 ? 'var(--primary)' : phase.color }">
          <PelvicMotion :progress="elapsed < 0 ? 1 : progress" :lift-end="rhythm.liftEnd" :relax-end="rhythm.relaxEnd" />
          <h3>{{ elapsed < 0 ? `准备 · ${Math.ceil(-elapsed / 1000)}` : phase.name }}</h3>
          {{ elapsed < 0 ? '调整坐姿，放松身体' : phase.hint }}
        </div>
        <div class="timeline">
          <span v-for="(width, i) in [rhythm.liftEnd, rhythm.relaxEnd - rhythm.liftEnd, 100 - rhythm.relaxEnd]" :key="i" :style="{width: width + '%', background: phases[i]?.color}" />
          <i :style="{ left: progress * 100 + '%' }" />
        </div>
        <div class="controls">
          <button @click="togglePause">{{ paused ? '继续' : '暂停' }}</button>
          <button @click="show(1, trial)">重播</button>
          <button :aria-pressed="slow" @click="slow = !slow">慢速</button>
          <small>{{ ((duration - Math.max(0, elapsed)) * (slow ? 2 : 1) / 1000).toFixed(1) }} 秒</small>
        </div>
        <label v-if="settings && !trial"><input v-model="custom" type="checkbox" @change="show(1)"> 按我的节奏演示（每组 {{ settings.intervalSeconds }} 秒）</label>
        <footer v-if="!trial"><button @click="show(2)">常见误区</button><button class="primary" @click="show(1, true)">跟着做一次</button></footer>
        <footer v-else><button @click="show(1)">退出体验</button></footer>
      </section>
      <small>{{ trial ? '本次体验不计入打卡、训练记录或排行榜。' : '如有疼痛或难以放松，请停止练习，必要时咨询医护人员。' }}</small>
    </dialog>
  </Teleport>
</template>

<style scoped>
.guide-entry, .guide button {
  cursor: pointer; font: inherit; font-size: 14px; font-weight: 600; border: 0;
  color: var(--primary-hover); background: transparent; padding: 10px 14px; border-radius: 24px;
}
.guide-entry { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.guide-entry:hover, .guide button:hover, .guide [aria-pressed=true] { background: var(--primary-light); }
:global(body:has(dialog.guide[open])) { overflow: hidden; }
.guide {
  width: min(460px, 94vw); max-height: 92dvh; color: var(--text-main); background: var(--bg-card);
  margin: auto; border: 0; border-radius: 24px; padding: 20px 24px; font-size: 14px; line-height: 1.65;
  box-shadow: var(--shadow-hover); overscroll-behavior: contain;
}
.guide::backdrop { background: rgb(9 25 35 / .48); backdrop-filter: blur(4px); }
header, nav, footer, .controls { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
header { font-size: 20px; margin-bottom: 14px; }
header button { font-size: 24px !important; line-height: 1; padding: 6px 10px !important; }
nav { background: var(--bg-subtle); padding: 4px; border-radius: 24px; }
.guide nav button { flex: 1; padding: 7px 0; color: var(--text-muted); }
.guide nav [aria-current] { background: var(--bg-card); color: var(--primary-hover); box-shadow: var(--shadow-sm); }
.scene {
  margin: 16px 0; text-align: center; border-radius: 18px; padding: 14px 6px;
  background: radial-gradient(ellipse at top, var(--primary-light), var(--bg-card-subtle));
}
.scene .pelvis { width: min(240px, 100%, 35vh); color: var(--phase, var(--primary)); }
h3 { font-size: 18px; margin: 6px 0; }
p, dd { margin: 6px 0; }
dt { font-weight: 700; margin-top: 12px; }
dt::before { content: '×'; margin-right: 8px; color: #e37555; }
dd { margin: 0 0 0 18px; color: var(--text-muted); }
.timeline { position: relative; display: flex; height: 6px; margin: 20px 6px 12px; }
.timeline i { position: absolute; top: -4px; transform: translateX(-50%); width: 14px; height: 14px; border-radius: 50%; background: var(--text-main); border: 2px solid var(--bg-card); }
small { display: block; color: var(--text-muted); font-size: 13px; font-variant-numeric: tabular-nums; }
label { display: block; margin-top: 8px; cursor: pointer; }
input { accent-color: var(--primary); }
footer { margin: 20px 0 12px; }
.guide .primary { background: var(--primary-hover); color: var(--bg-card); flex: 1; }
.guide .primary:hover { background: var(--primary); }
@media (max-width: 560px) {
  .guide { width: 100%; max-width: none; margin: auto 0 0; border-radius: 22px 22px 0 0; padding: 16px 16px calc(16px + env(safe-area-inset-bottom)); }
}
</style>
