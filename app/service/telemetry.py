from __future__ import annotations

import hashlib
import hmac
import json

from app.config import Settings
from app.infrastructure.database import fetch, write_txn
from app.infrastructure.database.schemas import TelemetryEvent
from app.utils import timeutil
from app.utils.exceptions import APIError

# 前端埋点：风控辅助数据。批量上报，逐条落库；不做业务校验（非关键路径），仅限制规模。

MAX_EVENTS_PER_BATCH = 200          # 单次上报最多事件数
MAX_DETAIL_CHARS = 2000             # 单条 detail 最大字符数
ALLOWED_KINDS = {"enter", "leave", "pointer", "action", "visibility"}
MAX_NAME_CHARS = 64                 # event / path 字段长度上限


def _clip(value: object, limit: int) -> str:
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    return text[:limit]


def _ip_hash(ip: str) -> str:
    return hmac.new(Settings.APP_SECRET, ip.encode(), hashlib.sha256).hexdigest()[:24]


def _normalize(raw: dict, now: float) -> dict:
    kind = _clip(raw.get("kind"), MAX_NAME_CHARS)
    if kind not in ALLOWED_KINDS:
        raise APIError("埋点类型不合法", 400)
    event = _clip(raw.get("event"), MAX_NAME_CHARS)
    if not event:
        raise APIError("埋点事件名缺失", 400)
    detail = raw.get("detail")
    if detail is not None and not isinstance(detail, (dict, list)):
        raise APIError("detail 需为对象或数组", 400)
    try:
        detail_text = json.dumps(detail, ensure_ascii=False, separators=(",", ":")) if detail is not None else ""
    except (TypeError, ValueError):
        raise APIError("detail 无法序列化", 400) from None
    if len(detail_text) > MAX_DETAIL_CHARS:
        raise APIError("detail 过长", 400)
    client_ts = raw.get("ts")
    if isinstance(client_ts, bool) or not isinstance(client_ts, (int, float)):
        client_ts = now
    return {
        "kind": kind,
        "event": event,
        "path": _clip(raw.get("path"), MAX_NAME_CHARS),
        "detail": detail_text,
        "client_ts": float(client_ts),
    }


async def record_batch(user: dict | None, visitor: str, ip: str, events: object, now: float) -> dict:
    """接收前端一批埋点事件（已由调用方开启无需额外事务；此处自行开写事务）。"""
    if not isinstance(events, list):
        raise APIError("events 需为数组", 400)
    if not events:
        return {"accepted": 0}
    if len(events) > MAX_EVENTS_PER_BATCH:
        raise APIError(f"单次上报事件数超过 {MAX_EVENTS_PER_BATCH}", 413)
    day = timeutil.day_key(now)
    subject = user["id"] if user else f"anon:{visitor}"
    username = user["username"] if user else "匿名访客"
    ip_hash = _ip_hash(ip)
    normalized = []
    for item in events:
        if not isinstance(item, dict):
            raise APIError("events 元素需为对象", 400)
        normalized.append(_normalize(item, now))
    async with write_txn():
        for row in normalized:
            await TelemetryEvent.create(
                day=day, subject=subject, username=username, visitor=visitor, ip_hash=ip_hash,
                kind=row["kind"], event=row["event"], path=row["path"], detail=row["detail"],
                client_ts=row["client_ts"], created_at=now,
            )
    return {"accepted": len(normalized)}


async def query_events(user_id: str, day: str, limit: int = 500) -> dict:
    """管理员查询某用户某天的埋点事件（按时间升序，用于还原操作过程）。"""
    if not isinstance(user_id, str) or not user_id.strip():
        raise APIError("缺少用户 ID")
    limit = max(1, min(int(limit), 2000))
    rows = await fetch(
        "SELECT id,day,subject,username,kind,event,path,detail,client_ts,created_at "
        "FROM telemetry_events WHERE subject=$1 AND day=$2 ORDER BY created_at ASC, id ASC LIMIT $3",
        user_id.strip(), day, limit)
    events = [{
        "id": str(r["id"]), "kind": r["kind"], "event": r["event"], "path": r["path"],
        "detail": r["detail"], "client_ts": timeutil.iso_time(r["client_ts"]),
        "created_at": timeutil.iso_time(r["created_at"]),
    } for r in rows]
    return {"user_id": user_id.strip(), "day": day, "count": len(events), "events": events}
