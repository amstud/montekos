-- Drafts are server-side and scoped to the account; historical invoices are snapshots.
CREATE TABLE IF NOT EXISTS shopping_carts (
    owner_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
    checkout_key TEXT NOT NULL UNIQUE,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sales_invoices (
    id INTEGER PRIMARY KEY,
    checkout_key TEXT NOT NULL UNIQUE,
    owner_key TEXT NOT NULL,
    creator_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    creator_name TEXT NOT NULL DEFAULT '',
    customer_name TEXT NOT NULL DEFAULT '',
    shop_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payment_method TEXT NOT NULL CHECK(payment_method IN ('card','cash')),
    discount_type TEXT NOT NULL CHECK(discount_type IN ('none','fixed','percent')),
    discount_value TEXT NOT NULL DEFAULT '0',
    fee INTEGER NOT NULL DEFAULT 0 CHECK(fee BETWEEN 0 AND 100000000),
    fee_label TEXT NOT NULL DEFAULT '',
    subtotal INTEGER NOT NULL CHECK(subtotal BETWEEN 0 AND 1000000000000),
    discount INTEGER NOT NULL CHECK(discount>=0 AND discount<=subtotal),
    taxable INTEGER NOT NULL CHECK(taxable=subtotal-discount+fee),
    tps INTEGER NOT NULL CHECK(tps BETWEEN 0 AND 1000000000000),
    tvq INTEGER NOT NULL CHECK(tvq BETWEEN 0 AND 1000000000000),
    total INTEGER NOT NULL CHECK(total=taxable+tps+tvq AND total<=1000000000000),
    tps_rate TEXT NOT NULL,
    tvq_rate TEXT NOT NULL,
    cash_payable INTEGER CHECK(cash_payable BETWEEN 0 AND 1000000000000),
    cash_received INTEGER CHECK(cash_received BETWEEN 0 AND 1000000000000),
    cash_change INTEGER CHECK(cash_change BETWEEN 0 AND 1000000000000),
    cash_tender TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT 'manual' CHECK(provider IN ('manual','square')),
    square_checkout_id TEXT NOT NULL DEFAULT '',
    square_payment_ids TEXT NOT NULL DEFAULT '[]',
    square_environment TEXT NOT NULL DEFAULT '' CHECK(square_environment IN ('','sandbox','production'))
);
CREATE INDEX IF NOT EXISTS sales_invoice_date ON sales_invoices(created_at,id);
CREATE TABLE IF NOT EXISTS sales_invoice_items (
    id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES sales_invoices(id) ON DELETE CASCADE,
    product_id INTEGER REFERENCES price_products(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    sku TEXT NOT NULL DEFAULT '',
    unit_price INTEGER NOT NULL CHECK(unit_price BETWEEN 0 AND 100000000),
    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 999),
    line_total INTEGER NOT NULL CHECK(line_total=unit_price*quantity)
);
CREATE INDEX IF NOT EXISTS sales_items_invoice ON sales_invoice_items(invoice_id,id);
