import { http, type RequestConfig } from './http'
import type { RhythmConfig as RhythmGameConfig } from '../composables/rhythmScoring'

export interface User {
  id: string
  username: string
  name: string
}

export interface RewardTier { through: number; amount: number }
export type CheckinTicketType = 'single' | 'ten' | 'hundred'
export interface TicketRewardTier { through: number; ticket_type: CheckinTicketType; count: number }
export interface Wallet { balance: number }
export interface Quota { limit: string; used: string; remaining: string }

export interface CheckinEntry {
  day: string
  user_id: string
  username: string
  rank: number
  amount: number
  completed_at: string
  claimed_at: string | null
  reward_status: 'unclaimed' | 'credited' | 'none'
  flow_id: string | null
  skipped?: boolean
  streak_days?: number
  reward_bonus_percent?: number
}

export interface Session {
  token: string
  mode: 'manual' | 'auto'
  repetitions: number
  step: number
  completed: boolean
  eligible: boolean
  wait_seconds: number
  expires_in: number | null
  interval_seconds?: number
  min_seconds?: number
}

export interface Review { reason: string; approved: boolean | number }
// rank 为不含「不发货名单」用户的名次；名单用户 skipped=true、rank=null（不占名次、奖励不变）；position 为完成先后序号
export interface CheckinLeaderboardItem { rank: number | null; position: number; skipped: boolean; username: string; amount: number; reward_status: CheckinEntry['reward_status']; completed_at: string }
// 连续打卡榜：streak_days 为当前连续工作日数；done_today=今日已打卡（否则是上个工作日已打、连续仍有效）
export interface StreakBoardItem { rank: number | null; position: number; skipped: boolean; username: string; streak_days: number; done_today: boolean }
export interface StreakBoardData { day: string; items: StreakBoardItem[] }
// 按日期查看的当日打卡榜（含 user_id，用于点击用户名弹窗）
export interface DayBoardItem { rank: number | null; position: number; skipped: boolean; username: string; user_id: string; amount: number; reward_status: CheckinEntry['reward_status']; completed_at: string }
export interface DayBoardData { day: string; total: number; leaderboard: DayBoardItem[] }
// 某用户打卡记录（日期 / 名次 / 打卡时间）
export interface UserCheckinRecord { day: string; rank: number; amount: number; reward_status: string; completed_at: string | null; steps: string[] }
export interface UserCheckinRecordsData { user: { user_id: string; username: string }; records: UserCheckinRecord[] }

export interface StatusData {
  user: User | null
  day: string
  is_open: boolean
  opened_at: string | null
  open_reason: string
  deadline: string
  timezone: string
  min_step_seconds: number
  reward_tiers: RewardTier[]
  ticket_reward_tiers?: TicketRewardTier[]
  wallet: Wallet | null
  quota: Quota
  oauth_ready: boolean
  total: number
  entry: CheckinEntry | null
  session: Session | null
  review: Review | null
  leaderboard: CheckinLeaderboardItem[]
  streak_days?: number
  tickets?: TicketBalances
  equipped_title?: EquippedTitleBadge | null
  total_checkin_days?: number
  practice_total_seconds?: number
  activity?: ActivityStatus
}
export interface ActivityStatus {
  active: boolean
  multiplier_bp: number
  name: string
  starts_at: number
  ends_at: number
}
export interface EquippedTitleBadge {
  id: string
  rarity: Rarity
  name: string
  icon: string
}

export interface SessionStartInput {
  mode?: 'manual' | 'auto'
  repetitions?: number
  interval_seconds?: number
}
export interface SessionData { session: Session }
export interface SessionCompleteData extends SessionData { entry: CheckinEntry }
export interface ClaimData {
  entry: CheckinEntry
  wallet: Wallet
  quota: Quota
  credited_amount?: number
  activity_applied?: boolean
  activity_bp?: number
  activity_name?: string
}

export interface PracticeLeaderboardItem { rank: number; username: string; count: number; duration_ms: number }
export interface PracticeRecord {
  round_id: string
  started_at: number
  ended_at: number
  repetitions: number
  interval_seconds: number
  mode: 'manual' | 'auto' | 'rhythm'
}
export interface PracticeData {
  user: User | null
  oauth_ready: boolean
  day: string
  leaderboard: PracticeLeaderboardItem[]
  total_leaderboard: PracticeLeaderboardItem[]
  // 按时长排名（时长模式）的今日榜 / 总榜；每条同时带 count 与 duration_ms。
  leaderboard_duration: PracticeLeaderboardItem[]
  total_leaderboard_duration: PracticeLeaderboardItem[]
  records: PracticeRecord[]
}
export interface PracticeUploadInput extends PracticeRecord { expected_user_id?: string }
export interface PracticeUploadData extends PracticeData { record: PracticeRecord }

export interface LedgerEntry {
  id: string
  kind: string
  reference: string
  delta: number
  balance_after: number
  created_at: string
}
export interface AdminCreditEntry extends Omit<LedgerEntry, 'created_at'> { user_id: string; created_at: number }
export interface Product {
  id: string
  category: string
  name: string
  description: string
  points_price: number
  ldc_amount: string
  user_daily_limit: number
  total_daily_limit: number
  is_active: boolean
  total_today_count: number
  total_remaining: number | null
  user_today_count: number
  user_remaining: number | null
  draw_count?: number
  discount_eligible?: number
  special_discount_bp?: number | null
  // 限时折扣：promo_bp 为折扣力度（8000=8 折），promo_ends_at 为结束时间（epoch 秒），与称号折扣叠加
  promo_enabled?: number
  promo_bp?: number | null
  promo_ends_at?: number | null
  promo_active?: boolean
  price_now?: number
}
export interface Purchase {
  order_no: string
  product_id: string
  category: string
  product_name: string
  user_id: string
  username: string
  points_cost: number
  ldc_amount: string
  status: 'pending' | 'success' | 'simulated' | 'failed' | 'uncertain'
  trade_no: string
  error: string
  created_at: string | number
  no_payout?: boolean
  day: string
  request_id: string | null
}
export interface ShopData {
  user: User | null
  oauth_ready: boolean
  wallet: Wallet | null
  quota: Quota
  discount: ShopDiscount
  ledger: LedgerEntry[]
  products: Product[]
  purchases: Purchase[]
}
export interface ShopDiscount { bp: number; label: string; saved_today: number; cap: number; remaining: number }
export interface PurchaseInput { product_id: string; request_id: string }
export interface PurchaseData { order: Purchase; status: Purchase['status']; trade_no: string; error: string }
export type CheckOutcome = 'success' | 'failed' | 'waiting' | 'unknown' | 'settled'
export interface OrderCheckData { order: Purchase; outcome: CheckOutcome; message: string; wallet?: Wallet }
export interface CheckAllData { checked: Partial<Record<CheckOutcome | 'error', number>>; reasons: string[] }

export type Rarity = 'N' | 'R' | 'SR' | 'SSR' | 'UR'
export type TicketType = 'single' | 'ten' | 'hundred'
export interface TicketBalances { single: number; ten: number; hundred: number }
export interface TitleItem {
  id: string
  code: string
  rarity: Rarity
  weight: number
  discount_bp: number
  is_active: boolean
  is_limited: boolean
  is_smeltable: boolean
  name: string
  description: string
  icon: string
  route: string
  copies: number
  owned: boolean
}
export interface TicketProduct { id: string; name: string; description: string; points_price: number; draw_count: number; price_now?: number; promo_active?: boolean }
export interface DrawHistoryItem { id: string; title_id: string; rarity: Rarity; is_new: boolean; created_at: string }
export interface TitleData {
  user: User | null
  tickets: TicketBalances
  pity: number
  pity_limit: number
  equipped_title_id: string | null
  collection: TitleItem[]
  ticket_products: TicketProduct[]
  recipes: Array<{ id: string; output_code: string; materials: string[] }>
  wallet: Wallet | null
  history: { draws: DrawHistoryItem[]; crafts: Array<Record<string, unknown>> }
}
export interface DrawInput { ticket_type: TicketType; request_id: string }
export interface DrawResultItem {
  title_id: string
  rarity: Rarity
  is_new: boolean
  name?: string
  description?: string
  icon?: string
}
export interface DrawData {
  batch: { id: string; ticket_type: TicketType; count: number }
  results: DrawResultItem[]
  pity: number
  pity_limit: number
  tickets: TicketBalances
}
export interface TicketPurchaseData { order: { order_no: string; product_name: string; points_cost: number; draw_count: number }; status: string; ticket_type: TicketType | null; tickets: TicketBalances; wallet: Wallet }
export interface SmeltData { kind: string; output: { title_id: string; rarity: Rarity; is_new: boolean }; consumed: Array<{ title_id: string; count: number }>; collection: { copies: number } }

export interface DonationLeaderboardItem { rank: number; username: string; amount: string; count: number }
export interface DonationOrder { order_no: string; amount: string; status: 'created' | 'paid'; created_at: string; paid_at: string | null }
export interface DonationsData {
  user: User | null
  oauth_ready: boolean
  donation_ready: boolean
  donation_leaderboard: DonationLeaderboardItem[]
  donation_orders: DonationOrder[]
}
export interface DonationPayment { action: string; fields: Record<string, string> }
export interface DonationCreateData { order: DonationOrder; payment: DonationPayment }

export interface ActivityConfig { enabled: boolean; multiplier_bp: number; starts_at: number; ends_at: number; name: string }
export interface Settings { deadline: string; min_step_seconds: number; reward_tiers: RewardTier[]; ticket_reward_tiers: TicketRewardTier[]; condition_url: string; no_payout_user_ids: string[]; activity: ActivityConfig; rhythm: RhythmConfig }
export interface AdminVisit { user_id: string; username: string; count: number; last_seen: string; reason: string; approved: boolean | number }
export interface AdminWallet { user_id: string; username: string; balance: number }
export interface PracticeTrigger {
  day: string
  user_id: string
  username: string
  group_no: number
  created_at: string
  flow_id: string
}
export interface AdminOverviewData {
  settings: Settings
  status: StatusData
  visits: AdminVisit[]
  rewards: CheckinEntry[]
  wallets: AdminWallet[]
  practice_triggers: PracticeTrigger[]
  products: Product[]
  purchases: Purchase[]
  admin_credit_enabled: boolean
}
export interface AdminUser { user_id: string; username: string }
export interface AdminUsersData { users: AdminUser[] }
export interface AdminCheckinGift { type: string; label: string; count: number }
export interface AdminCheckinDay {
  day: string
  rank: number
  amount: number
  reward_status: string
  completed_at: string | null
  claimed_at: string | null
  steps: string[]
  step_count: number
  gifts: AdminCheckinGift[]
}
export interface AdminCheckinSummary {
  checkin_days: number
  points_earned: number
  ldc_total: string
  ldc_count: number
  ticket_orders: number
  ticket_draws: number
  tickets_from_checkin: { single: number; ten: number; hundred: number }
}
export interface AdminUserCheckinsData {
  user: AdminUser
  summary: AdminCheckinSummary
  days: AdminCheckinDay[]
}
export interface SaveSettingsInput extends Partial<Settings> { secondary_secret?: string; secondary_password?: string }
export interface ReviewInput { user_id: string; approved: true }
export interface AddPointsInput { user_id: string; amount: number | string; request_id: string; secondary_secret: string }
export interface AddPointsData { user: Pick<User, 'id' | 'username'>; wallet: Wallet; entry: AdminCreditEntry }
export interface SaveProductInput {
  id?: string
  category: 'LDC' | 'TICKET'
  name: string
  description: string
  points_price: number
  ldc_amount: string
  user_daily_limit: number
  total_daily_limit: number
  is_active: boolean
  draw_count?: number
  promo_enabled?: boolean
  promo_discount_bp?: number
  promo_ends_at?: number
  secondary_secret?: string
  secondary_password?: string
}
export interface SaveProductData { product: Product }
export type EmptyData = Record<string, never> | null
export interface ReconcileInput { result: 'success' | 'failed'; trade_no?: string; secondary_secret?: string }
export interface ReconcileData { order: Purchase }

async function get<T>(url: string, config?: RequestConfig): Promise<T> {
  return (await http.get<T>(url, config)).data
}async function post<T>(url: string, body: unknown, config?: RequestConfig): Promise<T> {
  return (await http.post<T>(url, body, config)).data
}

export const status = (config?: RequestConfig) => get<StatusData>('/status', config)
export const visit = (config?: RequestConfig) => post<StatusData>('/visit', {}, config)
export const session = {
  start: (input: SessionStartInput = {}, config?: RequestConfig) => post<SessionData>('/session/start', input, config),
  step: (token: string, config?: RequestConfig) => post<SessionData>('/session/step', { token }, config),
  complete: (token: string, config?: RequestConfig) => post<SessionCompleteData>('/session/complete', { token }, config),
  rhythmComplete: (
    input: { avg_score: number; passed_notes: number; total_notes: number; duration_ms: number },
    config?: RequestConfig,
  ) => post<SessionCompleteData>('/session/rhythm-complete', input, config),
}
export const leaderboard = {
  streak: (config?: RequestConfig) => get<StreakBoardData>('/leaderboard/streak', config),
  day: (day?: string, config?: RequestConfig) => get<DayBoardData>('/leaderboard/day', { ...config, params: { ...config?.params, ...(day ? { day } : {}) } }),
  userRecords: (userId: string, config?: RequestConfig) => get<UserCheckinRecordsData>('/leaderboard/user', { ...config, params: { ...config?.params, user_id: userId } }),
}
export const claim = (config?: RequestConfig) => post<ClaimData>('/claim', {}, config)

export interface BetTier { days: number; multiplier_bp: number }
export interface BetProgress { done: number; total: number; remaining: number }
export interface BetItem {
  id: string
  username: string
  stake: number
  target_n: number
  multiplier_bp: number
  start_day: string
  deadline_day: string
  status: 'active' | 'won' | 'lost' | 'cancelled'
  claim_status: 'none' | 'unclaimed' | 'claimed'
  pending_payout: number
  payout: number
  created_at: string
  settled_at: string | null
  motto: string
  board_opt_in: boolean
  progress?: BetProgress
}
export interface BetsData { pool: number; tiers: BetTier[]; stake_max: number; active: BetItem | null; items: BetItem[] }
export interface BetBoardData { groups: { active: BetItem[]; won: BetItem[]; lost: BetItem[]; cancelled: BetItem[] }; total: number; active: number; won: number; lost: number; cancelled: number }
export interface OpenBetData { bet: BetItem; wallet: Wallet }
export interface ClaimBetData { bet: BetItem; wallet: Wallet; claimed: number }
export interface CancelBetData { bet: BetItem; wallet: Wallet; refund: number; pool_add: number }
export const bets = {
  get: (config?: RequestConfig) => get<BetsData>('/bets', config),
  board: (config?: RequestConfig) => get<BetBoardData>('/bets/board', config),
  open: (input: { target_n: number; stake: number; motto?: string; board_opt_in?: boolean }, config?: RequestConfig) => post<OpenBetData>('/bets', input, config),
  claim: (id: string, config?: RequestConfig) => post<ClaimBetData>(`/bets/${encodeURIComponent(id)}/claim`, {}, config),
  cancel: (id: string, config?: RequestConfig) => post<CancelBetData>(`/bets/${encodeURIComponent(id)}/cancel`, {}, config),
  setMotto: (id: string, motto: string, config?: RequestConfig) => post<{ bet: BetItem }>(`/bets/${encodeURIComponent(id)}/motto`, { motto }, config),
  publish: (id: string, config?: RequestConfig) => post<{ bet: BetItem }>(`/bets/${encodeURIComponent(id)}/publish`, {}, config),
}

export interface CalendarDay { day: string; weekday: number; is_workday: boolean; holiday_name: string; is_today: boolean; checked: boolean }
export interface CalendarData { month: string; today: string; days: CalendarDay[] }
export const checkinCalendar = (month: string, config?: RequestConfig) =>
  get<CalendarData>('/checkin/calendar', { ...config, params: { ...config?.params, month } })

export const practice = {
  get: (config?: RequestConfig) => get<PracticeData>('/practice', config),
  upload: (input: PracticeUploadInput, config?: RequestConfig) => post<PracticeUploadData>('/practice/records', input, config),
}
export const shop = {
  get: (config?: RequestConfig) => get<ShopData>('/shop', config),
  purchase: (input: PurchaseInput, config?: RequestConfig) => post<PurchaseData>('/shop/purchase', input, config),
  checkOrder: (orderNo: string, config?: RequestConfig) => post<OrderCheckData>(`/shop/orders/${encodeURIComponent(orderNo)}/check`, {}, config),
}
export interface TitleRankRarity { kinds: number; total: number }
export interface TitleRankItem {
  rank: number
  username: string
  best_rarity: Rarity | null
  title_kinds: number
  title_total: number
  by_rarity: Record<Rarity, TitleRankRarity>
}
export interface TitleLeaderboardData {
  total_users: number
  limit: number
  items: TitleRankItem[]
  me: { rank: number; best_rarity: Rarity | null; title_kinds: number; title_total: number } | null
}
export const titles = {
  get: (config?: RequestConfig) => get<TitleData>('/titles', config),
  leaderboard: (config?: RequestConfig) => get<TitleLeaderboardData>('/titles/leaderboard', config),
  draw: (input: DrawInput, config?: RequestConfig) => post<DrawData>('/titles/draw', input, config),
  buyTicket: (input: { product_id: string; request_id: string }, config?: RequestConfig) => post<TicketPurchaseData>('/titles/tickets/purchase', input, config),
  equip: (input: { title_id: string | null }, config?: RequestConfig) => post<{ equipped_title_id: string | null }>('/titles/equip', input, config),
  smelt: (input: { mode: 'random' | 'target'; input_rarity: Rarity; target_title_id?: string; materials: Array<{ title_id: string; count: number }>; request_id: string }, config?: RequestConfig) => post<SmeltData>('/titles/smelt', input, config),
  craft: (input: { recipe_id: string; materials: Array<{ title_id: string; count: number }>; request_id: string }, config?: RequestConfig) => post<SmeltData>('/titles/craft', input, config),
}
export const donations = {
  get: (config?: RequestConfig) => get<DonationsData>('/donations', config),
  create: (amount: string, config?: RequestConfig) => post<DonationCreateData>('/donations/create', { amount }, config),
}
export type TelemetryKind = 'enter' | 'leave' | 'pointer' | 'action' | 'visibility'
export interface TelemetryEventInput {
  kind: TelemetryKind
  event: string
  path?: string
  detail?: Record<string, unknown> | unknown[] | null
  ts?: number
}
export interface AdminTelemetryEvent {
  id: string
  kind: TelemetryKind
  event: string
  path: string
  detail: string
  client_ts: string
  created_at: string
}
export interface AdminTelemetryData {
  user_id: string
  day: string
  count: number
  events: AdminTelemetryEvent[]
}

// ── 节奏挑战（怡情） ──────────────────────────────────────────────────────────
export type RhythmConfig = RhythmGameConfig & {
  reward: {
    cap_bp: number
    attempt_tiers: Array<{ through: number; bp: number }>
    rest_bp: number
    entry_cost?: number
    week_multiplier: number
    month_multiplier: number
    rank_ticket_tiers?: Array<{ through: number; ticket_type: TicketType; count: number }>
  }
}
export interface RhythmTicketReward { ticket_type: TicketType; count: number; label: string }
export interface RhythmBoardRow { rank: number; user_id: string; username: string; score: number; duration_ms: number; tier: number; passed_notes: number; day: string; earned: number }
export interface RhythmBoardScope { period: string; ranked: boolean; rows: RhythmBoardRow[]; mine: RhythmBoardRow | null; total: number }
export interface RhythmDayReward {
  period: string; day: string; ranked: boolean; has_checkin?: boolean; attempts: number; best_score: number; best_eligible: number
  checkin_points: number; cap: number; amount: number; claimed: boolean; claimable: boolean; next_coef_bp: number; entry_cost?: number
}
export interface RhythmPeriodReward {
  period: string; amount: number; claimed: boolean; claimable: boolean; champion: string | null; is_champion: boolean
  rank?: number | null; tickets?: RhythmTicketReward | null; tickets_claimed?: boolean; tickets_claimable?: boolean
}
export interface RhythmRewards { day: RhythmDayReward; next: RhythmPeriodReward; week: RhythmPeriodReward; month: RhythmPeriodReward }
export interface RhythmData {
  config: RhythmConfig
  day: string
  board: { day: RhythmBoardScope; week: RhythmBoardScope; month: RhythmBoardScope }
  rewards: RhythmRewards | null
}
export interface RhythmAttemptInput { client_id: string; duration_ms: number; passed_notes: number; score: number; tier: number; avg_score: number }
export interface RhythmAttempt { id: string; day: string; attempt_no: number; score: number; duration_ms: number; passed_notes: number; avg_score: number; tier: number; coef_bp: number; eligible_points: number }
export interface RhythmStartData { client_id: string; entry_cost: number; balance: number }
export interface RhythmAttemptData { attempt: RhythmAttempt; balance?: number; rewards: RhythmRewards }
export type RhythmRewardKind = 'day' | 'next' | 'week' | 'month'
export interface RhythmClaimData { kind: RhythmRewardKind; period: string; credited: number; tickets_granted?: RhythmTicketReward | null; balance: number; rewards: RhythmRewards }
export const rhythm = {
  overview: (config?: RequestConfig) => get<RhythmData>('/rhythm', config),
  start: (clientId: string, config?: RequestConfig) => post<RhythmStartData>('/rhythm/start', { client_id: clientId }, config),
  submit: (input: RhythmAttemptInput, config?: RequestConfig) => post<RhythmAttemptData>('/rhythm/attempts', input, config),
  claim: (input: { kind: RhythmRewardKind; period: string }, config?: RequestConfig) => post<RhythmClaimData>('/rhythm/rewards/claim', input, config),
}
export const telemetry = {
  report: (events: TelemetryEventInput[], config?: RequestConfig) => post<{ accepted: number }>('/telemetry/events', { events }, config),
}
export const admin = {
  overview: (config?: RequestConfig) => get<AdminOverviewData>('/admin', config),
  telemetry: (userId: string, day: string, limit = 500, config?: RequestConfig) => get<AdminTelemetryData>('/admin/telemetry', { ...config, params: { ...config?.params, user_id: userId, day, limit } }),
  users: (q: string, config?: RequestConfig) => get<AdminUsersData>('/admin/users', { ...config, params: { ...config?.params, q } }),
  userCheckins: (userId: string, limit = 60, config?: RequestConfig) => get<AdminUserCheckinsData>(`/admin/users/${encodeURIComponent(userId)}/checkins`, { ...config, params: { ...config?.params, limit } }),
  open: (config?: RequestConfig) => post<EmptyData>('/admin/open', {}, config),
  saveSettings: (input: SaveSettingsInput, config?: RequestConfig) => post<EmptyData>('/admin/settings', input, config),
  review: (input: ReviewInput, config?: RequestConfig) => post<EmptyData>('/admin/review', input, config),
  addPoints: (input: AddPointsInput, config?: RequestConfig) => post<AddPointsData>('/admin/points/add', input, config),
  saveProduct: (input: SaveProductInput, config?: RequestConfig) => post<SaveProductData>('/admin/products', input, config),
  archiveProduct: (id: string, config?: RequestConfig) => post<EmptyData>(`/admin/products/${encodeURIComponent(id)}/archive`, {}, config),
  checkPurchase: (orderNo: string, config?: RequestConfig) => post<OrderCheckData>(`/admin/purchases/${encodeURIComponent(orderNo)}/check`, {}, config),
  checkAllPurchases: (config?: RequestConfig) => post<CheckAllData>('/admin/purchases/check', {}, config),
  reconcilePurchase: (orderNo: string, input: ReconcileInput, config?: RequestConfig) => post<ReconcileData>(`/admin/purchases/${encodeURIComponent(orderNo)}/reconcile`, input, config),
}

// 与 http.ts 一致的 API 前缀；子路径部署（如测试环境 /box）用 VITE_API_BASE=/box/api 覆盖。
export const API_BASE = (import.meta.env.VITE_API_BASE || '/api').replace(/\/$/, '')

const LOGIN_PATHS: Record<string, true> = { '/': true, '/practice': true, '/shop': true, '/bet': true, '/titles': true, '/leaderboard': true, '/profile': true, '/donate': true, '/admin': true }
const LOGIN_QUERY_KEYS: Record<string, Record<string, true>> = { '/bet': { sub: true }, '/titles': { tab: true } }
export function loginUrl(next = '/'): string {
  const [path = '/', rawQuery = ''] = next.split('?', 2)
  let safeNext = LOGIN_PATHS[path] ? path : '/'
  if (rawQuery && LOGIN_QUERY_KEYS[safeNext]) {
    const allowed = LOGIN_QUERY_KEYS[safeNext]
    const out = new URLSearchParams()
    for (const [k, v] of new URLSearchParams(rawQuery)) {
      if (allowed[k] && /^[A-Za-z0-9_-]{1,32}$/.test(v)) out.set(k, v)
    }
    const qs = out.toString()
    if (qs) safeNext = `${safeNext}?${qs}`
  }
  return `${API_BASE}/auth/linuxdo/start?${new URLSearchParams({ next: safeNext })}`
}
export function logoutUrl(): string {
  return `${API_BASE}/auth/logout`
}

export { ApiError, http } from './http'
export type { RequestConfig } from './http'
