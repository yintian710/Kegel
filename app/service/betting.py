"""押宝：押注积分赌接下来 N 个工作日连续打卡。

规则：
- 开赌即扣本金 S（points_ledger kind='bet_stake'）。
- 成功（窗口内 N 个工作日全部完成）：标记 won + unclaimed，计算待领 pending_payout（本金×倍率 + 奖池返还），
  钱包/奖池都不动；用户点「领取」才真正入账（kind='bet_payout'）并扣奖池。
- 失败（窗口内任一工作日断卡）：本金一半 S//2 进个人奖池 bet_pools，另一半销毁；无奖金。
- 奖池返还：赢得越多的净收益 W = S×M − S，领取时从个人奖池额外补 min(W, 奖池余额)。
- 一人同时仅一个 active 赌局（DB 唯一索引 + 应用层校验）。
"""
from __future__ import annotations

from datetime import date, timedelta

from app.infrastructure.database import execute, fetch, fetch_one, write_txn
from app.service import checkin, credits, review, workdays
from app.utils import timeutil
from app.utils.exceptions import APIError
from app.utils.snowflake import next_id

STAKE_MAX = 10000
MOTTO_MAX = 30
DEFAULT_BET_TIERS = [
    {"days": 5, "multiplier_bp": 11000},
    {"days": 10, "multiplier_bp": 13000},
    {"days": 20, "multiplier_bp": 20000},
]


async def get_tiers() -> list[dict]:
    settings = await checkin.get_settings()
    tiers = settings.get("bet_tiers") or DEFAULT_BET_TIERS
    return tiers


def _multiplier_for(tiers: list[dict], target_n: int) -> int | None:
    for tier in tiers:
        if tier["days"] == target_n:
            return tier["multiplier_bp"]
    return None


# ── 奖池 ──────────────────────────────────────────────────────────────────────

async def pool_balance(user_id: str) -> int:
    row = await fetch_one("SELECT balance FROM bet_pools WHERE user_id=$1", user_id)
    return row["balance"] if row else 0


async def _pool_add(user: dict, amount: int, now: float) -> int:
    if amount <= 0:
        return await pool_balance(user["id"])
    await execute(
        "INSERT INTO bet_pools(user_id,username,balance,updated_at) VALUES ($1,$2,$3,$4) "
        "ON CONFLICT(user_id) DO UPDATE SET balance=bet_pools.balance+$3, username=excluded.username, updated_at=excluded.updated_at",
        user["id"], user["username"], amount, now)
    return await pool_balance(user["id"])


async def _pool_take(user_id: str, amount: int, now: float) -> None:
    await execute("UPDATE bet_pools SET balance=balance-$1, updated_at=$2 WHERE user_id=$3",
                  amount, now, user_id)


# ── 视图 ──────────────────────────────────────────────────────────────────────

def _bet_view(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "username": row["username"],
        "stake": row["stake"],
        "target_n": row["target_n"],
        "multiplier_bp": row["multiplier_bp"],
        "start_day": row["start_day"],
        "deadline_day": row["deadline_day"],
        "status": row["status"],
        "claim_status": row["claim_status"],
        "pending_payout": row["pending_payout"],
        "payout": row["payout"],
        "created_at": timeutil.iso_time(row["created_at"]),
        "settled_at": timeutil.iso_time(row["settled_at"]),
        "motto": row.get("motto") or "",
        "board_opt_in": bool(row.get("board_opt_in") or 0),
    }


async def _progress(row: dict) -> dict:
    """计算 active 赌局进度：窗口内已完成的工作日数 / 目标数。"""
    start = date.fromisoformat(row["start_day"])
    deadline = date.fromisoformat(row["deadline_day"])
    window = await workdays.workdays_between(start, deadline)
    done = 0
    for d in window:
        row_entry = await fetch_one("SELECT 1 FROM entries WHERE day=$1 AND user_id=$2", d.isoformat(), row["user_id"])
        if row_entry:
            done += 1
    return {"done": done, "total": len(window), "remaining": max(len(window) - done, 0)}


async def bets_view(user: dict) -> dict:
    tiers = await get_tiers()
    rows = await fetch("SELECT * FROM bets WHERE user_id=$1 ORDER BY id DESC LIMIT 50", user["id"])
    items = []
    for row in rows:
        item = _bet_view(row)
        if row["status"] == "active":
            item["progress"] = await _progress(row)
        items.append(item)
    active = next((item for item in items if item["status"] == "active"), None)
    return {"pool": await pool_balance(user["id"]), "tiers": tiers, "stake_max": STAKE_MAX,
            "active": active, "items": items}


async def active_bets_board() -> dict:
    """线上赌局榜：只含用户勾选「参与线上赌局」的赌局（board_opt_in=1），按状态分组。

    - active：进行中，按已完成的进度降序（同进度按开始时间）。
    - won：已获胜（含未领取/已领取）。
    - lost：未达成（断卡）。
    - cancelled：已取消。
    失败/取消的赌局也保留展示，作为「曾经立下的决心」。每个条目附 progress。
    """
    rows = await fetch("SELECT * FROM bets WHERE board_opt_in=1 ORDER BY id DESC")
    groups: dict[str, list[dict]] = {"active": [], "won": [], "lost": [], "cancelled": []}
    for row in rows:
        view = _bet_view(row)
        view["progress"] = await _progress(row)
        groups.setdefault(row["status"], []).append(view)
    groups["active"].sort(key=lambda r: (-r["progress"]["done"], r["created_at"] or ""))
    total = sum(len(v) for v in groups.values())
    return {"groups": groups, "total": total,
            "active": len(groups["active"]), "won": len(groups["won"]),
            "lost": len(groups["lost"]), "cancelled": len(groups["cancelled"])}


# ── 开赌 ──────────────────────────────────────────────────────────────────────

def _parse_motto(raw) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise APIError("宣言需为文本")
    raw = raw.strip()
    if len(raw) > MOTTO_MAX:
        raise APIError(f"宣言最多 {MOTTO_MAX} 个字")
    return raw


async def open_bet(user: dict, body: dict) -> dict:
    target_n = body.get("target_n")
    stake = body.get("stake")
    if type(target_n) is not int or type(stake) is not int:
        raise APIError("参数不合法")
    if not 1 <= stake <= STAKE_MAX:
        raise APIError(f"本金需为 1–{STAKE_MAX} 的整数")
    tiers = await get_tiers()
    multiplier_bp = _multiplier_for(tiers, target_n)
    if multiplier_bp is None:
        raise APIError("目标天数不在可选档位内")
    motto = _parse_motto(body.get("motto"))
    board_opt_in = bool(body.get("board_opt_in", False))

    async with write_txn():
        now = timeutil.now()
        today = timeutil.day_key(now)
        await review.check_review(user["id"], today)
        existing = await fetch_one("SELECT id FROM bets WHERE user_id=$1 AND status='active'", user["id"])
        if existing:
            raise APIError("你已有进行中的赌局，请先等待结算", 409)
        if await credits.balance_of(user["id"]) < stake:
            raise APIError("站内积分余额不足", 409)

        # 窗口：从今天或下一个工作日开始，取连续 target_n 个工作日。
        start = date.fromisoformat(today)
        if not await workdays.is_workday(start):
            start = await workdays.next_workday(start)
        window: list[date] = []
        cursor = start
        while len(window) < target_n:
            window.append(cursor)
            cursor = await workdays.next_workday(cursor)
        deadline = window[-1]

        bet_id = next_id()
        # 幂等键按赌局 ID 唯一，避免同一用户同一天多笔开赌时，扣款流水因
        # kind+reference 去重被静默跳过（导致赌局已生效但本金未扣）。每笔赌局独立扣一次。
        await credits.spend_points(user, stake, "bet_stake", f"bet_stake:{bet_id}", now)
        await _insert_bet(bet_id, user, stake, target_n, multiplier_bp, start, deadline, motto, board_opt_in, now)

    rows = await fetch_one("SELECT * FROM bets WHERE id=$1", bet_id)
    return {"bet": _bet_view(rows), "wallet": await credits.wallet_view(user["id"])}


async def _insert_bet(bet_id: int, user: dict, stake: int, target_n: int, multiplier_bp: int,
                      start: date, deadline: date, motto: str, board_opt_in: bool, now: float) -> int:
    await execute(
        "INSERT INTO bets(id,user_id,username,stake,target_n,multiplier_bp,start_day,deadline_day,status,claim_status,"
        "pending_payout,payout,created_at,motto,board_opt_in) VALUES "
        "($1,$2,$3,$4,$5,$6,$7,$8,'active','none',0,0,$9,$10,$11)",
        bet_id, user["id"], user["username"], stake, target_n, multiplier_bp,
        start.isoformat(), deadline.isoformat(), now, motto, 1 if board_opt_in else 0)
    return bet_id


# ── 结算 ──────────────────────────────────────────────────────────────────────

async def _settle_lost(row: dict, now: float) -> None:
    user = {"id": row["user_id"], "username": row["username"]}
    pool_add = row["stake"] // 2
    burn = row["stake"] - pool_add
    await _pool_add(user, pool_add, now)
    await execute("UPDATE bets SET status='lost', claim_status='none', payout=$1, settled_at=$2 WHERE id=$3",
                  pool_add, now, row["id"])
    # burn 仅在审计层面存在：本金已在开赌时扣除，这里不再动钱。
    _ = burn


async def _settle_won(row: dict, now: float) -> None:
    total = row["stake"] * row["multiplier_bp"] // 10000
    pending = total  # 奖池返还额在领取时按当时奖池再算，先记本金×倍率
    await execute(
        "UPDATE bets SET status='won', claim_status='unclaimed', pending_payout=$1, settled_at=$2 WHERE id=$3",
        pending, now, row["id"])


async def settle_due() -> int:
    """结算所有到期赌局：断卡判负，全部完成判赢。返回结算数。要求外层不并发重入（tick 单线程）。

    判定口径（每个应打卡工作日）：
      - 严格早于今天（d < today）：当天已彻底结束（到 23:59:59 为止都没打卡），未打卡即判负。
      - 恰好是今天或未来工作日：当天仍未结束（今天整天都还有机会打卡），无法判定，跳过；同时说明窗口未走完（all_done=False）。
    """
    rows = await fetch("SELECT * FROM bets WHERE status='active'")
    count = 0
    for row in rows:
        start = date.fromisoformat(row["start_day"])
        deadline = date.fromisoformat(row["deadline_day"])
        window = await workdays.workdays_between(start, deadline)
        today = date.fromisoformat(timeutil.day_key())
        lost = False
        all_done = True
        for d in window:
            if d >= today:
                # 今天及未来：当天尚未结束（今天到 23:59 都还能打卡），无法判定
                all_done = False
                continue
            entry = await fetch_one("SELECT 1 FROM entries WHERE day=$1 AND user_id=$2", d.isoformat(), row["user_id"])
            if not entry:
                lost = True
                break
        if lost:
            async with write_txn():
                fresh = await fetch_one("SELECT * FROM bets WHERE id=$1", row["id"])
                if fresh["status"] != "active":
                    continue
                await _settle_lost(fresh, timeutil.now())
            count += 1
        elif all_done:
            async with write_txn():
                fresh = await fetch_one("SELECT * FROM bets WHERE id=$1", row["id"])
                if fresh["status"] != "active":
                    continue
                await _settle_won(fresh, timeutil.now())
            count += 1
    return count


# ── 领奖 ──────────────────────────────────────────────────────────────────────

async def claim_bet(user: dict, bet_id: str) -> dict:
    async with write_txn():
        now = timeutil.now()
        row = await fetch_one("SELECT * FROM bets WHERE id=$1 AND user_id=$2", int(bet_id), user["id"])
        if not row:
            raise APIError("赌局不存在", 404)
        if row["status"] != "won":
            raise APIError("该赌局尚未获胜或不可领取", 409)
        if row["claim_status"] == "claimed":
            return {"bet": _bet_view(row), "wallet": await credits.wallet_view(user["id"]), "claimed": 0}

        base = row["stake"] * row["multiplier_bp"] // 10000
        win = base - row["stake"]
        pool = await pool_balance(user["id"])
        grant = min(max(win, 0), pool)
        total = base + grant
        await credits.credit_bet(user, total, "bet_payout", f"bet:{row['id']}", now)
        if grant > 0:
            await _pool_take(user["id"], grant, now)
        await execute("UPDATE bets SET claim_status='claimed', payout=$1 WHERE id=$2", total, row["id"])
        fresh = await fetch_one("SELECT * FROM bets WHERE id=$1", row["id"])
    return {"bet": _bet_view(fresh), "wallet": await credits.wallet_view(user["id"]), "claimed": total}


async def cancel_bet(user: dict, bet_id: str) -> dict:
    """取消进行中的赌局：返还一半本金，另一半进个人奖池。

    两半用整数精确拆分（down-half 返还、其余进奖池），不四舍五入，二者之和恒等于本金。
    """
    async with write_txn():
        now = timeutil.now()
        row = await fetch_one("SELECT * FROM bets WHERE id=$1 AND user_id=$2", int(bet_id), user["id"])
        if not row:
            raise APIError("赌局不存在", 404)
        if row["status"] != "active":
            raise APIError("只能取消进行中的赌局", 409)

        refund = row["stake"] // 2
        pool_add = row["stake"] - refund  # 精确补足，二者之和 == stake，不产生舍入差额
        if refund > 0:
            await credits.credit_bet(user, refund, "bet_cancel_refund", f"bet_cancel:{row['id']}", now)
        await _pool_add({"id": row["user_id"], "username": row["username"]}, pool_add, now)
        await execute("UPDATE bets SET status='cancelled', claim_status='none', payout=$1, settled_at=$2 WHERE id=$3",
                      refund, now, row["id"])
        fresh = await fetch_one("SELECT * FROM bets WHERE id=$1", row["id"])
    return {"bet": _bet_view(fresh), "wallet": await credits.wallet_view(user["id"]), "refund": refund,
            "pool_add": pool_add}


async def set_motto(user: dict, bet_id: str, body: dict) -> dict:
    """给本人已参与线上赌局、且尚未写决心的赌局补写决心。已有决心不可修改（锁定）。"""
    motto = _parse_motto(body.get("motto"))
    if not motto:
        raise APIError("决心不能为空")
    async with write_txn():
        row = await fetch_one("SELECT * FROM bets WHERE id=$1 AND user_id=$2", int(bet_id), user["id"])
        if not row:
            raise APIError("赌局不存在", 404)
        if not row.get("board_opt_in"):
            raise APIError("该赌局未参与线上赌局，无法设置决心", 409)
        if (row.get("motto") or "").strip():
            raise APIError("决心一旦立下不可修改", 409)
        await execute("UPDATE bets SET motto=$1 WHERE id=$2", motto, row["id"])
        fresh = await fetch_one("SELECT * FROM bets WHERE id=$1", row["id"])
    return {"bet": _bet_view(fresh)}


async def publish_bet(user: dict, bet_id: str) -> dict:
    """把本人进行中的赌局公开到线上赌局榜（board_opt_in 0→1）。不可撤销；仅进行中可公开。

    - 仅本人、仅 active 可公开；
    - 已公开则幂等返回（不报错）；
    - 已结算（won/lost/cancelled）不满足 active，拒绝。
    """
    async with write_txn():
        row = await fetch_one("SELECT * FROM bets WHERE id=$1 AND user_id=$2", int(bet_id), user["id"])
        if not row:
            raise APIError("赌局不存在", 404)
        if row.get("board_opt_in"):
            return {"bet": _bet_view(row)}  # 已公开，幂等
        if row["status"] != "active":
            raise APIError("只有进行中的赌局可以公开", 409)
        await execute("UPDATE bets SET board_opt_in=1 WHERE id=$1", row["id"])
        fresh = await fetch_one("SELECT * FROM bets WHERE id=$1", row["id"])
    return {"bet": _bet_view(fresh)}
