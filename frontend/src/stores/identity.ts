import { defineStore } from 'pinia'
import { ref } from 'vue'
import { loginUrl, status, type EquippedTitleBadge, type StatusData, type User, type Wallet } from '../api'

export const useIdentityStore = defineStore('identity', () => {
  const user = ref<User | null>(null)
  const wallet = ref<Wallet | null>(null)
  const streakDays = ref<number>(0)
  const equippedTitle = ref<EquippedTitleBadge | null>(null)
  const oauthReady = ref(false)
  const loaded = ref(false)
  const loading = ref(false)
  let pending: Promise<StatusData> | null = null

  async function refresh(): Promise<StatusData> {
    if (pending) return pending
    loading.value = true
    pending = status()
    try {
      const data = await pending
      user.value = data.user
      wallet.value = data.wallet
      streakDays.value = data.entry?.streak_days ?? data.streak_days ?? 0
      equippedTitle.value = data.equipped_title ?? null
      oauthReady.value = data.oauth_ready
      loaded.value = true
      return data
    } finally {
      loading.value = false
      pending = null
    }
  }

  function setWallet(newWallet: Wallet | null) {
    wallet.value = newWallet
  }

  function setBalance(balance: number) {
    if (wallet.value) {
      wallet.value.balance = balance
    } else {
      wallet.value = { balance }
    }
  }

  function setStreak(streak: number) {
    streakDays.value = streak
  }

  function setEquippedTitle(title: EquippedTitleBadge | null) {
    equippedTitle.value = title
  }

  async function requireLogin(next: '/' | '/practice' | '/shop' | '/titles' | '/donate' | '/admin' | '/leaderboard' | '/profile' | string): Promise<boolean> {
    if (!loaded.value) await refresh()
    if (oauthReady.value && !user.value) {
      window.location.assign(loginUrl(next))
      return false
    }
    return true
  }

  return { user, wallet, streakDays, equippedTitle, oauthReady, loaded, loading, refresh, setWallet, setBalance, setStreak, setEquippedTitle, requireLogin }
})
