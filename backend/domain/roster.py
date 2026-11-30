"""Stage sequence, roster identity and collision detection scoped to one ceremony."""
from datetime import datetime
from enum import StrEnum
from typing import Annotated
import unicodedata

from pydantic import BaseModel, Field, StringConstraints

from core.errors import DomainError

Code = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9-]{2,35}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class Language(StrEnum):
    cmn = "cmn"
    eng = "eng"


class CeremonyOpen(BaseModel):
    code: Code
    venue: Label
    call_at: datetime


class MemberInput(BaseModel):
    person_code: Code
    display_name: Label
    marshal_code: Code
    cohort: Label
    stage_number: int = Field(ge=1, le=9999, strict=True)
    language: Language


def ceremony(conn, code, *, change=False):
    suffix = " FOR UPDATE" if change else " FOR SHARE"
    row = conn.execute("SELECT * FROM ceremonies WHERE code=%s" + suffix, (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Ceremony roster not found")
    if change and row["sealed"]:
        raise DomainError(409, "Ceremony cue sheet already sealed")
    return row


def schedule(conn, data):
    if data.call_at.tzinfo is None:
        raise DomainError(422, "Stage call time needs a UTC offset")
    return conn.execute(
        "INSERT INTO ceremonies(code,venue,call_at) VALUES (%s,%s,%s) RETURNING *",
        (data.code, data.venue, data.call_at),
    ).fetchone()


def add_member(conn, code, data):
    name_key = " ".join(unicodedata.normalize("NFKC", data.display_name).casefold().split())
    return conn.execute(
        "INSERT INTO roster_members(ceremony,person_code,display_name,name_key,marshal_code,cohort,"
        "language,stage_number) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING person_code,display_name,stage_number",
        (code, data.person_code, data.display_name, name_key, data.marshal_code, data.cohort, data.language.value,
         data.stage_number),
    ).fetchone()


def member(conn, code, person):
    row = conn.execute(
        "SELECT m.*,c.permission FROM roster_members m LEFT JOIN pronunciation_consents c ON "
        "(m.ceremony,m.person_code,m.consent_revision)=(c.ceremony,c.person_code,c.revision)"
        " WHERE m.ceremony=%s AND m.person_code=%s", (code, person)
    ).fetchone()
    if row is None:
        raise DomainError(404, "Person not on the stage roster")
    return row


def list_members(conn, code):
    return conn.execute(
        "SELECT m.person_code,m.display_name,m.cohort,m.language,m.stage_number,c.permission,"
        "count(*) OVER (PARTITION BY m.name_key)>1 AS duplicate_name "
        "FROM roster_members m LEFT JOIN pronunciation_consents c ON "
        "(m.ceremony,m.person_code,m.consent_revision)=(c.ceremony,c.person_code,c.revision)"
        " WHERE m.ceremony=%s ORDER BY m.stage_number", (code,)
    ).fetchall()


def has_alias(conn, member):
    matched = conn.execute(
        "SELECT count(*) AS matches FROM roster_members WHERE ceremony=%s AND name_key=%s",
        (member["ceremony"], member["name_key"]),
    ).fetchone()
    return matched["matches"] > 1
