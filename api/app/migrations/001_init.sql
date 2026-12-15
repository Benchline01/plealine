-- Firm Memory schema. One database per firm, so no tenant column is needed.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email         text NOT NULL UNIQUE,
    name          text NOT NULL,
    password_hash text NOT NULL,
    role          text NOT NULL CHECK (role IN ('admin', 'partner', 'associate', 'clerk', 'hr')),
    phone         text UNIQUE,              -- registered number for WhatsApp access later
    active        boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE clients (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name       text NOT NULL UNIQUE,
    phones     text[] NOT NULL DEFAULT '{}',  -- used to file calls under the right client
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE matters (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id  uuid NOT NULL REFERENCES clients(id),
    name       text NOT NULL,
    code       text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE matter_members (
    matter_id uuid NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
    user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (matter_id, user_id)
);

-- Archive: one row per unique file content (de-duplicated within this firm only).
CREATE TABLE blobs (
    sha256      text PRIMARY KEY,
    size_bytes  bigint NOT NULL,
    stored_path text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE documents (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title        text NOT NULL,
    filename     text NOT NULL,
    mime         text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('document', 'meeting', 'voice_note')),
    matter_id    uuid REFERENCES matters(id),
    visibility   text NOT NULL CHECK (visibility IN ('matter', 'firm', 'hr')),
    blob_sha256  text NOT NULL REFERENCES blobs(sha256),
    version      integer NOT NULL DEFAULT 1,
    supersedes   uuid REFERENCES documents(id) ON DELETE SET NULL,
    uploaded_by  uuid REFERENCES users(id),
    retain_until date,
    status       text NOT NULL DEFAULT 'processing' CHECK (status IN ('processing', 'ready', 'failed')),
    error        text,
    meta         jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (visibility <> 'matter' OR matter_id IS NOT NULL)
);
CREATE INDEX documents_matter_idx ON documents (matter_id);

CREATE TABLE chunks (
    id          bigserial PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ord         integer NOT NULL,
    text        text NOT NULL,
    parent_text text NOT NULL,
    page        integer,
    start_sec   real,
    end_sec     real,
    speaker     text,
    embedding   vector({EMBED_DIM}) NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX chunks_document_idx ON chunks (document_id);
CREATE INDEX chunks_tsv_idx ON chunks USING gin (tsv);
CREATE INDEX chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);

-- Enrolled voices. Stored only with written consent; deleted when the person leaves.
CREATE TABLE speakers (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    user_id     uuid REFERENCES users(id) ON DELETE SET NULL,
    embedding   real[] NOT NULL,
    consent_ref text NOT NULL,           -- reference to the signed consent form
    consent_at  timestamptz NOT NULL DEFAULT now(),
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Append-only audit trail.
CREATE TABLE audit_log (
    id          bigserial PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    user_id     uuid REFERENCES users(id) ON DELETE SET NULL,
    action      text NOT NULL,
    target_type text,
    target_id   text,
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX audit_log_at_idx ON audit_log (at DESC);

CREATE FUNCTION audit_log_is_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_is_append_only();
