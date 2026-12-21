from __future__ import annotations

from tortoise import fields
from tortoise.models import Model

from app.utils.snowflake import next_id


class RhythmAttempt(Model):
    id = fields.BigIntField(primary_key=True, generated=False, default=next_id)
    user_id = fields.TextField()
    username = fields.TextField()
    day = fields.TextField()
    client_id = fields.TextField()
    attempt_no = fields.IntField()
    score = fields.BigIntField()
    duration_ms = fields.IntField()
    passed_notes = fields.IntField()
    avg_score = fields.FloatField()
    tier = fields.IntField()
    coef_bp = fields.IntField()
    eligible_points = fields.BigIntField()
    created_at = fields.FloatField()

    class Meta:
        table = "rhythm_attempts"


class RhythmReward(Model):
    id = fields.BigIntField(primary_key=True, generated=False, default=next_id)
    user_id = fields.TextField()
    username = fields.TextField()
    kind = fields.TextField()
    period = fields.TextField()
    amount = fields.BigIntField()
    created_at = fields.FloatField()

    class Meta:
        table = "rhythm_rewards"
