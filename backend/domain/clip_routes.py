"""Interview recording submission, controlled playback, and independent attestation."""
from fastapi import APIRouter, Depends, Response

from core.access import allow
from core.db import transaction
from domain import attest_clip, clip_book, roster, suggestion_work

router = APIRouter(tags=["Recording and pronunciation approval"])


@router.post("/ceremonies/{code}/roster/{person}/clips", status_code=202)
def upload(code: roster.Code, person: roster.Code, data: clip_book.TakeInput, user=Depends(allow("operator"))):
    with transaction() as conn:
        roster.ceremony(conn, code, change=True)
        return clip_book.upload(conn, code, person, data, user["username"])


@router.get("/clips/{ref}")
def inspect(ref: roster.Code, _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        take = clip_book.clip(conn, ref)
        roster.ceremony(conn, take["ceremony"])
        status = clip_book.clip(conn, ref)
        return {"clip": status, "suggestions": suggestion_work.get(conn, ref),
                "attestation": conn.execute(
                    "SELECT * FROM pronunciation_attestations WHERE clip_ref=%s", (ref,)
                ).fetchone()}


@router.get("/clips/{ref}/audio", response_class=Response)
def playback(ref: roster.Code, _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        take = clip_book.clip(conn, ref)
        roster.ceremony(conn, take["ceremony"])
        take = clip_book.clip(conn, ref)
        member = clip_book.allowed(conn, take["ceremony"], take["person_code"])
        content = clip_book.audio(conn, take, member)
    return Response(content=content, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/clips/{ref}/attest", status_code=201)
def witness(ref: roster.Code, data: attest_clip.AttestationInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        take = clip_book.clip(conn, ref)
        roster.ceremony(conn, take["ceremony"], change=True)
        return attest_clip.attest(conn, ref, data, user["username"])


@router.post("/clips/{ref}/retake", status_code=201)
def retake(ref: roster.Code, data: attest_clip.RejectInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        take = clip_book.clip(conn, ref)
        roster.ceremony(conn, take["ceremony"], change=True)
        return attest_clip.reject(conn, ref, data, user["username"])
