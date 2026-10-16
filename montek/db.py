import sqlite3
import secrets
from pathlib import Path
from flask import current_app, g
DEFAULTS = {"shop":"Montek Solution","hourly_rate":"75","tps":"5","tvq":"9.975","language":"fr","ui_language":"fr"}

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=5)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("PRAGMA busy_timeout=5000")
    return g.db

def close_db(error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()

def _migrate_orders(connection):
    """Allow repair parts without inventing an inventory article or changing IDs."""
    columns={row["name"]:row for row in connection.execute("PRAGMA table_info(orders)")}
    expected={"kind","repair_id","label","reference","unit_cost","received_at"}
    if not columns["stock_id"]["notnull"] and expected.issubset(columns):
        return
    # No table references orders. Keep foreign keys enabled throughout this
    # transactional rebuild, including all stock and repair relationships.
    connection.execute("SAVEPOINT migrate_orders_v014")
    try:
        connection.execute("""CREATE TABLE orders_v014_new (
            id INTEGER PRIMARY KEY, stock_id INTEGER REFERENCES stock(id),
            qty INTEGER NOT NULL CHECK(qty>0), supplier TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT 'À commander', created_at TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'stock' CHECK(kind IN ('stock','repair')),
            repair_id INTEGER REFERENCES repairs(id), label TEXT NOT NULL DEFAULT '',
            reference TEXT NOT NULL DEFAULT '', unit_cost INTEGER NOT NULL DEFAULT 0 CHECK(unit_cost>=0 AND unit_cost<=100000000),
            received_at TEXT NOT NULL DEFAULT '',
            CHECK((kind='stock' AND stock_id IS NOT NULL AND repair_id IS NULL) OR (kind='repair' AND stock_id IS NULL)))""")
        defaults={"kind":"'stock'","repair_id":"NULL","label":"COALESCE(s.name,'')",
                  "reference":"COALESCE(s.sku,'')","unit_cost":"COALESCE(s.cost,0)","received_at":"''"}
        fields=("id","stock_id","qty","supplier","state","created_at",*defaults)
        selections=[f"o.{field}" if field in columns else defaults[field] for field in fields]
        connection.execute(f"""INSERT INTO orders_v014_new({','.join(fields)})
            SELECT {','.join(selections)} FROM orders o LEFT JOIN stock s ON s.id=o.stock_id""")
        connection.execute("DROP TABLE orders")
        connection.execute("ALTER TABLE orders_v014_new RENAME TO orders")
        connection.execute("RELEASE migrate_orders_v014")
    except Exception:
        connection.execute("ROLLBACK TO migrate_orders_v014")
        connection.execute("RELEASE migrate_orders_v014")
        raise

def initialize():
    connection = get_db()
    # The database stays on the workshop PC; phones access it through Flask.
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    connection.execute("INSERT OR IGNORE INTO workshop_meta(key,value) VALUES('workshop_id',?)",(secrets.token_hex(16),))
    migrations = {
        "repairs":{"client_id":"INTEGER REFERENCES clients(id)","external_ref":"TEXT NOT NULL DEFAULT ''",
                   "serial":"TEXT NOT NULL DEFAULT ''","photo":"TEXT NOT NULL DEFAULT ''",
                   "tax_tps":"TEXT NOT NULL DEFAULT '5'","tax_tvq":"TEXT NOT NULL DEFAULT '9.975'",
                   "device_type":"TEXT NOT NULL DEFAULT 'other'","brand":"TEXT NOT NULL DEFAULT ''",
                   "prediagnostic_state":"TEXT NOT NULL DEFAULT 'pending'",
                   "diagnostic_state":"TEXT NOT NULL DEFAULT 'pending'",
                   "diagnosis_tests":"TEXT NOT NULL DEFAULT ''","diagnosis_action":"TEXT NOT NULL DEFAULT ''",
                   "final_price":"INTEGER", "intake_at":"TEXT NOT NULL DEFAULT ''",
                   "handed_over_at":"TEXT NOT NULL DEFAULT ''",
                   "ready_at":"TEXT NOT NULL DEFAULT ''",
                   "acceptance_signature":"TEXT NOT NULL DEFAULT ''","acceptance_signed_at":"TEXT NOT NULL DEFAULT ''",
                   "exit_signature":"TEXT NOT NULL DEFAULT ''","exit_signed_at":"TEXT NOT NULL DEFAULT ''",
                   "handover_override":"TEXT NOT NULL DEFAULT ''",
                   "assigned_user_id":"INTEGER REFERENCES users(id)",
                   "estimated_price":"INTEGER CHECK(estimated_price BETWEEN 0 AND 100000000)",
                   "diagnostic_paid":"INTEGER NOT NULL DEFAULT 0 CHECK(diagnostic_paid IN (0,1))",
                   "diagnostic_waived":"INTEGER NOT NULL DEFAULT 0 CHECK(diagnostic_waived IN (0,1))",
                   "priority":"TEXT NOT NULL DEFAULT 'normal' CHECK(priority IN ('low','normal','high','urgent'))",
                   "diagnostic_paid_at":"TEXT NOT NULL DEFAULT ''",
                   "repair_paid":"INTEGER NOT NULL DEFAULT 0 CHECK(repair_paid IN (0,1))",
                   "repair_paid_at":"TEXT NOT NULL DEFAULT ''",
                   "repair_paid_amount":"INTEGER CHECK(repair_paid_amount BETWEEN 0 AND 100000000)"},
        "clients":{"last_name":"TEXT NOT NULL DEFAULT ''","first_name":"TEXT NOT NULL DEFAULT ''",
                   "phone":"TEXT NOT NULL DEFAULT ''","email":"TEXT NOT NULL DEFAULT ''","address":"TEXT NOT NULL DEFAULT ''"},
        "tasks":{"created_by":"TEXT NOT NULL DEFAULT ''",
                 "creator_user_id":"INTEGER REFERENCES users(id)",
                 "owner_user_id":"INTEGER REFERENCES users(id)"},
        "intakes":{"photo":"TEXT NOT NULL DEFAULT ''"},
        "quote_items":{"other":"INTEGER NOT NULL DEFAULT 0","credit":"INTEGER NOT NULL DEFAULT 0",
                       "hours":"TEXT NOT NULL DEFAULT '0'","rate":"INTEGER NOT NULL DEFAULT 0",
                       "source":"TEXT NOT NULL DEFAULT ''"},
    }
    added_repair_priority = False
    for table, fields in migrations.items():
        existing = {r["name"] for r in connection.execute(f"PRAGMA table_info({table})")}
        for column, definition in fields.items():
            if column not in existing:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                if table == 'repairs' and column == 'priority':
                    added_repair_priority = True
    if added_repair_priority:
        # Convert the old task-derived priority once. Later starts preserve an
        # explicit repair priority even if an urgent task is still open.
        connection.execute("""UPDATE repairs SET priority='urgent' WHERE id IN
            (SELECT repair_id FROM tasks WHERE priority='urgent' AND done=0 AND repair_id IS NOT NULL)""")
    _migrate_orders(connection)
    connection.execute("CREATE INDEX IF NOT EXISTS orders_kind_state ON orders(kind,state,id)")
    connection.execute("CREATE INDEX IF NOT EXISTS orders_repair ON orders(repair_id)")
    for key,value in DEFAULTS.items():
        connection.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",(key,value))
    connection.execute("UPDATE repairs SET diagnostic_state='completed' WHERE diagnostic_state='pending' AND trim(diagnosis)<>''")
    connection.execute("UPDATE repairs SET prediagnostic_state='completed' WHERE prediagnostic_state='pending' AND id IN (SELECT repair_id FROM diagnoses)")
    connection.execute("UPDATE repairs SET intake_at=created_at WHERE intake_at=''")
    for repair in connection.execute("SELECT * FROM repairs WHERE client_id IS NULL").fetchall():
        client = connection.execute("SELECT id FROM clients WHERE name=? AND contact=?",
                                    (repair["client"],repair["contact"])).fetchone()
        client_id = client["id"] if client else connection.execute(
            "INSERT INTO clients(name,contact) VALUES(?,?)",(repair["client"],repair["contact"])).lastrowid
        connection.execute("UPDATE repairs SET client_id=? WHERE id=?",(client_id,repair["id"]))
    connection.execute("CREATE INDEX IF NOT EXISTS tasks_owner_active ON tasks(owner_user_id,done,due)")
    connection.execute("CREATE INDEX IF NOT EXISTS repairs_assigned_status ON repairs(assigned_user_id,status,due)")
    # The retired approval status becomes an active repair. Preserve its history
    # and record the conversion once; later starts find no rows to convert.
    from .services import now
    for repair in connection.execute("SELECT id FROM repairs WHERE status='En attente d’accord'").fetchall():
        connection.execute("INSERT INTO events(repair_id,description,created_at) VALUES(?,?,?)",
                           (repair["id"],"Mise à jour : En attente d’accord → En réparation",now()))
        connection.execute("UPDATE repairs SET status='En réparation' WHERE id=?",(repair["id"],))
    from .repair_diagnoses import initialize_diagnoses
    initialize_diagnoses(connection)
    connection.execute("PRAGMA user_version=27")
    connection.commit()

def settings():
    return {r["key"]:r["value"] for r in get_db().execute("SELECT * FROM settings")}

def init_app(app):
    app.teardown_appcontext(close_db)
