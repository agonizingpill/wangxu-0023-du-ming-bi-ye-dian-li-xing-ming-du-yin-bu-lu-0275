"""Maintain the example library used for candidate ranking."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import exemplar_library

router = APIRouter(prefix="/exemplars", tags=["Phoneme exemplar library"])


@router.get("")
def coverage(_user=Depends(allow())):
    with transaction() as conn:
        return {"languages": conn.execute(
            "SELECT language,count(*) AS exemplars FROM phoneme_exemplars GROUP BY language ORDER BY language"
        ).fetchall()}


@router.post("", status_code=201)
def add(data: exemplar_library.ExemplarInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return exemplar_library.add(conn, data)
