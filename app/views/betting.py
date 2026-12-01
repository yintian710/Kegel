from __future__ import annotations

from fastapi import APIRouter, Request

from app.service import auth, betting
from app.utils.result import good
from app.views._common import current_user, json_body

router = APIRouter(prefix="/api")


@router.get("/bets")
async def bets(request: Request):
    user = auth.require_user(current_user(request))
    return good(await betting.bets_view(user))


@router.get("/bets/board")
async def bets_board(request: Request):
    auth.require_user(current_user(request))
    return good(await betting.active_bets_board())


@router.post("/bets")
async def open_bet(request: Request):
    body = await json_body(request)
    return good(await betting.open_bet(auth.require_user(current_user(request)), body))


@router.post("/bets/{bet_id}/claim")
async def claim_bet(request: Request, bet_id: str):
    return good(await betting.claim_bet(auth.require_user(current_user(request)), bet_id))


@router.post("/bets/{bet_id}/cancel")
async def cancel_bet(request: Request, bet_id: str):
    return good(await betting.cancel_bet(auth.require_user(current_user(request)), bet_id))


@router.post("/bets/{bet_id}/motto")
async def set_motto(request: Request, bet_id: str):
    body = await json_body(request)
    return good(await betting.set_motto(auth.require_user(current_user(request)), bet_id, body))


@router.post("/bets/{bet_id}/publish")
async def publish_bet(request: Request, bet_id: str):
    return good(await betting.publish_bet(auth.require_user(current_user(request)), bet_id))
