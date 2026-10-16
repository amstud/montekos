"""Versioned customer consent; upgrades never invent historical acceptance."""
from datetime import datetime

POLICY_VERSION = "montek-2026-10-13"
POLICIES = (
    "Le magasin n’est pas responsable des données dans les ordinateurs, téléphones, tablettes ou autres appareils électroniques lors de la réparation.",
    "Tout matériel laissé au magasin pour réparation ou diagnostic plus de 3 mois sera facturé 100 $ chaque mois supplémentaire jusqu’au 6e mois. À ce moment, le magasin pourra recycler la pièce sans préavis.",
    "Si le client annule la réparation et reprend son matériel durant le travail, les heures et les pièces utilisées seront facturées et devront être payées avant de récupérer le matériel.",
    "Les réparations après des dégâts d’eau ne sont pas garanties.",
)
INTAKE_LEGACY_DEFAULTS = {"completion": "legacy", "policy_version": "", "policies_accepted_at": "",
                          "diagnostic_consent": 0, "policy_1": 0, "policy_2": 0,
                          "policy_3": 0, "policy_4": 0, "reviewed_at": "", "assigned_user_id": None}


def init_intake_schema(connection):
    columns = {row[1] for row in connection.execute("PRAGMA table_info(intakes)")}
    for name, value in INTAKE_LEGACY_DEFAULTS.items():
        if name not in columns:
            if value is None:
                definition = "INTEGER REFERENCES users(id) ON DELETE SET NULL"
            elif type(value) is int:
                definition = "INTEGER NOT NULL DEFAULT 0 CHECK(" + name + " IN (0,1))"
            else:
                definition = "TEXT NOT NULL DEFAULT '" + value + "'"
            connection.execute(f"ALTER TABLE intakes ADD COLUMN {name} {definition}")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_intake_review ON intakes(completion,reviewed_at)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_intake_assignee ON intakes(assigned_user_id)")
    connection.commit()


def validate_consent(data):
    if any(data.get("policy_" + str(index)) != "1" for index in range(1, 5)):
        raise ValueError("Veuillez accepter les quatre politiques du magasin.")
    if data.get("diagnostic_consent") != "1":
        raise ValueError("Veuillez accepter le diagnostic de 35 $ avant de signer.")


def validate_intake_policy(row):
    if row["completion"] not in ("legacy", "customer", "staff"):
        raise ValueError("Mode de fiche client invalide.")
    if row["completion"] == "customer" and not row.get("repair_id"):
        raise ValueError("Une fiche complétée par le client doit avoir un dossier.")
    flags = [row[key] for key in ("policy_1", "policy_2", "policy_3", "policy_4", "diagnostic_consent")]
    if any(type(flag) is not int or flag not in (0, 1) for flag in flags):
        raise ValueError("Consentement de fiche client invalide.")
    for key in ("policies_accepted_at", "reviewed_at"):
        if row[key]:
            try:
                datetime.fromisoformat(row[key])
            except (TypeError, ValueError):
                raise ValueError("Date de consentement invalide.") from None
    accepted = bool(row["policy_version"] or row["policies_accepted_at"] or any(flags))
    if accepted and (row["policy_version"] != POLICY_VERSION or not row["policies_accepted_at"] or not all(flags)):
        raise ValueError("Consentement incomplet dans la fiche client.")
    if accepted and (not row.get("acceptance_signature") or row.get("acceptance_signed_at") != row["policies_accepted_at"]):
        raise ValueError("Le consentement doit correspondre à la signature d’acceptation.")
    if row["completion"] != "legacy" and not accepted:
        raise ValueError("Consentement manquant dans la fiche client.")
