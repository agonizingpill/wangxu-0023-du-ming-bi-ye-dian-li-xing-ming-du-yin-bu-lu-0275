"""Assemble stage cues with immutable ordered identities and audio fingerprints."""
from hashlib import sha256
import json

from pydantic import BaseModel

from core.errors import DomainError
from domain import origin_provenance
from domain.roster import Code


class CuePublish(BaseModel):
    export_ref: Code


def build(conn, code):
    rows = conn.execute(
        "SELECT m.stage_number,m.cohort,m.display_name,c.permission,k.ref,k.hash_sha256,"
        "a.matched_marshal_code,count(*) OVER (PARTITION BY m.name_key)>1 AS duplicate "
        "FROM roster_members m LEFT JOIN pronunciation_consents c "
        "ON (c.ceremony,c.person_code,c.revision)=(m.ceremony,m.person_code,m.consent_revision) "
        "LEFT JOIN pronunciation_clips k ON "
        "(k.ceremony,k.person_code,k.consent_revision)=(m.ceremony,m.person_code,m.consent_revision) "
        "AND k.status='verified' LEFT JOIN pronunciation_attestations a ON a.clip_ref=k.ref "
        "WHERE m.ceremony=%s ORDER BY m.stage_number", (code,)
    ).fetchall()
    if not rows:
        raise DomainError(409, "Cue sheet needs at least one roster row")
    result = []
    for row in rows:
        cue = {"stage_number": row["stage_number"], "cohort": row["cohort"]}
        if row["permission"] == "silent":
            cue.update(kind="silent", display_name=None, clip_ref=None, clip_sha256=None)
        elif row["permission"] != "recorded" or row["matched_marshal_code"] is None:
            raise DomainError(409, "Every stage member needs permission and an approved recording or a silent direction")
        elif row["duplicate"] and not row["matched_marshal_code"]:
            raise DomainError(409, "A same-name roster addition requires marshal verification of the earlier witness")
        else:
            origin_provenance.assert_release_clear(conn, row["ref"])
            cue.update(kind="approved_clip", display_name=row["display_name"], clip_ref=row["ref"],
                       clip_sha256=row["hash_sha256"])
        result.append(cue)
    return result


def publish(conn, code, data, actor):
    lines = build(conn, code)
    digest = sha256(json.dumps(lines, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    sheet = conn.execute(
        "INSERT INTO cue_sheets(ceremony,export_ref,fingerprint,signed_by) VALUES (%s,%s,%s,%s) RETURNING *",
        (code, data.export_ref, digest, actor),
    ).fetchone()
    for cue in lines:
        conn.execute(
            "INSERT INTO cue_lines(ceremony,stage_number,cohort,kind,display_name,clip_ref,clip_sha256) "
            "VALUES (%(code)s,%(stage_number)s,%(cohort)s,%(kind)s,%(display_name)s,%(clip_ref)s,%(clip_sha256)s)",
            {"code": code, **cue},
        )
    conn.execute("UPDATE ceremonies SET sealed=true WHERE code=%s", (code,))
    return {"sheet": sheet, "cues": lines}


def inspect(conn, code):
    sheet = conn.execute("SELECT * FROM cue_sheets WHERE ceremony=%s", (code,)).fetchone()
    if sheet is None:
        raise DomainError(404, "No cue sheet has been sealed")
    cues = conn.execute(
        "SELECT stage_number,cohort,kind,display_name,clip_ref,clip_sha256 FROM cue_lines "
        "WHERE ceremony=%s ORDER BY stage_number", (code,),
    ).fetchall()
    return {"sheet": sheet, "cues": cues}
