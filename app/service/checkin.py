from __future__ import annotations

import json
import secrets
import re
import time
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from app.common.http_client import json_request
from app.config import Settings
from app.infrastructure.database import execute, fetch, fetch_one, write_txn
from app.service import auth, catalog, credits, practice, review, rhythm_config, titles, workdays
from app.utils import timeutil
from app.utils.exceptions import APIError
from app.utils.snowflake import next_id

DEFAULT_SETTINGS: dict[str, Any] = {
    "deadline": "22:00", "min_step_seconds": 5,
    "reward_tiers": [{"through": 10, "amount": 1000},
                     {"through": 20, "amount": 500},
                     {"through": 50, "amount": 100}],
    "condition_url": "",
    catalog.NO_PAYOUT_KEY: [],
    "ticket_reward_tiers": [],
    # 限时积分活动：领取打卡奖励时若处于活动窗口内，对 entries.amount（基础+连续加成后总额）乘倍率。
    "activity": {"enabled": False, "multiplier_bp": 10000, "starts_at": 0, "ends_at": 0, "name": ""},
    # 节奏挑战：难度、谱面、计分与奖励参数（后台「规则」页配置，需二级密码）。
    "rhythm": rhythm_config.DEFAULT_CONFIG,
}


# ── 配置 ──────────────────────────────────────────────────────────────────────

async def get_settings() -> dict[str, Any]:
    values = dict(DEFAULT_SETTINGS)
    values.update({row["key"]: json.loads(row["value"]) for row in await fetch("SELECT key,value FROM checkin_settings")})
    return values


def validate_settings(body: dict[str, Any]) -> dict[str, Any]:
    if set(body) - set(DEFAULT_SETTINGS) - {"secondary_secret", "secondary_password"}:
        raise APIError("包含不支持的配置项")
    result: dict[str, Any] = {}
    if "deadline" in body:
        value = body["deadline"]
        try:
            parsed = datetime.strptime(value, "%H:%M")
        except (ValueError, TypeError):
            raise APIError("最晚开启时间需为 HH:MM") from None
        if parsed.strftime("%H:%M") != value:
            raise APIError("最晚开启时间需为 HH:MM")
        result["deadline"] = value
    if "min_step_seconds" in body:
        value = body["min_step_seconds"]
        if type(value) is not int or not 1 <= value <= 300:
            raise APIError("每组最短时长需为 1–300 秒整数")
        result["min_step_seconds"] = value
    if "reward_tiers" in body:
        tiers = body["reward_tiers"]
        if not isinstance(tiers, list) or not 1 <= len(tiers) <= 20:
            raise APIError("赠礼需配置 1–20 个连续档位")
        previous = 0
        normalized = []
        for tier in tiers:
            if not isinstance(tier, dict):
                raise APIError("赠礼档位格式错误")
            through = tier.get("through")
            try:
                amount = credits.parse_points(tier.get("amount"))
            except ValueError as exc:
                raise APIError(str(exc)) from None
            if type(through) is not int or not previous < through <= 100000:
                raise APIError("档位截止名次须为递增的整数")
            normalized.append({"through": through, "amount": amount})
            previous = through
        result["reward_tiers"] = normalized
    if "ticket_reward_tiers" in body:
        tiers = body["ticket_reward_tiers"]
        if not isinstance(tiers, list) or len(tiers) > 20:
            raise APIError("送券档位需为至多 20 条的列表")
        normalized = []
        for tier in tiers:
            if not isinstance(tier, dict):
                raise APIError("送券档位格式错误")
            through = tier.get("through")
            ttype = tier.get("ticket_type")
            count = tier.get("count")
            if type(through) is not int or not 1 <= through <= 100000:
                raise APIError("送券档位截止名次须为 1–100000 的整数")
            if ttype not in titles.TICKET_TYPES:
                raise APIError("送券档位的券类型须为 single / ten / hundred")
            if type(count) is not int or not 1 <= count <= 1000:
                raise APIError("送券数量须为 1–1000 的整数")
            normalized.append({"through": through, "ticket_type": ttype, "count": count})
        normalized.sort(key=lambda item: item["through"])
        result["ticket_reward_tiers"] = normalized
    if "condition_url" in body:
        value = body["condition_url"]
        if not isinstance(value, str) or len(value) > 2048:
            raise APIError("条件 API 地址格式错误")
        parsed_url = urlsplit(value)
        if value and (parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname
                      or parsed_url.username or parsed_url.password):
            raise APIError("条件 API 必须是 HTTP(S) 地址，认证密钥请配置环境变量")
        result["condition_url"] = value
    if catalog.NO_PAYOUT_KEY in body:
        ids = body[catalog.NO_PAYOUT_KEY]
        if not isinstance(ids, list) or len(ids) > 200 or not all(
                isinstance(item, str) and item.isascii() and item.isdecimal() and len(item) <= 20 for item in ids):
            raise APIError("不发货名单须为至多 200 个纯数字 LINUX DO 用户 ID")
        result[catalog.NO_PAYOUT_KEY] = list(dict.fromkeys(ids))
    if "activity" in body:
        activity = body["activity"]
        if not isinstance(activity, dict):
            raise APIError("活动配置格式错误")
        if set(activity) - {"enabled", "multiplier_bp", "starts_at", "ends_at", "name"}:
            raise APIError("活动配置包含不支持的项")
        enabled = activity.get("enabled", False)
        if type(enabled) is not bool:
            raise APIError("活动开关需为布尔值")
        multiplier_bp = activity.get("multiplier_bp", 10000)
        if type(multiplier_bp) is not int or not 10000 <= multiplier_bp <= 50000:
            raise APIError("活动倍率需为 10000–50000 的整数（万分比，10000=1倍）")
        starts_at = activity.get("starts_at", 0)
        ends_at = activity.get("ends_at", 0)
        if type(starts_at) is not int or type(ends_at) is not int or starts_at < 0 or ends_at < 0:
            raise APIError("活动起止时间格式错误")
        if starts_at >= ends_at:
            raise APIError("活动结束时间需晚于开始时间")
        name = activity.get("name", "") or ""
        if not isinstance(name, str) or len(name) > 30:
            raise APIError("活动名称需为至多 30 字的文本")
        result["activity"] = {"enabled": enabled, "multiplier_bp": multiplier_bp,
                              "starts_at": starts_at, "ends_at": ends_at, "name": name.strip()}
    if "rhythm" in body:
        result["rhythm"] = rhythm_config.validate(body["rhythm"])
    return result


async def save_settings(body: dict[str, Any]) -> None:
    values = validate_settings(body)
    async with write_txn():
        for key, value in values.items():
            await execute("INSERT INTO checkin_settings(key,value) VALUES ($1,$2) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(value))


# ── 开放日 ────────────────────────────────────────────────────────────────────

async def ensure_day(now: float) -> dict:
    today = timeutil.day_key(now)
    await execute("INSERT INTO days(day) VALUES ($1) ON CONFLICT(day) DO NOTHING", today)
    if timeutil.clock_hhmm(now) >= (await get_settings())["deadline"]:
        await execute("UPDATE days SET opened_at=$1,open_reason='deadline' WHERE day=$2 AND opened_at IS NULL", now, today)
    return await fetch_one("SELECT * FROM days WHERE day=$1", today)


async def open_today(reason: str) -> None:
    async with write_txn():
        now = timeutil.now()
        today = (await ensure_day(now))["day"]
        await execute("UPDATE days SET opened_at=$1,open_reason=$2 WHERE day=$3 AND opened_at IS NULL", now, reason, today)



async def _previous_workday(value: date) -> date:
    return await workdays.previous_workday(value)


async def _workday_streak(user_id: str, day: str) -> int:
    current = date.fromisoformat(day)
    completed: set[date] = set()
    for row in await fetch("SELECT day FROM entries WHERE user_id=$1 AND day<$2 ORDER BY day DESC", user_id, day):
        completed_day = date.fromisoformat(row["day"])
        if await workdays.is_workday(completed_day):
            completed.add(completed_day)

    streak = 1 if await workdays.is_workday(current) else 0
    expected = await workdays.previous_workday(current)
    while expected in completed:
        streak += 1
        expected = await workdays.previous_workday(expected)
    return streak


async def _streak_ending(workdays_set: set[date], last: date) -> int:
    """以 last（已完成的工作日）为末日向前数连续工作日；非工作日不增天也不中断。"""
    streak, expected = 1, await workdays.previous_workday(last)
    while expected in workdays_set:
        streak += 1
        expected = await workdays.previous_workday(expected)
    return streak


async def streak_leaderboard(today: str, limit: int = 50) -> dict:
    """连续打卡榜：按当前连续工作日数排名。今日已完成，或上一个工作日已完成（连续仍有效）的用户才上榜。
    不发货名单用户置灰、不占名次（与每日榜一致）。"""
    current = date.fromisoformat(today)
    previous = await workdays.previous_workday(current)
    days_by_user: dict[str, set[date]] = {}
    names: dict[str, str] = {}
    for row in await fetch("SELECT user_id,username,day FROM entries WHERE day>=$1 ORDER BY day",
                           (current - timedelta(days=400)).isoformat()):
        days_by_user.setdefault(row["user_id"], set()).add(date.fromisoformat(row["day"]))
        names[row["user_id"]] = row["username"]
    skipped = await catalog.no_payout_ids()
    rows = []
    for user_id, days in days_by_user.items():
        work_days = {d for d in days if await workdays.is_workday(d)}
        done_today = current in work_days
        if done_today:
            streak = await _streak_ending(work_days, current)
        elif previous in work_days:
            streak = await _streak_ending(work_days, previous)
        else:
            continue
        rows.append({"user_id": user_id, "username": names[user_id], "streak_days": streak, "done_today": done_today})
    rows.sort(key=lambda r: (-r["streak_days"], not r["done_today"], r["username"].lower()))
    items, counted = [], 0
    for position, row in enumerate(rows[:limit], start=1):
        is_skipped = row["user_id"] in skipped
        if not is_skipped:
            counted += 1
        items.append({"rank": None if is_skipped else counted, "position": position, "skipped": is_skipped,
                      "username": row["username"], "streak_days": row["streak_days"], "done_today": row["done_today"]})
    return {"day": today, "items": items}


def _streak_bonus_percent(streak_days: int) -> int:
    return min(max(streak_days - 1, 0), 100)


def _apply_streak_bonus(amount: int, bonus_percent: int) -> int:
    return amount * (100 + bonus_percent) // 100


def _activity_active(activity: dict | None, now: float) -> bool:
    """限时积分活动在「领取」时刻是否生效（enabled 且当前落在窗口内）。"""
    if not activity or not activity.get("enabled"):
        return False
    starts_at = activity.get("starts_at") or 0
    ends_at = activity.get("ends_at") or 0
    return starts_at <= now <= ends_at


def _apply_activity_bonus(amount: int, multiplier_bp: int) -> int:
    """对打卡奖励总额按万分比倍率放大，向下取整。"""
    return amount * multiplier_bp // 10000

# ── 视图 ──────────────────────────────────────────────────────────────────────

def entry_view(row: dict | None, streak_days: int | None = None) -> dict | None:
    if row is None:
        return None
    result = {**row, "completed_at": timeutil.iso_time(row["completed_at"]),
              "claimed_at": timeutil.iso_time(row["claimed_at"])}
    if streak_days is not None:
        result.update(streak_days=streak_days, reward_bonus_percent=_streak_bonus_percent(streak_days))
    return result


async def _entry(day: str, user_id: str) -> dict | None:
    return await fetch_one("SELECT * FROM entries WHERE day=$1 AND user_id=$2", day, user_id)


async def _effective_ranks(day: str) -> dict[str, int | None]:
    """当日名次（不发货名单用户不占名次，None）。entries.rank 仍是按完成先后的唯一序号。"""
    skipped = await catalog.no_payout_ids()
    ranks: dict[str, int | None] = {}
    counted = 0
    for row in await fetch("SELECT user_id FROM entries WHERE day=$1 ORDER BY rank", day):
        if row["user_id"] in skipped:
            ranks[row["user_id"]] = None
        else:
            counted += 1
            ranks[row["user_id"]] = counted
    return ranks


def _ranked(view: dict | None, ranks: dict[str, int | None]) -> dict | None:
    """名单用户保留原序号并标记 skipped；其余用户 rank 替换为不含名单用户的名次。"""
    if view is None:
        return None
    effective = ranks.get(view["user_id"])
    return {**view, "rank": view["rank"] if effective is None else effective, "skipped": effective is None}


async def status_view(user: dict | None, now: float, subject: str = "") -> dict:
    day = await ensure_day(now)
    config = await get_settings()
    identity = user["id"] if user else subject
    entry = await _entry(day["day"], identity)
    if entry and entry["reward_status"] == "unclaimed" and not entry["flow_id"]:
        entry = None
    session = await practice.get_session(day["day"], identity)
    pending = await review.has_pending_review(day["day"], identity)
    if session and not session["eligible"] and user and day["opened_at"] is not None and not pending:
        session = None
    streak_days = await _workday_streak(identity, day["day"]) if user else 0
    tickets = await titles.user_tickets(user["id"]) if user else {"single": 0, "ten": 0, "hundred": 0}
    equipped_title = await titles.equipped_badge(user["id"]) if user else None
    ranks = await _effective_ranks(day["day"])
    # 个人中心概览：当前登录用户的累计打卡天数与总练习时长（秒）。
    total_checkin_days = 0
    practice_total_seconds = 0
    if user:
        total_checkin_days = (await fetch_one(
            "SELECT COUNT(*) AS n FROM entries WHERE user_id=$1", user["id"]))["n"]
        ms = (await fetch_one(
            "SELECT COALESCE(SUM(repetitions * interval_seconds * 1000),0)::bigint AS ms FROM training_records WHERE user_id=$1",
            user["id"]))["ms"] or 0
        practice_total_seconds = int(ms) // 1000
    board = [{"rank": ranks.get(row["user_id"]), "position": row["rank"], "skipped": ranks.get(row["user_id"]) is None,
              "username": row["username"], "amount": row["amount"], "reward_status": row["reward_status"],
              "completed_at": timeutil.iso_time(row["completed_at"])}
             for row in await fetch("SELECT rank,user_id,username,amount,reward_status,completed_at FROM entries "
                                    "WHERE day=$1 ORDER BY rank", day["day"])]
    activity = config.get("activity") or {}
    activity_active = _activity_active(activity, now)
    return {"user": user, "day": day["day"], "is_open": day["opened_at"] is not None,
            "opened_at": timeutil.iso_time(day["opened_at"]), "open_reason": day["open_reason"],
            "deadline": config["deadline"], "timezone": Settings.SITE_TZ_NAME,
            "min_step_seconds": config["min_step_seconds"], "reward_tiers": config["reward_tiers"],
            "ticket_reward_tiers": config["ticket_reward_tiers"],
            "activity": {"active": activity_active,
                         "multiplier_bp": int(activity.get("multiplier_bp") or 10000),
                         "name": activity.get("name") or "",
                         "starts_at": activity.get("starts_at") or 0,
                         "ends_at": activity.get("ends_at") or 0},
            "wallet": await credits.wallet_view(identity) if user else None,
            "quota": await catalog.quota_view(day["day"]), "oauth_ready": Settings.oauth_ready(),
            "total": (await fetch_one("SELECT COUNT(*) AS n FROM entries WHERE day=$1", day["day"]))["n"],
            "entry": _ranked(entry_view(entry, streak_days if entry else None), ranks),
            "session": practice.view(session, now), "review": pending,
            "streak_days": streak_days, "leaderboard": board, "tickets": tickets,
            "equipped_title": equipped_title,
            "total_checkin_days": total_checkin_days, "practice_total_seconds": practice_total_seconds}


_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize_day(day: str | None) -> str:
    """校验并归一化日期参数 YYYY-MM-DD；为空取今天，非法直接报错。"""
    if not day:
        return timeutil.day_key()
    if not isinstance(day, str) or not _DAY_RE.match(day):
        raise APIError("日期格式须为 YYYY-MM-DD")
    try:
        date.fromisoformat(day)
    except ValueError:
        raise APIError("日期格式须为 YYYY-MM-DD") from None
    return day


async def day_leaderboard(day: str | None) -> dict:
    """公开：按日期查看当日打卡榜（名次、完成时间、积分赠礼）。默认今天。"""
    target = _normalize_day(day)
    ranks = await _effective_ranks(target)
    rows = await fetch("SELECT rank,user_id,username,amount,reward_status,completed_at FROM entries "
                       "WHERE day=$1 ORDER BY rank", target)
    board = [{"rank": ranks.get(row["user_id"]), "position": row["rank"],
              "skipped": ranks.get(row["user_id"]) is None,
              "username": row["username"], "user_id": row["user_id"], "amount": row["amount"],
              "reward_status": row["reward_status"], "completed_at": timeutil.iso_time(row["completed_at"])}
             for row in rows]
    return {"day": target, "total": len(board), "leaderboard": board}


async def user_checkin_records(user_id: str, limit: int = 200) -> dict:
    """公开：某用户的打卡记录（日期、名次、打卡时间），用于榜单点击用户名的弹窗。"""
    if not isinstance(user_id, str) or not user_id.isascii() or not user_id.isdecimal():
        raise APIError("无效的用户 ID")
    limit = max(1, min(int(limit), 500))
    rows = await fetch(
        "SELECT day,user_id,username,rank,amount,reward_status,completed_at,flow_id "
        "FROM entries WHERE user_id=$1 ORDER BY day DESC LIMIT $2", user_id, limit)
    username = rows[0]["username"] if rows else ""
    if not username:
        wallet = await fetch_one("SELECT username FROM points_wallets WHERE user_id=$1", user_id)
        username = wallet["username"] if wallet else ""

    # 逐次打卡时间来自 practice_triggers（flow_id 关联）
    flow_ids = [r["flow_id"] for r in rows if r["flow_id"]]
    steps: dict[str, list[float]] = {}
    if flow_ids:
        for t in await fetch(
                "SELECT flow_id,group_no,created_at FROM practice_triggers "
                "WHERE flow_id = ANY($1::text[]) ORDER BY flow_id,group_no", flow_ids):
            steps.setdefault(t["flow_id"], []).append(t["created_at"])

    records = [{
        "day": r["day"], "rank": r["rank"], "amount": r["amount"],
        "reward_status": r["reward_status"],
        "completed_at": timeutil.iso_time(r["completed_at"]),
        "steps": [timeutil.iso_time(s) for s in steps.get(r["flow_id"] or "", [])],
    } for r in rows]
    return {"user": {"user_id": user_id, "username": username}, "records": records}


async def practice_api_view(user: dict | None, today: str) -> dict:
    result = {"user": user, "oauth_ready": Settings.oauth_ready(), "day": today}
    result.update(await practice.training_data(user, today))
    return result


# ── 访问记录 ──────────────────────────────────────────────────────────────────

async def record_visit_for(user: dict | None, visitor: str, ip: str, kind: str, now: float) -> None:
    subject = user["id"] if user else f"anon:{visitor}"
    async with write_txn():
        await review.record_visit(subject, user["username"] if user else "匿名访客", visitor, ip, kind, now)


async def visit(user: dict | None, visitor: str, ip: str) -> dict:
    now = timeutil.now()
    await record_visit_for(user, visitor, ip, "visit", now)
    return await status_view(user, now, auth.practice_identity(user, visitor)["id"])


# ── 首页打卡流程 ──────────────────────────────────────────────────────────────

async def _record_attempt(user: dict | None, visitor: str, ip: str, skip_auto_step: bool = False) -> None:
    identity = user or {"id": f"anon:{visitor}"}
    if skip_auto_step:
        row = await practice.get_session(timeutil.day_key(), identity["id"])
        if row and row["mode"] == "auto":
            return
    await record_visit_for(user, visitor, ip, "trigger", timeutil.now())


async def start_session(user: dict | None, visitor: str, ip: str, body: dict) -> dict:
    await _record_attempt(user, visitor, ip)
    mode = body.get("mode", "manual")
    repetitions = body.get("repetitions", 3) if mode == "manual" else body.get("repetitions")
    if mode not in {"manual", "auto"}:
        raise APIError("练习模式仅支持 manual 或 auto")
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or not 1 <= repetitions <= 20:
        raise APIError("练习次数须为 1–20 的整数")
    identity = auth.practice_identity(user, visitor)
    async with write_txn():
        now = timeutil.now()
        day = await ensure_day(now)
        config = await get_settings()
        interval_seconds = body.get("interval_seconds") if mode == "auto" else config["min_step_seconds"]
        if mode == "auto" and (isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int)
                               or not 2 <= interval_seconds <= 5):
            raise APIError("自动练习间隔须为 2–5 秒的整数")
        pending = await review.has_pending_review(day["day"], identity["id"])
        eligible = bool(user and day["opened_at"] is not None and not pending)
        row = await practice.start(identity, day["day"], eligible, mode, repetitions, interval_seconds, now)
    return {"session": practice.view(row, now)}


async def advance_session(user: dict | None, visitor: str, ip: str, body: dict) -> dict:
    await _record_attempt(user, visitor, ip, skip_auto_step=True)
    token = body.get("token")
    if not isinstance(token, str):
        raise APIError("缺少练习凭证")
    identity = auth.practice_identity(user, visitor)
    async with write_txn():
        now = timeutil.now()
        row = await practice.advance(identity, timeutil.day_key(now), token, now)
    return {"session": practice.view(row, now)}


async def complete_session(user: dict | None, visitor: str, body: dict) -> dict:
    token = body.get("token")
    if not isinstance(token, str):
        raise APIError("缺少练习凭证")
    identity = auth.practice_identity(user, visitor)
    async with write_txn():
        now = timeutil.now()
        today = timeutil.day_key(now)
        row = await practice.complete(identity["id"], today, token, now)
        entry = None
        streak_days = None
        if user:
            pending = await review.has_pending_review(today, user["id"])
            if row["eligible"] and not pending:
                rank = (await fetch_one("SELECT COUNT(*)+1 AS n FROM entries WHERE day=$1", today))["n"]
                # 不发货名单用户不占名次：其他人按「不含名单用户」的名次领奖；名单用户自己的积分奖励按原序号计算、保持不变。
                skipped = await catalog.no_payout_ids()
                reward_rank = rank if user["id"] in skipped else (await fetch_one(
                    "SELECT COUNT(*)+1 AS n FROM entries WHERE day=$1 AND user_id <> ALL($2::text[])",
                    today, list(skipped)))["n"]
                base_amount = next((tier["amount"] for tier in (await get_settings())["reward_tiers"]
                                    if reward_rank <= tier["through"]), 0)
                streak_days = await _workday_streak(user["id"], today)
                amount = _apply_streak_bonus(base_amount, _streak_bonus_percent(streak_days))
                await execute("""INSERT INTO entries(day,user_id,username,rank,amount,completed_at,reward_status,flow_id)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(day,user_id) DO UPDATE SET
                    flow_id=excluded.flow_id,completed_at=excluded.completed_at
                    WHERE entries.reward_status='unclaimed' AND entries.flow_id IS NULL""",
                              today, user["id"], user["username"], rank, amount, row["updated_at"],
                              "unclaimed" if amount > 0 else "none", row["flow_id"])
            entry = await _entry(today, user["id"])
            ranks = await _effective_ranks(today)
            if entry and streak_days is None:
                streak_days = await _workday_streak(user["id"], today)
            # 打卡脚本规律性检测：识别「每天固定时刻打卡 + 完全无前端埋点」的自动化脚本，命中写 reviews 待人工复核。
            try:
                await review.check_bot_pattern(user["id"], user["username"], today, now)
            except Exception as exc:  # noqa: BLE001 — 风控辅助，失败不应影响用户打卡
                print(f"打卡脚本检测失败: {type(exc).__name__}", flush=True)
        return {"session": practice.view(row, now), "entry": _ranked(entry_view(entry, streak_days), ranks) if entry else None}


async def rhythm_complete_session(user: dict | None, visitor: str, body: dict) -> dict:
    """节奏模式一次性完成今日打卡（跳过经典 1/3 -> 2/3 -> 3/3 分步等待）。"""
    from app.service import rhythm_config
    avg_score = body.get("avg_score")
    if isinstance(avg_score, bool) or not isinstance(avg_score, (int, float)) or not 0 <= avg_score <= 100:
        raise APIError("平均分须为 0–100 的数字", 400)
    duration_ms = body.get("duration_ms")
    if type(duration_ms) is not int or duration_ms < 10_000 or duration_ms > 600_000:
        raise APIError("节奏打卡时长不合法", 400)
    identity = auth.practice_identity(user, visitor)
    async with write_txn():
        now = timeutil.now()
        today = timeutil.day_key(now)
        settings = await get_settings()
        pass_score = rhythm_config.merged(settings.get("rhythm"))["pass_score"]
        if avg_score < pass_score:
            raise APIError(f"均分未达 {pass_score} 分，本次不算数", 400)
        day_row = await fetch_one("SELECT opened_at FROM days WHERE day=$1", today)
        eligible = 1 if (user and day_row and day_row["opened_at"] is not None) else 0
        flow_id = secrets.token_hex(16)
        token = secrets.token_urlsafe(18)
        repetitions = 3
        await execute(
            """INSERT INTO sessions(day,user_id,token,step,updated_at,expires_at,min_seconds,flow_id,eligible,mode,repetitions,interval_seconds)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,'rhythm',$10,5)
               ON CONFLICT(day,user_id) DO UPDATE SET
               token=excluded.token,step=excluded.step,updated_at=excluded.updated_at,expires_at=excluded.expires_at,
               flow_id=excluded.flow_id,eligible=excluded.eligible,mode='rhythm',repetitions=excluded.repetitions,interval_seconds=5""",
            today, identity["id"], token, repetitions, now, now + practice.IDLE_SECONDS,
            int(settings["min_step_seconds"]), flow_id, eligible, repetitions)
        step_gap = max(float(int(settings["min_step_seconds"])), (duration_ms / 1000) / repetitions)
        for group_no in range(1, repetitions + 1):
            trigger_at = now - (repetitions - group_no + 1) * step_gap
            await execute(
                """INSERT INTO practice_triggers(id,day,user_id,username,flow_id,group_no,min_seconds,created_at,mode,repetitions)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,'rhythm',$9) ON CONFLICT(flow_id,group_no) DO NOTHING""",
                next_id(), today, identity["id"], identity["username"], flow_id, group_no,
                int(settings["min_step_seconds"]), trigger_at, repetitions)
        row = await fetch_one("SELECT * FROM sessions WHERE day=$1 AND user_id=$2", today, identity["id"])
        entry = None
        streak_days = None
        ranks = {}
        if user:
            pending = await review.has_pending_review(today, user["id"])
            if eligible and not pending:
                rank = (await fetch_one("SELECT COUNT(*)+1 AS n FROM entries WHERE day=$1", today))["n"]
                skipped = await catalog.no_payout_ids()
                reward_rank = rank if user["id"] in skipped else (await fetch_one(
                    "SELECT COUNT(*)+1 AS n FROM entries WHERE day=$1 AND user_id <> ALL($2::text[])",
                    today, list(skipped)))["n"]
                base_amount = next((tier["amount"] for tier in settings["reward_tiers"]
                                    if reward_rank <= tier["through"]), 0)
                streak_days = await _workday_streak(user["id"], today)
                amount = _apply_streak_bonus(base_amount, _streak_bonus_percent(streak_days))
                await execute("""INSERT INTO entries(day,user_id,username,rank,amount,completed_at,reward_status,flow_id)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(day,user_id) DO UPDATE SET
                    flow_id=excluded.flow_id,completed_at=excluded.completed_at
                    WHERE entries.reward_status='unclaimed' AND entries.flow_id IS NULL""",
                              today, user["id"], user["username"], rank, amount, now,
                              "unclaimed" if amount > 0 else "none", flow_id)
            entry = await _entry(today, user["id"])
            ranks = await _effective_ranks(today)
            if entry and streak_days is None:
                streak_days = await _workday_streak(user["id"], today)
            try:
                await review.check_bot_pattern(user["id"], user["username"], today, now)
            except Exception as exc:  # noqa: BLE001
                print(f"打卡脚本检测失败: {type(exc).__name__}", flush=True)
        return {"session": practice.view(row, now), "entry": _ranked(entry_view(entry, streak_days), ranks) if entry else None}


async def claim(user: dict) -> dict:
    async with write_txn():
        now = timeutil.now()
        today = timeutil.day_key(now)
        await review.check_review(user["id"], today)
        row = await _entry(today, user["id"])
        if not row:
            raise APIError("请先完成打卡练习", 409)
        activity = (await get_settings()).get("activity") or {}
        activity_applied = False
        activity_bp = 10000
        activity_name = ""
        credited_amount = int(row["amount"])
        if row["reward_status"] == "unclaimed":
            await practice.verify(row["flow_id"], user["id"], today, row["completed_at"])
            # 限时积分活动：仅在「领取」时刻处于活动窗口内时，对 entries.amount 乘倍率入账（只结算一次，幂等）。
            credited_amount = int(row["amount"])
            if _activity_active(activity, now):
                activity_applied = True
                activity_bp = int(activity.get("multiplier_bp") or 10000)
                activity_name = activity.get("name") or ""
                credited_amount = _apply_activity_bonus(credited_amount, activity_bp)
            await credits.credit_checkin(user, credited_amount, f"{today}:{user['id']}", now)
            await execute("UPDATE entries SET reward_status='credited',claimed_at=$1 WHERE day=$2 AND user_id=$3",
                          now, today, user["id"])
            row = await _entry(today, user["id"])
        # 抽卡券在「领取」时发放（幂等 reference=checkin:{day}），不再在打卡完成时预发；即使积分档位为 0 也按送券档位发放。
        if row["reward_status"] in ("unclaimed", "credited", "none"):
            ranks = await _effective_ranks(today)
            await titles.grant_checkin_tickets(user["id"], ranks.get(user["id"]) or int(row["rank"]), today, now)
        streak_days = await _workday_streak(user["id"], today)
        return {"entry": entry_view(row, streak_days), "wallet": await credits.wallet_view(user["id"]),
                "quota": await catalog.quota_view(today),
                "credited_amount": credited_amount, "activity_applied": activity_applied,
                "activity_bp": activity_bp, "activity_name": activity_name}


async def upload_training_record(user: dict, body: dict) -> dict:
    expected = body.get("expected_user_id")
    if expected is not None and expected != user["id"]:
        raise APIError("登录账号已切换，请刷新后重新训练", 409)
    now = timeutil.now()
    today = timeutil.day_key(now)
    async with write_txn():
        await review.check_review(user["id"], today)
        row = await practice.save_training_record(user, today, body, int(now * 1000))
    result = await practice_api_view(user, today)
    result["record"] = practice.training_record_view(row)
    return result


# ── 定时任务 ──────────────────────────────────────────────────────────────────

_next_condition = 0.0
_next_bet_settle = 0.0


async def tick() -> None:
    """Once a second: roll the day over and, while closed, poll the optional condition URL every 30 seconds."""
    global _next_condition, _next_bet_settle
    try:
        day = await ensure_day(timeutil.now())
        # 押宝结算：每 60 秒尝试一次，避免每秒扫表。
        monotonic0 = time.monotonic()
        if monotonic0 >= _next_bet_settle:
            _next_bet_settle = monotonic0 + 60
            try:
                from app.service import betting
                await betting.settle_due()
            except Exception as exc:  # noqa: BLE001
                print(f"押宝结算失败: {type(exc).__name__}", flush=True)
        url = (await get_settings())["condition_url"]
        monotonic = time.monotonic()
        if day["opened_at"] is None and url and monotonic >= _next_condition:
            _next_condition = monotonic + 30
            headers = {"Authorization": f"Bearer {Settings.CONDITION_TOKEN}"} if Settings.CONDITION_TOKEN else {}
            result = await json_request(url, headers=headers, timeout=5)
            # 只把响应应用到发起请求时的那一天。
            if result.get("open") is True and day["day"] == timeutil.day_key():
                await open_today("condition")
    except Exception as exc:
        print(f"开启条件检查失败: {type(exc).__name__}", flush=True)


# ── 月历 ──────────────────────────────────────────────────────────────────────

async def calendar_view(user: dict | None, month: str) -> dict:
    """某月每天的工作日/节假日标注；登录用户补当日是否已打卡。month 形如 YYYY-MM。"""
    import re
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        raise APIError("月份格式需为 YYYY-MM")
    await workdays.ensure_holidays_loaded()
    days = await workdays.month_calendar(month)
    if user:
        checked = set()
        first = f"{month}-01"
        # 直接按前缀取该月本人打卡的日期
        for row in await fetch("SELECT day FROM entries WHERE user_id=$1 AND day LIKE $2", user["id"], f"{month}-%"):
            checked.add(row["day"])
        for d in days:
            d["checked"] = d["day"] in checked
    else:
        for d in days:
            d["checked"] = False
    return {"month": month, "today": timeutil.day_key(), "days": days}
