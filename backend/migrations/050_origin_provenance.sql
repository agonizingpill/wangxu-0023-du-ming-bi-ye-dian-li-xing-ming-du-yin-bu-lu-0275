-- Same-origin (duplicate audio provenance) detection across people in one ceremony.
CREATE TABLE origin_labels (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    language text NOT NULL CHECK (language IN ('cmn','eng')),
    labelled_by text NOT NULL REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE origin_label_pairs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label_id bigint NOT NULL REFERENCES origin_labels(id),
    clip_a text NOT NULL REFERENCES pronunciation_clips(ref),
    clip_b text NOT NULL REFERENCES pronunciation_clips(ref),
    label boolean NOT NULL,
    features jsonb NOT NULL,
    CHECK (clip_a < clip_b),
    UNIQUE (clip_a, clip_b)
);
CREATE TABLE origin_models (
    ref text PRIMARY KEY,
    language text NOT NULL CHECK (language IN ('cmn','eng')),
    estimator text NOT NULL,
    feature_names text[] NOT NULL,
    coefficients jsonb NOT NULL,
    threshold double precision NOT NULL CHECK (threshold BETWEEN 0 AND 1),
    train_digest text NOT NULL CHECK (length(train_digest)=64),
    fitted_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE origin_model_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_ref text NOT NULL REFERENCES origin_models(ref),
    event text NOT NULL,
    actor text NOT NULL REFERENCES users(username),
    detail jsonb NOT NULL,
    happened_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE origin_training_pairs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_ref text NOT NULL REFERENCES origin_models(ref),
    fold text NOT NULL CHECK (fold IN ('train','accept')),
    label boolean NOT NULL,
    features jsonb NOT NULL,
    clip_a text NOT NULL REFERENCES pronunciation_clips(ref),
    clip_b text NOT NULL REFERENCES pronunciation_clips(ref),
    CHECK (clip_a < clip_b)
);
CREATE TABLE origin_findings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ceremony text NOT NULL REFERENCES ceremonies(code),
    clip_a text NOT NULL REFERENCES pronunciation_clips(ref),
    clip_b text NOT NULL REFERENCES pronunciation_clips(ref),
    score double precision NOT NULL CHECK (score BETWEEN 0 AND 1),
    features jsonb NOT NULL,
    a_start_ms integer NOT NULL CHECK (a_start_ms >= 0),
    a_end_ms integer NOT NULL CHECK (a_end_ms >= a_start_ms),
    b_start_ms integer NOT NULL CHECK (b_start_ms >= 0),
    b_end_ms integer NOT NULL CHECK (b_end_ms >= b_start_ms),
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open','dismissed','returned')),
    detected_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    decided_by text REFERENCES users(username),
    desk_note text,
    CHECK (clip_a < clip_b),
    UNIQUE (clip_a, clip_b)
);
CREATE INDEX origin_open_ceremony ON origin_findings(ceremony) WHERE status = 'open';
-- Holds are enforced in the application layer: one clip may be named by several
-- open findings at once, and every one of them must be resolved before release.
CREATE INDEX origin_open_clips_a ON origin_findings(clip_a) WHERE status = 'open';
CREATE INDEX origin_open_clips_b ON origin_findings(clip_b) WHERE status = 'open';
CREATE TABLE origin_reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    finding_id bigint NOT NULL REFERENCES origin_findings(id),
    action text NOT NULL CHECK (action IN ('dismiss','return_b','return_a')),
    reviewed_by text NOT NULL REFERENCES users(username),
    desk_note text NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT now()
);
