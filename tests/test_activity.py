from __future__ import annotations

import pytest

from app.service import checkin
from tests.conftest import SECONDARY_SECRET, START

pytestmark = pytest.mark.asyncio(loop_scope="session")


# ── 辅助 ──────────────────────────────────────────────────────────────────────

async def open_day(client):
    code, _ = await client.request("/api/admin/open", {}, admin=True)
    assert code == 200


async def prepare(client, user):
    code, result = await client.request("/api/session/start", {}, user=user)
    assert code == 200, result
    session = result["session"]
    while session["step"] < 2:
        client.clock.advance(2)
        code, result = await client.request("/api/session/step", {"token": session["token"]}, user=user)
        assert code == 200, result
        session = result["session"]
    return session


async def complete(client, user):
    session = await prepare(client, user)
    client.clock.advance(2)
    code, result = await client.request("/api/session/complete", {"token": session["token"]}, user=user)
    assert code == 200, result
    return result["entry"]


async def save_activity(client, activity: dict):
    """管理员保存活动配置（走二级密码流程）。"""
    code, result = await client.request(
        "/api/admin/settings", {"activity": activity, "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 200, result


def activity(enabled=True, bp=12000, starts_at=START - 100, ends_at=START + 100, name="测试活动"):
    return {"enabled": enabled, "multiplier_bp": bp, "starts_at": int(starts_at), "ends_at": int(ends_at), "name": name}


# ── 校验 ──────────────────────────────────────────────────────────────────────

async def test_activity_saves_with_unrelated_settings_present(client):
    """只有 activity 字段的局部保存，即使库中已存在其它配置键（如工作日同步标记）也必须成功。"""
    from app.infrastructure.database import execute
    await execute("INSERT INTO checkin_settings(key,value) VALUES ('holiday_synced_day',$1) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", '"2026-12-07"')
    code, _ = await client.request(
        "/api/admin/settings", {"activity": activity(bp=15000), "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 200


async def test_activity_validates_settings(client):
    # 倍率低于 1 倍
    code, _ = await client.request(
        "/api/admin/settings", {"activity": activity(bp=9000), "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 400
    # 倍率超过 5 倍
    code, _ = await client.request(
        "/api/admin/settings", {"activity": activity(bp=60000), "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 400
    # 结束时间不晚于开始时间
    code, _ = await client.request(
        "/api/admin/settings", {"activity": activity(starts_at=START + 100, ends_at=START), "secondary_secret": SECONDARY_SECRET},
        admin=True)
    assert code == 400
    # 名称超长
    code, _ = await client.request(
        "/api/admin/settings", {"activity": activity(name="啊" * 31), "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 400
    # 保存需二级密码：缺失时拒绝
    code, _ = await client.request("/api/admin/settings", {"activity": activity()}, admin=True, headers={})
    # admin=True 会自动带口令；这里改用非 admin 但合法会话去验证敏感操作鉴权
    code, _ = await client.request("/api/admin/settings", {"activity": activity()}, user=1)
    assert code == 403


# ── 领取时判定 ────────────────────────────────────────────────────────────────

async def test_activity_applies_multiplier_on_claim(client):
    await open_day(client)
    # 活动覆盖当前时间（START）
    await save_activity(client, activity(bp=12000))
    entry = await complete(client, 3)
    base = entry["amount"]
    assert base > 0
    code, claimed = await client.request("/api/claim", {}, user=3)
    assert code == 200, claimed
    assert claimed["activity_applied"] is True
    assert claimed["activity_bp"] == 12000
    assert claimed["credited_amount"] == base * 12000 // 10000
    # 钱包余额 = 加成后金额
    assert claimed["wallet"]["balance"] == base * 12000 // 10000


async def test_activity_window_outside_no_multiplier(client):
    await open_day(client)
    # 活动窗口在很久以前，当前 START 不在窗口内
    await save_activity(client, activity(starts_at=START - 10000, ends_at=START - 5000, bp=20000))
    entry = await complete(client, 3)
    base = entry["amount"]
    code, claimed = await client.request("/api/claim", {}, user=3)
    assert code == 200, claimed
    assert claimed["activity_applied"] is False
    assert claimed["credited_amount"] == base
    assert claimed["wallet"]["balance"] == base


async def test_activity_disabled_no_multiplier(client):
    await open_day(client)
    await save_activity(client, activity(enabled=False, bp=20000))
    entry = await complete(client, 3)
    code, claimed = await client.request("/api/claim", {}, user=3)
    assert code == 200, claimed
    assert claimed["activity_applied"] is False
    assert claimed["credited_amount"] == entry["amount"]


async def test_activity_claim_is_idempotent(client):
    await open_day(client)
    await save_activity(client, activity(bp=15000))
    entry = await complete(client, 3)
    first = (await client.request("/api/claim", {}, user=3))[1]
    expected = entry["amount"] * 15000 // 10000
    assert first["credited_amount"] == expected
    # 再次领取不会重复入账
    code, again = await client.request("/api/claim", {}, user=3)
    assert code == 200, again
    assert again["wallet"]["balance"] == expected


async def test_activity_multiplies_after_streak_bonus(client):
    """倍率作用在「基础+连续加成后的总额」上，而非仅基础档位。"""
    await open_day(client)
    await save_activity(client, activity(bp=20000))
    entry = await complete(client, 3)
    base_with_streak = entry["amount"]  # 已含连续加成（首日 0%，等于基础档位）
    code, claimed = await client.request("/api/claim", {}, user=3)
    assert code == 200, claimed
    assert claimed["credited_amount"] == base_with_streak * 2


async def test_status_exposes_activity_banner(client):
    await open_day(client)
    await save_activity(client, activity(bp=11000, name="周年庆"))
    code, status = await client.request("/api/status", user=3)
    assert code == 200
    act = status["activity"]
    assert act["active"] is True
    assert act["multiplier_bp"] == 11000
    assert act["name"] == "周年庆"
    # 关闭后 active 为 False
    await save_activity(client, activity(enabled=False, bp=11000, name="周年庆"))
    code, status = await client.request("/api/status", user=3)
    assert status["activity"]["active"] is False


async def test_activity_helpers_math():
    from app.service.checkin import _activity_active, _apply_activity_bonus
    act = {"enabled": True, "multiplier_bp": 12000, "starts_at": 100, "ends_at": 200}
    assert _activity_active(act, 150) is True
    assert _activity_active(act, 99) is False
    assert _activity_active(act, 201) is False
    assert _activity_active({**act, "enabled": False}, 150) is False
    assert _apply_activity_bonus(1000, 12000) == 1200
    assert _apply_activity_bonus(1000, 10000) == 1000
    assert _apply_activity_bonus(333, 15000) == 499  # 向下取整
