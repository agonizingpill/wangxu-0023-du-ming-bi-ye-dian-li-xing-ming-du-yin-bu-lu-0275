CREATE TABLE pronunciation_attestations (
    clip_ref text PRIMARY KEY REFERENCES pronunciation_clips(ref),
    exemplar_ref text NOT NULL REFERENCES phoneme_exemplars(ref),
    witnessed_by text NOT NULL REFERENCES users(username),
    matched_marshal_code boolean NOT NULL,
    desk_note text NOT NULL
);
CREATE TABLE rejected_takes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clip_ref text NOT NULL REFERENCES pronunciation_clips(ref),
    reason text NOT NULL,
    rejected_by text NOT NULL REFERENCES users(username),
    rejected_at timestamptz NOT NULL DEFAULT now()
);
