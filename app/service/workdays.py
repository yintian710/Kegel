"""工作日/节假日日历：数据来自 timor.tech，每个自然日最多拉取一次并落库 workday_calendar。

业务判定（streak、押宝、月历）一律只读本地表；无记录日期回落「周一至周五为工作日」的周末规则。
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from app.common.http_client import json_request
from app.config import Settings
from app.infrastructure.database import execute, fetch, fetch_one
from app.utils import timeutil

_SYNC_KEY = "holiday_synced_day"

# 进程内缓存：date -> bool。由每日同步后刷新；tick 触发清理过期项。
_cache: dict[date, bool] = {}
_cache_years: set[int] = set()


def _weekend_rule(d: date) -> bool:
    """无日历数据时的兜底：周一到周五为工作日。"""
    return d.weekday() < 5


def _parse_day(value: str) -> date:
    return date.fromisoformat(value)


async def is_workday(d: date) -> bool:
    if d in _cache:
        return _cache[d]
    key = d.isoformat()
    row = await fetch_one("SELECT is_workday FROM workday_calendar WHERE day=$1", key)
    value = bool(row["is_workday"]) if row else _weekend_rule(d)
    _cache[d] = value
    return value


async def previous_workday(d: date) -> date:
    cursor = d - timedelta(days=1)
    while not await is_workday(cursor):
        cursor -= timedelta(days=1)
    return cursor


async def next_workday(d: date) -> date:
    cursor = d + timedelta(days=1)
    while not await is_workday(cursor):
        cursor += timedelta(days=1)
    return cursor


async def workdays_between(start: date, end: date) -> list[date]:
    """含首尾，按工作日过滤。"""
    result: list[date] = []
    cursor = start
    while cursor <= end:
        if await is_workday(cursor):
            result.append(cursor)
        cursor += timedelta(days=1)
    return result


async def month_calendar(month: str) -> list[dict]:
    """返回某月（YYYY-MM）每一天：日期、是否工作日、节假日名称、是否今天。打卡标记由调用方补。"""
    year, mon = int(month[:4]), int(month[5:7])
    first = date(year, mon, 1)
    nxt = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    today = timeutil.day_key()
    # 一次性读出该月落库记录
    rows = await fetch("SELECT day,is_workday,note FROM workday_calendar WHERE day>=$1 AND day<$2",
                       first.isoformat(), nxt.isoformat())
    table = {row["day"]: row for row in rows}
    days: list[dict] = []
    cursor = first
    while cursor < nxt:
        key = cursor.isoformat()
        row = table.get(key)
        is_work = bool(row["is_workday"]) if row else _weekend_rule(cursor)
        note = row["note"] if row else ""
        days.append({"day": key, "weekday": cursor.isoweekday(), "is_workday": is_work,
                     "holiday_name": "" if is_work else note, "is_today": key == today})
        cursor += timedelta(days=1)
    return days


def _url_for_year(year: int) -> str:
    return f"{Settings.HOLIDAY_API_BASE}/year/{year}/"


async def _upsert_year(year: int, now: float) -> int:
    """拉取并落库整年节假日。返回写入行数。失败抛异常由上层吞掉。"""
    payload = await json_request(_url_for_year(year), timeout=10)
    holiday = payload.get("holiday") or {}
    written = 0
    for mmdd, item in holiday.items():
        day = item.get("date")
        if not day:
            continue
        # holiday=true 为法定休息日；holiday=false（补班）为工作日。
        is_work = 0 if item.get("holiday") else 1
        note = item.get("name") or ""
        await execute(
            "INSERT INTO workday_calendar(day,is_workday,note,source) VALUES ($1,$2,$3,'timor') "
            "ON CONFLICT(day) DO UPDATE SET is_workday=excluded.is_workday, note=excluded.note, source='timor'",
            day, is_work, note)
        written += 1
    _cache_years.add(year)
    return written


async def sync_holidays(force: bool = False) -> dict:
    """每个自然日最多拉取一次当年 + 下一年。返回统计。网络失败不抛错。"""
    today_key = timeutil.day_key()
    if not force:
        row = await fetch_one("SELECT value FROM checkin_settings WHERE key=$1", _SYNC_KEY)
        if row and row["value"]:
            try:
                if json.loads(row["value"]) == today_key:
                    return {"skipped": True}
            except (ValueError, TypeError):
                pass
    now = timeutil.now()
    year = date.fromisoformat(today_key).year
    result: dict = {"written": 0, "years": []}
    for y in (year, year + 1):
        try:
            result["written"] += await _upsert_year(y, now)
            result["years"].append(y)
        except Exception as exc:  # noqa: BLE001 网络/JSON 失败都不应影响业务
            result.setdefault("errors", []).append(f"{y}: {type(exc).__name__}")
    if result.get("years"):
        # 仅当至少成功拉取一年，才把「今天已同步」标记落库，避免失败后整天不再重试。
        await execute(
            "INSERT INTO checkin_settings(key,value) VALUES ($1,$2) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            _SYNC_KEY, json.dumps(today_key))
        _cache.clear()
    return result


async def ensure_holidays_loaded() -> None:
    """首次需要工作日判断时调用：若今日尚未同步，尝试同步（内部按日去重）。"""
    try:
        await sync_holidays()
    except Exception:  # noqa: BLE001
        pass
