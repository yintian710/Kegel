from __future__ import annotations

import pytest

from app.service import telemetry


@pytest.mark.asyncio(loop_scope="session")
async def test_report_and_query_admin(client, clock):
    # 匿名访客上报一批事件
    body = {"events": [
        {"kind": "enter", "event": "site_enter", "detail": {"referrer": "https://x"}, "ts": clock.value * 1000},
        {"kind": "pointer", "event": "pointer_move", "detail": {"x": 10, "y": 20}},
        {"kind": "action", "event": "checkin_start", "path": "/"},
        {"kind": "visibility", "event": "hidden"},
    ]}
    code, data = await client.request("/api/telemetry/events", body)
    assert code == 200
    assert data["accepted"] == 4

    # 登录用户上报，可用管理员接口按 user_id+day 查询
    code, data = await client.request("/api/telemetry/events", {"events": [
        {"kind": "action", "event": "checkin_complete", "path": "/", "detail": {"step": 3}},
    ]}, user=5001)
    assert code == 200 and data["accepted"] == 1

    day = "2026-10-26"  # START 对应的 day
    code, data = await client.request(f"/api/admin/telemetry?user_id=5001&day={day}", admin=True)
    assert code == 200
    assert data["count"] == 1
    assert data["events"][0]["event"] == "checkin_complete"
    assert data["events"][0]["detail"] == '{"step":3}'


@pytest.mark.asyncio(loop_scope="session")
async def test_rejects_bad_payload(client):
    code, msg = await client.request("/api/telemetry/events", {"events": []})
    assert code == 200  # 空批直接接受 0 条
    code, msg = await client.request("/api/telemetry/events", {"events": [{"kind": "bogus", "event": "x"}]})
    assert code == 400
    code, msg = await client.request("/api/telemetry/events", {"events": [{"kind": "action"}]})
    assert code == 400
    # detail 需为对象/数组
    code, msg = await client.request("/api/telemetry/events", {"events": [{"kind": "action", "event": "x", "detail": "str"}]})
    assert code == 400
    # 超过单批上限
    code, msg = await client.request("/api/telemetry/events", {"events": [{"kind": "action", "event": "x"}] * 201})
    assert code == 413


@pytest.mark.asyncio(loop_scope="session")
async def test_detail_length_limit(client):
    big = {"k": "a" * 3000}
    code, msg = await client.request("/api/telemetry/events", {"events": [{"kind": "action", "event": "x", "detail": big}]})
    assert code == 400


@pytest.mark.asyncio(loop_scope="session")
async def test_admin_query_requires_admin(client):
    code, msg = await client.request("/api/admin/telemetry?user_id=5001")
    assert code in (401, 403)
