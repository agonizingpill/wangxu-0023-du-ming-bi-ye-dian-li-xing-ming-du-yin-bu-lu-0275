"""Version each person's direction on spoken audio and retire prior active takes."""
from enum import StrEnum

from pydantic import BaseModel

from domain import roster


class Permission(StrEnum):
    recorded = "recorded"
    silent = "silent"


class ConsentInput(BaseModel):
    consent_ref: roster.Code
    permission: Permission


def record(conn, ceremony, person, data, actor):
    member = roster.member(conn, ceremony, person)
    rev = member["consent_revision"] + 1
    row = conn.execute(
        "INSERT INTO pronunciation_consents(ceremony,person_code,revision,permission,consent_ref,signed_by)"
        " VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (ceremony, person, rev, data.permission.value, data.consent_ref, actor),
    ).fetchone()
    conn.execute("UPDATE roster_members SET consent_revision=%s WHERE ceremony=%s AND person_code=%s",
                 (rev, ceremony, person))
    conn.execute(
        "UPDATE pronunciation_clips SET status='withdrawn' WHERE ceremony=%s AND person_code=%s "
        "AND status IN ('queued','ready','verified')", (ceremony, person)
    )
    return row
