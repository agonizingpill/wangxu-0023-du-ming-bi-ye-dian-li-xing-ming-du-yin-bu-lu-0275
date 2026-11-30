"""Seal the ordered emcee handoff and retrieve the original manifest."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import cue_sheet, roster

router = APIRouter(prefix="/ceremonies/{code}/cue-sheet", tags=["Immutable stage cue export"])


@router.post("", status_code=201)
def publish(code: roster.Code, data: cue_sheet.CuePublish, user=Depends(allow("admin"))):
    with transaction() as conn:
        roster.ceremony(conn, code, change=True)
        return cue_sheet.publish(conn, code, data, user["username"])


@router.get("")
def inspect(code: roster.Code, _user=Depends(allow())):
    with transaction() as conn:
        roster.ceremony(conn, code)
        return cue_sheet.inspect(conn, code)
