-- Operator billing is separate from a workshop's retail sales and payments.
CREATE TABLE IF NOT EXISTS owner_billing_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    tps_registration TEXT NOT NULL DEFAULT '',
    tvq_registration TEXT NOT NULL DEFAULT '',
    tps_rate TEXT NOT NULL DEFAULT '0',
    tvq_rate TEXT NOT NULL DEFAULT '0'
);
INSERT OR IGNORE INTO owner_billing_settings(id) VALUES (1);

CREATE TABLE IF NOT EXISTS owner_billing_merchants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    address TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS owner_billing_invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT UNIQUE,
    merchant_id INTEGER NOT NULL REFERENCES owner_billing_merchants(id),
    period TEXT NOT NULL,
    receipts INTEGER NOT NULL CHECK (receipts BETWEEN -100000000000 AND 100000000000),
    commission INTEGER NOT NULL CHECK (commission >= 0),
    subtotal INTEGER NOT NULL CHECK (subtotal >= 6900),
    tps INTEGER NOT NULL CHECK (tps >= 0),
    tvq INTEGER NOT NULL CHECK (tvq >= 0),
    total INTEGER NOT NULL CHECK (total = subtotal + tps + tvq),
    evidence TEXT NOT NULL,
    issuer_json TEXT NOT NULL,
    merchant_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    due_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'issued' CHECK (status IN ('issued', 'paid', 'cancelled')),
    payment_url TEXT NOT NULL DEFAULT '',
    paid_at TEXT NOT NULL DEFAULT '',
    payment_reference TEXT NOT NULL DEFAULT '',
    cancel_reason TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS owner_billing_active_month
    ON owner_billing_invoices(merchant_id, period) WHERE status != 'cancelled';

CREATE TABLE IF NOT EXISTS owner_billing_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES owner_billing_invoices(id),
    event TEXT NOT NULL,
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS owner_billing_events_invoice ON owner_billing_events(invoice_id, id);
