"""Role-limited take intake with byte fingerprints and consent binding."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from core.jobs import enqueue
from domain import exemplar_library, roster, wav_validation

META = "ref,ceremony,person_code,consent_revision,tokens,hash_sha256,duration_ms,uploader,status"


class TakeInput(BaseModel):
    ref: roster.Code
    wav_base64: str = Field(min_length=100, max_length=1_333_340)
    tokens: exemplar_library.Phonemes


def clip(conn, ref):
    row = conn.execute(f"SELECT {META} FROM pronunciation_clips WHERE ref=%s", (ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Pronunciation take not found")
    return row


def allowed(conn, code, person):
    member = roster.member(conn, code, person)
    if member["permission"] != "recorded":
        raise DomainError(409, "Active recording permission is required for this roster member")
    return member


def upload(conn, code, person, data, user):
    member = allowed(conn, code, person)
    if len(exemplar_library.samples(conn, member["language"])) < 3:
        raise DomainError(409, "Three same-language curated phoneme exemplars are required")
    wav, checksum, duration = wav_validation.decode(data.wav_base64)
    row = conn.execute(
        "INSERT INTO pronunciation_clips(ref,ceremony,person_code,consent_revision,tokens,wav,hash_sha256,"
        "duration_ms,uploader) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING " + META,
        (data.ref, code, person, member["consent_revision"], data.tokens, wav, checksum, duration, user),
    ).fetchone()
    job = enqueue(conn, "suggest_pronunciation", {"ref": data.ref})
    # Re-screen the whole ceremony so two takes submitted together still find
    # each other; existing findings are never duplicated.
    enqueue(conn, "scan_origin", {"ceremony": code})
    return {"clip": row, "job": job}


def audio(conn, document, member):
    if document["consent_revision"] != member["consent_revision"] or document["status"] == "withdrawn":
        raise DomainError(409, "Take belongs to an earlier recording permission")
    return conn.execute("SELECT wav FROM pronunciation_clips WHERE ref=%s", (document["ref"],)).fetchone()["wav"]
