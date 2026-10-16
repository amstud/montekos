"""Technical reports, distinct from the retired automatic prediagnosis table."""
from .db import get_db


def initialize_diagnoses(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS repair_diagnoses (
        id INTEGER PRIMARY KEY, repair_id INTEGER NOT NULL REFERENCES repairs(id),
        report TEXT NOT NULL, author_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
        author_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1))""")
    columns={row['name'] for row in connection.execute('PRAGMA table_info(repair_photos)')}
    if 'diagnostic_id' not in columns:
        connection.execute('ALTER TABLE repair_photos ADD COLUMN diagnostic_id INTEGER REFERENCES repair_diagnoses(id)')
    connection.execute('CREATE INDEX IF NOT EXISTS repair_diagnoses_repair ON repair_diagnoses(repair_id,id)')
    connection.execute('CREATE INDEX IF NOT EXISTS repair_photos_diagnostic ON repair_photos(diagnostic_id)')
    # Repeated starts never replace reports. Even old photo-only diagnostics get
    # a preserved first report to which every existing attachment belongs.
    for repair in connection.execute("""SELECT r.* FROM repairs r WHERE NOT EXISTS
        (SELECT 1 FROM repair_diagnoses d WHERE d.repair_id=r.id) AND
        (trim(r.diagnosis)<>'' OR trim(r.diagnosis_tests)<>'' OR trim(r.diagnosis_action)<>'' OR
        EXISTS(SELECT 1 FROM repair_photos p WHERE p.repair_id=r.id AND p.kind='diagnosis'))""").fetchall():
        report='\n\n'.join(repair[key] for key in ('diagnosis_tests','diagnosis','diagnosis_action') if repair[key])
        connection.execute("""INSERT INTO repair_diagnoses(repair_id,report,created_at,updated_at)
            VALUES(?,?,?,?)""",(repair['id'],report,repair['created_at'],repair['created_at']))
    connection.execute("""UPDATE repair_photos SET diagnostic_id=(SELECT MIN(id) FROM repair_diagnoses d
        WHERE d.repair_id=repair_photos.repair_id) WHERE kind='diagnosis' AND diagnostic_id IS NULL""")


def reports_for_repair(repair_id):
    reports=[dict(row) for row in get_db().execute(
        'SELECT * FROM repair_diagnoses WHERE repair_id=? ORDER BY id DESC',(repair_id,))]
    photos=get_db().execute("SELECT * FROM repair_photos WHERE repair_id=? AND kind='diagnosis' ORDER BY id",(repair_id,)).fetchall()
    grouped={}
    for photo in photos:
        grouped.setdefault(photo['diagnostic_id'],[]).append(photo)
    for report in reports:
        report['photos']=grouped.get(report['id'],[])
    return reports


class DiagnosisConflict(ValueError):
    pass


ENGLISH={
    'Diagnostics techniques':'Technical diagnoses',
    'Nouveau diagnostic':'New diagnosis',
    'Modifier ce diagnostic':'Edit this diagnosis',
    'Diagnostic':'Diagnosis',
    'Rapport conservé de la version précédente':'Report retained from the previous version',
    'Aucun rapport rédigé.':'No written report.',
    'Ce diagnostic a été modifié. Rechargez la page avant de continuer.':'This diagnosis changed. Reload the page before continuing.',
    'Diagnostic introuvable pour cet appareil.':'Diagnosis not found for this device.',
    'Rechargez le diagnostic avant de le modifier.':'Reload the diagnosis before editing it.',
    'Diagnostic technique ajouté':'Technical diagnosis added',
    'Diagnostic technique modifié':'Technical diagnosis edited',
}
