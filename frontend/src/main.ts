import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router, { prefetchRouteComponents } from './router'
import { startTelemetry } from './composables/useTelemetry'
import './styles/styles.css'

createApp(App).use(createPinia()).use(router).mount('#app')

// 埋点：注册全局监听（鼠标轨迹、可见性/焦点、页面进出）并开始批量上报。
startTelemetry()

// 首屏渲染后，空闲时预取其余页面组件，避免切 tab 时才下载 chunk 造成卡顿感。
const schedulePrefetch = (): void => {
  const ric = (window as Window & { requestIdleCallback?: (cb: () => void) => void }).requestIdleCallback
  if (ric) {
    ric(() => prefetchRouteComponents())
  } else {
    window.setTimeout(prefetchRouteComponents, 1200)
  }
}
if (document.readyState === 'complete') {
  schedulePrefetch()
} else {
  window.addEventListener('load', schedulePrefetch, { once: true })
}
