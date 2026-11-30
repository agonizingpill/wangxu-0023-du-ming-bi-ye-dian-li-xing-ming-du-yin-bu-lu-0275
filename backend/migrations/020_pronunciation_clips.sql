CREATE TABLE phoneme_exemplars (
    ref text PRIMARY KEY,
    language text NOT NULL CHECK (language IN ('cmn','eng')),
    token_sequence text[] NOT NULL CHECK (cardinality(token_sequence) BETWEEN 2 AND 24)
);
CREATE TABLE pronunciation_clips (
    ref text PRIMARY KEY,
    ceremony text NOT NULL,
    person_code text NOT NULL,
    consent_revision integer NOT NULL,
    tokens text[] NOT NULL CHECK (cardinality(tokens) BETWEEN 2 AND 24),
    wav bytea NOT NULL CHECK (octet_length(wav) BETWEEN 100 AND 1000000),
    hash_sha256 text NOT NULL CHECK (length(hash_sha256)=64),
    duration_ms integer NOT NULL CHECK (duration_ms BETWEEN 120 AND 12000),
    uploader text NOT NULL REFERENCES users(username),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','ready','verified','rejected','withdrawn')),
    UNIQUE (ceremony,hash_sha256),
    FOREIGN KEY(ceremony,person_code,consent_revision)
        REFERENCES pronunciation_consents(ceremony,person_code,revision)
);
CREATE UNIQUE INDEX one_active_take
ON pronunciation_clips(ceremony,person_code) WHERE status IN ('queued','ready','verified');
CREATE TABLE phoneme_suggestions (
    clip_ref text PRIMARY KEY REFERENCES pronunciation_clips(ref),
    options jsonb NOT NULL,
    ambiguous boolean NOT NULL,
    library_digest text NOT NULL CHECK (length(library_digest)=64)
);
