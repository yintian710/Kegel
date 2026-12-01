from __future__ import annotations

from tortoise import fields
from tortoise.models import Model

from app.utils.snowflake import next_id


class Bet(Model):
    id = fields.BigIntField(primary_key=True, generated=False, default=next_id)
    user_id = fields.TextField()
    username = fields.TextField()
    stake = fields.BigIntField()
    target_n = fields.IntField()
    multiplier_bp = fields.IntField()
    start_day = fields.TextField()
    deadline_day = fields.TextField()
    status = fields.TextField(default="active")
    claim_status = fields.TextField(default="none")
    pending_payout = fields.BigIntField(default=0)
    payout = fields.BigIntField(default=0)
    created_at = fields.FloatField()
    settled_at = fields.FloatField(null=True)
    motto = fields.TextField(default="")
    board_opt_in = fields.IntField(default=0)

    class Meta:
        table = "bets"


class BetPool(Model):
    user_id = fields.CharField(max_length=256, primary_key=True)
    username = fields.TextField(default="")
    balance = fields.BigIntField(default=0)
    updated_at = fields.FloatField()

    class Meta:
        table = "bet_pools"


class WorkdayCalendar(Model):
    day = fields.CharField(max_length=10, primary_key=True)
    is_workday = fields.IntField()
    note = fields.TextField(default="")
    source = fields.TextField(default="timor")

    class Meta:
        table = "workday_calendar"
