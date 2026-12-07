import { createRouter, createWebHistory } from 'vue-router'
import { applyDocumentPreferences } from '../composables/usePreferences'
import { trackRoute } from '../composables/useTelemetry'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      component: () => import('../pages/HomePage.vue'),
      meta: {
        title: '你今天提肛了吗？ · 提肛打卡',
        description: '每天三次，给自己一点向上的力量。LINUX DO 每日提肛打卡。',
      },
    },
    {
      path: '/practice',
      component: () => import('../pages/PracticePage.vue'),
      meta: {
        title: '提肛练习',
        description: '提肛练习，可配置次数、间隔和浏览器提醒，无需登录即可使用。',
      },
    },
    {
      path: '/shop',
      component: () => import('../pages/ShopPage.vue'),
      meta: {
        title: '商店 · 提肛打卡',
        description: '使用站内积分兑换 LDC，购买后自动发货到 Linux DO 账户。',
      },
    },
    {
      path: '/titles',
      component: () => import('../pages/TitlesPage.vue'),
      meta: {
        title: '称号抽卡 · 提肛打卡',
        description: '用抽卡券抽取称号，收集图鉴、熔炼合成并解锁 LDC 折扣。',
      },
    },
    {
      path: '/leaderboard',
      component: () => import('../pages/LeaderboardPage.vue'),
      meta: {
        title: '排行榜 · 提肛打卡',
        description: '坚持榜、总积分榜与每日排名，见证你的健康成长。',
      },
    },
    {
      path: '/profile',
      component: () => import('../pages/ProfilePage.vue'),
      meta: {
        title: '个人中心 · 提肛打卡',
        description: '查看个人打卡资产、概览日历与完成记录。',
      },
    },
    {
      path: '/donate',
      component: () => import('../pages/DonatePage.vue'),
      meta: {
        title: 'LDC 赞助 · 提肛打卡',
        description: '通过 LINUX DO Credit 赞助本站，查看已确认的 LDC 赞助榜。',
      },
    },
    {
      path: '/bet',
      component: () => import('../pages/BettingPage.vue'),
      meta: { title: '怡情 · 提肛打卡', description: '打卡杠杆：押注积分赌连续工作日打卡，赢取倍率奖励。' },
    },
    {
      path: '/admin',
      component: () => import('../pages/AdminPage.vue'),
      meta: { title: '管理后台 · 提肛打卡', description: '' },
    },
  ],
})

router.afterEach((to, from) => {
  applyDocumentPreferences(String(to.meta.title ?? ''), String(to.meta.description ?? ''))
  trackRoute(to.path, from.path === to.path ? undefined : from.path)
})

// 预取所有页面组件 chunk：应用空闲后把所有懒加载页面在后台下载好，
// 这样点导航切换时无需再等 chunk 下载（跨国网络下尤其明显），可秒切。
const prefetched = new Set<string>()
export function prefetchRouteComponents(): void {
  for (const record of router.getRoutes()) {
    const component = record.components?.default as unknown
    if (typeof component !== 'function' || prefetched.has(record.path)) continue
    prefetched.add(record.path)
    try {
      // 懒加载组件是返回 Promise 的 import 函数，调用即触发 chunk 下载。
      const result = (component as () => unknown)()
      if (result && typeof (result as Promise<unknown>).then === 'function') {
        (result as Promise<unknown>).catch(() => prefetched.delete(record.path))
      }
    } catch {
      prefetched.delete(record.path)
    }
  }
}

export default router
