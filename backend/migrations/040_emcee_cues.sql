CREATE TABLE cue_sheets (
    ceremony text PRIMARY KEY REFERENCES ceremonies(code),
    export_ref text NOT NULL UNIQUE,
    fingerprint text NOT NULL CHECK (length(fingerprint)=64),
    signed_by text NOT NULL REFERENCES users(username)
);
CREATE TABLE cue_lines (
    ceremony text NOT NULL REFERENCES cue_sheets(ceremony),
    stage_number integer NOT NULL,
    cohort text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('approved_clip','silent')),
    display_name text,
    clip_ref text REFERENCES pronunciation_attestations(clip_ref),
    clip_sha256 text,
    PRIMARY KEY(ceremony,stage_number),
    CHECK ((kind='silent' AND display_name IS NULL AND clip_ref IS NULL AND clip_sha256 IS NULL)
        OR (kind='approved_clip' AND display_name IS NOT NULL AND clip_ref IS NOT NULL AND length(clip_sha256)=64))
);
