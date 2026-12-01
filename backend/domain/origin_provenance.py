"""Same-origin screening, release holds and desk review of duplicate audio.

A take whose edited bytes (trim, gain, resample, mild speed change) match
another person's take in the same ceremony is held for desk review regardless
of its current approval state.  Review outcomes are deliberately narrow:

* ``dismiss`` releases only this one pair (a false alarm);
* ``return_a`` / ``return_b`` sends only the wrongly attached take back while
  any other open finding keeps holding both clips it names.

Re-running a scan never opens a second review for a pair that already has a
finding, and a dismissed pair is not re-opened automatically.
"""
from pydantic import BaseModel, StringConstraints
from psycopg.types.json import Jsonb
from typing import Annotated

from core.errors import DomainError
from core.jobs import enqueue
from domain import acoustics, clip_book, origin_model, roster

Code = roster.Code
Label = roster.Label

# A pair only becomes a finding when the discriminator is this confident.
HOLD_SCORE_FLOOR = 0.5
# The shared segment must cover at least this fraction of the shorter take.
# Unrelated recordings can contain brief coincidentally similar fragments;
# those fall below this floor and never reach the desk queue.
MIN_COVERAGE = 0.5
# Hard acoustic floor on the mean frame cosine.  On the labelled library,
# edited same-origin takes warp to >=0.99 frame cosine while genuinely
# different voices stay below ~0.2; 0.8 leaves a wide margin on both sides.
MIN_FRAME_COSINE = 0.8
# Exact byte duplicates inside one ceremony are already blocked at upload;
# origin screening covers the edited-but-same-source cases instead.


class OriginModelInput(BaseModel):
    ref: Code
    language: roster.Language


class LabelPairInput(BaseModel):
    clip_a: Code
    clip_b: Code
    same_origin: bool


class ReviewInput(BaseModel):
    action: Annotated[str, StringConstraints(pattern=r"^(dismiss|return_a|return_b)$")]
    desk_note: Label


def active_model(conn, language: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM origin_models WHERE language=%s ORDER BY fitted_at DESC, ref DESC LIMIT 1",
        (language,),
    ).fetchone()


def _pair_key(ref_a: str, ref_b: str) -> tuple[str, str]:
    first, second = sorted((ref_a, ref_b))
    return first, second


def _labelled_library(conn, language: str) -> list[dict]:
    rows = conn.execute(
        "SELECT p.clip_a, p.clip_b, p.label, p.features "
        "FROM origin_label_pairs p JOIN origin_labels l ON l.id=p.label_id "
        "WHERE l.language=%s ORDER BY p.id", (language,),
    ).fetchall()
    if not rows:
        raise DomainError(409, "Annotated same-origin library is empty for this language")
    return [dict(row) for row in rows]


def label_pair(conn, data: LabelPairInput, actor: str) -> dict:
    """Register an annotated pair; features are computed from the raw takes."""
    clip_a_ref, clip_b_ref = _pair_key(data.clip_a, data.clip_b)
    clip_a = clip_book.clip(conn, clip_a_ref)
    clip_b = clip_book.clip(conn, clip_b_ref)
    if clip_a["ceremony"] != clip_b["ceremony"]:
        raise DomainError(409, "Annotated pairs must come from the same ceremony")
    member = roster.member(conn, clip_a["ceremony"], clip_a["person_code"])
    overlap = acoustics.compare_wav(_wav(conn, clip_a_ref), _wav(conn, clip_b_ref))
    existing = conn.execute(
        "SELECT id FROM origin_label_pairs WHERE clip_a=%s AND clip_b=%s",
        (clip_a_ref, clip_b_ref),
    ).fetchone()
    if existing is not None:
        return conn.execute(
            "UPDATE origin_label_pairs SET label=%s,features=%s WHERE id=%s RETURNING *",
            (data.same_origin, Jsonb(acoustics.feature_vector(overlap)), existing["id"]),
        ).fetchone()
    label = conn.execute(
        "INSERT INTO origin_labels(language,labelled_by) VALUES (%s,%s) RETURNING id",
        (member["language"], actor),
    ).fetchone()
    return conn.execute(
        "INSERT INTO origin_label_pairs(label_id,clip_a,clip_b,label,features) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (label["id"], clip_a_ref, clip_b_ref, data.same_origin,
         Jsonb(acoustics.feature_vector(overlap))),
    ).fetchone()


def _wav(conn, ref: str) -> bytes:
    return conn.execute("SELECT wav FROM pronunciation_clips WHERE ref=%s", (ref,)).fetchone()["wav"]


def train(conn, data: OriginModelInput, actor: str) -> dict:
    language = data.language.value
    library = _labelled_library(conn, language)
    fitted = origin_model.fit(data.ref, language, library)
    existing = conn.execute("SELECT 1 FROM origin_models WHERE ref=%s", (data.ref,)).fetchone()
    if existing is not None:
        raise DomainError(409, "An origin model with this ref already exists")
    row = conn.execute(
        "INSERT INTO origin_models(ref,language,estimator,feature_names,coefficients,threshold,"
        "train_digest) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (fitted.ref, language, "logistic-regression", list(fitted.feature_names),
         Jsonb({"weights": fitted.weights, "bias": fitted.bias}),
         fitted.threshold, fitted.digest),
    ).fetchone()
    for fold, rows in (("train", fitted.train_rows), ("accept", fitted.accept_rows)):
        for item in rows:
            conn.execute(
                "INSERT INTO origin_training_pairs(model_ref,fold,label,features,clip_a,clip_b) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (row["ref"], fold, item["label"], Jsonb(item["features"]),
                 item["clip_a"], item["clip_b"]),
            )
    conn.execute(
        "INSERT INTO origin_model_audit(model_ref,event,actor,detail) VALUES (%s,%s,%s,%s)",
        (row["ref"], "fitted", actor, Jsonb(fitted.metrics)),
    )
    return {"model": row, "metrics": fitted.metrics}


def _candidate_clips(conn, ceremony: str) -> list[dict]:
    """Clips that still participate in the release flow, across people."""
    return conn.execute(
        "SELECT ref,ceremony,person_code,wav,hash_sha256,status,duration_ms "
        "FROM pronunciation_clips WHERE ceremony=%s AND status <> 'withdrawn' "
        "ORDER BY ref", (ceremony,),
    ).fetchall()


def scan_ceremony(conn, ceremony: str) -> dict:
    """Compare every cross-person pair; open one finding per suspicious pair."""
    roster.ceremony(conn, ceremony, change=True)
    clips = _candidate_clips(conn, ceremony)
    languages = {
        row["person_code"]: row["language"]
        for row in conn.execute(
            "SELECT person_code,language FROM roster_members WHERE ceremony=%s", (ceremony,)
        ).fetchall()
    }
    models: dict[str, dict] = {}
    missing_languages: set[str] = set()
    opened, skipped, evaluated = [], [], 0
    for i, clip_a in enumerate(clips):
        for clip_b in clips[i + 1:]:
            if clip_a["person_code"] == clip_b["person_code"]:
                continue  # same person's retakes are a desk judgement, not a cross-person hold
            key_a, key_b = _pair_key(clip_a["ref"], clip_b["ref"])
            prior = conn.execute(
                "SELECT id,status FROM origin_findings WHERE clip_a=%s AND clip_b=%s",
                (key_a, key_b),
            ).fetchone()
            if prior is not None:
                skipped.append({"pair": [key_a, key_b], "existing": prior["status"]})
                continue
            lang_a = languages.get(clip_a["person_code"], "cmn")
            lang_b = languages.get(clip_b["person_code"], "cmn")
            if lang_a != lang_b or lang_a in missing_languages:
                continue  # the discriminator is fitted per language
            language = lang_a
            if language not in models:
                model = active_model(conn, language)
                if model is None:
                    # No discriminator yet: skip this language rather than fail
                    # the whole scan; it will be screened after a model is fitted.
                    missing_languages.add(language)
                    continue
                models[language] = model
            overlap = acoustics.compare_wav(clip_a["wav"], clip_b["wav"])
            evaluated += 1
            probability = origin_model.score(models[language],
                                             acoustics.feature_vector(overlap))
            if (probability < HOLD_SCORE_FLOOR or overlap.coverage < MIN_COVERAGE
                    or overlap.score < MIN_FRAME_COSINE):
                continue
            finding = conn.execute(
                "INSERT INTO origin_findings(ceremony,clip_a,clip_b,score,features,"
                "a_start_ms,a_end_ms,b_start_ms,b_end_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "RETURNING id,clip_a,clip_b,score,a_start_ms,a_end_ms,b_start_ms,b_end_ms",
                (ceremony, key_a, key_b, round(probability, 6),
                 Jsonb({"acoustic": acoustics.feature_vector(overlap),
                        "overlap": overlap.__dict__}),
                 overlap.a_start_ms, overlap.a_end_ms,
                 overlap.b_start_ms, overlap.b_end_ms),
            ).fetchone()
            opened.append(dict(finding))
    return {"ceremony": ceremony, "evaluated_pairs": evaluated,
            "opened": len(opened), "skipped": skipped, "findings": opened}


def open_findings_for(conn, clip_ref: str) -> list[dict]:
    return conn.execute(
        "SELECT * FROM origin_findings WHERE status='open' AND (%s IN (clip_a,clip_b)) "
        "ORDER BY id", (clip_ref,),
    ).fetchall()


def assert_release_clear(conn, clip_ref: str) -> None:
    """Gate used by attestation and cue sealing before a take can be released."""
    blocked = open_findings_for(conn, clip_ref)
    if blocked:
        raise DomainError(409, "Take is held by an unresolved same-origin duplicate finding")


def list_findings(conn, ceremony: str, status: str | None = None) -> list[dict]:
    sql = ("SELECT f.*, ra.person_code AS person_a, rb.person_code AS person_b, "
           "ka.hash_sha256 AS hash_a, kb.hash_sha256 AS hash_b "
           "FROM origin_findings f "
           "JOIN pronunciation_clips ka ON ka.ref=f.clip_a "
           "JOIN pronunciation_clips kb ON kb.ref=f.clip_b "
           "JOIN roster_members ra ON (ra.ceremony,ra.person_code)=(ka.ceremony,ka.person_code) "
           "JOIN roster_members rb ON (rb.ceremony,rb.person_code)=(kb.ceremony,kb.person_code) "
           "WHERE f.ceremony=%s")
    params: list = [ceremony]
    if status:
        sql += " AND f.status=%s"
        params.append(status)
    sql += " ORDER BY f.id"
    return conn.execute(sql, params).fetchall()


def review(conn, finding_id: int, data: ReviewInput, actor: str) -> dict:
    finding = conn.execute(
        "SELECT * FROM origin_findings WHERE id=%s FOR UPDATE", (finding_id,)
    ).fetchone()
    if finding is None:
        raise DomainError(404, "Same-origin finding not found")
    if finding["status"] != "open":
        raise DomainError(409, "This pair already has a recorded desk decision")
    clip_a = clip_book.clip(conn, finding["clip_a"])
    clip_b = clip_book.clip(conn, finding["clip_b"])
    if clip_a["uploader"] == actor or clip_b["uploader"] == actor:
        raise DomainError(409, "A different desk witness must review the duplicate finding")

    wrong_ref = None
    if data.action == "dismiss":
        new_status = "dismissed"
    else:
        new_status = "returned"
        wrong_ref = finding["clip_a"] if data.action == "return_a" else finding["clip_b"]
        target = clip_book.clip(conn, wrong_ref)
        if target["status"] == "withdrawn":
            raise DomainError(409, "The wrongly attached take is already withdrawn")
        conn.execute(
            "INSERT INTO rejected_takes(clip_ref,reason,rejected_by) VALUES (%s,%s,%s)",
            (wrong_ref, f"same-origin finding {finding_id}: {data.desk_note}", actor),
        )
        conn.execute("UPDATE pronunciation_clips SET status='rejected' WHERE ref=%s", (wrong_ref,))
    conn.execute(
        "UPDATE origin_findings SET status=%s,decided_at=now(),decided_by=%s,desk_note=%s "
        "WHERE id=%s", (new_status, actor, data.desk_note, finding_id),
    )
    conn.execute(
        "INSERT INTO origin_reviews(finding_id,action,reviewed_by,desk_note) "
        "VALUES (%s,%s,%s,%s) RETURNING *",
        (finding_id, data.action, actor, data.desk_note),
    )
    remaining = open_findings_for(conn, wrong_ref) if wrong_ref else []
    return {"finding_id": finding_id, "action": data.action,
            "returned_clip": wrong_ref,
            "still_held": [item["id"] for item in remaining]}


def queue_scan(conn, ceremony: str) -> dict:
    roster.ceremony(conn, ceremony)
    return {"job": enqueue(conn, "scan_origin", {"ceremony": ceremony})}
