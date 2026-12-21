from __future__ import annotations

import hashlib
import hmac
import statistics

from app.config import Settings
from app.infrastructure.database import execute, fetch, fetch_one
from app.infrastructure.database.schemas import Visit
from app.utils import timeutil
from app.utils.exceptions import APIError

# 访问记录只辅助识别规律性访问，写函数要求调用方已开启 database.write_txn()。

# 打卡脚本规律性检测的默认阈值（可由 checkin_settings.bot_guard 覆盖）。
# 逻辑：连续多天在几乎相同的时刻完成打卡（完成时刻秒-of-day 标准差很小），
# 且当天完全没有前端埋点（绕过页面直接调 API），高度疑似自动化脚本。
BOT_GUARD_DEFAULTS = {
    "enabled": True,
    "min_days": 5,             # 至少多少个有打卡记录的自然日才参与判定
    "max_time_sd_seconds": 1200,  # 完成时刻（秒-of-day）标准差上限，1200s=20 分钟
    "require_no_telemetry": True,  # 回看窗口内必须没有任何埋点事件才判为脚本
}
# 检测时回看最近多少天（含今天）的打卡时刻。
_BOT_LOOKBACK_DAYS = 45

# 「仅提示」类型的风控记录前缀：这类记录不参与 check_review 的 403 拦截，只供管理员后台参考。
BOT_FLAG_PREFIX = "[脚本疑似] "
_BOT_FLAG_NOT_BLOCKING = "(reason NOT LIKE '" + BOT_FLAG_PREFIX + "%')"


async def _bot_guard_settings() -> dict:
    row = await fetch_one("SELECT value FROM checkin_settings WHERE key='bot_guard'")
    values = dict(BOT_GUARD_DEFAULTS)
    if row:
        import json
        try:
            values.update(json.loads(row["value"]))
        except (ValueError, TypeError):
            pass
    return values


async def check_bot_pattern(user_id: str, username: str, today: str, now: float) -> None:
    """打卡完成时调用：识别「每天固定时刻打卡 + 无前端埋点」的自动化脚本，命中则写 reviews 待人工复核。

    需在 database.write_txn() 上下文中调用。判定偏保守，只命中强特征组合，避免误伤作息规律的真人。
    """
    cfg = await _bot_guard_settings()
    if not cfg.get("enabled", True):
        return

    # 已有待审核记录则不重复写。
    existing = await fetch_one("SELECT 1 FROM reviews WHERE day=$1 AND user_id=$2 AND approved=0", today, user_id)
    if existing:
        return

    # 1) 回看窗口内必须完全没有埋点（require_no_telemetry）。真人多日打卡难免有浏览器埋点；
    #    纯 API 脚本每天零埋点。用回看窗口而非「仅今天」，避免某天埋点恰好晚到 15 秒造成误判。
    if cfg.get("require_no_telemetry", True):
        has_tel = await fetch_one(
            "SELECT 1 FROM telemetry_events WHERE subject=$1 AND created_at >= $2 LIMIT 1",
            user_id, now - _BOT_LOOKBACK_DAYS * 86400)
        if has_tel:
            return

    # 2) 完成时刻规律性：回看最近若干天的 completed_at，计算「秒-of-day」标准差。
    row = await fetch_one(
        "SELECT COUNT(*) AS n FROM entries WHERE user_id=$1 AND completed_at >= $2",
        user_id, now - _BOT_LOOKBACK_DAYS * 86400)
    days = int(row["n"]) if row else 0
    if days < int(cfg.get("min_days", 5)):
        return
    stamps = await fetch(
        "SELECT completed_at FROM entries WHERE user_id=$1 AND completed_at >= $2 ORDER BY completed_at",
        user_id, now - _BOT_LOOKBACK_DAYS * 86400)
    sod = [float(r["completed_at"]) % 86400 for r in stamps]
    if len(sod) < 2:
        return
    sd = statistics.pstdev(sod)
    if sd > float(cfg.get("max_time_sd_seconds", 1200)):
        return

    # 命中：写入待复核。reason 说明证据，供管理员判断。
    # 注意：[脚本疑似] 前缀标记为「仅提示」——check_review/has_pending_review 会跳过此类记录，
    # 不直接冻结用户打卡/领奖，交由管理员在后台据此人工判断（避免误伤作息规律的真人）。
    reason = (f"{BOT_FLAG_PREFIX}近 {days} 天完成时刻标准差仅 {sd:.0f} 秒"
              f"（阈值 {int(cfg.get('max_time_sd_seconds', 1200))} 秒），且回看期无任何前端埋点")
    await execute("INSERT INTO reviews(day,user_id,reason) VALUES ($1,$2,$3) "
                  "ON CONFLICT(day,user_id) DO UPDATE SET reason=excluded.reason",
                  today, user_id, reason)


async def check_review(subject: str, today: str) -> None:
    row = await fetch_one("SELECT * FROM reviews WHERE day=$1 AND user_id=$2 AND " + _BOT_FLAG_NOT_BLOCKING,
                          today, subject)
    if row and not row["approved"]:
        raise APIError(f"访问规律异常，等待管理员审核：{row['reason']}", 403)


async def has_pending_review(day: str, subject: str) -> dict | None:
    return await fetch_one("SELECT reason,approved FROM reviews WHERE day=$1 AND user_id=$2 AND approved=0 AND "
                           + _BOT_FLAG_NOT_BLOCKING, day, subject)


async def record_visit(subject: str, username: str, visitor: str, ip: str, kind: str, now: float) -> None:
    today = timeutil.day_key(now)
    ip_hash = hmac.new(Settings.APP_SECRET, ip.encode(), hashlib.sha256).hexdigest()[:24]
    await Visit.create(day=today, subject=subject, username=username, visitor=visitor,
                       ip_hash=ip_hash, kind=kind, created_at=now)
    recent_count = (await fetch_one("SELECT COUNT(*) AS n FROM visits WHERE subject=$1 AND created_at>$2",
                                    subject, now - 600))["n"]
    rows = await fetch("SELECT created_at FROM visits WHERE subject=$1 AND kind=$2 ORDER BY id DESC LIMIT 6",
                       subject, kind)
    reason = ""
    if recent_count >= 20:
        reason = "10 分钟内访问或启动次数达到 20 次"
    elif len(rows) == 6:
        stamps = [row["created_at"] for row in rows]
        intervals = [stamps[i] - stamps[i + 1] for i in range(5)]
        mean = sum(intervals) / 5
        if 30 <= mean <= 172800 and max(intervals) - min(intervals) <= max(2, mean * .02):
            reason = "连续 6 次访问呈固定周期"
    if reason:
        await execute("INSERT INTO reviews(day,user_id,reason) VALUES ($1,$2,$3) "
                      "ON CONFLICT(day,user_id) DO UPDATE SET reason=excluded.reason", today, subject, reason)


async def approve(user_id: str, day: str) -> None:
    if not await execute("UPDATE reviews SET approved=1 WHERE day=$1 AND user_id=$2", day, user_id):
        raise APIError("没有找到待审核记录", 404)
