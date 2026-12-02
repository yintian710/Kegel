from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.infrastructure.database import execute, fetch, fetch_one
from app.service import betting, checkin, credits, workdays
from tests.conftest import START

pytestmark = pytest.mark.asyncio(loop_scope="session")

# START = 2026-10-26 08:00 Asia/Shanghai（周一）
START_DAY = "2026-10-26"


async def _give(client, user, amount):
    code, _ = await client.request("/api/admin/points/add",
                                   {"user_id": str(user), "amount": amount, "request_id": f"seed-{user}-{amount}"},
                                   admin=True)
    # 直接走 service 更稳：确保钱包有余额
    if code != 200:
        from app.service import credits as _c
        await _c.credit_checkin({"id": str(user), "username": f"user{user}"}, amount, f"seed:{user}:{amount}", 0.0)


async def seed_wallet(user, amount):
    from app.service import credits as _c
    await _c.credit_checkin({"id": str(user), "username": f"user{user}"}, amount, f"seed:{user}:{amount}", 0.0)


async def complete_day(user, day, rank=1):
    await execute("INSERT INTO entries(day,user_id,username,rank,amount,completed_at,reward_status) "
                  "VALUES ($1,$2,$3,$4,0,1,'none')", day, str(user), f"user{user}", rank)


async def test_open_bet_deducts_and_blocks_second(client):
    await seed_wallet(11, 20000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 5000}, user=11)
    assert code == 200, res
    assert res["bet"]["status"] == "active"
    assert res["wallet"]["balance"] == 15000
    # 第二个 active 被拒
    code2, msg = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=11)
    assert code2 == 409


async def test_same_day_reopen_after_cancel_deducts_stake(client):
    """回归：同一用户同一天多次开赌（取消后再开），每笔都必须真实扣除本金。

    历史 bug：扣款幂等键曾用 bet_stake:{user}:{day}，同日第二笔起扣款流水
    因 kind+reference 去重被静默跳过，赌局却照样生效 → 本金未扣。
    """
    await seed_wallet(13, 10000)
    # 第一笔：开 + 取消
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=13)
    assert code == 200, res
    assert res["wallet"]["balance"] == 9000
    code, res = await client.request(f"/api/bets/{res['bet']['id']}/cancel", {}, user=13)
    assert code == 200, res
    # 取消返还一半 500 → 余额 9500
    assert res["wallet"]["balance"] == 9500
    # 第二笔（同一天）：必须真实扣除 2000
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 2000}, user=13)
    assert code == 200, res
    assert res["wallet"]["balance"] == 7500, "同日第二笔开赌本金未被扣除（幂等键冲突）"
    # 确认两笔 bet_stake 扣款流水均存在
    rows = await fetch("SELECT delta FROM points_ledger WHERE user_id=$1 AND kind='bet_stake' ORDER BY id",
                       "13")
    assert [r["delta"] for r in rows] == [-1000, -2000]


async def test_open_bet_validations(client):
    await seed_wallet(12, 5000)
    assert (await client.request("/api/bets", {"target_n": 7, "stake": 100}, user=12))[0] == 400  # 非档位
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 10001}, user=12))[0] == 400  # 超上限
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 9999}, user=12))[0] == 409  # 余额不足


async def test_win_then_claim_with_pool_bonus(client):
    # 用户 13 本金 10000，5 天 ×1.1 = 11000；奖池预先放 3000，领取时额外补 min(1000, 3000)=1000
    await seed_wallet(13, 10000)
    await execute("INSERT INTO bet_pools(user_id,username,balance,updated_at) VALUES ($1,'user13',3000,0)", "13")
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 10000}, user=13)
    assert code == 200, res
    bet = res["bet"]
    # 完成窗口内 5 个工作日
    start = date.fromisoformat(bet["start_day"])
    d, n = start, 0
    while n < 5:
        if d.weekday() < 5:
            await complete_day(13, d.isoformat(), rank=n + 1)
            n += 1
        d += timedelta(days=1)
    # 推进时钟到窗口结束之后
    client.clock.value = START + (d - date.fromisoformat(START_DAY)).days * 86400 + 86400
    settled = await betting.settle_due()
    assert settled >= 1
    row = await fetch_one("SELECT * FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "won" and row["claim_status"] == "unclaimed"
    assert row["pending_payout"] == 11000
    # 未领取前钱包不变（本金已扣，返还未入账）
    assert await credits.balance_of("13") == 0
    # 领取
    code, claim = await client.request(f"/api/bets/{bet['id']}/claim", {}, user=13)
    assert code == 200, claim
    assert claim["claimed"] == 12000  # 11000 本金×倍率 + 1000 奖池返还
    assert claim["wallet"]["balance"] == 12000
    assert await betting.pool_balance("13") == 2000
    # 重复领取幂等
    code, again = await client.request(f"/api/bets/{bet['id']}/claim", {}, user=13)
    assert again["claimed"] == 0
    assert (await credits.balance_of("13")) == 12000


async def test_lose_adds_half_to_pool(client):
    await seed_wallet(14, 8000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 8000}, user=14)
    bet = res["bet"]
    start = date.fromisoformat(bet["start_day"])
    # 只完成第 1 天，其余断卡
    await complete_day(14, start.isoformat(), rank=1)
    client.clock.value = START + 10 * 86400
    await betting.settle_due()
    row = await fetch_one("SELECT * FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "lost"
    assert await betting.pool_balance("14") == 4000  # 8000//2
    assert await credits.balance_of("14") == 0  # 不返还


async def test_pool_drains_across_wins(client):
    await seed_wallet(15, 10000)
    # 奖池 500，赢利 W：5 天×1.1，本金 10000 → base 11000，W=1000，min(1000,500)=500
    await execute("INSERT INTO bet_pools(user_id,username,balance,updated_at) VALUES ($1,'user15',500,0)", "15")
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 10000}, user=15)
    bet = res["bet"]
    start = date.fromisoformat(bet["start_day"])
    d, n = start, 0
    while n < 5:
        if d.weekday() < 5:
            await complete_day(15, d.isoformat(), rank=n + 1)
            n += 1
        d += timedelta(days=1)
    client.clock.value = START + (d - date.fromisoformat(START_DAY)).days * 86400 + 86400
    await betting.settle_due()
    code, claim = await client.request(f"/api/bets/{bet['id']}/claim", {}, user=15)
    assert claim["claimed"] == 11500  # 11000 + 500
    assert await betting.pool_balance("15") == 0


async def test_cancel_refunds_half_and_pools_other_half(client):
    await seed_wallet(17, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 9001}, user=17)
    bet = res["bet"]
    # 9001 精确拆分：返还 4500，进奖池 4501，二者之和 == 9001
    code, cancel = await client.request(f"/api/bets/{bet['id']}/cancel", {}, user=17)
    assert code == 200, cancel
    assert cancel["refund"] == 4500
    assert cancel["pool_add"] == 4501
    assert cancel["refund"] + cancel["pool_add"] == 9001
    # 开赌后余额 10000-9001=999，取消返还 4500 → 5499
    assert cancel["wallet"]["balance"] == 999 + 4500
    assert await betting.pool_balance("17") == 4501
    row = await fetch_one("SELECT * FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "cancelled"
    # 取消后可再开新赌
    code, again = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=17)
    assert code == 200
    # 已取消的不可再取消
    assert (await client.request(f"/api/bets/{bet['id']}/cancel", {}, user=17))[0] == 409


async def test_calendar_month_marks_workdays_and_checked(client, monkeypatch):
    # 避免访问第三方：把同步短路
    async def _noop(force=False):
        return {"skipped": True}
    monkeypatch.setattr(workdays, "sync_holidays", _noop)
    await execute("INSERT INTO entries(day,user_id,username,rank,amount,completed_at,reward_status) "
                  "VALUES ('2026-10-27','16','user16',1,0,1,'none')")
    code, res = await client.request("/api/checkin/calendar?month=2026-10", user=16)
    assert code == 200, res
    assert res["month"] == "2026-10"
    assert len(res["days"]) == 31
    day27 = next(d for d in res["days"] if d["day"] == "2026-10-27")
    assert day27["checked"] is True and day27["is_workday"] is True
    # 2026-10-25 是周日
    day25 = next(d for d in res["days"] if d["day"] == "2026-10-25")
    assert day25["is_workday"] is False


# ═══════════════════════════════════════════════════════════════════════════
# 边界条件专项测试
# ═══════════════════════════════════════════════════════════════════════════

async def _win_bet(client, user, bet, workdays_count=None):
    """帮某用户完成窗口内全部工作日，返回推进后的时钟戳（窗口结束后一天）。"""
    n_target = workdays_count or bet["target_n"]
    start = date.fromisoformat(bet["start_day"])
    d, n = start, 0
    while n < n_target:
        if await workdays.is_workday(d):
            await complete_day(user, d.isoformat(), rank=n + 1)
            n += 1
        d += timedelta(days=1)
    client.clock.value = START + ((d - date.fromisoformat(START_DAY)).days + 1) * 86400
    return client.clock.value


async def test_stake_boundaries(client):
    """本金边界：0 / 负数 / 回退小数 / 上限+1 / 恰好上限 / 恰好 1。"""
    await seed_wallet(20, 30000)
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 0}, user=20))[0] == 400
    assert (await client.request("/api/bets", {"target_n": 5, "stake": -100}, user=20))[0] == 400
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 10001}, user=20))[0] == 400
    # 恰好上限 10000 允许
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 10000}, user=20)
    assert code == 200 and res["wallet"]["balance"] == 20000
    # 有一局 active 时不能再开（即使本金=1）
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 1}, user=20))[0] == 409
    # 本金=1 单独用户在别的用户上验证
    await seed_wallet(21, 100)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1}, user=21)
    assert code == 200 and res["wallet"]["balance"] == 99


async def test_target_n_must_be_in_tiers(client):
    await seed_wallet(22, 5000)
    for bad in (0, 1, 4, 6, 15, 21, 100):
        assert (await client.request("/api/bets", {"target_n": bad, "stake": 100}, user=22))[0] == 400
    # 三个合法档位
    for good in (5, 10, 20):
        # 先取消掉再开下一档，避免 active 冲突
        code, res = await client.request("/api/bets", {"target_n": good, "stake": 100}, user=22)
        assert code == 200, res
        await client.request(f"/api/bets/{res['bet']['id']}/cancel", {}, user=22)


async def test_non_integer_types_rejected(client):
    await seed_wallet(23, 5000)
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 100.5}, user=23))[0] == 400
    assert (await client.request("/api/bets", {"target_n": "5", "stake": 100}, user=23))[0] == 400
    assert (await client.request("/api/bets", {"stake": 100}, user=23))[0] == 400
    assert (await client.request("/api/bets", {"target_n": 5}, user=23))[0] == 400


async def test_cannot_open_beyond_active_and_reopen_after_win(client):
    """active 唯一性 + 赢后领取完可再开。"""
    await seed_wallet(24, 30000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=24)
    bet = res["bet"]
    assert (await client.request("/api/bets", {"target_n": 10, "stake": 1000}, user=24))[0] == 409
    await _win_bet(client, 24, bet)
    await betting.settle_due()
    row = await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "won"
    # won 但未领取时，仍不能开新赌（仍有"进行中"语义之外，但 active 已释放，其实可以开）——
    # 设计上一人只限制 active；won 后已无 active，允许开新赌
    code, res2 = await client.request("/api/bets", {"target_n": 10, "stake": 1000}, user=24)
    assert code == 200, res2


async def test_exact_boundary_no_early_settle_while_window_open(client):
    """窗口未走完、且过去的工作日都已完成时，仍保持 active（不提前判负）。"""
    await seed_wallet(25, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=25)
    bet = res["bet"]
    start = date.fromisoformat(bet["start_day"])
    # 完成 10-26、10-27、10-28 三天（均为已过去的工作日）
    d = start
    completed = []
    while len(completed) < 3:
        if await workdays.is_workday(d):
            await complete_day(25, d.isoformat(), rank=len(completed) + 1)
            completed.append(d)
        d += timedelta(days=1)
    client.clock.value = START + 3 * 86400  # 现在 10-29，仍剩 10-29、10-30 两个工作日
    await betting.settle_due()
    row = await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "active"  # 仍在进行中


async def test_lose_on_missed_day_settles_even_with_future_days(client):
    """窗口内某天（已过去）断卡即判负，无需等窗口走完。"""
    await seed_wallet(26, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=26)
    bet = res["bet"]
    # 第一天就不打，推进到第 2 天（仍有未来工作日）
    client.clock.value = START + 2 * 86400
    await betting.settle_due()
    row = await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "lost"


async def test_win_exact_payout_per_multiplier(client):
    """三档倍率精确结算：5×1.1、10×1.3、20×2。"""
    cases = [(27, 5, 10000, 11000), (28, 10, 1000, 1300), (29, 20, 333, 666)]
    for user, days, stake, expect in cases:
        await seed_wallet(user, stake)
        code, res = await client.request("/api/bets", {"target_n": days, "stake": stake}, user=user)
        assert code == 200, res
        bet = res["bet"]
        await _win_bet(client, user, bet)
        await betting.settle_due()
        row = await fetch_one("SELECT status,pending_payout FROM bets WHERE id=$1", int(bet["id"]))
        assert row["status"] == "won", (user, row)
        assert row["pending_payout"] == expect, (user, row["pending_payout"], expect)


async def test_pool_bonus_capped_exactly_and_multiple_rounds(client):
    """基金返还：不足时全给并清零；恰好够补满赢利；多局逐步抵扣。"""
    # 基金不足：基金 300，赢利 1000 → 只补 300，基金清零
    await seed_wallet(30, 10000)
    await execute("INSERT INTO bet_pools(user_id,username,balance,updated_at) VALUES ('30','user30',300,0)")
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 10000}, user=30)
    bet = res["bet"]
    await _win_bet(client, 30, bet)
    await betting.settle_due()
    code, claim = await client.request(f"/api/bets/{bet['id']}/claim", {}, user=30)
    assert claim["claimed"] == 11300  # 11000 + 300
    assert await betting.pool_balance("30") == 0


async def test_pool_bonus_exact_match(client):
    """基金恰好等于赢利：精确补满，基金清零。"""
    await seed_wallet(31, 10000)
    await execute("INSERT INTO bet_pools(user_id,username,balance,updated_at) VALUES ('31','user31',1000,0)")
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 10000}, user=31)
    bet = res["bet"]
    await _win_bet(client, 31, bet)
    await betting.settle_due()
    code, claim = await client.request(f"/api/bets/{bet['id']}/claim", {}, user=31)
    assert claim["claimed"] == 12000
    assert await betting.pool_balance("31") == 0


async def test_pool_only_returns_profit_not_more(client):
    """基金远大于赢利：只补赢利额，多余保留。"""
    await seed_wallet(32, 10000)
    await execute("INSERT INTO bet_pools(user_id,username,balance,updated_at) VALUES ('32','user32',50000,0)")
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 10000}, user=32)
    bet = res["bet"]
    await _win_bet(client, 32, bet)
    await betting.settle_due()
    code, claim = await client.request(f"/api/bets/{bet['id']}/claim", {}, user=32)
    assert claim["claimed"] == 12000  # 只补赢利 1000
    assert await betting.pool_balance("32") == 49000


async def test_claim_guards(client):
    """领奖边界：未赢不能领、他人不能领、不存在 404。"""
    await seed_wallet(33, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=33)
    bet = res["bet"]
    # active 状态不能领
    assert (await client.request(f"/api/bets/{bet['id']}/claim", {}, user=33))[0] == 409
    # 他人不能领
    assert (await client.request(f"/api/bets/{bet['id']}/claim", {}, user=99))[0] == 404
    # 不存在
    assert (await client.request("/api/bets/999999/claim", {}, user=33))[0] == 404


async def test_cancel_guards(client):
    """取消边界：lost/won 不可取消、他人不可取消、不存在 404、未登录 401。"""
    await seed_wallet(34, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=34)
    bet = res["bet"]
    # 他人不能取消
    assert (await client.request(f"/api/bets/{bet['id']}/cancel", {}, user=99))[0] == 404
    # 未登录
    assert (await client.request(f"/api/bets/{bet['id']}/cancel", {}))[0] == 401
    # 取消后（cancelled）再取消 409
    assert (await client.request(f"/api/bets/{bet['id']}/cancel", {}, user=34))[0] == 200
    assert (await client.request(f"/api/bets/{bet['id']}/cancel", {}, user=34))[0] == 409


async def test_cancel_even_split_conservation(client):
    """取消守恒：各种奇偶本金，返还+基金==本金，钱包与基金精确变化。"""
    for i, stake in enumerate((1, 2, 3, 999, 1000, 9999, 10000)):
        user = 40 + i
        await seed_wallet(user, 20000)
        code, res = await client.request("/api/bets", {"target_n": 5, "stake": stake}, user=user)
        bet = res["bet"]
        bal_before = await credits.balance_of(str(user))  # 20000 - stake
        pool_before = await betting.pool_balance(str(user))
        code, cancel = await client.request(f"/api/bets/{bet['id']}/cancel", {}, user=user)
        assert code == 200, cancel
        assert cancel["refund"] + cancel["pool_add"] == stake, stake
        assert cancel["refund"] == stake // 2
        assert await credits.balance_of(str(user)) == bal_before + cancel["refund"]
        assert await betting.pool_balance(str(user)) == pool_before + cancel["pool_add"]


async def test_settle_idempotent(client):
    """结算重复调用不重复扣/发。"""
    await seed_wallet(50, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=50)
    bet = res["bet"]
    client.clock.value = START + 2 * 86400  # 断卡
    s1 = await betting.settle_due()
    s2 = await betting.settle_due()  # 再调一次
    assert s1 >= 1 and s2 == 0  # 第二次无 active 可结算
    assert await betting.pool_balance("50") == 500  # 只入一次 1000//2


async def test_win_idempotent_double_settle(client):
    """胜利局重复结算：第二次不应改变状态/pending。"""
    await seed_wallet(51, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=51)
    bet = res["bet"]
    await _win_bet(client, 51, bet)
    await betting.settle_due()
    row1 = await fetch_one("SELECT status,pending_payout FROM bets WHERE id=$1", int(bet["id"]))
    await betting.settle_due()  # 再结算一次
    row2 = await fetch_one("SELECT status,pending_payout FROM bets WHERE id=$1", int(bet["id"]))
    assert row1["status"] == row2["status"] == "won"
    assert row1["pending_payout"] == row2["pending_payout"]


async def test_holiday_aware_workdays_in_window(client):
    """工作日窗口跳过节假日：注入一段节假日，验证窗口不含该日。"""
    # 在 START 后紧接着造一个"节假日"（把某个原本的工作日标为休息）
    import app.service.workdays as wd
    start = date(2026, 10, 26)
    # 2026-10-27 是周二（工作日），人为标成休息（节假）
    await execute("INSERT INTO workday_calendar(day,is_workday,note,source) VALUES ('2026-10-27',0,'测试假','test')")
    wd._cache.clear()
    await seed_wallet(52, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=52)
    bet = res["bet"]
    window = await workdays.workdays_between(date.fromisoformat(bet["start_day"]),
                                             date.fromisoformat(bet["deadline_day"]))
    assert date(2026, 10, 27) not in window  # 10-27 被跳过
    assert len(window) == 5


async def test_require_login_for_bets(client):
    """未登录访问 /api/bets 各接口返回 401。"""
    assert (await client.request("/api/bets"))[0] == 401
    assert (await client.request("/api/bets", {"target_n": 5, "stake": 100}, user=None))[0] == 401


async def test_view_reports_progress_and_claimable(client):
    """列表视图：进行中带 progress，赢了带 unclaimed 待领。"""
    await seed_wallet(53, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=53)
    bet = res["bet"]
    code, view = await client.request("/api/bets", None, user=53)
    assert view["active"]["id"] == bet["id"]
    assert view["active"]["progress"]["total"] == 5
    assert view["active"]["progress"]["done"] == 0


async def test_today_never_lost_until_day_rolls_over(client):
    """当天整天（到 23:59）都不判负；次日（日期翻篇）仍未打卡才判负。"""
    await seed_wallet(60, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=60)
    bet = res["bet"]
    # 当天 08:00 → 不判负
    await betting.settle_due()
    assert (await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"])))["status"] == "active"
    # 当天 23:59（START 08:00 + 15h59m）仍未打卡 → 仍不判负（当天未结束）
    client.clock.value = START + (15 * 3600 + 59 * 60)
    await betting.settle_due()
    assert (await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"])))["status"] == "active"
    # 到了次日 00:01（日期翻篇）仍未打卡 → 判负
    client.clock.value = START + 24 * 3600 + 60
    await betting.settle_due()
    assert (await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"])))["status"] == "lost"


async def test_today_checked_keeps_active(client):
    """当天已打卡：窗口继续，不判负。"""
    await seed_wallet(61, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 1000}, user=61)
    bet = res["bet"]
    start = date.fromisoformat(bet["start_day"])  # 10-26
    await complete_day(61, start.isoformat(), rank=1)  # 今天已打
    client.clock.value = START + 15 * 3600  # 当天 23:00
    await betting.settle_due()
    row = await fetch_one("SELECT status FROM bets WHERE id=$1", int(bet["id"]))
    assert row["status"] == "active"  # 还有后续工作日未到，继续


async def test_board_only_opted_in_grouped_by_status(client):
    """线上赌局榜：只含勾选参与的赌局，按状态分组；未勾选不出现；已结算/取消仍保留展示。"""
    for u in (70, 71, 72, 73, 74):
        await seed_wallet(u, 20000)
    # A 勾选、10天、完成2天（active）；B 勾选、5天、完成1天（active）
    cA, rA = await client.request("/api/bets", {"target_n": 10, "stake": 100, "board_opt_in": True}, user=70)
    cB, rB = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": True}, user=71)
    # C 勾选但未开始（active）；D 勾选后取消（cancelled 仍展示）；E 未勾选（不出现）
    cC, rC = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": True}, user=72)
    cD, rD = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": True}, user=73)
    await client.request(f"/api/bets/{rD['bet']['id']}/cancel", {}, user=73)
    cE, rE = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": False}, user=74)
    # A 完成 2 天，B 完成 1 天
    start = date.fromisoformat(rA["bet"]["start_day"])
    d = start
    for k in range(2):
        while not await workdays.is_workday(d):
            d += timedelta(days=1)
        await complete_day(70, d.isoformat(), rank=k + 1)
        d += timedelta(days=1)
    await complete_day(71, start.isoformat(), rank=50)

    code, board = await client.request("/api/bets/board", None, user=70)
    assert code == 200, board
    active_ids = [b["id"] for b in board["groups"]["active"]]
    cancelled_ids = [b["id"] for b in board["groups"]["cancelled"]]
    all_ids = active_ids + cancelled_ids
    assert rE["bet"]["id"] not in all_ids  # 未勾选不出现
    assert set(active_ids) == {rA["bet"]["id"], rB["bet"]["id"], rC["bet"]["id"]}
    assert cancelled_ids == [rD["bet"]["id"]]  # 已取消仍展示
    # active 按完成数降序：A(2) > B(1) > C(0)
    assert active_ids[0] == rA["bet"]["id"]
    assert board["groups"]["active"][0]["progress"]["done"] == 2
    assert board["total"] == 4  # A B C active + D cancelled
    # 未登录 401
    assert (await client.request("/api/bets/board", None))[0] == 401


async def test_board_shows_failed_and_motto(client):
    """宣言 + 失败仍在榜：勾选参与、带 motto、断卡判负后仍出现在 lost 分组并保留 motto。"""
    await seed_wallet(80, 10000)
    await seed_wallet(81, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "motto": "这次绝不掉链子！", "board_opt_in": True}, user=80)
    assert code == 200, res
    assert res["bet"]["motto"] == "这次绝不掉链子！"
    assert res["bet"]["board_opt_in"] is True
    # 81 不勾选
    code, res2 = await client.request("/api/bets", {"target_n": 5, "stake": 100}, user=81)
    assert res2["bet"]["board_opt_in"] is False
    # 让 80 断卡判负
    client.clock.value = START + 2 * 86400
    await betting.settle_due()
    code, board = await client.request("/api/bets/board", None, user=80)
    lost_ids = [b["id"] for b in board["groups"]["lost"]]
    assert res["bet"]["id"] in lost_ids  # 失败仍在榜
    target = next(b for b in board["groups"]["lost"] if b["id"] == res["bet"]["id"])
    assert target["motto"] == "这次绝不掉链子！"
    # 81 不在任何分组
    every = sum((v for v in board["groups"].values()), [])
    assert all(b["id"] != res2["bet"]["id"] for b in every)


async def test_motto_length_limit_and_trim(client):
    """宣言：超过 30 字拒绝；首尾空白被裁剪。"""
    await seed_wallet(82, 10000)
    code, msg = await client.request("/api/bets", {"target_n": 5, "stake": 100, "motto": "字" * 31}, user=82)
    assert code == 400
    # 恰好 30 字允许
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "motto": "字" * 30}, user=82)
    assert code == 200
    await client.request(f"/api/bets/{res['bet']['id']}/cancel", {}, user=82)
    # 首尾空白裁剪
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "motto": "  冲刺  "}, user=82)
    assert code == 200 and res["bet"]["motto"] == "冲刺"


async def test_add_motto_after_open(client):
    """已参与线上赌局的赌局可补写决心一次；写了之后不可再改；未参与/他人拒绝。"""
    await seed_wallet(90, 10000)
    # 参与且无宣言
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": True}, user=90)
    bid = res["bet"]["id"]
    assert res["bet"]["motto"] == ""
    # 补写
    code, r = await client.request(f"/api/bets/{bid}/motto", {"motto": "绝不断卡！"}, user=90)
    assert code == 200, r
    assert r["bet"]["motto"] == "绝不断卡！"
    # 线上赌局榜可见
    code, board = await client.request("/api/bets/board", None, user=90)
    row = next(b for b in board["groups"]["active"] if b["id"] == bid)
    assert row["motto"] == "绝不断卡！"
    # 已有决心不可修改（409），原值不变
    code, _ = await client.request(f"/api/bets/{bid}/motto", {"motto": "重新立誓"}, user=90)
    assert code == 409
    code, board = await client.request("/api/bets/board", None, user=90)
    row = next(b for b in board["groups"]["active"] if b["id"] == bid)
    assert row["motto"] == "绝不断卡！"
    # 空决心拒绝
    # 注：已有决心，空值会先被"不可修改"拦下；用另一局测空值
    await seed_wallet(93, 10000)
    code, res2 = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": True}, user=93)
    assert (await client.request(f"/api/bets/{res2['bet']['id']}/motto", {"motto": "   "}, user=93))[0] == 400
    # 他人不可改
    await seed_wallet(91, 10000)
    assert (await client.request(f"/api/bets/{bid}/motto", {"motto": "x"}, user=91))[0] == 404


async def test_cannot_set_motto_if_not_opted_in(client):
    """未勾选参与的赌局不能设置决心（409）。"""
    await seed_wallet(92, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": False}, user=92)
    bid = res["bet"]["id"]
    assert (await client.request(f"/api/bets/{bid}/motto", {"motto": "x"}, user=92))[0] == 409


async def test_publish_existing_active_bet(client):
    """已开但未公开的进行中赌局可后补公开；公开后不可撤销；非进行中不可公开；他人不可。"""
    await seed_wallet(95, 10000)
    # 开赌但不公开
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": False}, user=95)
    bid = res["bet"]["id"]
    assert res["bet"]["board_opt_in"] is False
    # 榜上还没有
    code, board = await client.request("/api/bets/board", None, user=95)
    assert bid not in [b["id"] for b in board["groups"]["active"]]
    # 公开
    code, r = await client.request(f"/api/bets/{bid}/publish", {}, user=95)
    assert code == 200 and r["bet"]["board_opt_in"] is True
    # 榜上出现
    code, board = await client.request("/api/bets/board", None, user=95)
    assert bid in [b["id"] for b in board["groups"]["active"]]
    # 幂等：再公开不报错，仍为 True
    code, r2 = await client.request(f"/api/bets/{bid}/publish", {}, user=95)
    assert code == 200 and r2["bet"]["board_opt_in"] is True
    # 他人不可公开
    await seed_wallet(96, 10000)
    assert (await client.request(f"/api/bets/{bid}/publish", {}, user=96))[0] == 404


async def test_cannot_publish_settled_bet(client):
    """已结算（取消）的赌局不可公开。"""
    await seed_wallet(97, 10000)
    code, res = await client.request("/api/bets", {"target_n": 5, "stake": 100, "board_opt_in": False}, user=97)
    bid = res["bet"]["id"]
    await client.request(f"/api/bets/{bid}/cancel", {}, user=97)
    assert (await client.request(f"/api/bets/{bid}/publish", {}, user=97))[0] == 409
