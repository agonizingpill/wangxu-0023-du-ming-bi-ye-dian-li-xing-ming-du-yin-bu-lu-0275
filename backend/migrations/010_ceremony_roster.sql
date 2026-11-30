CREATE TABLE ceremonies (
    code text PRIMARY KEY,
    venue text NOT NULL,
    call_at timestamptz NOT NULL,
    sealed boolean NOT NULL DEFAULT false
);
CREATE TABLE roster_members (
    ceremony text NOT NULL REFERENCES ceremonies(code),
    person_code text NOT NULL,
    display_name text NOT NULL,
    name_key text NOT NULL,
    marshal_code text NOT NULL,
    cohort text NOT NULL,
    language text NOT NULL CHECK (language IN ('cmn','eng')),
    stage_number integer NOT NULL CHECK (stage_number BETWEEN 1 AND 9999),
    consent_revision integer NOT NULL DEFAULT 0 CHECK (consent_revision >= 0),
    PRIMARY KEY(ceremony,person_code),
    UNIQUE(ceremony,stage_number),
    UNIQUE(ceremony,marshal_code)
);
CREATE INDEX roster_name_collision ON roster_members(ceremony,name_key);
CREATE TABLE pronunciation_consents (
    ceremony text NOT NULL,
    person_code text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    permission text NOT NULL CHECK (permission IN ('recorded','silent')),
    consent_ref text NOT NULL UNIQUE,
    signed_by text NOT NULL REFERENCES users(username),
    PRIMARY KEY(ceremony,person_code,revision),
    FOREIGN KEY(ceremony,person_code) REFERENCES roster_members(ceremony,person_code)
);
