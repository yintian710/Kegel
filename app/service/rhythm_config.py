"""节奏挑战的可配置参数：默认值、合并与校验（叶子模块，不依赖其他 service）。"""
from __future__ import annotations

import copy
from typing import Any

from app.utils.exceptions import APIError

DEFAULT_CONFIG: dict[str, Any] = {
    "pass_score": 80,
    "challenge": {
        "start_threshold": 80, "end_threshold": 92, "ramp_start": 10, "ramp_end": 120,
        "lives": 3, "perfect_ms": 45, "zero_ms": 300, "tap_max_hold_ms": 250,
        "hold_min": [1.0, 0.8], "hold_max": [1.8, 2.6], "gap": [1.4, 0.95],
        "tap_burst_min": 2, "tap_burst_max": 4, "tap_spacing": [0.5, 0.34], "tap_prob": [0.3, 0.55],
        "base_tap": 10, "base_hold": 10, "base_hold_per_sec": 8,
        "quality_pow": 3, "combo_cap": 40, "time_cap": 120,
    },
    "reward": {
        "entry_cost": 50,
        "cap_bp": 2500,
        "attempt_tiers": [],
        "rest_bp": 10000,
        "week_multiplier": 2, "month_multiplier": 3,
        "rank_ticket_tiers": [
            {"through": 1, "ticket_type": "ten", "count": 2},
            {"through": 3, "ticket_type": "ten", "count": 1},
            {"through": 5, "ticket_type": "single", "count": 5},
            {"through": 10, "ticket_type": "single", "count": 3},
        ],
    },
}

# 字段 -> (类型, 下限, 上限)；pair 为 [前期, 后期] 两个浮点数
_CHALLENGE_SPEC: dict[str, tuple[str, float, float]] = {
    "start_threshold": ("int", 1, 100), "end_threshold": ("int", 1, 100),
    "ramp_start": ("int", 0, 3600), "ramp_end": ("int", 1, 3600),
    "lives": ("int", 1, 20), "perfect_ms": ("int", 0, 1000), "zero_ms": ("int", 1, 2000),
    "tap_max_hold_ms": ("int", 50, 2000),
    "hold_min": ("pair", 0.3, 10), "hold_max": ("pair", 0.3, 10), "gap": ("pair", 0.5, 10),
    "tap_burst_min": ("int", 1, 8), "tap_burst_max": ("int", 1, 8),
    "tap_spacing": ("pair", 0.15, 3), "tap_prob": ("pair", 0, 1),
    "base_tap": ("int", 0, 1000), "base_hold": ("int", 0, 1000), "base_hold_per_sec": ("int", 0, 1000),
    "quality_pow": ("float", 1, 8), "combo_cap": ("int", 1, 1000), "time_cap": ("int", 1, 3600),
}
_REWARD_KEYS = {"entry_cost", "cap_bp", "attempt_tiers", "rest_bp", "week_multiplier", "month_multiplier", "rank_ticket_tiers"}
_TICKET_TYPES = {"single", "ten", "hundred"}


def merged(raw: Any) -> dict[str, Any]:
    """存储值与默认值深合并（存储缺项时回落默认）。"""
    result = copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(raw, dict):
        return result
    if "pass_score" in raw:
        result["pass_score"] = raw["pass_score"]
    for section in ("challenge", "reward"):
        if isinstance(raw.get(section), dict):
            result[section].update(raw[section])
    return result


def _number(value: Any, kind: str, lo: float, hi: float, name: str) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise APIError(f"{name} 需为数字")
    if kind == "int" and (type(value) is not int):
        raise APIError(f"{name} 需为整数")
    if not lo <= value <= hi:
        raise APIError(f"{name} 需在 {lo:g}–{hi:g} 之间")
    return value


def validate(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise APIError("节奏配置格式错误")
    if set(raw) - {"pass_score", "challenge", "reward"}:
        raise APIError("节奏配置包含不支持的项")
    config = merged(raw)
    config["pass_score"] = _number(config["pass_score"], "int", 1, 100, "及格线")
    challenge = config["challenge"]
    if set(challenge) - set(_CHALLENGE_SPEC):
        raise APIError("挑战配置包含不支持的项")
    for key, (kind, lo, hi) in _CHALLENGE_SPEC.items():
        value = challenge[key]
        if kind == "pair":
            if not isinstance(value, list) or len(value) != 2:
                raise APIError(f"{key} 需为 [前期, 后期] 两个数字")
            challenge[key] = [_number(item, "float", lo, hi, key) for item in value]
        else:
            challenge[key] = _number(value, kind, lo, hi, key)
    if challenge["end_threshold"] < challenge["start_threshold"]:
        raise APIError("最终门槛不得低于起始门槛")
    if challenge["ramp_end"] <= challenge["ramp_start"]:
        raise APIError("升到最终门槛的时间需晚于开始升门槛的时间")
    if challenge["tap_burst_max"] < challenge["tap_burst_min"]:
        raise APIError("点按连击个数上限不得小于下限")
    for index in (0, 1):
        if challenge["hold_max"][index] < challenge["hold_min"][index]:
            raise APIError("长条最长时长不得小于最短时长")
    if challenge["zero_ms"] <= challenge["perfect_ms"]:
        raise APIError("零分误差需大于满分误差")
    reward = config["reward"]
    if set(reward) - _REWARD_KEYS:
        raise APIError("奖励配置包含不支持的项")
    reward["entry_cost"] = _number(reward.get("entry_cost", 50), "int", 0, 10000, "挑战消耗积分")
    reward["cap_bp"] = _number(reward["cap_bp"], "int", 0, 10000, "打卡积分封顶比例")
    reward["rest_bp"] = _number(reward["rest_bp"], "int", 0, 10000, "超出分档后的系数")
    reward["week_multiplier"] = _number(reward["week_multiplier"], "int", 1, 20, "周奖励倍数")
    reward["month_multiplier"] = _number(reward["month_multiplier"], "int", 1, 50, "月奖励倍数")
    tiers = reward["attempt_tiers"]
    if not isinstance(tiers, list) or len(tiers) > 8:
        raise APIError("次数系数分档需为至多 8 档的列表")
    previous, normalized = 0, []
    for tier in tiers:
        if not isinstance(tier, dict) or set(tier) != {"through", "bp"}:
            raise APIError("次数系数分档格式错误")
        through = _number(tier["through"], "int", 1, 1000, "分档截止次数")
        if through <= previous:
            raise APIError("分档截止次数需递增")
        normalized.append({"through": through, "bp": _number(tier["bp"], "int", 0, 10000, "次数系数")})
        previous = through
    reward["attempt_tiers"] = normalized
    rank_tiers = reward.get("rank_ticket_tiers")
    if rank_tiers is not None:
        if not isinstance(rank_tiers, list) or len(rank_tiers) > 8:
            raise APIError("日榜抽卡券分档需为至多 8 档的列表")
        prev_r, norm_r = 0, []
        for tier in rank_tiers:
            if not isinstance(tier, dict) or set(tier) != {"through", "ticket_type", "count"}:
                raise APIError("日榜抽卡券分档格式错误")
            through = _number(tier["through"], "int", 1, 100, "名次截止")
            if through <= prev_r:
                raise APIError("日榜抽卡券分档名次需递增")
            ttype = tier["ticket_type"]
            if ttype not in _TICKET_TYPES:
                raise APIError("日榜抽卡券类型不支持")
            count = _number(tier["count"], "int", 1, 100, "抽卡券数量")
            norm_r.append({"through": through, "ticket_type": ttype, "count": count})
            prev_r = through
        reward["rank_ticket_tiers"] = norm_r
    return config
