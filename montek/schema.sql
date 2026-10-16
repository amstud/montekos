CREATE TABLE IF NOT EXISTS clients (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, contact TEXT NOT NULL DEFAULT '',
 language TEXT NOT NULL DEFAULT 'fr', notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS repairs (
 id INTEGER PRIMARY KEY, client TEXT NOT NULL, contact TEXT NOT NULL DEFAULT '',
 model TEXT NOT NULL, problem TEXT NOT NULL, accessories TEXT NOT NULL DEFAULT '',
 location TEXT NOT NULL DEFAULT 'Réception', due TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'À diagnostiquer', diagnosis TEXT NOT NULL DEFAULT '',
 approved INTEGER NOT NULL DEFAULT 0 CHECK(approved IN (0,1)), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quote_items (
 id INTEGER PRIMARY KEY, repair_id INTEGER NOT NULL REFERENCES repairs(id),
 label TEXT NOT NULL, part INTEGER NOT NULL CHECK(part>=0),
 shipping INTEGER NOT NULL CHECK(shipping>=0), labor INTEGER NOT NULL CHECK(labor>=0)
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, repair_id INTEGER NOT NULL REFERENCES repairs(id),
 description TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pickup_contacts (
 id INTEGER PRIMARY KEY, repair_id INTEGER NOT NULL REFERENCES repairs(id),
 kind TEXT NOT NULL CHECK(kind IN ('call_out','call_in','message','plan')),
 outcome TEXT NOT NULL DEFAULT '' CHECK(outcome IN ('','answered','unanswered')),
 channel TEXT NOT NULL DEFAULT '' CHECK(channel IN ('','sms','email','other')),
 notes TEXT NOT NULL DEFAULT '', promised_at TEXT NOT NULL DEFAULT '',
 promise_updated INTEGER NOT NULL DEFAULT 0 CHECK(promise_updated IN (0,1)),
 creator_user_id INTEGER REFERENCES users(id), created_by TEXT NOT NULL DEFAULT '',
 contact_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pickup_contacts_repair ON pickup_contacts(repair_id,id);
CREATE TABLE IF NOT EXISTS tasks (
 id INTEGER PRIMARY KEY, repair_id INTEGER REFERENCES repairs(id),
 title TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT '', due TEXT NOT NULL,
 priority TEXT NOT NULL DEFAULT 'normal', done INTEGER NOT NULL DEFAULT 0 CHECK(done IN (0,1))
);
CREATE TABLE IF NOT EXISTS stock (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, sku TEXT NOT NULL DEFAULT '',
 location TEXT NOT NULL DEFAULT '', qty INTEGER NOT NULL CHECK(qty>=0),
 minimum INTEGER NOT NULL CHECK(minimum>=0), cost INTEGER NOT NULL CHECK(cost>=0)
);
CREATE TABLE IF NOT EXISTS stock_moves (
 id INTEGER PRIMARY KEY, stock_id INTEGER NOT NULL REFERENCES stock(id),
 delta INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
 id INTEGER PRIMARY KEY, stock_id INTEGER REFERENCES stock(id),
 qty INTEGER NOT NULL CHECK(qty>0), supplier TEXT NOT NULL DEFAULT '',
 state TEXT NOT NULL DEFAULT 'À commander', created_at TEXT NOT NULL,
 kind TEXT NOT NULL DEFAULT 'stock' CHECK(kind IN ('stock','repair')),
 repair_id INTEGER REFERENCES repairs(id), label TEXT NOT NULL DEFAULT '',
 reference TEXT NOT NULL DEFAULT '', unit_cost INTEGER NOT NULL DEFAULT 0 CHECK(unit_cost>=0 AND unit_cost<=100000000),
 received_at TEXT NOT NULL DEFAULT '',
 CHECK((kind='stock' AND stock_id IS NOT NULL AND repair_id IS NULL) OR (kind='repair' AND stock_id IS NULL))
);
CREATE TABLE IF NOT EXISTS diagnoses (
 id INTEGER PRIMARY KEY, repair_id INTEGER NOT NULL REFERENCES repairs(id),
 symptom TEXT NOT NULL, answers TEXT NOT NULL, summary TEXT NOT NULL,
 estimate INTEGER NOT NULL CHECK(estimate>=0), confirmed_costs INTEGER NOT NULL DEFAULT 0,
 danger INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guide_runs (
 id INTEGER PRIMARY KEY, repair_id INTEGER REFERENCES repairs(id),
 guide_key TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0,
 done INTEGER NOT NULL DEFAULT 0 CHECK(done IN (0,1)), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intakes (
 id INTEGER PRIMARY KEY,
 last_name TEXT NOT NULL, first_name TEXT NOT NULL, phone TEXT NOT NULL, email TEXT NOT NULL,
 address TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT 'fr',
 device_type TEXT NOT NULL DEFAULT 'other', brand TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
 serial TEXT NOT NULL DEFAULT '', problem TEXT NOT NULL DEFAULT '', accessories TEXT NOT NULL DEFAULT '',
 acceptance_signature TEXT NOT NULL DEFAULT '', acceptance_signed_at TEXT NOT NULL DEFAULT '',
 received_at TEXT NOT NULL, repair_id INTEGER REFERENCES repairs(id), photo TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS repair_photos (
 id INTEGER PRIMARY KEY, repair_id INTEGER NOT NULL REFERENCES repairs(id),
 kind TEXT NOT NULL DEFAULT 'diagnosis' CHECK(kind='diagnosis'),
 photo TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_repairs_due ON repairs(due);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due);
CREATE INDEX IF NOT EXISTS idx_quote_repair ON quote_items(repair_id);
CREATE INDEX IF NOT EXISTS idx_repair_photos ON repair_photos(repair_id,kind);
CREATE TABLE IF NOT EXISTS price_products (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '',
 sku TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL CHECK(price>=0 AND price<=100000000),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_product_photos (
 id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES price_products(id) ON DELETE CASCADE,
 photo TEXT NOT NULL, feature TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_price_product_photos ON price_product_photos(product_id);
CREATE TABLE IF NOT EXISTS workshop_meta (
 key TEXT PRIMARY KEY, value TEXT NOT NULL
);
