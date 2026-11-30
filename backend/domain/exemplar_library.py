"""Curated phoneme tokens used as examples, separate from private take waveforms."""
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from domain.roster import Code, Language

Phonemes = Annotated[
    list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,11}$")]], Field(min_length=2, max_length=24)
]


class ExemplarInput(BaseModel):
    ref: Code
    language: Language
    token_sequence: Phonemes


def add(conn, data):
    return conn.execute(
        "INSERT INTO phoneme_exemplars(ref,language,token_sequence) VALUES (%s,%s,%s) RETURNING *",
        (data.ref, data.language.value, data.token_sequence),
    ).fetchone()


def samples(conn, language):
    return conn.execute(
        "SELECT ref,token_sequence FROM phoneme_exemplars WHERE language=%s ORDER BY ref LIMIT 240", (language,)
    ).fetchall()
