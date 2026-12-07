from __future__ import annotations

from tortoise import fields
from tortoise.models import Model

from app.utils.snowflake import next_id


class TelemetryEvent(Model):
    """前端埋点事件（风控辅助）。批量上报，一条事件一行。

    kind: enter/leave 页面进出；pointer 鼠标轨迹采样；action 操作行为；visibility 可见性/焦点。
    detail: 事件附加信息的 JSON 文本（坐标、目标元素、路由、停留时长等）。
    """

    id = fields.BigIntField(primary_key=True, generated=False, default=next_id)
    day = fields.TextField()
    subject = fields.TextField()
    username = fields.TextField()
    visitor = fields.TextField()
    ip_hash = fields.TextField()
    kind = fields.TextField()
    event = fields.TextField()
    path = fields.TextField(default="")
    detail = fields.TextField(default="")
    client_ts = fields.FloatField()
    created_at = fields.FloatField()

    class Meta:
        table = "telemetry_events"
