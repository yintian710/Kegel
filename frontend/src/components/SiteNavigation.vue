<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { API_BASE, loginUrl, logoutUrl } from '../api'
import { applyTheme, ft, preferenceQuery, preferences, triggerHaptic, updatePreferences } from '../composables/usePreferences'
import { useIdentity } from '../composables/useIdentity'

const route = useRoute()
const router = useRouter()
const { user, wallet, streakDays, equippedTitle, oauthReady, loaded, loading, refresh } = useIdentity()
const loadFailed = ref(false)
const userMenuOpen = ref(false)
const drawerOpen = ref(false)
const menuRef = ref<HTMLElement | null>(null)

// 佩戴称号徽章的各等级配色（底色按等级）
const rarityBadgeStyle: Record<string, { color: string; bg: string; border: string }> = {
  UR: { color: '#b45309', bg: '#fef3c7', border: '#fcd34d' },
  SSR: { color: '#7c3aed', bg: '#ede9fe', border: '#c4b5fd' },
  SR: { color: '#2563eb', bg: '#dbeafe', border: '#93c5fd' },
  R: { color: '#059669', bg: '#d1fae5', border: '#6ee7b7' },
  N: { color: '#6b7280', bg: '#f3f4f6', border: '#d1d5db' },
}
const equippedStyle = computed(() => {
  const r = equippedTitle.value?.rarity
  return r ? rarityBadgeStyle[r] : null
})
const equippedIcon = computed(() => {
  const icon = equippedTitle.value?.icon
  if (icon && icon.length <= 4 && !icon.includes('/')) return icon
  switch (equippedTitle.value?.rarity) {
    case 'UR': return '👑'
    case 'SSR': return '💎'
    case 'SR': return '🔮'
    case 'R': return '🌿'
    default: return '🪷'
  }
})

const pages = [
  { path: '/', label: '首页', icon: '🏠' },
  { path: '/practice', label: '练习', icon: '⚡' },
  { path: '/shop', label: '商城', icon: '🛍️' },
  { path: '/bet', label: '怡情', icon: '🎲' },
  { path: '/titles', label: '称号', icon: '👑' },
  { path: '/leaderboard', label: '排行榜', icon: '🏆' },
] as const

const carriedQuery = computed(() => preferenceQuery())

// 悬停/聚焦导航项时预取该页面的 chunk，点击时可秒切。
const prefetching = new Set<string>()
function prefetchPath(path: string): void {
  const record = router.getRoutes().find((r) => r.path === path)
  const component = record?.components?.default as unknown
  if (typeof component !== 'function' || prefetching.has(path)) return
  prefetching.add(path)
  try {
    const result = (component as () => unknown)()
    if (result && typeof (result as Promise<unknown>).then === 'function') {
      (result as Promise<unknown>).catch(() => prefetching.delete(path))
    }
  } catch {
    prefetching.delete(path)
  }
}

function toggleUserMenu(): void {
  userMenuOpen.value = !userMenuOpen.value
}

function closeUserMenu(e: MouseEvent): void {
  if (menuRef.value && !menuRef.value.contains(e.target as Node)) {
    userMenuOpen.value = false
  }
}

function handleAccount(): void {
  if (user.value) {
    toggleUserMenu()
  } else if (oauthReady.value) {
    window.location.assign(loginUrl(route.path))
  }
}

function handleLogout(): void {
  window.location.assign(logoutUrl())
}

function cycleTheme(): void {
  const current = preferences.theme || 'system'
  const next = current === 'dark' ? 'light' : current === 'light' ? 'system' : 'dark'
  updatePreferences({ theme: next })
  applyTheme()
  triggerHaptic()
}

function openSettings(): void {
  userMenuOpen.value = false
  drawerOpen.value = false
  const el = document.getElementById('practicePreferences') as HTMLDetailsElement | null
  if (el) {
    el.open = !el.open
  }
}

function toggleDrawer(): void {
  drawerOpen.value = !drawerOpen.value
  if (drawerOpen.value) {
    userMenuOpen.value = false
  }
}

function closeDrawer(): void {
  drawerOpen.value = false
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && drawerOpen.value) {
    closeDrawer()
  }
}

watch(
  () => route.fullPath,
  () => {
    drawerOpen.value = false
    userMenuOpen.value = false
  },
)

onMounted(async () => {
  document.addEventListener('click', closeUserMenu)
  document.addEventListener('keydown', onKeydown)
  try {
    await refresh()
  } catch {
    loadFailed.value = true
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('click', closeUserMenu)
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <header class="site-header-container" data-site-navigation>
    <div class="site-header-inner">
      <div class="header-left-group">
        <!-- 移动端侧边栏菜单按钮 -->
        <button
          class="icon-btn mobile-menu-btn"
          type="button"
          :aria-expanded="drawerOpen"
          aria-controls="mobileNavDrawer"
          aria-label="打开导航菜单"
          data-interactive
          @click="toggleDrawer"
        >
          <svg viewBox="0 0 24 24" width="20" height="20" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round">
            <line x1="4" y1="6" x2="20" y2="6" />
            <line x1="4" y1="12" x2="20" y2="12" />
            <line x1="4" y1="18" x2="20" y2="18" />
          </svg>
        </button>

        <!-- 品牌 Logo -->
        <RouterLink class="site-brand" :to="{ path: '/', query: carriedQuery }" data-interactive>
        <div class="brand-icon-box">
          <svg class="lotus-svg" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path d="M16 4C16 4 11 12 11 18C11 21.3137 13.2386 24 16 24C18.7614 24 21 21.3137 21 18C21 12 16 4 16 4Z" fill="url(#lotus-grad)" />
            <path d="M9 13C9 13 4 18 5 23C5.5 25.5 8 26.5 11 25.5C13 24.8 14.5 23 15 21C13 20 10.5 17.5 9 13Z" fill="url(#lotus-grad-left)" opacity="0.85" />
            <path d="M23 13C23 13 28 18 27 23C26.5 25.5 24 26.5 21 25.5C19 24.8 17.5 23 17 21C19 20 21.5 17.5 23 13Z" fill="url(#lotus-grad-right)" opacity="0.85" />
            <path d="M7 23C11 27 21 27 25 23C23 27.5 9 27.5 7 23Z" fill="var(--primary)" opacity="0.9" />
            <defs>
              <linearGradient id="lotus-grad" x1="16" y1="4" x2="16" y2="24" gradientUnits="userSpaceOnUse">
                <stop stop-color="#2dd4bf" />
                <stop offset="1" stop-color="#0d9488" />
              </linearGradient>
              <linearGradient id="lotus-grad-left" x1="5" y1="13" x2="15" y2="25" gradientUnits="userSpaceOnUse">
                <stop stop-color="#5eead4" />
                <stop offset="1" stop-color="#0f766e" />
              </linearGradient>
              <linearGradient id="lotus-grad-right" x1="27" y1="13" x2="17" y2="25" gradientUnits="userSpaceOnUse">
                <stop stop-color="#5eead4" />
                <stop offset="1" stop-color="#0f766e" />
              </linearGradient>
            </defs>
          </svg>
        </div>
        <span class="brand-title">{{ ft('提肛打卡') }}</span>
        <span class="brand-badge">Daily</span>
      </RouterLink>
      </div>

      <!-- 中间主导航 (桌面端显示) -->
      <nav class="site-nav desktop-nav" aria-label="主导航" data-interactive>
        <RouterLink
          v-for="page in pages"
          :key="page.path"
          class="nav-link"
          :class="{ active: route.path === page.path }"
          :aria-current="route.path === page.path ? 'page' : undefined"
          :to="{ path: page.path, query: carriedQuery }"
          @mouseenter="prefetchPath(page.path)"
          @focus="prefetchPath(page.path)"
        >
          <span class="nav-icon">{{ page.icon }}</span>
          <span class="nav-label">{{ ft(page.label) }}</span>
        </RouterLink>
      </nav>

      <!-- 右侧快捷状态与工具栏 -->
      <div class="header-actions">
        <!-- 当前佩戴称号徽章 (登录且已佩戴时显示，底色按等级) -->
        <RouterLink
          v-if="user && equippedTitle"
          class="equipped-title-pill"
          :to="{ path: '/titles', query: { ...carriedQuery, tab: 'owned' } }"
          :title="`当前佩戴称号：${equippedTitle.name}（${equippedTitle.rarity}）`"
          :style="equippedStyle ? { color: equippedStyle.color, background: equippedStyle.bg, borderColor: equippedStyle.border } : undefined"
        >
          <span class="equipped-pill-icon">{{ equippedIcon }}</span>
          <span class="equipped-pill-name">{{ equippedTitle.name }}</span>
        </RouterLink>

        <!-- 连续打卡天数胶囊 (登录后显示) -->
        <RouterLink
          v-if="user"
          class="status-pill streak-pill"
          to="/profile"
          title="点击查看个人打卡概览"
        >
          <span class="pill-fire">🔥</span>
          <span class="pill-text">连续打卡 <strong>{{ streakDays }}</strong> 天</span>
        </RouterLink>

        <!-- 积分资产胶囊 (登录后显示) -->
        <RouterLink
          v-if="user"
          class="status-pill points-pill"
          to="/shop"
          title="点击前往积分商城"
        >
          <span class="pill-coin">🪙</span>
          <span class="pill-text">积分 <strong>{{ (wallet?.balance ?? 0).toLocaleString() }}</strong></span>
        </RouterLink>

        <!-- 主题切换按钮 -->
        <button
          class="icon-btn theme-toggle-btn"
          type="button"
          :title="`当前外观: ${preferences.theme === 'dark' ? '深色' : preferences.theme === 'light' ? '浅色' : '跟随系统'}`"
          aria-label="切换主题外观"
          @click="cycleTheme"
        >
          <span v-if="preferences.theme === 'dark'">🌙</span>
          <span v-else-if="preferences.theme === 'light'">☀️</span>
          <span v-else>💻</span>
        </button>

        <!-- 用户头像或登录按钮 -->
        <div v-if="user" ref="menuRef" class="user-profile-menu-wrap">
          <button
            class="user-avatar-btn"
            type="button"
            :class="{ active: userMenuOpen }"
            aria-label="用户账户菜单"
            @click="handleAccount"
          >
            <div class="user-avatar">
              <span>{{ user.username.slice(0, 1).toUpperCase() }}</span>
            </div>
            <span class="user-name">@{{ user.username }}</span>
            <span class="dropdown-chevron">▾</span>
          </button>

          <!-- 下拉菜单浮层 -->
          <transition name="dropdown-fade">
            <div v-if="userMenuOpen" class="user-dropdown-panel">
              <div class="dropdown-header">
                <div class="dropdown-avatar">{{ user.username.slice(0, 1).toUpperCase() }}</div>
                <div class="dropdown-user-info">
                  <div class="dropdown-name">{{ user.name || user.username }}</div>
                  <div class="dropdown-username">@{{ user.username }}</div>
                </div>
              </div>
              <div class="dropdown-divider" />
              <RouterLink class="dropdown-item" to="/profile" @click="userMenuOpen = false">
                <span>👤</span> 个人中心
              </RouterLink>
              <RouterLink class="dropdown-item" to="/shop" @click="userMenuOpen = false">
                <span>🪙</span> 积分资产 ({{ (wallet?.balance ?? 0).toLocaleString() }} 分)
              </RouterLink>
              <RouterLink class="dropdown-item" to="/titles" @click="userMenuOpen = false">
                <span>👑</span> 称号背包
              </RouterLink>
              <button class="dropdown-item" type="button" @click="openSettings">
                <span>⚙️</span> 偏好设置
              </button>
              <RouterLink class="dropdown-item" to="/admin" @click="userMenuOpen = false">
                <span>🛡️</span> 管理后台
              </RouterLink>
              <div class="dropdown-divider" />
              <button class="dropdown-item text-danger" type="button" @click="handleLogout">
                <span>🚪</span> 退出登录
              </button>
            </div>
          </transition>
        </div>

        <button
          v-else
          class="login-pill-btn"
          type="button"
          :disabled="!loaded || loading || !oauthReady"
          @click="handleAccount"
        >
          {{ !loaded || loading ? '正在加载…' : oauthReady ? 'LINUX DO 登录' : '登录未配置' }}
        </button>
      </div>
    </div>
  </header>

  <!-- 移动端侧边栏抽屉导航 -->
  <Teleport to="body">
    <transition name="drawer-backdrop">
      <div
        v-if="drawerOpen"
        class="mobile-drawer-backdrop"
        aria-hidden="true"
        @click="closeDrawer"
      />
    </transition>
    <transition name="drawer-slide">
      <aside
        v-if="drawerOpen"
        id="mobileNavDrawer"
        class="mobile-nav-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="导航菜单"
        data-interactive
      >
        <div class="drawer-header">
          <RouterLink class="site-brand" :to="{ path: '/', query: carriedQuery }" @click="closeDrawer">
            <div class="brand-icon-box">
              <svg class="lotus-svg" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path d="M16 4C16 4 11 12 11 18C11 21.3137 13.2386 24 16 24C18.7614 24 21 21.3137 21 18C21 12 16 4 16 4Z" fill="url(#lotus-grad-drawer)" />
                <path d="M9 13C9 13 4 18 5 23C5.5 25.5 8 26.5 11 25.5C13 24.8 14.5 23 15 21C13 20 10.5 17.5 9 13Z" fill="url(#lotus-grad-drawer-l)" opacity="0.85" />
                <path d="M23 13C23 13 28 18 27 23C26.5 25.5 24 26.5 21 25.5C19 24.8 17.5 23 17 21C19 20 21.5 17.5 23 13Z" fill="url(#lotus-grad-drawer-r)" opacity="0.85" />
                <path d="M7 23C11 27 21 27 25 23C23 27.5 9 27.5 7 23Z" fill="var(--primary)" opacity="0.9" />
                <defs>
                  <linearGradient id="lotus-grad-drawer" x1="16" y1="4" x2="16" y2="24" gradientUnits="userSpaceOnUse">
                    <stop stop-color="#2dd4bf" />
                    <stop offset="1" stop-color="#0d9488" />
                  </linearGradient>
                  <linearGradient id="lotus-grad-drawer-l" x1="5" y1="13" x2="15" y2="25" gradientUnits="userSpaceOnUse">
                    <stop stop-color="#5eead4" />
                    <stop offset="1" stop-color="#0f766e" />
                  </linearGradient>
                  <linearGradient id="lotus-grad-drawer-r" x1="27" y1="13" x2="17" y2="25" gradientUnits="userSpaceOnUse">
                    <stop stop-color="#5eead4" />
                    <stop offset="1" stop-color="#0f766e" />
                  </linearGradient>
                </defs>
              </svg>
            </div>
            <span class="brand-title">{{ ft('提肛打卡') }}</span>
          </RouterLink>
          <button class="drawer-close-btn" type="button" aria-label="关闭导航菜单" @click="closeDrawer">✕</button>
        </div>

        <div v-if="user" class="drawer-user-card">
          <div class="drawer-user-row">
            <div class="dropdown-avatar">{{ user.username.slice(0, 1).toUpperCase() }}</div>
            <div class="dropdown-user-info">
              <div class="dropdown-name">{{ user.name || user.username }}</div>
              <div class="dropdown-username">@{{ user.username }}</div>
            </div>
          </div>
          <RouterLink
            v-if="equippedTitle"
            class="drawer-title-pill"
            :to="{ path: '/titles', query: { ...carriedQuery, tab: 'owned' } }"
            :style="equippedStyle ? { color: equippedStyle.color, background: equippedStyle.bg, borderColor: equippedStyle.border } : undefined"
            @click="closeDrawer"
          >
            <span>{{ equippedIcon }}</span>
            <span>{{ equippedTitle.name }}</span>
          </RouterLink>
          <div class="drawer-stats-row">
            <RouterLink class="drawer-stat-chip streak-pill" to="/profile" @click="closeDrawer">
              <span>🔥</span>
              <strong>{{ streakDays }}</strong> 天
            </RouterLink>
            <RouterLink class="drawer-stat-chip points-pill" to="/shop" @click="closeDrawer">
              <span>🪙</span>
              <strong>{{ (wallet?.balance ?? 0).toLocaleString() }}</strong> 分
            </RouterLink>
          </div>
        </div>

        <nav class="drawer-nav" aria-label="移动端主导航">
          <RouterLink
            v-for="page in pages"
            :key="page.path"
            class="drawer-nav-link"
            :class="{ active: route.path === page.path }"
            :aria-current="route.path === page.path ? 'page' : undefined"
            :to="{ path: page.path, query: carriedQuery }"
            @click="closeDrawer"
          >
            <span class="drawer-nav-icon">{{ page.icon }}</span>
            <span class="drawer-nav-label">{{ ft(page.label) }}</span>
            <span v-if="route.path === page.path" class="drawer-nav-dot" aria-hidden="true" />
          </RouterLink>
        </nav>

        <div class="drawer-footer">
          <button class="drawer-foot-item" type="button" @click="openSettings">
            <span>⚙️</span> 偏好设置
          </button>
          <RouterLink v-if="user" class="drawer-foot-item" to="/profile" @click="closeDrawer">
            <span>👤</span> 个人中心
          </RouterLink>
          <RouterLink v-if="user" class="drawer-foot-item" to="/admin" @click="closeDrawer">
            <span>🛡️</span> 管理后台
          </RouterLink>
          <button v-if="user" class="drawer-foot-item text-danger" type="button" @click="handleLogout">
            <span>🚪</span> 退出登录
          </button>
          <button
            v-else
            class="login-pill-btn drawer-login-btn"
            type="button"
            :disabled="!loaded || loading || !oauthReady"
            @click="handleAccount"
          >
            {{ !loaded || loading ? '正在加载…' : oauthReady ? 'LINUX DO 登录' : '登录未配置' }}
          </button>
        </div>
      </aside>
    </transition>
  </Teleport>
</template>

<style scoped>
.site-header-container {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  height: 60px;
  z-index: 1000;
  width: 100%;
  background: var(--glass-bg);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border-bottom: 1px solid var(--border);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.04);
  transition: background-color 0.3s ease, border-color 0.3s ease;
}

.site-header-inner {
  max-width: 1360px;
  margin: 0 auto;
  height: 100%;
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.header-left-group {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex-shrink: 0;
}

.mobile-menu-btn {
  display: none;
  flex-shrink: 0;
}

.site-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  text-decoration: none;
  color: var(--text-main);
  flex-shrink: 0;
}

.brand-icon-box {
  width: 32px;
  height: 32px;
  border-radius: var(--radius-sm);
  background: var(--primary-light);
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--primary-border);
}

.lotus-svg {
  width: 22px;
  height: 22px;
}

.brand-title {
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.brand-badge {
  font-size: 10px;
  font-weight: 700;
  color: var(--primary);
  background: var(--primary-light);
  border: 1px solid var(--primary-border);
  padding: 1px 6px;
  border-radius: var(--radius-pill);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.site-nav {
  display: flex;
  align-items: center;
  gap: 4px;
}

.nav-link {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border-radius: var(--radius-pill);
  font-size: 14px;
  font-weight: 500;
  color: var(--text-muted);
  text-decoration: none;
  transition: all 0.2s ease;
}

.nav-link:hover {
  color: var(--text-main);
  background: var(--bg-subtle);
}

.nav-link.active {
  color: var(--primary);
  background: var(--primary-light);
  font-weight: 600;
}

.nav-icon {
  font-size: 14px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: var(--radius-pill);
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  transition: all 0.2s ease;
}

.streak-pill {
  background: var(--amber-light);
  color: #b45309;
  border: 1px solid var(--amber-border);
}

[data-theme="dark"] .streak-pill {
  color: #fbbf24;
}

.streak-pill:hover {
  transform: translateY(-1px);
  filter: brightness(1.05);
}

.points-pill {
  background: var(--primary-light);
  color: var(--primary);
  border: 1px solid var(--primary-border);
}

.points-pill:hover {
  transform: translateY(-1px);
  filter: brightness(1.05);
}

.equipped-title-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: var(--radius-pill);
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  border: 1px solid transparent;
  transition: all 0.2s ease;
  max-width: 180px;
}

.equipped-title-pill:hover {
  transform: translateY(-1px);
  filter: brightness(1.05);
}

.equipped-pill-icon {
  font-size: 14px;
  line-height: 1;
}

.equipped-pill-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pill-text strong {
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.user-profile-menu-wrap {
  position: relative;
}

.user-avatar-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px 4px 4px;
  border-radius: var(--radius-pill);
  background: var(--bg-card);
  border: 1px solid var(--border);
  color: var(--text-main);
  cursor: pointer;
  transition: all 0.2s ease;
}

.user-avatar-btn:hover, .user-avatar-btn.active {
  border-color: var(--primary-border);
  background: var(--primary-light);
}

.user-avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--primary) 0%, #065f46 100%);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
}

.user-name {
  font-size: 13px;
  font-weight: 600;
  max-width: 110px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dropdown-chevron {
  font-size: 11px;
  color: var(--text-muted);
}

.user-dropdown-panel {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  width: 220px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-hover);
  padding: 6px;
  z-index: 120;
}

.dropdown-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
}

.dropdown-avatar {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: linear-gradient(135deg, var(--primary) 0%, #065f46 100%);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
}

.dropdown-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-main);
}

.dropdown-username {
  font-size: 12px;
  color: var(--text-muted);
}

.dropdown-divider {
  height: 1px;
  background: var(--border-light);
  margin: 4px 0;
}

.dropdown-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 12px;
  font-size: 13px;
  color: var(--text-main);
  border-radius: var(--radius-sm);
  text-decoration: none;
  background: none;
  border: none;
  cursor: pointer;
  transition: all 0.15s ease;
  text-align: left;
}

.dropdown-item:hover {
  background: var(--bg-subtle);
  color: var(--primary);
}

.dropdown-item.text-danger:hover {
  background: rgba(239, 68, 68, 0.1);
  color: #ef4444;
}

.login-pill-btn {
  padding: 6px 16px;
  font-size: 13px;
  font-weight: 600;
  border-radius: var(--radius-pill);
  background: var(--primary);
  color: #ffffff;
  cursor: pointer;
  border: none;
  transition: all 0.2s ease;
}

.login-pill-btn:hover {
  background: var(--primary-hover);
  transform: translateY(-1px);
}

.dropdown-fade-enter-active, .dropdown-fade-leave-active {
  transition: opacity 0.15s ease, transform 0.15s ease;
}

.dropdown-fade-enter-from, .dropdown-fade-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

@media (max-width: 900px) {
  .site-header-inner {
    padding: 0 12px;
    gap: 8px;
  }
  .mobile-menu-btn {
    display: inline-flex;
    width: 34px;
    height: 34px;
  }
  .desktop-nav {
    display: none !important;
  }
  .header-actions .streak-pill,
  .header-actions .points-pill {
    display: none;
  }
  .equipped-title-pill {
    display: none;
  }
  .header-actions {
    gap: 6px;
  }
  .icon-btn {
    width: 34px;
    height: 34px;
  }
  .user-name {
    max-width: 82px;
  }
  .brand-title {
    font-size: 16px;
  }
}

@media (max-width: 480px) {
  .brand-badge {
    display: none;
  }
  .user-name {
    display: none;
  }
  .user-avatar-btn {
    padding: 3px 6px 3px 3px;
    gap: 4px;
  }
  .login-pill-btn {
    padding: 6px 12px;
    font-size: 12px;
  }
}

/* 移动端侧边栏抽屉 */
.mobile-drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 10050;
  background: rgba(15, 23, 42, 0.45);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
}

.mobile-nav-drawer {
  position: fixed;
  top: 0;
  left: 0;
  bottom: 0;
  width: min(296px, 84vw);
  z-index: 10060;
  background: var(--bg-card);
  border-right: 1px solid var(--border);
  box-shadow: 12px 0 36px rgba(15, 23, 42, 0.16);
  display: flex;
  flex-direction: column;
  padding: 14px 14px 20px;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
}

.drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 4px 14px;
  border-bottom: 1px solid var(--border-light);
}

.drawer-close-btn {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--bg-subtle);
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  border: none;
  cursor: pointer;
}

.drawer-close-btn:hover {
  color: var(--text-main);
  background: var(--border);
}

.drawer-user-card {
  margin-top: 14px;
  padding: 12px;
  border-radius: var(--radius);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.drawer-user-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.drawer-title-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  align-self: flex-start;
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  font-size: 12px;
  font-weight: 600;
  border: 1px solid transparent;
  text-decoration: none;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drawer-stats-row {
  display: flex;
  gap: 8px;
}

.drawer-stat-chip {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
}

.drawer-nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 14px;
  flex: 1;
}

.drawer-nav-link {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  font-size: 15px;
  font-weight: 500;
  color: var(--text-muted);
  text-decoration: none;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.drawer-nav-link:hover {
  background: var(--bg-subtle);
  color: var(--text-main);
}

.drawer-nav-link.active {
  background: var(--primary-light);
  color: var(--primary);
  font-weight: 700;
}

.drawer-nav-icon {
  font-size: 17px;
  width: 22px;
  text-align: center;
}

.drawer-nav-label {
  flex: 1;
}

.drawer-nav-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--primary);
}

.drawer-footer {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--border-light);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.drawer-foot-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  font-size: 14px;
  color: var(--text-main);
  text-decoration: none;
  background: none;
  border: none;
  cursor: pointer;
  text-align: left;
}

.drawer-foot-item:hover {
  background: var(--bg-subtle);
  color: var(--primary);
}

.drawer-foot-item.text-danger:hover {
  background: rgba(239, 68, 68, 0.1);
  color: #ef4444;
}

.drawer-login-btn {
  width: 100%;
  padding: 10px 16px;
  margin-top: 4px;
}

.drawer-backdrop-enter-active, .drawer-backdrop-leave-active {
  transition: opacity 0.2s ease;
}
.drawer-backdrop-enter-from, .drawer-backdrop-leave-to {
  opacity: 0;
}

.drawer-slide-enter-active, .drawer-slide-leave-active {
  transition: transform 0.24s cubic-bezier(0.16, 1, 0.3, 1);
}
.drawer-slide-enter-from, .drawer-slide-leave-to {
  transform: translateX(-100%);
}
</style>
