from __future__ import annotations

from fastapi import APIRouter, Request

from app.service import auth, rhythm
from app.utils.result import good
from app.views._common import current_user, json_body

router = APIRouter(prefix="/api/rhythm")


@router.get("")
async def overview(request: Request):
    return good(await rhythm.overview(current_user(request)))


@router.post("/start")
async def start_attempt(request: Request):
    body = await json_body(request)
    return good(await rhythm.start_attempt(auth.require_user(current_user(request)), body))


@router.post("/attempts")
async def submit_attempt(request: Request):
    body = await json_body(request)
    return good(await rhythm.submit_attempt(auth.require_user(current_user(request)), body))


@router.post("/rewards/claim")
async def claim_reward(request: Request):
    body = await json_body(request)
    return good(await rhythm.claim_reward(auth.require_user(current_user(request)), body))
