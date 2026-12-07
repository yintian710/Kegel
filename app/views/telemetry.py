from __future__ import annotations

from fastapi import APIRouter, Request

from app.service import auth, telemetry
from app.utils import timeutil
from app.utils.exceptions import APIError
from app.utils.result import good
from app.views._common import client_ip, current_user, json_body, visitor_of

router = APIRouter(prefix="/api")


@router.post("/telemetry/events")
async def telemetry_events(request: Request):
    body = await json_body(request)
    return good(await telemetry.record_batch(current_user(request), visitor_of(request),
                                             client_ip(request), body.get("events"), timeutil.now()))


@router.get("/admin/telemetry")
async def admin_telemetry(request: Request):
    auth.require_admin(current_user(request))
    queries = request.query_params
    user_id = queries.get("user_id", "")
    day = queries.get("day", "") or timeutil.day_key()
    try:
        limit = int(queries.get("limit", "500"))
    except (TypeError, ValueError):
        raise APIError("limit 必须是整数")
    return good(await telemetry.query_events(user_id, day, limit))
