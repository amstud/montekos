-- No credentials, buyer card details or unverified invoices are stored here.
CREATE TABLE IF NOT EXISTS square_locations (
    id TEXT NOT NULL, environment TEXT NOT NULL, credential_hash TEXT NOT NULL,
    name TEXT NOT NULL, currency TEXT NOT NULL, country TEXT NOT NULL,
    PRIMARY KEY (id,environment,credential_hash)
);
CREATE TABLE IF NOT EXISTS square_device_pairs (
    id INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
    environment TEXT NOT NULL, credential_hash TEXT NOT NULL,
    location_id TEXT NOT NULL, name TEXT NOT NULL, remote_id TEXT,
    code TEXT NOT NULL DEFAULT '', pair_by TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'UNKNOWN', device_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS square_payment_attempts (
    id INTEGER PRIMARY KEY, owner_key TEXT NOT NULL, cart_checkout_key TEXT NOT NULL,
    cart_revision INTEGER NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
    reference_id TEXT NOT NULL UNIQUE, snapshot TEXT NOT NULL,
    environment TEXT NOT NULL, credential_hash TEXT NOT NULL,
    location_id TEXT NOT NULL, device_id TEXT NOT NULL,
    remote_checkout_id TEXT UNIQUE,
    status TEXT NOT NULL CHECK(status IN ('UNKNOWN','PENDING','IN_PROGRESS','CANCEL_REQUESTED','VERIFYING','CANCELED','REJECTED','COMPLETED')),
    remote_status TEXT NOT NULL DEFAULT '', payment_ids TEXT NOT NULL DEFAULT '[]',
    invoice_id INTEGER REFERENCES sales_invoices(id),
    error_code TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS square_attempt_cart ON square_payment_attempts(owner_key,cart_checkout_key,id DESC);
-- Intent creation is serialized by BEGIN IMMEDIATE and explicit owner/device
-- checks. A late completion of an older cancellation must remain recordable
-- even when a newer intent exists, so status indexes are not unique.
CREATE INDEX IF NOT EXISTS square_unresolved_owner ON square_payment_attempts(owner_key,status);
CREATE INDEX IF NOT EXISTS square_unresolved_device ON square_payment_attempts(environment,device_id,status);
