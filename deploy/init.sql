-- Schema of record for P02. The API also runs an idempotent CREATE TABLE IF NOT EXISTS
-- (SQLAlchemy create_all) at start-up, so this file and the ORM model must stay equivalent.
CREATE TABLE IF NOT EXISTS model_invocations (
    id              VARCHAR(36) PRIMARY KEY,
    tenant_id       VARCHAR(80) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    fingerprint     VARCHAR(64) NOT NULL,
    status          VARCHAR(24) NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT now(),
    record          JSONB NOT NULL,
    CONSTRAINT uq_invocation_idempotency UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_model_invocations_tenant_id ON model_invocations (tenant_id);
