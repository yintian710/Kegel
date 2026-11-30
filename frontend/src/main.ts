import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router, { prefetchRouteComponents } from './router'
import './styles/styles.css'

createApp(App).use(createPinia()).use(router).mount('#app')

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
