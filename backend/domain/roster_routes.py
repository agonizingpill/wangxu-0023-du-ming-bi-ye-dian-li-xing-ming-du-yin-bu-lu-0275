"""Open ceremonies, check same-name collisions and enter consent evidence."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import consent_records, roster

router = APIRouter(prefix="/ceremonies", tags=["Ceremonies, roster and consent"])


@router.post("", status_code=201)
def schedule(data: roster.CeremonyOpen, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return roster.schedule(conn, data)


@router.get("/{code}/roster")
def stage_roster(code: roster.Code, _user=Depends(allow())):
    with transaction() as conn:
        event = roster.ceremony(conn, code)
        return {"ceremony": event, "members": roster.list_members(conn, code)}


@router.post("/{code}/roster", status_code=201)
def add(code: roster.Code, data: roster.MemberInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        roster.ceremony(conn, code, change=True)
        return roster.add_member(conn, code, data)


@router.post("/{code}/roster/{person}/consent", status_code=201)
def consent(code: roster.Code, person: roster.Code, data: consent_records.ConsentInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        roster.ceremony(conn, code, change=True)
        return consent_records.record(conn, code, person, data, user["username"])
