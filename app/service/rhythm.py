"""节奏挑战（怡情）：成绩上传、榜单与奖励。

奖励规则：
- 当日奖励：当天第 N 局可得 = 分数 × 次数系数；当日奖励 = min(当天各局可得的最大值, 当日打卡积分 × 封顶比例)。
  当日打卡积分取 entries.amount（基础+连续加成，不含活动倍率）。每天只能领一次，休息日也可领。
- 排名只算工作日：每个工作日榜首（原始分最高、并列先达成者）可在下一个工作日领「次日补领」，金额=其当日奖励；
  每个工作周（周一至周五，节假日剔除）榜首在下一自然周内领周奖励（当日奖励 × 周倍数）；上月榜首在下个月内领月奖励（× 月倍数）。
- 奖励在领取时结算，凭证表 rhythm_rewards 的唯一约束 + points_ledger 幂等引用保证只领一次。
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import arrow

from app.config import Settings
from app.infrastructure.database import fetch, fetch_one, write_txn
from app.infrastructure.database.schemas import RhythmAttempt, RhythmReward
from app.service import checkin, credits, rhythm_config, review, titles, workdays
from app.utils import timeutil
from app.utils.exceptions import APIError

BOARD_LIMIT = 50
TIER_COUNT = 5
TIER_SECONDS = 24
MAX_DURATION_MS = 1_800_000
KINDS = ("day", "next", "week", "month")


async def get_config() -> dict[str, Any]:
    return rhythm_config.merged((await checkin.get_settings()).get("rhythm"))


def attempt_coefficient(reward: dict, attempt_no: int) -> int:
    """已取消挑战倍率，固定按 1.0（10000 bp）计入。"""
    return 10000


_TICKET_LABELS = {"single": "单抽券", "ten": "十连券", "hundred": "百连券"}


def rank_ticket_for(reward: dict, rank: int | None) -> dict | None:
    """按配置返回某日榜名次应得的抽卡券奖励；未入围返回 None。"""
    if rank is None or rank <= 0:
        return None
    for tier in reward.get("rank_ticket_tiers") or []:
        if rank <= tier["through"]:
            ttype = tier["ticket_type"]
            return {"ticket_type": ttype, "count": int(tier["count"]),
                    "label": _TICKET_LABELS.get(ttype, ttype)}
    return None


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ── 成绩上传 ──────────────────────────────────────────────────────────────────

def _int(body: dict, key: str, lo: int, hi: int, label: str) -> int:
    value = body.get(key)
    if type(value) is not int or not lo <= value <= hi:
        raise APIError(f"{label}须为 {lo}–{hi} 的整数", 400)
    return value


def _attempt_payload(body: dict, cfg: dict) -> dict:
    client_id = body.get("client_id")
    if not isinstance(client_id, str) or not 16 <= len(client_id) <= 128 \
            or not all(ch.isalnum() or ch in "-_" for ch in client_id):
        raise APIError("挑战编号格式错误", 400)
    duration_ms = _int(body, "duration_ms", 1000, MAX_DURATION_MS, "挑战时长（毫秒）")
    passed_notes = _int(body, "passed_notes", 0, 100000, "通过音符数")
    score = _int(body, "score", 0, 100_000_000, "挑战得分")
    tier = _int(body, "tier", 0, TIER_COUNT - 1, "段位")
    avg_score = body.get("avg_score")
    if isinstance(avg_score, bool) or not isinstance(avg_score, (int, float)) or not 0 <= avg_score <= 100:
        raise APIError("平均分须为 0–100 的数字", 400)
    seconds = duration_ms / 1000
    challenge = cfg["challenge"]
    min_gap = min(challenge["gap"])
    min_tap_sp = min(challenge["tap_spacing"])
    burst_max = max(1, challenge["tap_burst_max"])
    # 按音符实际占用时间计算理论最大密度（含 burst 与 gap）与最大每秒得分率。
    burst_span = max(0.25, (burst_max - 1) * min_tap_sp + min_gap)
    max_tap_rate = burst_max / burst_span
    if passed_notes > math.ceil(seconds * max_tap_rate) + 3:
        raise APIError("通过音符数与时长不符", 400)
    longest = max(challenge["hold_max"])
    shortest = min(challenge["hold_min"])
    per_note = max(challenge["base_tap"], challenge["base_hold"] + challenge["base_hold_per_sec"] * longest)
    tap_dps = max_tap_rate * challenge["base_tap"] * 4
    hold_dps = max(
        (challenge["base_hold"] + challenge["base_hold_per_sec"] * shortest) / max(0.5, shortest + min_gap),
        (challenge["base_hold"] + challenge["base_hold_per_sec"] * longest) / max(0.5, longest + min_gap),
    ) * 4
    max_dps = max(tap_dps, hold_dps)
    max_by_count = math.ceil(passed_notes * per_note * 4)
    max_by_time = math.ceil((seconds + 2) * max_dps * 1.25)
    if score > min(max_by_count, max_by_time):
        raise APIError("得分超出理论上限", 400)
    if tier > min(TIER_COUNT - 1, int(seconds // TIER_SECONDS)):
        raise APIError("段位与时长不符", 400)
    return {"client_id": client_id, "duration_ms": duration_ms, "passed_notes": passed_notes,
            "score": score, "tier": tier, "avg_score": round(float(avg_score), 1)}


def attempt_view(row: dict) -> dict:
    return {"id": str(row["id"]), "day": row["day"], "attempt_no": row["attempt_no"], "score": row["score"],
            "duration_ms": row["duration_ms"], "passed_notes": row["passed_notes"], "avg_score": row["avg_score"],
            "tier": row["tier"], "coef_bp": row["coef_bp"], "eligible_points": row["eligible_points"]}


async def start_attempt(user: dict, body: dict) -> dict:
    """开局扣取挑战门票积分（默认 50 积分/次，按 client_id 幂等）。"""
    client_id = body.get("client_id")
    if not isinstance(client_id, str) or not 16 <= len(client_id) <= 128 \
            or not all(ch.isalnum() or ch in "-_" for ch in client_id):
        raise APIError("挑战编号格式错误", 400)
    cfg = await get_config()
    cost = int(cfg["reward"].get("entry_cost", 50))
    now = timeutil.now()
    today = timeutil.day_key(now)
    async with write_txn():
        await review.check_review(user["id"], today)
        if cost > 0:
            balance = await credits.spend_points(user, cost, "rhythm_entry", f"entry:{client_id}", now)
        else:
            balance = await credits.balance_of(user["id"])
    return {"client_id": client_id, "entry_cost": cost, "balance": balance}


async def submit_attempt(user: dict, body: dict) -> dict:
    cfg = await get_config()
    payload = _attempt_payload(body, cfg)
    now = timeutil.now()
    today = timeutil.day_key(now)
    async with write_txn():
        await review.check_review(user["id"], today)
        existing = await fetch_one("SELECT * FROM rhythm_attempts WHERE user_id=$1 AND client_id=$2",
                                   user["id"], payload["client_id"])
        if existing:
            if existing["score"] != payload["score"] or existing["duration_ms"] != payload["duration_ms"]:
                raise APIError("挑战编号已用于不同成绩", 409)
            return {"attempt": attempt_view(existing), "rewards": await rewards_view(user, today=today, cfg=cfg)}
        last = await fetch_one("SELECT created_at FROM rhythm_attempts WHERE user_id=$1 ORDER BY created_at DESC LIMIT 1",
                               user["id"])
        if last and payload["duration_ms"] / 1000 > now - last["created_at"] + 5:
            raise APIError("两局挑战间隔小于上一局的时长，成绩无效", 409)
        used = (await fetch_one("SELECT COUNT(*) AS n FROM rhythm_attempts WHERE user_id=$1 AND day=$2",
                                user["id"], today))["n"]
        attempt_no = used + 1
        cost = int(cfg["reward"].get("entry_cost", 50))
        if cost > 0:
            await credits.spend_points(user, cost, "rhythm_entry", f"entry:{payload['client_id']}", now)
        coef = 10000
        row = await RhythmAttempt.create(
            user_id=user["id"], username=user["username"], day=today, client_id=payload["client_id"],
            attempt_no=attempt_no, score=payload["score"], duration_ms=payload["duration_ms"],
            passed_notes=payload["passed_notes"], avg_score=payload["avg_score"], tier=payload["tier"],
            coef_bp=coef, eligible_points=payload["score"], created_at=now)
        saved = await fetch_one("SELECT * FROM rhythm_attempts WHERE id=$1", row.id)
        balance = await credits.balance_of(user["id"])
    return {"attempt": attempt_view(saved), "balance": balance, "rewards": await rewards_view(user, today=today, cfg=cfg)}


# ── 榜单（只算工作日） ────────────────────────────────────────────────────────

async def _ranked_rows(days: list[str]) -> list[dict]:
    """每个用户在给定工作日集合内的最高分一局，按分数降序、先达成者在前。"""
    if not days:
        return []
    rows = await fetch(
        "SELECT DISTINCT ON (user_id) user_id,username,score,duration_ms,tier,passed_notes,day,created_at,id "
        "FROM rhythm_attempts WHERE day = ANY($1::text[]) ORDER BY user_id, score DESC, created_at ASC, id", days)
    rows.sort(key=lambda row: (-row["score"], row["created_at"], row["id"]))
    return rows


def _board_row(rank: int, row: dict, earned: dict[str, int]) -> dict:
    return {"rank": rank, "user_id": str(row["user_id"]), "username": row["username"], "score": row["score"],
            "duration_ms": row["duration_ms"], "tier": row["tier"], "passed_notes": row["passed_notes"], "day": row["day"],
            "earned": earned.get(row["user_id"], 0)}


def _day_start(d: date) -> float:
    return arrow.get(d.isoformat()).replace(tzinfo=Settings.SITE_TZ_NAME).timestamp()


async def _earned(user_ids: list[str], start: date, end: date) -> dict[str, int]:
    """各用户在 [start, end) 自然日区间内通过挑战奖励已领到的积分总额。"""
    if not user_ids:
        return {}
    rows = await fetch("SELECT user_id,SUM(amount)::bigint AS total FROM rhythm_rewards "
                       "WHERE user_id = ANY($1::text[]) AND created_at >= $2 AND created_at < $3 GROUP BY user_id",
                       user_ids, _day_start(start), _day_start(end))
    return {row["user_id"]: int(row["total"]) for row in rows}


async def _scope_board(days: list[date], user: dict | None, start: date, end: date) -> dict:
    rows = await _ranked_rows([d.isoformat() for d in days])
    mine_index = next((i for i, row in enumerate(rows) if user is not None and row["user_id"] == user["id"]), None)
    wanted = {row["user_id"] for row in rows[:BOARD_LIMIT]}
    if mine_index is not None:
        wanted.add(rows[mine_index]["user_id"])
    earned = await _earned(sorted(wanted), start, end)
    top = [_board_row(index + 1, row, earned) for index, row in enumerate(rows[:BOARD_LIMIT])]
    mine = _board_row(mine_index + 1, rows[mine_index], earned) if mine_index is not None else None
    return {"rows": top, "mine": mine, "total": len(rows)}


async def board_view(user: dict | None, today: date) -> dict:
    week_start = _week_start(today)
    month_first = today.replace(day=1)
    next_month = (month_first + timedelta(days=32)).replace(day=1)
    day_ranked = await workdays.is_workday(today)
    return {
        "day": {"period": today.isoformat(), "ranked": day_ranked,
                **(await _scope_board([today] if day_ranked else [], user, today, today + timedelta(days=1)))},
        "week": {"period": week_start.isoformat(), "ranked": True,
                 **(await _scope_board(await workdays.workdays_between(week_start, week_start + timedelta(days=6)), user,
                                       week_start, week_start + timedelta(days=7)))},
        "month": {"period": month_first.strftime("%Y-%m"), "ranked": True,
                  **(await _scope_board(await workdays.workdays_between(month_first, next_month - timedelta(days=1)), user,
                                       month_first, next_month))},
    }


# ── 奖励 ──────────────────────────────────────────────────────────────────────

async def _checkin_points(user_id: str, day: str) -> int:
    row = await fetch_one("SELECT amount FROM entries WHERE day=$1 AND user_id=$2", day, user_id)
    return int(row["amount"]) if row else 0


async def _day_reward(user_id: str, day: str, cfg: dict) -> dict:
    row = await fetch_one("SELECT COUNT(*) AS n, COALESCE(MAX(score),0) AS best, COALESCE(MAX(eligible_points),0) AS eligible "
                          "FROM rhythm_attempts WHERE user_id=$1 AND day=$2", user_id, day)
    checkin_points = await _checkin_points(user_id, day)
    cap = checkin_points * cfg["reward"]["cap_bp"] // 10000
    return {"day": day, "attempts": row["n"], "best_score": int(row["best"]), "best_eligible": int(row["eligible"]),
            "checkin_points": checkin_points, "cap": cap, "amount": min(int(row["eligible"]), cap)}


async def _champion(days: list[date]) -> dict | None:
    rows = await _ranked_rows([d.isoformat() for d in days])
    return rows[0] if rows else None


async def _targets(today: date) -> dict:
    """当前各档奖励所对应的周期（以及它们的榜首排名范围）。"""
    latest = today if await workdays.is_workday(today) else await workdays.previous_workday(today)
    next_day = await workdays.previous_workday(latest)
    this_monday = _week_start(today)
    week_start = this_monday - timedelta(days=7)
    week_end = this_monday - timedelta(days=1)
    month_last = today.replace(day=1) - timedelta(days=1)
    month_first = month_last.replace(day=1)
    return {
        "day": (today.isoformat(), [today] if await workdays.is_workday(today) else []),
        "next": (next_day.isoformat(), [next_day]),
        "week": (week_start.isoformat(), await workdays.workdays_between(week_start, week_end)),
        "month": (month_first.strftime("%Y-%m"), await workdays.workdays_between(month_first, month_last)),
    }


async def _claimed(user_id: str, kind: str, period: str) -> bool:
    return bool(await fetch_one("SELECT 1 FROM rhythm_rewards WHERE user_id=$1 AND kind=$2 AND period=$3",
                                user_id, kind, period))


async def _rank_of(days: list[date], user_id: str) -> tuple[int | None, dict | None]:
    """返回 (该用户在给定工作日集合的名次 1-based, 榜首行)。"""
    rows = await _ranked_rows([d.isoformat() for d in days])
    champion = rows[0] if rows else None
    rank = next((i + 1 for i, row in enumerate(rows) if row["user_id"] == user_id), None)
    return rank, champion


async def _champion_reward(kind: str, days: list[date], user_id: str, cfg: dict) -> tuple[int, dict | None]:
    """返回 (该用户在此周期可领金额, 榜首行)。非榜首为 0。"""
    champion = await _champion(days)
    if champion is None or champion["user_id"] != user_id:
        return 0, champion
    base = (await _day_reward(user_id, champion["day"], cfg))["amount"]
    multiplier = {"next": 1, "week": cfg["reward"]["week_multiplier"], "month": cfg["reward"]["month_multiplier"]}[kind]
    return base * multiplier, champion


async def rewards_view(user: dict, *, today: str | None = None, cfg: dict | None = None) -> dict:
    cfg = cfg or await get_config()
    today = today or timeutil.day_key()
    today_date = date.fromisoformat(today)
    targets = await _targets(today_date)
    day_period, _ = targets["day"]
    daily = await _day_reward(user["id"], today, cfg)
    claimed = await _claimed(user["id"], "day", day_period)
    result: dict[str, Any] = {
        "day": {**daily, "period": day_period, "claimed": claimed, "ranked": await workdays.is_workday(today_date),
                "has_checkin": daily["checkin_points"] > 0,
                "claimable": daily["amount"] > 0 and not claimed,
                "entry_cost": int(cfg["reward"].get("entry_cost", 50)),
                "next_coef_bp": 10000},
    }
    for kind in ("next", "week", "month"):
        period, days = targets[kind]
        amount, champion = await _champion_reward(kind, days, user["id"], cfg)
        claimed = await _claimed(user["id"], kind, period)
        entry: dict[str, Any] = {
            "period": period, "amount": amount, "claimed": claimed,
            "claimable": amount > 0 and not claimed,
            "champion": champion["username"] if champion else None,
            "is_champion": bool(champion and champion["user_id"] == user["id"]),
        }
        if kind == "next":
            rank, _ = await _rank_of(days, user["id"])
            ticket_reward = rank_ticket_for(cfg["reward"], rank)
            tickets_claimed = await titles.rhythm_rank_tickets_claimed(user["id"], period)
            tickets_claimable = ticket_reward is not None and not tickets_claimed
            entry.update({
                "rank": rank,
                "tickets": ticket_reward,
                "tickets_claimed": tickets_claimed,
                "tickets_claimable": tickets_claimable,
                "claimable": (amount > 0 and not claimed) or tickets_claimable,
            })
        result[kind] = entry
    return result


async def claim_reward(user: dict, body: dict) -> dict:
    kind, period = body.get("kind"), body.get("period")
    if kind not in KINDS or not isinstance(period, str):
        raise APIError("奖励类型或周期错误", 400)
    cfg = await get_config()
    now = timeutil.now()
    today = timeutil.day_key(now)
    tickets_granted = None
    credited = 0
    async with write_txn():
        await review.check_review(user["id"], today)
        targets = await _targets(date.fromisoformat(today))
        expected, days = targets[kind]
        if period != expected:
            raise APIError("该周期的奖励已过期或尚未开放", 409)
        if kind == "next":
            points_claimed = await _claimed(user["id"], kind, period)
            amount, _ = await _champion_reward(kind, days, user["id"], cfg)
            rank, _ = await _rank_of(days, user["id"])
            ticket_reward = rank_ticket_for(cfg["reward"], rank)
            tickets_claimed = await titles.rhythm_rank_tickets_claimed(user["id"], period)
            can_points = amount > 0 and not points_claimed
            can_tickets = ticket_reward is not None and not tickets_claimed
            if not can_points and not can_tickets:
                raise APIError("该奖励已领取" if (points_claimed or tickets_claimed) else "暂无可领取的积分或抽卡券", 409)
            if can_points:
                await RhythmReward.create(user_id=user["id"], username=user["username"], kind=kind, period=period,
                                          amount=amount, created_at=now)
                await credits.credit_bet(user, amount, "rhythm_reward", f"{kind}:{period}:{user['id']}", now)
                credited = amount
            if can_tickets and ticket_reward is not None:
                await titles.grant_rhythm_rank_tickets(
                    user["id"], period, ticket_reward["ticket_type"], ticket_reward["count"], now)
                tickets_granted = ticket_reward
        else:
            if await _claimed(user["id"], kind, period):
                raise APIError("该奖励已领取", 409)
            if kind == "day":
                amount = (await _day_reward(user["id"], today, cfg))["amount"]
            else:
                amount, _ = await _champion_reward(kind, days, user["id"], cfg)
            if amount <= 0:
                raise APIError("暂无可领取的积分", 409)
            await RhythmReward.create(user_id=user["id"], username=user["username"], kind=kind, period=period,
                                      amount=amount, created_at=now)
            await credits.credit_bet(user, amount, "rhythm_reward", f"{kind}:{period}:{user['id']}", now)
            credited = amount
        balance = await credits.balance_of(user["id"])
    return {"kind": kind, "period": period, "credited": credited, "tickets_granted": tickets_granted,
            "balance": balance, "rewards": await rewards_view(user, today=today, cfg=cfg)}


# ── 总览 ──────────────────────────────────────────────────────────────────────

async def overview(user: dict | None) -> dict:
    cfg = await get_config()
    today = timeutil.day_key()
    return {"config": cfg, "day": today, "board": await board_view(user, date.fromisoformat(today)),
            "rewards": await rewards_view(user, today=today, cfg=cfg) if user else None}
