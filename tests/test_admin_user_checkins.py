from __future__ import annotations

import pytest

from app.infrastructure.database import execute
from app.utils.snowflake import next_id
from tests.conftest import ADMIN_USER_ID, START

pytestmark = pytest.mark.asyncio(loop_scope="session")

UID = 1234567


async def _seed():
    # 两条打卡：day1 有三次打点 + 积分赠礼 + 抽卡券赠礼；day2 无打点、未领取。
    await execute(
        "INSERT INTO entries(day,user_id,username,rank,amount,completed_at,reward_status,claimed_at,flow_id) "
        "VALUES ('2026-10-27',$1,'alice',3,1000,$2,'credited',$2,'flow-a'),"
        "('2026-10-26',$1,'alice',8,500,$3,'unclaimed',NULL,'flow-b')",
        str(UID), START, START - 86400)
    for group, offset in ((1, 0.0), (2, 16.0), (3, 37.0)):
        await execute(
            "INSERT INTO practice_triggers(id,day,user_id,username,flow_id,group_no,min_seconds,created_at) "
            "VALUES ($1,'2026-10-27',$2,'alice','flow-a',$3,8,$4)",
            next_id(), str(UID), group, START + offset)
    await execute(
        "INSERT INTO title_ticket_ledger(id,user_id,ticket_type,delta,reason,reference,balance_after,created_at) "
        "VALUES ($1,$2,'ten',1,'checkin','checkin:2026-10-27',1,$3)", next_id(), str(UID), START)
    # 兑换：LDC 成功一笔 5.00、模拟一笔 3.50；抽卡券成功 2 单共 30 抽
    await execute(
        "INSERT INTO shop_products(id,category,name,points_price,ldc_amount,is_active) "
        "VALUES (1,'LDC','LDC5',1000,'5.00',1),(2,'TICKET','十连',3000,'0.00',1)")
    await execute(
        "INSERT INTO shop_purchases(order_no,product_id,category,product_name,user_id,username,points_cost,"
        "ldc_amount,status,created_at,day,draw_count) VALUES "
        "('o1',1,'LDC','LDC5',$1,'alice',1000,'5.00','success',$2,'2026-10-27',0),"
        "('o2',1,'LDC','LDC5',$1,'alice',1000,'3.50','simulated',$2,'2026-10-27',0),"
        "('o3',1,'LDC','LDC5',$1,'alice',1000,'9.00','failed',$2,'2026-10-27',0),"
        "('o4',2,'TICKET','十连',$1,'alice',3000,'0.00','success',$2,'2026-10-27',10),"
        "('o5',2,'TICKET','十连',$1,'alice',3000,'0.00','success',$2,'2026-10-27',20)",
        str(UID), START)


async def test_checkins_requires_admin(client):
    assert (await client.request(f"/api/admin/users/{UID}/checkins"))[0] == 401


async def test_checkins_detail(client):
    await _seed()
    code, data = await client.request(f"/api/admin/users/{UID}/checkins", admin=True)
    assert code == 200, data
    assert data["user"]["username"] == "alice"
    s = data["summary"]
    assert s["checkin_days"] == 2
    assert s["points_earned"] == 1000          # 只有 credited 计入
    assert s["ldc_total"] == "8.50"            # success 5.00 + simulated 3.50，failed 不计
    assert s["ldc_count"] == 2
    assert s["ticket_orders"] == 2 and s["ticket_draws"] == 30
    assert s["tickets_from_checkin"]["ten"] == 1

    days = {d["day"]: d for d in data["days"]}
    d1 = days["2026-10-27"]
    assert d1["rank"] == 3 and d1["reward_status"] == "credited"
    assert d1["step_count"] == 3 and len(d1["steps"]) == 3
    assert d1["gifts"][0]["type"] == "ten" and d1["gifts"][0]["count"] == 1
    d2 = days["2026-10-26"]
    assert d2["step_count"] == 0 and d2["steps"] == [] and d2["gifts"] == []
    assert d2["reward_status"] == "unclaimed"


async def test_checkins_empty_and_bad_id(client):
    code, data = await client.request("/api/admin/users/9999999/checkins", admin=True)
    assert code == 200 and data["days"] == [] and data["summary"]["checkin_days"] == 0
    assert (await client.request("/api/admin/users/abc/checkins", admin=True))[0] == 400
