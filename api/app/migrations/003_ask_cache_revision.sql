CREATE TABLE ask_cache_revision (
    id smallint PRIMARY KEY CHECK (id = 1),
    revision bigint NOT NULL DEFAULT 1
);
INSERT INTO ask_cache_revision (id) VALUES (1);

-- Chunk replacement is committed with a documents update in the ingestion pipeline.

CREATE FUNCTION bump_ask_cache_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE ask_cache_revision SET revision = revision + 1 WHERE id = 1;
    RETURN NULL;
END;
$$;

CREATE TRIGGER users_ask_cache_revision AFTER INSERT OR UPDATE OR DELETE ON users
    FOR EACH STATEMENT EXECUTE FUNCTION bump_ask_cache_revision();
CREATE TRIGGER clients_ask_cache_revision AFTER INSERT OR UPDATE OR DELETE ON clients
    FOR EACH STATEMENT EXECUTE FUNCTION bump_ask_cache_revision();
CREATE TRIGGER matters_ask_cache_revision AFTER INSERT OR UPDATE OR DELETE ON matters
    FOR EACH STATEMENT EXECUTE FUNCTION bump_ask_cache_revision();
CREATE TRIGGER matter_members_ask_cache_revision AFTER INSERT OR UPDATE OR DELETE ON matter_members
    FOR EACH STATEMENT EXECUTE FUNCTION bump_ask_cache_revision();
CREATE TRIGGER documents_ask_cache_revision AFTER INSERT OR UPDATE OR DELETE ON documents
    FOR EACH STATEMENT EXECUTE FUNCTION bump_ask_cache_revision();
