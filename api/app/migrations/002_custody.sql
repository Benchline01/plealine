-- Chain of custody: who added each file, from where, and a tamper-evident ledger.

ALTER TABLE documents ADD COLUMN provenance jsonb NOT NULL DEFAULT '{}'::jsonb;

-- Each entry's hash covers its own fields and the previous entry's hash (an HMAC chain keyed by a
-- server secret). Changing, inserting or removing an entry breaks every hash after it.
CREATE TABLE ledger (
    id          bigserial PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    event       text NOT NULL CHECK (event IN ('added', 'deleted')),
    document_id uuid NOT NULL,           -- kept after the document is deleted
    sha256      text NOT NULL,
    actor_id    uuid,
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    prev_hash   text NOT NULL,
    entry_hash  text NOT NULL UNIQUE
);
CREATE INDEX ledger_document_idx ON ledger (document_id);

CREATE FUNCTION ledger_is_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ledger is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER ledger_no_update BEFORE UPDATE OR DELETE ON ledger
    FOR EACH ROW EXECUTE FUNCTION ledger_is_append_only();
