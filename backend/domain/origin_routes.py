"""Annotated origin library, discriminator fitting, scans and desk review."""
from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain import clip_book, origin_provenance, roster

router = APIRouter(tags=["Same-origin duplicate screening"])


@router.post("/origin/labels", status_code=201)
def add_label(data: origin_provenance.LabelPairInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        take = clip_book.clip(conn, data.clip_a)
        roster.ceremony(conn, take["ceremony"], change=True)
        return origin_provenance.label_pair(conn, data, user["username"])


@router.post("/origin/models", status_code=201)
def fit_model(data: origin_provenance.OriginModelInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        return origin_provenance.train(conn, data, user["username"])


@router.get("/origin/models")
def models(_user=Depends(allow("operator", "admin", "viewer"))):
    with transaction() as conn:
        return conn.execute(
            "SELECT ref,language,estimator,threshold,train_digest,fitted_at "
            "FROM origin_models ORDER BY language,fitted_at DESC"
        ).fetchall()


@router.post("/ceremonies/{code}/origin-scan", status_code=202)
def scan(code: roster.Code, user=Depends(allow("admin"))):
    with transaction() as conn:
        roster.ceremony(conn, code, change=True)
        return origin_provenance.queue_scan(conn, code)


@router.get("/ceremonies/{code}/origin-findings")
def findings(code: roster.Code, status: str | None = Query(None, pattern="^(open|dismissed|returned)$"),
             _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        roster.ceremony(conn, code)
        return {"findings": origin_provenance.list_findings(conn, code, status)}


@router.post("/origin-findings/{finding_id}/review", status_code=201)
def review(finding_id: int, data: origin_provenance.ReviewInput, user=Depends(allow("admin"))):
    with transaction() as conn:
        return origin_provenance.review(conn, finding_id, data, user["username"])
