from __future__ import annotations

import pytest

from app.infrastructure.database import execute, fetch, fetch_one
from app.service import rhythm_config, workdays
from tests.conftest import SECONDARY_SECRET, START

pytestmark = pytest.mark.asyncio(loop_scope="session")

# START = 2026-10-26 08:00 Asia/Shanghai（周一）
DAY = 86400


@pytest.fixture(autouse=True)
def _fresh_workday_cache():
    workdays._cache.clear()
    yield
    workdays._cache.clear()


async def checkin_entry(user, day, amount=1000):
    await execute("INSERT INTO entries(day,user_id,username,rank,amount,completed_at,reward_status) "
                  "VALUES ($1,$2,$3,$4,$5,1,'none') ON CONFLICT(day,user_id) DO UPDATE SET amount=excluded.amount",
                  day, str(user), f"user{user}", int(user), amount)


_counter = {"n": 0}


def attempt_body(score, *, passed=24, duration=12000, tier=0, client_id=None, avg=90):
    _counter["n"] += 1
    return {"client_id": client_id or f"rhythm-attempt-{_counter['n']:08d}", "duration_ms": duration,
            "passed_notes": passed, "score": score, "tier": tier, "avg_score": avg}


async def play(client, user, score, **kwargs):
    client.clock.advance(15)
    body = attempt_body(score, **kwargs)
    await execute("INSERT INTO points_wallets(user_id,username,balance) VALUES ($1,$2,1000) "
                  "ON CONFLICT(user_id) DO UPDATE SET balance=GREATEST(points_wallets.balance, 1000)",
                  str(user), f"user{user}")
    code, result = await client.request("/api/rhythm/attempts", body, user=user)
    assert code == 200, result
    return result


async def balance(user):
    row = await fetch_one("SELECT balance FROM points_wallets WHERE user_id=$1", str(user))
    return row["balance"] if row else 0


# ── 配置 ──────────────────────────────────────────────────────────────────────

async def test_public_overview_and_defaults(client):
    code, data = await client.request("/api/rhythm")
    assert code == 200
    assert data["rewards"] is None
    assert data["config"] == rhythm_config.DEFAULT_CONFIG
    assert data["board"]["day"]["ranked"] is True
    assert (await client.request("/api/rhythm/attempts", attempt_body(10)))[0] == 401
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "x"}))[0] == 401


async def test_admin_can_tune_config_with_secondary_password(client):
    config = rhythm_config.merged(None)
    config["challenge"]["lives"] = 5
    config["reward"]["cap_bp"] = 1000
    config["reward"]["attempt_tiers"] = [{"through": 2, "bp": 9000}]
    code, _ = await client.request("/api/admin/settings", {"rhythm": config}, admin=True, headers={"X-Secondary-Password": "wrong"})
    assert code != 200
    code, result = await client.request("/api/admin/settings", {"rhythm": config, "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 200, result
    _, data = await client.request("/api/rhythm")
    assert data["config"]["challenge"]["lives"] == 5
    assert data["config"]["reward"]["cap_bp"] == 1000 and data["config"]["reward"]["attempt_tiers"] == [{"through": 2, "bp": 9000}]


@pytest.mark.parametrize("mutate", [
    lambda c: c["challenge"].update(end_threshold=70),                       # 终点门槛低于起点
    lambda c: c["challenge"].update(ramp_end=5),                             # 升门槛区间倒置
    lambda c: c["challenge"].update(zero_ms=20),                             # 零分误差不大于满分误差
    lambda c: c["challenge"].update(lives=0),
    lambda c: c["challenge"].update(hold_min=[1.0]),
    lambda c: c["challenge"].update(bogus=1),
    lambda c: c["reward"].update(cap_bp=10001),
    lambda c: c["reward"].update(attempt_tiers=[{"through": 5, "bp": 9000}, {"through": 5, "bp": 8000}]),
    lambda c: c["reward"].update(week_multiplier=0),
    lambda c: c.update(pass_score=101),
])
async def test_admin_config_validation(client, mutate):
    config = rhythm_config.merged(None)
    mutate(config)
    code, _ = await client.request("/api/admin/settings", {"rhythm": config, "secondary_secret": SECONDARY_SECRET}, admin=True)
    assert code == 400


# ── 成绩上传与校验 ────────────────────────────────────────────────────────────

async def test_attempt_validation_and_idempotency(client):
    cases = [
        attempt_body(1, duration=500),                      # 时长过短
        attempt_body(1, passed=1000),                       # 通过数与时长不符
        attempt_body(99999),                                # 得分超出理论上限
        attempt_body(10, tier=3),                           # 12 秒不可能到 LV.4
        attempt_body(10, avg=101),
        {**attempt_body(10), "client_id": "short"},
        {**attempt_body(10), "score": "10"},
    ]
    for body in cases:
        client.clock.advance(15)
        assert (await client.request("/api/rhythm/attempts", body, user=1))[0] == 400, body
    await execute("INSERT INTO points_wallets(user_id,username,balance) VALUES ('1','user1',1000) "
                  "ON CONFLICT(user_id) DO UPDATE SET balance=1000")
    body = attempt_body(100, client_id="idempotent-attempt-01")
    client.clock.advance(15)
    code, first = await client.request("/api/rhythm/attempts", body, user=1)
    assert code == 200 and first["attempt"]["attempt_no"] == 1
    code, again = await client.request("/api/rhythm/attempts", body, user=1)
    assert code == 200 and again["attempt"]["id"] == first["attempt"]["id"]
    assert (await client.request("/api/rhythm/attempts", {**body, "score": 200}, user=1))[0] == 409
    assert (await fetch_one("SELECT COUNT(*) AS n FROM rhythm_attempts WHERE user_id='1'"))["n"] == 1


async def test_attempts_cannot_overlap_in_time(client):
    await execute("INSERT INTO points_wallets(user_id,username,balance) VALUES ('1','user1',1000) "
                  "ON CONFLICT(user_id) DO UPDATE SET balance=1000")
    code, _ = await client.request("/api/rhythm/attempts", attempt_body(10, duration=60000, passed=100), user=1)
    assert code == 200
    client.clock.advance(5)  # 上一局 60 秒，5 秒后又提交一局 60 秒 -> 不可能
    code, message = await client.request("/api/rhythm/attempts", attempt_body(10, duration=60000, passed=100), user=1)
    assert code == 409 and "间隔" in message


async def test_attempt_coefficient_by_attempt_number(client):
    # 已取消挑战倍率：所有局数 coef_bp 恒为 10000，eligible_points == score
    coefs = []
    for _ in range(10):
        result = await play(client, 1, 100)
        coefs.append(result["attempt"]["coef_bp"])
    assert coefs == [10000] * 10
    eligible = [row["eligible_points"] for row in await fetch(
        "SELECT eligible_points FROM rhythm_attempts WHERE user_id='1' ORDER BY attempt_no")]
    assert eligible == [100] * 10

    # 每次挑战扣 50 积分：余额不足 409；开局 start 扣 50 后同 client_id 提交不重复扣费
    await execute("INSERT INTO points_wallets(user_id,username,balance) VALUES ('99','user99',40) "
                  "ON CONFLICT(user_id) DO UPDATE SET balance=40")
    assert (await client.request("/api/rhythm/start", {"client_id": "entry-cost-test-0001"}, user=99))[0] == 409
    await execute("UPDATE points_wallets SET balance=120 WHERE user_id='99'")
    code, st = await client.request("/api/rhythm/start", {"client_id": "entry-cost-test-0002"}, user=99)
    assert code == 200 and st["entry_cost"] == 50 and st["balance"] == 70
    client.clock.advance(15)
    code, sub = await client.request("/api/rhythm/attempts", attempt_body(120, client_id="entry-cost-test-0002"), user=99)
    assert code == 200 and sub["balance"] == 70 and sub["attempt"]["eligible_points"] == 120


# ── 当日奖励 ──────────────────────────────────────────────────────────────────

async def test_day_reward_uses_best_eligible_and_caps_at_quarter_of_checkin(client):
    await checkin_entry(1, "2026-10-26", 1000)  # 封顶 250
    for _ in range(5):
        await play(client, 1, 10)               # 前 5 局系数 1.0
    await play(client, 1, 1000)                 # 无倍率 -> 可得 1000，被封顶 250
    _, data = await client.request("/api/rhythm", user=1)
    day = data["rewards"]["day"]
    assert (day["attempts"], day["best_score"], day["best_eligible"], day["cap"], day["amount"]) == (6, 1000, 1000, 250, 250)
    assert day["claimable"] is True and day["next_coef_bp"] == 10000

    bal_before = await balance(1)
    code, claim = await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=1)
    assert code == 200 and claim["credited"] == 250 and await balance(1) == bal_before + 250
    assert claim["rewards"]["day"]["claimed"] is True
    ledger = await fetch("SELECT kind,reference,delta FROM points_ledger WHERE user_id='1' AND kind='rhythm_reward'")
    assert [(r["kind"], r["delta"]) for r in ledger] == [("rhythm_reward", 250)]
    # 只能领一次；继续刷也不能再领
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=1))[0] == 409
    client.clock.advance(20)
    await play(client, 1, 2000, duration=30000, passed=50)
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=1))[0] == 409
    assert await balance(1) == bal_before + 200  # 领过奖励后又玩 1 局扣了 50


async def test_day_reward_below_cap_pays_exact_eligible_points(client):
    await checkin_entry(2, "2026-10-26", 1000)
    await play(client, 2, 120)
    await play(client, 2, 80)
    code, claim = await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=2)
    assert code == 200 and claim["credited"] == 120


async def test_day_reward_requires_checkin_points_and_attempts(client):
    await play(client, 3, 500)  # 没打卡 -> 打卡积分 0 -> 封顶 0
    _, data = await client.request("/api/rhythm", user=3)
    assert data["rewards"]["day"]["amount"] == 0 and data["rewards"]["day"]["claimable"] is False
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=3))[0] == 409
    await checkin_entry(4, "2026-10-26", 1000)  # 打了卡但没玩
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=4))[0] == 409
    # 周期必须是今天
    await play(client, 4, 100)
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-25"}, user=4))[0] == 409


async def test_activity_multiplier_does_not_inflate_the_cap(client):
    # entries.amount 存的是未乘活动倍率的快照；封顶只看它
    await checkin_entry(5, "2026-10-26", 400)
    await play(client, 5, 5000, passed=100, duration=70000)
    _, data = await client.request("/api/rhythm", user=5)
    assert data["rewards"]["day"]["cap"] == 100 and data["rewards"]["day"]["amount"] == 100


async def test_weekend_can_play_and_claim_but_is_not_ranked(client):
    client.clock.advance(5 * DAY)  # 2026-10-31 周六
    await checkin_entry(6, "2026-10-31", 1000)
    await play(client, 6, 999)
    _, data = await client.request("/api/rhythm", user=6)
    assert data["board"]["day"]["ranked"] is False and data["board"]["day"]["rows"] == []
    assert data["board"]["week"]["rows"] == [] and data["board"]["month"]["rows"] == []
    assert data["rewards"]["day"]["ranked"] is False and data["rewards"]["day"]["amount"] == 250
    code, claim = await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-31"}, user=6)
    assert code == 200 and claim["credited"] == 250


# ── 榜单 ──────────────────────────────────────────────────────────────────────

async def test_board_ranks_best_score_with_earliest_tiebreak(client):
    await play(client, 1, 300)
    await play(client, 2, 700)
    await play(client, 3, 700)      # 与 user2 同分，晚到
    await play(client, 1, 100)      # user1 的低分局不影响最高分
    _, data = await client.request("/api/rhythm", user=1)
    rows = data["board"]["day"]["rows"]
    assert [(r["rank"], r["username"], r["score"]) for r in rows] == [(1, "user2", 700), (2, "user3", 700), (3, "user1", 300)]
    assert data["board"]["day"]["mine"]["rank"] == 3 and data["board"]["day"]["total"] == 3
    assert all(r["earned"] == 0 for r in rows)


async def test_board_shows_bonus_already_earned_in_the_period(client):
    await checkin_entry(2, "2026-10-26", 1000)
    await play(client, 2, 150)
    await play(client, 3, 90)
    code, claim = await client.request("/api/rhythm/rewards/claim", {"kind": "day", "period": "2026-10-26"}, user=2)
    assert code == 200 and claim["credited"] == 150
    _, data = await client.request("/api/rhythm", user=3)
    for scope in ("day", "week", "month"):
        rows = {r["username"]: r["earned"] for r in data["board"][scope]["rows"]}
        assert rows == {"user2": 150, "user3": 0}, scope
    # 三天后（同周同月）：当日榜不含周一领到的奖励，周榜和月榜仍含
    client.clock.value = START + 3 * DAY
    await play(client, 2, 60)
    _, later = await client.request("/api/rhythm", user=2)
    assert later["board"]["day"]["rows"][0]["earned"] == 0
    assert later["board"]["week"]["rows"][0]["earned"] == 150
    assert later["board"]["month"]["rows"][0]["earned"] == 150
    # 下个月：月榜区间换了，不再计入
    client.clock.value = START + 7 * DAY
    await play(client, 2, 60)
    _, nov = await client.request("/api/rhythm", user=2)
    assert nov["board"]["month"]["rows"][0]["earned"] == 0


# ── 冠军的次日 / 周 / 月奖励 ──────────────────────────────────────────────────

async def test_champion_bonuses_next_workday_week_and_month(client):
    # 周一：user2 夺冠（800 分，当日奖励 250）
    await checkin_entry(1, "2026-10-26", 1000)
    await checkin_entry(2, "2026-10-26", 1000)
    await play(client, 1, 500)
    await play(client, 2, 800)
    # 周二：次日补领只属于周一榜首
    client.clock.value = START + DAY
    _, two = await client.request("/api/rhythm", user=2)
    _, one = await client.request("/api/rhythm", user=1)
    assert two["rewards"]["next"]["period"] == "2026-10-26" and two["rewards"]["next"]["amount"] == 250
    assert two["rewards"]["next"]["claimable"] is True and one["rewards"]["next"]["amount"] == 0
    assert one["rewards"]["next"]["champion"] == "user2"
    code, one_claim = await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=1)
    assert code == 200 and one_claim["credited"] == 0 and one_claim["tickets_granted"]["ticket_type"] == "ten"
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=1))[0] == 409
    bal2_before = await balance(2)
    code, claim = await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=2)
    assert code == 200 and claim["credited"] == 250 and await balance(2) == bal2_before + 250
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=2))[0] == 409

    # 周五：user4 刷出 3000 分（当日奖励仍被封顶 250），user5 低分
    client.clock.value = START + 4 * DAY
    await checkin_entry(4, "2026-10-30", 1000)
    await checkin_entry(5, "2026-10-30", 1000)
    await play(client, 4, 3000, passed=80, duration=45000)
    await play(client, 5, 100)
    # 周六：休息日不能领周五榜首的次日补领，也不参与排名
    client.clock.value = START + 5 * DAY
    _, sat = await client.request("/api/rhythm", user=4)
    assert sat["rewards"]["next"]["period"] == "2026-10-29" and sat["rewards"]["next"]["amount"] == 0
    # 下周一：周五榜首领次日补领；上周与上月榜首领周/月奖励（金额为其当日奖励 ×2 / ×3）
    client.clock.value = START + 7 * DAY
    _, mon = await client.request("/api/rhythm", user=4)
    rewards = mon["rewards"]
    assert (rewards["next"]["period"], rewards["next"]["amount"]) == ("2026-10-30", 250)
    assert (rewards["week"]["period"], rewards["week"]["amount"]) == ("2026-10-26", 500)
    assert (rewards["month"]["period"], rewards["month"]["amount"]) == ("2026-10", 750)
    for kind, period, amount in (("next", "2026-10-30", 250), ("week", "2026-10-26", 500), ("month", "2026-10", 750)):
        code, claim = await client.request("/api/rhythm/rewards/claim", {"kind": kind, "period": period}, user=4)
        assert code == 200 and claim["credited"] == amount, (kind, claim)
    assert await balance(4) == 2450  # 初始 1000 - 挑战费 50 + (250 + 500 + 750)
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "week", "period": "2026-10-26"}, user=4))[0] == 409
    # 非榜首领不到
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "week", "period": "2026-10-26"}, user=2))[0] == 409
    # 过了窗口就过期：再过一周，上上周的周奖励不可领
    client.clock.value = START + 14 * DAY
    await checkin_entry(7, "2026-11-09", 1000)
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "week", "period": "2026-10-26"}, user=2))[0] == 409
    ledger = await fetch("SELECT reference FROM points_ledger WHERE kind='rhythm_reward' AND user_id='4' ORDER BY reference")
    assert [row["reference"] for row in ledger] == ["month:2026-10:4", "next:2026-10-30:4", "week:2026-10-26:4"]


async def test_holiday_is_excluded_from_ranking_and_next_claim_skips_it(client):
    # 周二 10-27 设为节假日：周一榜首的次日补领顺延到下一个真工作日（周三）
    await execute("INSERT INTO workday_calendar(day,is_workday,note,source) VALUES ('2026-10-27',0,'测试假','test')")
    workdays._cache.clear()
    await checkin_entry(1, "2026-10-26", 1000)
    await play(client, 1, 400)
    client.clock.value = START + DAY          # 周二（节假日）
    _, tue = await client.request("/api/rhythm", user=1)
    assert tue["rewards"]["next"]["amount"] == 0  # 周一榜首要等下一个工作日（周三）
    client.clock.value = START + 2 * DAY      # 周三
    _, wed = await client.request("/api/rhythm", user=1)
    assert (wed["rewards"]["next"]["period"], wed["rewards"]["next"]["amount"]) == ("2026-10-26", 250)
    # 节假日打的成绩不进榜
    client.clock.value = START + DAY
    await checkin_entry(2, "2026-10-27", 1000)
    await play(client, 2, 999)
    _, data = await client.request("/api/rhythm", user=2)
    assert data["board"]["day"]["ranked"] is False
    assert [r["username"] for r in data["board"]["week"]["rows"]] == ["user1"]


# ── 练习页节奏模式记录 ────────────────────────────────────────────────────────

async def test_practice_accepts_rhythm_mode_records(client):
    ended = int(client.clock.value * 1000)
    body = {"round_id": "rhythm-round-0000001", "started_at": ended - 8000, "ended_at": ended,
            "repetitions": 2, "interval_seconds": 4, "mode": "rhythm"}
    code, result = await client.request("/api/practice/records", body, user=1)
    assert code == 200, result
    assert result["record"]["mode"] == "rhythm"
    assert (await client.request("/api/practice/records", {**body, "round_id": "rhythm-round-0000002", "mode": "bogus"}, user=1))[0] == 400
    row = await fetch_one("SELECT mode FROM training_records WHERE user_id='1'")
    assert row["mode"] == "rhythm"
    # 节奏模式允许最高 2 倍等效次数/时长（如 16s 墙钟时间计 2 倍 = 4 次 × 4s = 16s 或 8s 墙钟计 4×4=16s）
    ended2 = int(client.clock.value * 1000) - 20000
    body2 = {"round_id": "rhythm-round-0000003", "started_at": ended2 - 8000, "ended_at": ended2,
             "repetitions": 4, "interval_seconds": 4, "mode": "rhythm"}
    assert (await client.request("/api/practice/records", body2, user=1))[0] == 200


# ── 日榜抽卡券阶梯 / 理论分上限 / 登录回跳 ─────────────────────────────────────

async def test_daily_rank_ticket_tiers_and_idempotency(client):
    from app.service import titles
    # 周一：11 位用户依次打 1000..100 分，其中第 1 名有打卡积分（1000）
    await checkin_entry(1, "2026-10-26", 1000)
    for rank in range(1, 12):
        await play(client, rank, 1100 - rank * 100)
    client.clock.value = START + DAY  # 周二领取周一奖励
    expected = {
        1: ("ten", 2, 250),
        2: ("ten", 1, 0),
        3: ("ten", 1, 0),
        4: ("single", 5, 0),
        5: ("single", 5, 0),
        6: ("single", 3, 0),
        10: ("single", 3, 0),
    }
    for uid, (ttype, count, pts) in expected.items():
        code, ov = await client.request("/api/rhythm", user=uid)
        assert code == 200
        nxt = ov["rewards"]["next"]
        assert nxt["rank"] == uid and nxt["claimable"] is True
        assert nxt["tickets"]["ticket_type"] == ttype and nxt["tickets"]["count"] == count
        code, res = await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=uid)
        assert code == 200, (uid, res)
        assert res["credited"] == pts
        assert res["tickets_granted"]["ticket_type"] == ttype and res["tickets_granted"]["count"] == count
        tickets = await titles.user_tickets(str(uid))
        assert tickets[ttype] == count
        # 重复领取 409 且券数不翻倍
        assert (await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=uid))[0] == 409
        assert (await titles.user_tickets(str(uid)))[ttype] == count
    # 第 11 名无券无积分
    assert (await client.request("/api/rhythm/rewards/claim", {"kind": "next", "period": "2026-10-26"}, user=11))[0] == 409


async def test_score_upper_bound_tightened(client):
    # 12 秒理论最大得分率受限于 tap/hold 时间成本，伪造 3000 分必须被拒
    client.clock.advance(15)
    assert (await client.request("/api/rhythm/attempts", attempt_body(3000, passed=24, duration=12000), user=1))[0] == 400
    # 12 秒 40 个音符（3.33/s）超过理论密度上限
    client.clock.advance(15)
    assert (await client.request("/api/rhythm/attempts", attempt_body(500, passed=40, duration=12000), user=1))[0] == 400


async def test_oauth_sanitize_next_path():
    from app.service.auth import sanitize_next_path
    assert sanitize_next_path("/bet?sub=challenge") == "/bet?sub=challenge"
    assert sanitize_next_path("/titles?tab=smelt") == "/titles?tab=smelt"
    assert sanitize_next_path("/bet?evil=1&sub=challenge") == "/bet?sub=challenge"
    assert sanitize_next_path("https://evil.example/steal") == "/"
    assert sanitize_next_path("/unknown?sub=x") == "/"


async def test_rhythm_complete_one_shot(client):
    # 开放今日打卡
    assert (await client.request("/api/admin/open", {}, admin=True))[0] == 200
    # 均分未达标：400，不写 entries
    assert (await client.request("/api/session/rhythm-complete",
                                 {"avg_score": 79.5, "passed_notes": 2, "total_notes": 4, "duration_ms": 16000}, user=7))[0] == 400
    assert await fetch_one("SELECT * FROM entries WHERE user_id='7'") is None
    # 时长过短：400
    assert (await client.request("/api/session/rhythm-complete",
                                 {"avg_score": 90, "passed_notes": 4, "total_notes": 4, "duration_ms": 3000}, user=7))[0] == 400
    # 均分达标：一次性完成，直接写 entries 和 3 条 rhythm triggers
    code, res = await client.request("/api/session/rhythm-complete",
                                     {"avg_score": 88.5, "passed_notes": 4, "total_notes": 4, "duration_ms": 16000}, user=7)
    assert code == 200, res
    assert res["entry"] is not None and res["entry"]["reward_status"] == "unclaimed"
    assert res["session"]["step"] == 3
    triggers = await fetch("SELECT group_no, mode FROM practice_triggers WHERE user_id='7' ORDER BY group_no")
    assert [(r["group_no"], r["mode"]) for r in triggers] == [(1, "rhythm"), (2, "rhythm"), (3, "rhythm")]
    # 关键：节奏打卡完成后能直接领取奖励，不能报 429 练习间隔未达标
    claim_code, claim_res = await client.request("/api/claim", {}, user=7)
    assert claim_code == 200, claim_res
