"""Persist candidate names from the bound language and submitted phoneme transcription."""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import clip_book, exemplar_library, phoneme_neighbors, roster


def get(conn, ref):
    return conn.execute("SELECT * FROM phoneme_suggestions WHERE clip_ref=%s", (ref,)).fetchone()


def rank(conn, ref):
    take = clip_book.clip(conn, ref)
    roster.ceremony(conn, take["ceremony"], change=True)
    take = clip_book.clip(conn, ref)
    viewer = clip_book.allowed(conn, take["ceremony"], take["person_code"])
    if take["status"] != "queued" or take["consent_revision"] != viewer["consent_revision"]:
        raise DomainError(409, "Take is no longer awaiting suggestions under its current permission")
    library = exemplar_library.samples(conn, viewer["language"])
    candidates, ambiguous, digest = phoneme_neighbors.nearest(take["tokens"], library)
    result = conn.execute(
        "INSERT INTO phoneme_suggestions(clip_ref,options,ambiguous,library_digest) VALUES (%s,%s,%s,%s)"
        " RETURNING *",
        (ref, Jsonb(candidates), ambiguous, digest),
    ).fetchone()
    conn.execute("UPDATE pronunciation_clips SET status='ready' WHERE ref=%s", (ref,))
    return result
