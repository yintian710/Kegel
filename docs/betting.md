# 押宝功能设计方案（页面主名「怡情」，副名「打卡杠杆」）

> 状态：设计稿（未实现）。落地时以本文为准，并同步 `sql/schema.sql` 与 `docs/api_reference.md`。

## 1. 一句话概括

用户押注入站内积分，赌「接下来连续 N 个工作日都能完成当日打卡」。达成则返还本金 × 按 N 阶梯的倍率；中途断卡则本金一半进入该用户的**个人奖池**（另一半销毁），此后用户再开新赌并赢利时，从个人奖池里按「本次赢利额」额外奖励，奖池不够就全给，直到清空。

## 2. 背景与依赖（现状调研结论）

- **打卡「当天完成」判定**：首页三次打卡走 `/api/session/start → /step → /complete`，完成时在 `entries` 表写入一行 `(day, user_id)`。因此「某工作日已完成打卡」= `entries` 中存在该 `(day, user_id)`。押宝以此为准，不涉及独立练习 `training_records`。
- **工作日口径改造**：现有连续打卡 streak 用 `_previous_workday`（只跳周末 `weekday()>=5`）。本次按用户要求，**存量 streak 与押宝统一改为接入法定节假日日历**（见 §6）。
- **积分账本**：`points_wallets`(余额) + `points_ledger`(流水，`UNIQUE(kind,reference)` 幂等)。所有写钱操作必须在 `write_txn()` 事务内，写在 `app/service/credits.py`。
- **时间**：统一 `Asia/Shanghai`，`timeutil.day_key/now`。
- **主键**：Snowflake（`next_id`）。复合主键表禁止 `instance.save()`，用 `filter().update()/create()`。

## 3. 术语与规则

| 概念 | 定义 |
| --- | --- |
| 本金 S | 用户开赌押上的积分数（整数，1 ≤ S ≤ 10000） |
| 目标天数 N | 赌接下来 N 个**工作日**（按日历表判定，见 §6）连续打卡 |
| 倍率 M(N) | 由后台按天数阶梯配置，越长越高。赢时返还 `S × M` |
| 赢利 W | `S × M − S`（净收益，向下取整） |
| 个人奖池 P | 该用户失败累积的待返积分，单独记账、不计入钱包余额 |
| 断卡 | 赌局窗口内某个应打卡工作日结束仍未在 `entries` 出现该用户 |

### 3.1 开赌

- 用户选择目标天数 N（从后台档位里选）与本金 S。开赌立即从钱包扣 S（写 `points_ledger(kind='bet_stake')`）。
- 记录一条 `bets` 行：`status='active'`，`start_day`（开赌当日之后的第一个工作日，或当天若当天仍可打卡）、`target_n=N`、`multiplier_bp=M`、`stake=S`、`deadline_day`（窗口内最后一个应打卡工作日）。
- 同一用户同一时间**只允许一个 active 赌局**（避免重复押注造成状态歧义）。已有 active 赌局时，需先结算/放弃才能开新赌。（奖池待返不影响开新赌，可继续开。）

### 3.2 结算

两条独立触发路径，最终都以 `bets.id` 幂等：

- **成功**：窗口内 N 个工作日全部在 `entries` 出现 → `status='won'`，但**奖金不直接入账，转为待领取**。
  - 应得总额 `total = S × M + pool_grant`（`pool_grant = min(W, 当前奖池余额 P)`）。
  - 记录到 `bets.pending_payout`，`bets.claim_status='unclaimed'`。**此时不动钱包、不扣奖池**（奖池在领取时才扣，避免用户弃领还丢奖池）。
  - 用户到押宝页点「领取」→ `claim_bet(bet_id)`：在 `write_txn()` 内校验 `claim_status='unclaimed'` → 入账钱包 `kind='bet_payout'`（reference=`bet:{bet_id}`）→ 扣减奖池 `pool_grant`（写 `bet_pool_out`）→ `claim_status='claimed'`。幂等由 `points_ledger UNIQUE(kind,reference)` + `claim_status` 双重保证。
  - 若本次本金来自「复投」需另行处理（见 §7）。
- **失败**：窗口内任一工作日断卡 → `status='lost'`。
  - `pool_add = S // 2` 进入个人奖池（`kind='bet_pool_in'`，reference=`bet:{bet_id}:pool_in`）。失败无奖金，直接结算入奖池（无需领取）。
  - 另一半 `S − S//2` 销毁/平台回收（只记一条 `kind='bet_burn'` 的负向审计，不进任何钱包；余额在开赌时已扣，这里不再动钱）。
  - 不返还钱包。

> 结算幂等：以 `points_ledger` 的 `UNIQUE(kind,reference)` 天然幂等，加上 `bets.status` 状态机双重保护。重复结算直接返回已有结果，不重复发钱。
>
> **领奖独立于结算**：`won` 只代表"这局赢了，奖金待领"，`claimed` 才完成真实入账。可借鉴现有打卡 `entries.reward_status ∈ (unclaimed/credited)` 的模式。

### 3.3 奖池返还语义（用户原话确认）

> 「他再次押宝，此时倍率假设是 1.2，赚了 400 分，那么从奖池里拿出 400 分奖励（奖池不够就全给）」

即：**每次赢，额外从个人奖池再奖 = 本次赢利 W**（封顶于奖池余额 P）。可多次累积触发，直到奖池清零。奖池与钱包分开存储，用户可在押宝页看到「奖池余额」。

### 3.4 取消（active 状态可取消）

赌局**未失败、仍在进行中**时可主动取消（`POST /api/bets/<id>/cancel`）：

- **返还一半本金到钱包**，另一半进入个人奖池。
- 两半用**整数精确拆分**、**不四舍五入**：返还 `stake // 2`，进奖池 `stake - (stake // 2)`，二者之和**恒等于本金**（奇数额外那 1 分归奖池）。
- 取消后 `status='cancelled'`，`payout` 记为返还额（审计）。取消不进入奖池返还的「赢利」口径，即取消本身不触发额外奖池返还。
- 已结算（won/lost/cancelled）的赌局不可再取消；取消后可立即开新赌。

### 3.5 线上赌局、决心与公开

- **参与 = 勾选**：开赌时可选 `board_opt_in`（默认不参与）。只有 `board_opt_in=1` 的赌局才会出现在「线上赌局」榜；未勾选的不展示。
- **补公开**：已开但未参与、且**仍进行中（active）**的赌局，可本人通过 `POST /api/bets/<id>/publish` 补设为参与（`board_opt_in` 0→1）。**只允许 active 状态公开**，已结算（won/lost/cancelled）不可后补公开；**公开不可撤销**（不能改回 0）；已公开时该接口幂等返回。
- **决心（motto）**：开赌时可写（可选，≤30 字）。已参与但当时没写的，可赛后（任意状态，只要本人且该局已参与）通过 `POST /api/bets/<id>/motto` 补写**一次**；**一旦立下不可修改**（已有非空决心再设返回 409）；空决心拒绝。
- **线上赌局榜**（`GET /api/bets/board`）按状态分组返回：`active`（进行中，按进度降序）、`won`（已获胜）、`lost`（未达成）、`cancelled`（已取消）。**失败/取消的赌局只要已参与，仍保留展示**，作为"曾经立下的决心"。每个条目附 `progress` 与 `motto`。

## 4. 数据表设计（新增，写入 `sql/schema.sql`）

```sql
-- 押宝赌局
CREATE TABLE IF NOT EXISTS bets (
    id            BIGINT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    username      TEXT NOT NULL,
    stake         BIGINT NOT NULL CHECK (stake > 0),
    target_n      INTEGER NOT NULL CHECK (target_n > 0),
    multiplier_bp INTEGER NOT NULL CHECK (multiplier_bp >= 10000), -- 万分比，10000=1.0倍
    start_day     TEXT NOT NULL,   -- 窗口第一个应打卡工作日
    deadline_day  TEXT NOT NULL,   -- 窗口最后一个应打卡工作日
    status        TEXT NOT NULL CHECK (status IN ('active','won','lost','cancelled')),
    claim_status  TEXT NOT NULL DEFAULT 'none' CHECK (claim_status IN ('none','unclaimed','claimed')),
    pending_payout BIGINT NOT NULL DEFAULT 0, -- won 后待领取总额（本金×倍率 + 奖池返还）
    created_at    DOUBLE PRECISION NOT NULL,
    settled_at    DOUBLE PRECISION,
    motto         TEXT NOT NULL DEFAULT '',        -- 决心宣言（立下不可改）
    board_opt_in  INTEGER NOT NULL DEFAULT 0,      -- 是否参与线上赌局（勾选=1，公开不可撤销）
    payout        BIGINT NOT NULL DEFAULT 0  -- 赢时实发（含奖池返还），输时为奖池入账额，审计用
);
CREATE INDEX IF NOT EXISTS bets_user ON bets(user_id, status);
-- 每人最多一个 active
CREATE UNIQUE INDEX IF NOT EXISTS bets_one_active ON bets(user_id) WHERE status='active';

-- 个人奖池（每人一行）
CREATE TABLE IF NOT EXISTS bet_pools (
    user_id     TEXT PRIMARY KEY,
    username    TEXT NOT NULL DEFAULT '',
    balance     BIGINT NOT NULL DEFAULT 0 CHECK (balance >= 0),
    updated_at  DOUBLE PRECISION NOT NULL
);

-- 工作日/节假日日历（供 streak 与押宝统一判定工作日）
CREATE TABLE IF NOT EXISTS workday_calendar (
    day        TEXT PRIMARY KEY,     -- YYYY-MM-DD
    is_workday INTEGER NOT NULL,     -- 1=工作日 0=休息（周末/法定节假日/调休补班按实际填）
    note       TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT 'timor'  -- 数据来源，便于区分人工/第三方
);
```

> **关于「周六调休上班」**：`workday_calendar` 以 `is_workday` 为准而非 `weekday()`，因此调休补班日可标记为工作日、法定节假日标记为休息。未预置的日期回落 `weekday() < 5`（见 §6）。

## 5. 后端分层落点（遵循 views→service→infrastructure）

- **Model**：新增 `app/infrastructure/database/schemas/bet.py`（`Bet`、`BetPool`、`WorkdayCalendar`）。
- **service**：
  - `app/service/betting.py`：`open_bet(user, target_n, stake)`、`settle_bet(bet_id)`、`_check_and_settle(...)`、`pool_view(user_id)`、`bet_list(user_id)`、`tier_config()`。
  - 复用 `credits.spend_points`（押注扣款）/ 新增 `credits.pool_grant`、`credits.pool_add`（奖池收发，均要求 `write_txn()`）。
- **views**：`app/views/betting.py` 路由：
  - `GET  /api/bets`（列表 + 奖池余额 + 可选档位 + 每个 active/won 赌局的进度与待领状态）
  - `GET  /api/bets/board` 线上赌局榜（只含 `board_opt_in=1` 的赌局，按状态分组，见 §3.5）
  - `POST /api/bets` 开赌 `{target_n, stake, motto?, board_opt_in?}`（校验：本人无 active 赌局、stake 在范围内、target_n 在档位内、余额足够、motto ≤30 字）
  - `POST /api/bets/<id>/claim` 领取已赢的奖金（幂等；只允许本人、且 `claim_status='unclaimed'`）
  - `POST /api/bets/<id>/cancel`（取消进行中赌局：返还一半本金、另一半进奖池，整数精确拆分不四舍五入）
  - `POST /api/bets/<id>/motto` 补写决心 `{motto}`（仅本人、已参与线上赌局、且**尚无决心**；已有决心不可修改）
  - `POST /api/bets/<id>/publish` 把本人**进行中**赌局公开到线上赌局（`board_opt_in` 0→1；**不可撤销**）
- **月历接口**（个人中心「打卡与日历」翻页用，只读，见 §8.1）：`GET /api/checkin/calendar?month=YYYY-MM`
- **配置**：档位放 `checkin_settings` 新键 `bet_tiers`，默认 `[{"days":5,"multiplier_bp":11000}, {"days":10,"multiplier_bp":13000}, {"days":20,"multiplier_bp":20000}]`（即 5天×1.1、10天×1.3、20天×2），后台可改（走 `validate_settings`）。`bet_stake_max` 控制本金上限（默认 10000）。
- **调度**：复用 `checkin.tick()`（每秒跑），节流为每 60 秒调一次 `betting.settle_due()`：扫描 active 赌局——某应打卡工作日**严格早于今天**且 `entries` 缺失即判负；窗口内工作日全部已完成即判赢；否则（还有今天/未来工作日未走完）继续等。结算用 `write_txn()`（含全局咨询锁）串行化。

## 6. 工作日判定（存量 streak 改造）

把 `checkin._previous_workday` / `_workday_streak` / `_streak_ending` / `streak_leaderboard` 里所有 `weekday() < 5`、`_previous_workday` 统一改为基于 `workday_calendar`：

- `app/service/workdays.py`：
  - `async def is_workday(d: date) -> bool`：查 `workday_calendar`，无记录回落 `d.weekday() < 5`。
  - `async def previous_workday(d) -> date` / `next_workday(d)`：按日历向前/向后找第一个工作日。
  - `async def workdays_between(start, end) -> list[date]`。
  - 为性能，一次性把窗口区间日历读进内存缓存（`_cache: dict[date,bool]`，进程内 + 每日 tick 清理）。
- **零数据兼容**：节假日表为空时全部回落周末规则，与现状行为完全一致，可安全上线。上线后逐日自动同步（见 §6.1）。

### 6.1 节假日数据来源与自动同步（timor.tech）

数据源：`https://timor.tech/api/holiday/year/{YYYY}/`（注意**整年请求须在年后加斜杠**；按月为 `/year/{YYYY}-{MM}`；按日、按日详情等其余端点不变）。每天更新**当年与下一年**。

返回结构（`holiday` 以 `MM-DD` 为键）：

```json
{"code":0,"holiday":{
  "01-01":{"holiday":true,"name":"元旦","date":"2026-01-01","wage":3},
  "01-04":{"holiday":false,"name":"元旦后补班","after":true,"target":"元旦","date":"2026-01-04"},
  ...
}}
```

映射规则：

- `holiday == true` → 法定休息日 → `is_workday = 0`（写 `note=name`）。
- `holiday == false`（含 `after`/`target` 的补班日）→ **调休上班** → `is_workday = 1`（写 `note=name`，如「春节后补班」）。
- 未出现在 `holiday` 中的日期 → 不入库，读取时回落 `weekday() < 5`。

同步实现（`app/service/workdays.py` 内的 `sync_holidays()`）：

- **每个自然日最多请求一次第三方接口**：timor.tech 该接口数据每天只更新一次，因此我们**每天只查一次**即可，绝不频繁请求。
  - 用「当天是否已同步」标记去重：内存 `_last_sync_day` + 落库 `checkin_settings.holiday_synced_day=YYYY-MM-DD`（进程重启后也不会重复拉）。
  - 触发点：每天第一次需要节假日时（服务启动后的首个工作日判断 / 首次访问月历）拉一次；当日后续请求全部走本地 `workday_calendar` 表，不再访问第三方。
  - 同一自然日即便多实例/多请求并发，靠 DB 标记 + `write_txn()` 咨询锁保证只真正请求一次。
- **必须落库**：第三方返回的节假日/补班日，逐日写入本地 `workday_calendar` 表（`is_workday`、`note`、`source='timor'`）。业务判定（streak、押宝、月历）**一律只读本地表**，不实时调第三方；第三方仅作为"每天一次"的数据源往里灌。
  - 拉取**当年 + 下一年**两份（`year/{Y}/`、`year/{Y+1}/`），对 `holiday` 中每一天 `UPSERT workday_calendar(day, is_workday, note, source)`。
  - 落库幂等：同一日期重复同步只更新不新增（按 `day` 主键 UPSERT）。
- 只增量写有变化的行；网络失败不抛错（记 warning，保留下次重试，业务继续用库里已有数据/周末规则）。
- 同时清理「已过期且与周末规则一致」的旧行（可选，减表体积）。
- 配置：`Settings.HOLIDAY_API_BASE`（默认 `https://timor.tech/api/holiday`，便于测试指向 mock）。

> 落库后读取永远走本地表：无记录的日期回落周末规则，所以**只入库节假日与补班日**即可，不必铺满全年 365 天，表很轻。跨年时下一年数据在当年下半年即可逐步落库（接口每天更新）。

## 7. 边界与细节决策

1. **窗口起点**：开赌当天若「当天仍开放且未打卡」则当天计入窗口；否则从下一个工作日算起。统一取 `next_workday(今天)`（今天未结束则含今天，由 `is_openable` 判断）。
2. **本金上限/下限**：`1 ≤ S ≤ 10000`（`bet_stake_max`，可后台调）；`N` 必须在档位内。
3. **一个 active 赌局/人**（DB 唯一索引兜底）；奖池不受限，可同时存在。
4. **断卡即失败**，不需等窗口走完。口径按「自然日」：某个应打卡工作日**当天（00:00–23:59）整天都还有机会打卡**，只要日期翻篇（进入次日）后该日仍无打卡记录即判负并结算，后续天数不追。即：`settle_due` 只对**严格早于今天（`< 今天`）**的工作日判负，当天与未来日不判负。
5. **用户销号/不发货名单**：名单用户可参与，正常结算（押宝不涉 LDC）。
6. **审计**：所有钱变动只经 `points_ledger`；奖池变动记 `bet_pools` 同时在 ledger 写 `bet_pool_in / bet_pool_out`（给用户可查）。
7. **复投**：本设计**不支持**用赢来的钱自动续赌（避免复杂链），需用户手动再开新赌。

## 8. 前端落点

### 8.1 押宝页 `frontend/src/pages/BettingPage.vue`（路由 `/bet`，导航加「押宝」项）

- 展示：奖池余额、当前 active 赌局（进度：已过 x/N 个工作日、剩余应打卡日）、可选档位卡片（天数→倍率）、本金输入、开赌按钮。
- **待领奖金区**：`status='won' && claim_status='unclaimed'` 的赌局显示「领取 xx 积分」按钮（调用 `POST /api/bets/<id>/claim`），领取前明确提示「本金×倍率 + 奖池返还 = 共 xx」。
- 历史赌局列表（赢/输、盈亏、奖池增减、领取状态）。
- 复用 `AppLayout` 与 `ScrollTable`，风格沿用现有 Naive UI 视觉。
- `frontend/src/api/index.ts` 增补 bet 相关函数与类型。

### 8.2 个人中心「打卡与日历」改造 `frontend/src/pages/ProfilePage.vue`

- **修 bug**：当前 `profileTab` 被赋值但右侧内容未按 tab 切换，「打卡与日历」点了没反应。改为按 `profileTab` 渲染不同面板。
- 「打卡概览」改为**当前月月历**（不再是写死的本周一~日）：
  - 顶部显示 `YYYY 年 M 月`，左右箭头翻页（上一月/下一月），默认当前月。
  - 有月历网格（周一~周日 7 列），每个日期格子标记：`今天`、`已打卡`、`法定节假日`、`补班工作日`。
  - 每月数据来自 `GET /api/checkin/calendar?month=YYYY-MM`。
- **翻页数据来源**：无节假日数据的年份/月份，接口按周末规则返回（周五工作、周六日休息），不报错。
- 数据实时性：节假日表每日随 `sync_holidays()` 更新，翻到今年/明年都能拿到最新；更早/更远无数据的月份回落周末规则。

## 8.3 月历接口 `GET /api/checkin/calendar?month=YYYY-MM`

只读，需登录（未登录可返回空打卡标记但仍有工作日标注，视需求）。
返回本月每一天：日期、是否工作日、是否节假日/名称、是否本人已打卡、是否今天。

```json
{"month":"2026-12","today":"2026-12-01","days":[
  {"day":"2026-12-01","weekday":2,"is_workday":true,"holiday_name":"","checked":true,"is_today":true},
  {"day":"2026-12-06","weekday":7,"is_workday":false,"holiday_name":"","checked":false,"is_today":false}
]}
```

- `is_workday` 由 `workdays.is_workday()` 决定（节假日表命中则按表，否则回落周末）。
- `checked` 来自 `entries` 该月本人是否有记录。
- 无节假日数据的月份照样返回，全部按周末规则，前端正常渲染。

## 9. 结算时序（伪代码）

```
# 每日 deadline 后
for bet in active_bets whose 某个应打卡工作日已过:
    if 该工作日 entries 缺失该用户:
        settle_as_lost(bet)          # S//2 → 奖池，另一半销毁
    elif 所有目标工作日都已完成:
        settle_as_won(bet)           # 标记 won，计算待领，不直接发钱
    else:
        continue

settle_as_won(bet):
    with write_txn():
        if bet.status != 'active': return
        W = S*M - S
        grant = min(W, pool.balance)
        bet.status='won'
        bet.claim_status='unclaimed'
        bet.pending_payout = S*M + grant     # 奖金待领，钱包与奖池都不动

# 用户点「领取」时
claim_bet(bet_id):
    with write_txn():
        if bet.claim_status != 'unclaimed': return 已有结果
        # 重新按当前奖池计算 grant（结算到领取之间奖池可能变动），min(W, P)，封顶
        grant = min(W, pool.balance)
        credit(kind='bet_payout', ref=f'bet:{id}', amount=S*M + grant)
        if grant>0: pool.balance -= grant; ledger(kind='bet_pool_out', amount=grant)
        bet.claim_status='claimed'; bet.payout = S*M + grant
```

## 10. 测试计划（`tests/test_betting.py`）

- 开赌扣款、余额不足拒绝、超上限拒绝、同人重复开赌拒绝（已有 active 时拒绝）。
- 结算成功：`won`+`unclaimed`，钱包不变；领取后按 `S×M` 入账、奖池按 W 封顶扣除；重复领取幂等、不重复发钱。
- 成功但一直不领取：钱包与奖池均不变（弃领不丢奖池）。
- 失败结算：S//2 进奖池、另一半不返、重复结算幂等。
- 奖池：多次赢（各自领取）逐步抵扣直到清零。
- 工作日判定：节假日表为空时等于周末规则；灌入一条工作日/一条休息日后行为正确。
- 节假日同步：mock `HOLIDAY_API_BASE` 返回已知 JSON，验证 `holiday:true→休息`、`holiday:false→补班工作日`、未列出日期回落周末规则；重复同步幂等。
- 存量 streak：改为日历口径后原有用例（`test_workday_streak_*`）仍通过，并补一条含节假日的用例。

## 11. 迁移与上线

1. `sql/schema.sql` 追加 §4 三张表（幂等）。
2. 首次部署后由 `workdays.sync_holidays()` 自动拉取当年+下一年（无需手建）；测试用 `HOLIDAY_API_BASE` 指向 mock。
3. 老代码路径（`_workday_streak` 等）切换 `workdays` 模块，回归 `tests/test_checkin.py`。
4. 后台加「押宝档位」配置项与节假日导入按钮（可选，二期）。
5. 更新 `AGENTS.md` 数据表清单、API 速查、`docs/api_reference.md`。

## 12. 已确认数值

- 本金上限：10000（1 万）。
- 档位：5 天 ×1.1 / 10 天 ×1.3 / 20 天 ×2。
- 赢时奖金页面领取；一人同时仅一个赌局；节假日每日查第三方一次并落库。
- 是否要「主动放弃」入口（等价于立即按失败结算）。
- 奖池是否也展示在个人中心页。
