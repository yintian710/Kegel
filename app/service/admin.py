from __future__ import annotations

import re

from app.config import Settings
from app.infrastructure.database import fetch, write_txn
from app.service import auth, catalog, checkin, credits, review
from app.utils import timeutil
from app.utils.exceptions import APIError

_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_-]{16,128}")


async def overview(user: dict | None) -> dict:
    state = await checkin.status_view(user, timeutil.now())
    visits = await fetch("""
        SELECT v.subject AS user_id, MAX(v.username) AS username, COUNT(*) AS count,
               MAX(v.created_at) AS last_seen, COALESCE(r.reason,'') AS reason,
               COALESCE(r.approved,0) AS approved
        FROM visits v LEFT JOIN reviews r ON r.day=v.day AND r.user_id=v.subject
        WHERE v.day=$1 GROUP BY v.subject, r.reason, r.approved ORDER BY last_seen DESC LIMIT 200
    """, state["day"])
    for item in visits:
        item["last_seen"] = timeutil.iso_time(item["last_seen"])
    rewards = [checkin.entry_view(row) for row in await fetch("SELECT * FROM entries ORDER BY day DESC,rank LIMIT 500")]
    wallets = await fetch("SELECT user_id,username,balance FROM points_wallets ORDER BY balance DESC,user_id LIMIT 500")
    triggers = await fetch("SELECT day,user_id,username,group_no,created_at,flow_id FROM practice_triggers "
                           "ORDER BY id DESC LIMIT 200")
    for item in triggers:
        item["created_at"] = timeutil.iso_time(item["created_at"])
    return {"settings": await checkin.get_settings(), "status": state, "visits": visits, "rewards": rewards,
            "wallets": wallets, "practice_triggers": triggers,
            "products": await catalog.list_products(today=state["day"], include_inactive=True),
            "purchases": await catalog.all_purchases(),
            "admin_credit_enabled": bool(Settings.ADMIN_POINTS_PASSWORD_HASH)}


async def search_users(query: str) -> list[dict]:
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 128:
        raise APIError("请输入用户名或用户 ID（最多 128 字符）")
    query = query.strip().removeprefix("@")
    if not query:
        raise APIError("请输入用户名或用户 ID")
    return await fetch("""WITH known AS (
        SELECT user_id,username,1 AS priority,0::double precision AS seen_at FROM points_wallets
        UNION ALL SELECT subject,username,0,created_at FROM visits
        UNION ALL SELECT user_id,username,0,completed_at FROM entries
        UNION ALL SELECT user_id,username,0,created_at FROM donation_orders
    ), ranked AS (
        SELECT user_id,username,ROW_NUMBER() OVER (
            PARTITION BY user_id ORDER BY priority DESC,seen_at DESC,username
        ) AS pos FROM known
        WHERE user_id<>'' AND user_id !~ '[^0-9]'
    ) SELECT ranked.user_id,ranked.username,COALESCE(wallet.balance,0) AS balance
      FROM ranked LEFT JOIN points_wallets AS wallet USING(user_id)
      WHERE pos=1 AND (ranked.user_id=$1 OR strpos(lower(ranked.username),lower($1))>0)
      ORDER BY (ranked.user_id=$1) DESC,ranked.username,ranked.user_id LIMIT 50""", query)


_TICKET_LABEL = {"single": "单抽券", "ten": "十连券", "hundred": "百连券"}


async def user_checkins(user_id: str, limit: int = 60) -> dict:
    """管理端只读：某用户的每日打卡明细、赠礼、三次打卡时间与兑换汇总。"""
    if not isinstance(user_id, str) or not user_id.isascii() or not user_id.isdecimal():
        raise APIError("无效的用户 ID")
    limit = max(1, min(int(limit), 200))
    rows = await fetch(
        "SELECT day,user_id,username,rank,amount,reward_status,completed_at,claimed_at,flow_id "
        "FROM entries WHERE user_id=$1 ORDER BY day DESC LIMIT $2", user_id, limit)
    if not rows:
        return {"user": {"user_id": user_id, "username": await _username_of(user_id)},
                "summary": _empty_summary(), "days": []}

    username = rows[0]["username"]
    days = [r["day"] for r in rows]
    flow_ids = [r["flow_id"] for r in rows if r["flow_id"]]

    # 三次打卡时间：从 practice_triggers 按 flow_id 聚合（第 1/2/3 次打点）
    steps: dict[str, list[float]] = {}
    if flow_ids:
        for t in await fetch(
                "SELECT flow_id,group_no,created_at FROM practice_triggers "
                "WHERE flow_id = ANY($1::text[]) ORDER BY flow_id,group_no", flow_ids):
            steps.setdefault(t["flow_id"], []).append(t["created_at"])

    # 当天赠礼券：title_ticket_ledger reason=checkin, reference=checkin:{day}
    gifts: dict[str, list[dict]] = {}
    for g in await fetch(
            "SELECT ticket_type,SUM(delta) AS cnt,reference FROM title_ticket_ledger "
            "WHERE user_id=$1 AND reason='checkin' AND reference = ANY($2::text[]) "
            "GROUP BY ticket_type,reference", user_id, [f"checkin:{d}" for d in days]):
        if g["cnt"] and g["cnt"] > 0:
            day = g["reference"].split(":", 1)[1]
            gifts.setdefault(day, []).append(
                {"type": g["ticket_type"], "label": _TICKET_LABEL.get(g["ticket_type"], g["ticket_type"]),
                 "count": int(g["cnt"])})

    day_items = []
    for r in rows:
        st = steps.get(r["flow_id"] or "", [])
        day_items.append({
            "day": r["day"], "rank": r["rank"], "amount": r["amount"],
            "reward_status": r["reward_status"],
            "completed_at": timeutil.iso_time(r["completed_at"]),
            "claimed_at": timeutil.iso_time(r["claimed_at"]),
            "steps": [timeutil.iso_time(s) for s in st],
            "step_count": len(st),
            "gifts": gifts.get(r["day"], []),
        })

    return {"user": {"user_id": user_id, "username": username},
            "summary": await _checkin_summary(user_id, len(days)),
            "days": day_items}


async def _username_of(user_id: str) -> str:
    rows = await fetch("SELECT username FROM points_wallets WHERE user_id=$1", user_id)
    return rows[0]["username"] if rows else ""


def _empty_summary() -> dict:
    return {"checkin_days": 0, "points_earned": 0, "ldc_total": "0.00", "ldc_count": 0,
            "ticket_orders": 0, "ticket_draws": 0,
            "tickets_from_checkin": {"single": 0, "ten": 0, "hundred": 0}}


async def _checkin_summary(user_id: str, checkin_days: int) -> dict:
    """汇总：打卡天数、累计积分、累计兑换 LDC、抽卡券兑换与打卡获券。"""
    summary = _empty_summary()
    summary["checkin_days"] = checkin_days
    earned = await fetch(
        "SELECT COALESCE(SUM(amount),0) AS s FROM entries WHERE user_id=$1 AND reward_status='credited'",
        user_id)
    summary["points_earned"] = int(earned[0]["s"] or 0)

    # 兑换：LDC 累计（成功/模拟）+ 抽卡券订单数与抽数
    cents = 0.0
    for p in await fetch(
            "SELECT category,COUNT(*) AS cnt,status,"
            "COALESCE(SUM(CASE WHEN category='LDC' THEN ROUND(ldc_amount::numeric*100) ELSE 0 END),0) AS cents,"
            "COALESCE(SUM(draw_count),0) AS draws "
            "FROM shop_purchases WHERE user_id=$1 GROUP BY category,status", user_id):
        if p["status"] in ("success", "simulated"):
            if p["category"] == "LDC":
                summary["ldc_count"] += int(p["cnt"])
                cents += int(p["cents"] or 0) / 100
            elif p["category"] == "TICKET":
                summary["ticket_orders"] += int(p["cnt"])
                summary["ticket_draws"] += int(p["draws"] or 0)
    summary["ldc_total"] = f"{cents:.2f}"

    for t in await fetch(
            "SELECT ticket_type,COALESCE(SUM(delta),0) AS cnt FROM title_ticket_ledger "
            "WHERE user_id=$1 AND reason='checkin' GROUP BY ticket_type", user_id):
        if t["ticket_type"] in summary["tickets_from_checkin"]:
            summary["tickets_from_checkin"][t["ticket_type"]] = int(t["cnt"] or 0)
    return summary


async def approve_review(body: dict) -> None:
    if body.get("approved") is not True or not isinstance(body.get("user_id"), str):
        raise APIError("需指定审核账号并明确批准")
    await review.approve(body["user_id"], timeutil.day_key())


async def add_points(body: dict) -> dict:
    auth.verify_secondary_secret(body.get("secondary_secret"))
    user_id, request_id = body.get("user_id"), body.get("request_id")
    if not isinstance(user_id, str) or not user_id.isascii() or not user_id.isdecimal():
        raise APIError("请选择有效用户")
    if not isinstance(request_id, str) or not _REQUEST_ID_RE.fullmatch(request_id):
        raise APIError("加积分操作编号格式错误")
    try:
        amount = credits.parse_points(body.get("amount"))
    except ValueError as exc:
        raise APIError(str(exc)) from None
    if amount <= 0:
        raise APIError("增加积分必须是正整数")
    async with write_txn():
        found = next((item for item in await search_users(user_id) if item["user_id"] == user_id), None)
        if not found:
            raise APIError("没有找到此用户", 404)
        entry = await credits.grant_points({"id": user_id, "username": found["username"]},
                                           amount, request_id, timeutil.now())
        wallet = await credits.wallet_view(user_id)
    return {"user": {"id": user_id, "username": found["username"]}, "wallet": wallet, "entry": entry}
