from __future__ import annotations

import pytest

from app.infrastructure.database import execute, fetch_one
from app.service import catalog, credits, titles
from app.utils import timeutil
from tests.conftest import ADMIN_USER_ID

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def seed_pool():
    base = [("N-01", "N"), ("N-02", "N"), ("R-01", "R"), ("SR-01", "SR"),
            ("SSR-01", "SSR"), ("SSR-02", "SSR"), ("SSR-03", "SSR"), ("UR-01", "UR")]
    for code, rarity in base:
        await titles.admin_save({"code": code, "rarity": rarity, "weight": 1, "name": code})


async def make_product(draw_count: int, price: int, name: str) -> str:
    product = await catalog.save({"category": "TICKET", "name": name, "description": "",
                                  "points_price": price, "draw_count": draw_count, "is_active": True})
    return str(product["id"])


async def give_points(uid: int, amount: int, ref: str):
    await credits.grant_points({"id": str(uid), "username": f"user{uid}"}, amount, ref, timeutil.now())


async def give_tickets(uid: int, ticket_type: str, count: int, ref: str):
    await titles._ensure_state(str(uid))
    await titles._ticket_apply(str(uid), ticket_type, count, "admin", ref, timeutil.now())


async def give_title_copies(uid: int, code: str, count: int):
    row = await fetch_one("SELECT id FROM title_defs WHERE code=$1", code)
    for _ in range(count):
        await titles._give_title(str(uid), row["id"], timeutil.now())


async def test_purchase_ticket_with_points_and_idempotent(client):
    await seed_pool()
    product_id = await make_product(10, 475, "十连券")
    uid = 5001
    await give_points(uid, 1000, "seed-points-5001")
    body = {"product_id": product_id, "request_id": "req-purchase-5001-01"}
    code, data = await client.request("/api/titles/tickets/purchase", body, user=uid)
    assert code == 200, data
    assert data["status"] == "success"
    assert data["ticket_type"] == "ten"
    assert data["tickets"]["ten"] == 1
    assert data["wallet"]["balance"] == 525
    # 同一 request_id 重放：不重复扣分、不重复发券
    code, data = await client.request("/api/titles/tickets/purchase", body, user=uid)
    assert code == 200
    assert data["tickets"]["ten"] == 1
    assert (await client.request("/api/titles", user=uid))[1]["wallet"]["balance"] == 525


async def test_draw_consumes_ticket_and_rejects_when_short(client):
    await seed_pool()
    uid = 5002
    await give_tickets(uid, "ten", 1, "seed-ten-5002")
    code, data = await client.request("/api/titles/draw", {"ticket_type": "ten", "request_id": "req-draw-5002-0001"},
                                      user=uid)
    assert code == 200, data
    assert len(data["results"]) == 10
    assert data["tickets"]["ten"] == 0
    # 券不足
    code, message = await client.request("/api/titles/draw", {"ticket_type": "ten", "request_id": "req-draw-5002-0002"},
                                         user=uid)
    assert code == 400 and "券不足" in message
    # 单抽券也没有
    code, message = await client.request("/api/titles/draw", {"ticket_type": "single", "request_id": "req-draw-5002-0003"},
                                         user=uid)
    assert code == 400


async def test_draw_idempotent_by_request_id(client):
    await seed_pool()
    uid = 5003
    await give_tickets(uid, "single", 2, "seed-single-5003")
    body = {"ticket_type": "single", "request_id": "req-draw-5003-0001"}
    code, first = await client.request("/api/titles/draw", body, user=uid)
    assert code == 200
    code, again = await client.request("/api/titles/draw", body, user=uid)
    assert code == 200
    assert first["batch"]["id"] == again["batch"]["id"]
    assert again["tickets"]["single"] == 1  # 只扣了一张


async def test_ten_pull_sr_floor_is_deterministic(client, monkeypatch):
    await seed_pool()
    uid = 5004
    await give_tickets(uid, "ten", 1, "seed-ten-5004")
    # 让 SSR 判定不触发（>=30），其余权重选择恒取第一项（N），从而依赖 10 连保底补 SR。
    monkeypatch.setattr(titles.secrets, "randbelow", lambda n: 999 if n == 1000 else 0)
    code, data = await client.request("/api/titles/draw", {"ticket_type": "ten", "request_id": "req-floor-5004-0001"},
                                      user=uid)
    assert code == 200, data
    rarities = [item["rarity"] for item in data["results"]]
    assert rarities == ["N"] * 9 + ["SR"]


async def test_hundred_guarantees_ssr(client, monkeypatch):
    await seed_pool()
    uid = 5005
    await give_tickets(uid, "hundred", 1, "seed-hundred-5005")
    # 关闭基础 SSR 出货（>=30），其余权重恒取第一项（N），从而只能靠百连保底补 SSR。
    monkeypatch.setattr(titles.secrets, "randbelow", lambda n: 999 if n == 1000 else 0)
    code, data = await client.request("/api/titles/draw", {"ticket_type": "hundred", "request_id": "req-hundred-5005-0001"},
                                      user=uid)
    assert code == 200, data
    rarities = [item["rarity"] for item in data["results"]]
    assert len(rarities) == 100
    assert rarities[-1] == "SSR"
    assert rarities.count("SSR") == 1
    assert data["pity"] == 0


async def test_single_has_no_guarantee(client, monkeypatch):
    await seed_pool()
    uid = 5009
    await give_tickets(uid, "single", 1, "seed-single-5009")
    monkeypatch.setattr(titles.secrets, "randbelow", lambda n: 999 if n == 1000 else 0)
    code, data = await client.request("/api/titles/draw", {"ticket_type": "single", "request_id": "req-single-5009-0001"},
                                      user=uid)
    assert code == 200, data
    assert data["results"][0]["rarity"] in ("N", "R", "SR")
    assert data["pity"] == 0


async def test_smelt_random_upgrades_and_consumes(client):
    await seed_pool()
    uid = 5006
    await give_title_copies(uid, "N-01", 3)
    n_id = (await fetch_one("SELECT id FROM title_defs WHERE code='N-01'"))["id"]
    code, data = await client.request("/api/titles/smelt", {
        "mode": "random", "input_rarity": "N", "materials": [{"title_id": str(n_id), "count": 3}],
        "request_id": "req-smelt-5006-01"}, user=uid)
    assert code == 200, data
    assert data["output"]["rarity"] == "R"
    row = await fetch_one("SELECT copies FROM user_titles WHERE user_id=$1 AND title_id=$2", str(uid), n_id)
    assert row is None  # 熔炼到 0 删除


async def test_ur_craft_consumes_and_blocks_duplicate(client):
    await seed_pool()
    await titles.set_config("ur_recipes", [
        {"id": "r1", "output_code": "UR-01", "materials": ["SSR-01", "SSR-02", "SSR-03"]}])
    uid = 5007
    for code in ("SSR-01", "SSR-02", "SSR-03"):
        await give_title_copies(uid, code, 1)
    ids = {code: (await fetch_one("SELECT id FROM title_defs WHERE code=$1", code))["id"]
           for code in ("SSR-01", "SSR-02", "SSR-03")}
    materials = [{"title_id": str(ids[c]), "count": 1} for c in ("SSR-01", "SSR-02", "SSR-03")]
    code, data = await client.request("/api/titles/craft", {
        "recipe_id": "r1", "materials": materials, "request_id": "req-ur-5007-0001"}, user=uid)
    assert code == 200, data
    assert data["output"]["rarity"] == "UR"
    ur_id = (await fetch_one("SELECT id FROM title_defs WHERE code='UR-01'"))["id"]
    assert await fetch_one("SELECT 1 FROM user_titles WHERE user_id=$1 AND title_id=$2", str(uid), ur_id)
    # 再合成同一个 UR：409 且不扣材料（材料已不足也会先命中已拥有判断）
    code, message = await client.request("/api/titles/craft", {
        "recipe_id": "r1", "materials": materials, "request_id": "req-ur-5007-0002"}, user=uid)
    assert code == 409


async def test_checkin_grants_configured_tickets_and_is_idempotent(client):
    await seed_pool()
    uid = 6001
    code, _ = await client.request("/api/admin/settings", {
        "ticket_reward_tiers": [{"through": 10, "ticket_type": "ten", "count": 1}]}, admin=True)
    assert code == 200
    assert (await client.request("/api/admin/open", {}, admin=True))[0] == 200
    # 完成打卡
    code, started = await client.request("/api/session/start", {}, user=uid)
    assert code == 200, started
    session = started["session"]
    while session["step"] < 2:
        client.clock.advance(2)
        code, stepped = await client.request("/api/session/step", {"token": session["token"]}, user=uid)
        assert code == 200, stepped
        session = stepped["session"]
    client.clock.advance(2)
    code, done = await client.request("/api/session/complete", {"token": session["token"]}, user=uid)
    assert code == 200, done
    # 完成打卡本身不预发券
    tickets = (await client.request("/api/titles", user=uid))[1]["tickets"]
    assert tickets["ten"] == 0
    # 点击领取后与积分一起发放
    assert (await client.request("/api/claim", {}, user=uid))[0] == 200
    tickets = (await client.request("/api/titles", user=uid))[1]["tickets"]
    assert tickets["ten"] == 1
    # 重复发券（同一天）幂等
    today = timeutil.day_key(client.clock.value)
    await titles.grant_checkin_tickets(str(uid), 1, today, client.clock.value)
    tickets = (await client.request("/api/titles", user=uid))[1]["tickets"]
    assert tickets["ten"] == 1


async def test_equip_requires_ownership(client):
    await seed_pool()
    uid = 5008
    code, message = await client.request("/api/titles/equip", {"title_id": "1"}, user=uid)
    assert code == 409
    await give_title_copies(uid, "N-01", 1)
    n_id = (await fetch_one("SELECT id FROM title_defs WHERE code='N-01'"))["id"]
    code, data = await client.request("/api/titles/equip", {"title_id": str(n_id)}, user=uid)
    assert code == 200 and data["equipped_title_id"] == str(n_id)


async def test_owned_cards_do_not_affect_draw(client, monkeypatch):
    """已拥有的卡不改变抽卡：仍可能再次抽到，记为重复副本。"""
    await seed_pool()
    uid = 5010
    await give_title_copies(uid, "SR-01", 1)
    await give_tickets(uid, "single", 1, "seed-single-5010")
    sr_id = (await fetch_one("SELECT id FROM title_defs WHERE code='SR-01'"))["id"]

    def fake(n):
        if n == 1000:
            return 999  # 不触发 SSR
        if n == 97:
            return 96   # 在 N/R/SR 权重中命中 SR
        return 0        # 其余权重选择取第一项

    monkeypatch.setattr(titles.secrets, "randbelow", fake)
    code, data = await client.request("/api/titles/draw", {"ticket_type": "single", "request_id": "req-owned-5010-0001"},
                                      user=uid)
    assert code == 200, data
    result = data["results"][0]
    assert result["rarity"] == "SR"
    assert result["title_id"] == str(sr_id)   # 已拥有的卡照样会被抽到
    assert result["is_new"] is False          # 记为重复副本
    row = await fetch_one("SELECT copies FROM user_titles WHERE user_id=$1 AND title_id=$2", str(uid), sr_id)
    assert row["copies"] == 2


async def _own(uid: int, code_counts: dict[str, int]) -> None:
    """给用户直接发放称号副本（走 grants，不经过抽卡）。"""
    await execute("INSERT INTO points_wallets(user_id,username,balance) VALUES ($1,$2,0) "
                  "ON CONFLICT(user_id) DO NOTHING", str(uid), f"user{uid}")
    for code, count in code_counts.items():
        await give_title_copies(uid, code, count)


async def test_title_leaderboard_ranks_by_rarity_then_kinds_then_total(client):
    await seed_pool()
    await _own(1, {"N-01": 5})                                   # 只有 N
    await _own(2, {"R-01": 1, "N-01": 9})                        # 只有 R
    await _own(3, {"SR-01": 1})                                  # 只有 SR
    await _own(4, {"SSR-01": 1})                                 # 1 种 SSR
    await _own(5, {"SSR-01": 3})                                 # 1 种 SSR，副本更多 → 排在 4 前
    await _own(6, {"SSR-01": 1, "SSR-02": 1})                    # 2 种 SSR → 排在 5 前
    await _own(7, {"UR-01": 1})                                  # 有 UR
    await _own(8, {"UR-01": 2})                                  # 同 1 种 UR，副本更多 → 第 1

    code, board = await client.request("/api/titles/leaderboard", user=3)
    assert code == 200
    assert [(row["username"], row["rank"]) for row in board["items"]] == [
        ("user8", 1), ("user7", 2), ("user6", 3), ("user5", 4), ("user4", 5),
        ("user3", 6), ("user2", 7), ("user1", 8)]
    assert board["total_users"] == 8
    assert board["me"] == {"rank": 6, "best_rarity": "SR", "title_kinds": 1, "title_total": 1}
    first = board["items"][0]
    assert first["best_rarity"] == "UR" and first["title_kinds"] == 1 and first["title_total"] == 2
    assert first["by_rarity"]["UR"] == {"kinds": 1, "total": 2}
    assert first["by_rarity"]["SSR"] == {"kinds": 0, "total": 0}


async def test_title_leaderboard_no_ur_always_after_ur(client):
    await seed_pool()
    await _own(1, {"N-01": 1, "N-02": 1, "R-01": 1, "SR-01": 1, "SSR-01": 1})  # 各等级都有，无 UR
    await _own(2, {"UR-01": 1, "N-01": 1})                                     # 有 UR
    code, board = await client.request("/api/titles/leaderboard")
    assert [row["username"] for row in board["items"]] == ["user2", "user1"]
    assert board["items"][1]["best_rarity"] == "SSR"
    assert board["me"] is None


async def test_title_leaderboard_tie_break_and_limit(client):
    await seed_pool()
    for uid in (11, 12, 13):
        await _own(uid, {"N-01": 2})                             # 完全并列
    code, board = await client.request("/api/titles/leaderboard")
    assert [row["username"] for row in board["items"]] == ["user11", "user12", "user13"]
    assert [row["rank"] for row in board["items"]] == [1, 2, 3]
    small = await titles.title_leaderboard(None, limit=2)
    assert len(small["items"]) == 2 and small["total_users"] == 3
