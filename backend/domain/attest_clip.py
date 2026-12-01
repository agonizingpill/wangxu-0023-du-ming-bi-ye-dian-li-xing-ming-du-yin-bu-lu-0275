"""Independently attest the exact audio bytes and verify marshal identity for collisions."""
from pydantic import BaseModel, StringConstraints
from typing import Annotated

from core.errors import DomainError
from domain import clip_book, origin_provenance, roster, suggestion_work


class AttestationInput(BaseModel):
    waveform_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    exemplar_ref: roster.Code
    marshal_code: roster.Code | None = None
    desk_note: roster.Label


class RejectInput(BaseModel):
    reason: roster.Label


def attest(conn, ref, data, actor):
    take = clip_book.clip(conn, ref)
    # A same-origin hold blocks release no matter what state the take is in,
    # including one that was already verified elsewhere.
    origin_provenance.assert_release_clear(conn, ref)
    if take["status"] != "ready" or take["uploader"] == actor:
        raise DomainError(409, "Take needs a ready independent desk witness")
    member = clip_book.allowed(conn, take["ceremony"], take["person_code"])
    if take["consent_revision"] != member["consent_revision"] or data.waveform_sha256 != take["hash_sha256"]:
        raise DomainError(409, "Audio fingerprint or recording permission revision differs")
    suggestion = suggestion_work.get(conn, ref)
    matched = data.marshal_code == member["marshal_code"]
    if (roster.has_alias(conn, member) or suggestion["ambiguous"]) and not matched:
        raise DomainError(409, "Ambiguous pronunciation or duplicate name needs the matching marshal code")
    if data.marshal_code is not None and not matched:
        raise DomainError(409, "Marshal code belongs to a different roster person")
    if data.exemplar_ref not in {option["ref"] for option in suggestion["options"]}:
        raise DomainError(409, "Witness must choose from the ranked references after listening")
    row = conn.execute(
        "INSERT INTO pronunciation_attestations(clip_ref,exemplar_ref,witnessed_by,matched_marshal_code,desk_note)"
        " VALUES (%s,%s,%s,%s,%s) RETURNING *", (ref, data.exemplar_ref, actor, matched, data.desk_note)
    ).fetchone()
    conn.execute("UPDATE pronunciation_clips SET status='verified' WHERE ref=%s", (ref,))
    return row


def reject(conn, ref, data, actor):
    take = clip_book.clip(conn, ref)
    if take["uploader"] == actor:
        raise DomainError(409, "A different desk witness must return the take")
    if take["status"] == "verified":
        member = roster.member(conn, take["ceremony"], take["person_code"])
        attestation = conn.execute(
            "SELECT matched_marshal_code FROM pronunciation_attestations WHERE clip_ref=%s", (ref,)
        ).fetchone()
        if not roster.has_alias(conn, member) or attestation["matched_marshal_code"]:
            raise DomainError(409, "An approved take may only be returned for a newly discovered same-name collision")
    elif take["status"] not in {"queued", "ready"}:
        raise DomainError(409, "Only an active take can be returned for another recording")
    row = conn.execute(
        "INSERT INTO rejected_takes(clip_ref,reason,rejected_by) VALUES (%s,%s,%s) RETURNING *",
        (ref, data.reason, actor),
    ).fetchone()
    conn.execute("UPDATE pronunciation_clips SET status='rejected' WHERE ref=%s", (ref,))
    return row
