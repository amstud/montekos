import base64
import json
import re
import sqlite3
from datetime import date,datetime
from decimal import Decimal
from pathlib import Path
from flask import current_app
from .db import get_db,DEFAULTS
from .services import amount,STATUSES,DEVICE_LABELS,quote
from .signature import validate_signature
from .photos import save_photo,discard_photo
TABLES=("clients","repairs","intakes","repair_diagnoses","repair_photos","quote_items","events","pickup_contacts","tasks","task_assignees","stock","stock_moves","orders","diagnoses","guide_runs","price_products","price_product_photos","sales_invoices","sales_invoice_items","daily_templates","daily_assignees","daily_completions","team_messages","team_message_recipients","settings")
USER_REFERENCES={"repairs":("assigned_user_id",),"intakes":("assigned_user_id",),"tasks":("creator_user_id","owner_user_id"),
                 "daily_templates":("assigned_user_id","created_by"),"daily_completions":("done_by",),
                 "pickup_contacts":("creator_user_id",),"sales_invoices":("creator_user_id",),
                 "team_messages":("sender_id",),"repair_diagnoses":("author_user_id",)}

def export_data():
    tables={name:[dict(row) for row in get_db().execute(f"SELECT * FROM {name}")] for name in TABLES}
    photos={}
    for record in (*tables["repairs"],*tables["intakes"],*tables["repair_photos"],*tables["price_product_photos"]):
        name=record["photo"]
        if name and re.fullmatch(r"[a-f0-9]{32}\.jpg",name):
            source=Path(current_app.config["UPLOAD_FOLDER"])/name
            if source.exists():
                photos[name]=base64.b64encode(source.read_bytes()).decode("ascii")
    workshop_id=get_db().execute("SELECT value FROM workshop_meta WHERE key='workshop_id'").fetchone()["value"]
    return {"version":2,"workshop_id":workshop_id,"tables":tables,"photos":photos}

def restore_data(payload):
    if not isinstance(payload,dict) or payload.get("version")!=2:
        raise ValueError("Format de sauvegarde non reconnu.")
    source_workshop=payload.get("workshop_id")
    if "workshop_id" in payload and (not isinstance(source_workshop,str) or not re.fullmatch(r"[a-f0-9]{32}",source_workshop)):
        raise ValueError("Identifiant d’atelier de sauvegarde invalide.")
    tables=payload.get("tables")
    legacy_assignments={name for name in ("task_assignees","daily_assignees") if isinstance(tables,dict) and name not in tables}
    if isinstance(tables,dict):
        for legacy_optional in ("intakes","repair_photos","repair_diagnoses","price_products","price_product_photos","daily_templates","daily_completions","pickup_contacts","sales_invoices","sales_invoice_items","task_assignees","daily_assignees","team_messages","team_message_recipients"):
            tables.setdefault(legacy_optional,[])
    if not isinstance(tables,dict) or set(tables)!=set(TABLES):
        raise ValueError("Sauvegarde incomplète.")
    connection=get_db()
    legacy_stock=None
    for table in TABLES:
        rows=tables[table]
        columns={row["name"]:row for row in connection.execute(f"PRAGMA table_info({table})")}
        if not isinstance(rows,list) or len(rows)>20000:
            raise ValueError("Volume de sauvegarde invalide.")
        for row in rows:
            if not isinstance(row,dict):
                raise ValueError("Colonnes de sauvegarde invalides.")
            if table=="repairs":
                # Sauvegardes v0.2 : ajouter uniquement les nouveaux champs connus.
                defaults={"device_type":"other","brand":"","prediagnostic_state":"pending",
                          "diagnostic_state":"completed" if row.get("diagnosis") else "pending",
                          "diagnosis_tests":"","diagnosis_action":"","final_price":None,
                          "intake_at":row.get("created_at",""),"handed_over_at":"","ready_at":"",
                          "acceptance_signature":"","acceptance_signed_at":"",
                          "exit_signature":"","exit_signed_at":"","handover_override":"",
                          "estimated_price":None,"diagnostic_paid":0,"diagnostic_paid_at":"",
                          "diagnostic_waived":0,"priority":"normal",
                          "repair_paid":0,"repair_paid_at":"","repair_paid_amount":None}
                for key,value in defaults.items():
                    row.setdefault(key,value)
                if "assigned_user_id" in columns:
                    row.setdefault("assigned_user_id",None)
            if table=="clients":
                for key in ("last_name","first_name","phone","email","address"):
                    row.setdefault(key,"")
            if table=='repair_photos':
                row.setdefault('diagnostic_id',None)
            if table=="tasks":
                row.setdefault("created_by","")
                for key in ("creator_user_id","owner_user_id"):
                    if key in columns:
                        row.setdefault(key,None)
            if table=="intakes":
                row.setdefault("photo","")
                from .intake_policy import INTAKE_LEGACY_DEFAULTS
                for key,value in INTAKE_LEGACY_DEFAULTS.items():
                    row.setdefault(key,value)
            if table=="daily_templates":
                row.setdefault("weekday_mask",127)
            if table=="sales_invoices" and not any(key in row for key in ("cash_payable","cash_received","cash_change","cash_tender")):
                # v0.19 invoices recorded the payment method without a tender.
                # Do not fabricate amounts received or change on old receipts.
                row.update(cash_payable=None,cash_received=None,cash_change=None,cash_tender="")
            if table=="sales_invoices" and not any(key in row for key in ("provider","square_checkout_id","square_payment_ids","square_environment")):
                row.update(provider="manual",square_checkout_id="",square_payment_ids="[]",square_environment="")
            if table=="orders":
                # Orders before v0.14 were stock replenishments. Rebuild their
                # article snapshot without fabricating receipt dates or parts.
                if legacy_stock is None:
                    legacy_stock={item["id"]:item for item in tables["stock"]}
                article=legacy_stock.get(row.get("stock_id"),{})
                defaults={"kind":"stock","repair_id":None,"label":article.get("name",""),
                          "reference":article.get("sku",""),"unit_cost":article.get("cost",0),"received_at":""}
                for key,value in defaults.items():
                    row.setdefault(key,value)
            if set(row)!=set(columns):
                raise ValueError("Colonnes de sauvegarde invalides.")
            for key,value in row.items():
                column=columns[key]
                if value is None:
                    if column["notnull"] or column["pk"]:
                        raise ValueError("Valeur manquante.")
                elif column["type"].startswith("INTEGER"):
                    maximum=2**63-1 if key=="id" or key.endswith("_id") else 10**12
                    if type(value) is not int or abs(value)>maximum:
                        raise ValueError("Valeur numérique invalide.")
                elif not isinstance(value,str) or len(value)>(100000 if key.endswith("_signature") else 60004 if table=='repair_diagnoses' and key=='report' else 20000):
                    raise ValueError("Texte de sauvegarde invalide.")
    for repair in tables["repairs"]:
        if repair["status"]=="En attente d’accord":
            repair["status"]="En réparation"
        if repair["status"] not in STATUSES:
            raise ValueError("Statut de dossier invalide.")
        if repair['priority'] not in ('low','normal','high','urgent'):
            raise ValueError('Priorité de dossier invalide.')
        if type(repair['diagnostic_waived']) is not int or repair['diagnostic_waived'] not in (0,1):
            raise ValueError('État du diagnostic offert invalide.')
        if repair['diagnostic_waived'] and repair['diagnostic_paid']:
            raise ValueError('Un diagnostic offert ne peut pas être enregistré comme payé.')
        if repair["device_type"] not in DEVICE_LABELS or any(
            repair[key] not in ("pending","skipped","completed") for key in ("prediagnostic_state","diagnostic_state")):
            raise ValueError("Parcours d’appareil invalide.")
        amount(repair["tax_tps"],Decimal("100"));amount(repair["tax_tvq"],Decimal("100"))
        if repair["final_price"] is not None and not 0<=repair["final_price"]<=100000000:
            raise ValueError("Prix final invalide.")
        for key in ("acceptance_signature","exit_signature"):
            repair[key]=validate_signature(repair[key])
    for intake in tables["intakes"]:
        if intake["language"] not in ("fr","en") or intake["device_type"] not in DEVICE_LABELS:
            raise ValueError("Fiche client invalide.")
        intake["acceptance_signature"]=validate_signature(intake["acceptance_signature"])
        from .intake_policy import validate_intake_policy
        validate_intake_policy(intake)
    for photo in tables["repair_photos"]:
        if photo["kind"]!="diagnosis" or not re.fullmatch(r"[a-f0-9]{32}\.jpg",photo["photo"]):
            raise ValueError("Photo de diagnostic invalide.")
    repair_records={row['id']:row for row in tables['repairs']}
    report_records={row['id']:row for row in tables['repair_diagnoses']}
    if len(report_records)!=len(tables['repair_diagnoses']):
        raise ValueError('Diagnostic de sauvegarde invalide.')
    for report in tables['repair_diagnoses']:
        if report['repair_id'] not in repair_records or not 1<=report['revision']<=10**12 or len(report['author_name'])>300:
            raise ValueError('Diagnostic de sauvegarde invalide.')
        for key in ('created_at','updated_at'):
            try:
                datetime.fromisoformat(report[key])
            except ValueError:
                raise ValueError('Date de diagnostic invalide.') from None
    # Old backups carry the technical report in repairs and have no report
    # identity. Rebuild a first entry without inventing an author or losing a
    # photo-only report. Explicit cross-repair photo links are never repaired.
    next_report_id=max(report_records,default=0)+1
    reports_by_repair={}
    photos_by_repair={}
    for report in tables['repair_diagnoses']:
        reports_by_repair.setdefault(report['repair_id'],[]).append(report)
    for photo in tables['repair_photos']:
        if photo['diagnostic_id'] is None:
            photos_by_repair.setdefault(photo['repair_id'],[]).append(photo)
    for repair_id,repair in repair_records.items():
        existing=reports_by_repair.get(repair_id,[])
        unlinked=photos_by_repair.get(repair_id,[])
        legacy_report='\n\n'.join(repair[key] for key in ('diagnosis_tests','diagnosis','diagnosis_action') if repair[key])
        if not existing and (legacy_report or unlinked):
            stamp=repair['created_at']
            try:
                datetime.fromisoformat(stamp)
            except ValueError:
                raise ValueError('Date de diagnostic invalide.') from None
            report={'id':next_report_id,'repair_id':repair_id,'report':legacy_report,'author_user_id':None,
                'author_name':'','created_at':stamp,'updated_at':stamp,'revision':1}
            tables['repair_diagnoses'].append(report)
            report_records[next_report_id]=report
            next_report_id+=1
            existing=[report]
        for photo in unlinked:
            photo['diagnostic_id']=min(report['id'] for report in existing)
    for photo in tables['repair_photos']:
        report=report_records.get(photo['diagnostic_id'])
        if report is None or report['repair_id']!=photo['repair_id']:
            raise ValueError('Liens de diagnostic invalides.')
    for product in tables["price_products"]:
        if not product["name"].strip() or len(product["name"])>300 or len(product["category"])>100 or len(product["sku"])>100 or not 0<=product["price"]<=100000000:
            raise ValueError("Produit ou prix de catalogue invalide.")
    from .sales import validate_invoice_records
    validate_invoice_records(tables["sales_invoices"],tables["sales_invoice_items"])
    for template in tables["daily_templates"]:
        if not template["title"].strip() or len(template["title"])>300 or template["active"] not in (0,1):
            raise ValueError("Tâche quotidienne invalide.")
        if not 1<=template["weekday_mask"]<=127:
            raise ValueError("Jours de répétition invalides.")
        for key in ("created_at","updated_at"):
            try:
                datetime.fromisoformat(template[key])
            except ValueError:
                raise ValueError("Date de répétition invalide.") from None
    for completion in tables["daily_completions"]:
        try:
            if date.fromisoformat(completion["work_date"]).isoformat()!=completion["work_date"]:
                raise ValueError()
            datetime.fromisoformat(completion["completed_at"])
        except ValueError:
            raise ValueError("Date de tâche quotidienne invalide.") from None
    reference_counts={}
    for photo in tables["price_product_photos"]:
        reference_counts[photo["product_id"]]=reference_counts.get(photo["product_id"],0)+1
        if not re.fullmatch(r"[a-f0-9]{32}\.jpg",photo["photo"]) or reference_counts[photo["product_id"]]>8:
            raise ValueError("Photo de catalogue invalide.")
    for item in tables["quote_items"]:
        if any(item[k]<0 for k in ("part","shipping","labor","other","credit","rate")):
            raise ValueError("Coût invalide.")
        if item["credit"]>sum(item[k] for k in ("part","shipping","labor","other")):
            raise ValueError("Crédit invalide.")
    # Payment records are meaningful only for their saved amount. Never restore
    # a paid flag onto a different estimate or price.
    quote_items={}
    for item in tables["quote_items"]:
        quote_items.setdefault(item["repair_id"],[]).append(item)
    for repair in tables["repairs"]:
        for key in ("estimated_price","repair_paid_amount"):
            if repair[key] is not None and not 0<=repair[key]<=100000000:
                raise ValueError("Montant d’estimation ou de paiement invalide.")
        for flag,date_key in (("diagnostic_paid","diagnostic_paid_at"),("repair_paid","repair_paid_at")):
            if repair[flag] not in (0,1) or bool(repair[date_key])!=bool(repair[flag]):
                raise ValueError("État de paiement ou date invalide.")
            if repair[date_key]:
                try:
                    datetime.fromisoformat(repair[date_key])
                except ValueError:
                    raise ValueError("Date de paiement invalide.") from None
        estimated=repair["estimated_price"]
        items=quote_items.get(repair["id"],[])
        if estimated is None and items:
            estimated=quote(repair,items)["total"]
        payable=repair["final_price"] if repair["final_price"] is not None else estimated
        if repair["repair_paid"]:
            if payable is None or repair["repair_paid_amount"]!=payable:
                raise ValueError("Le montant payé ne correspond pas au prix du dossier.")
        elif repair["repair_paid_amount"] is not None:
            raise ValueError("Un dossier non payé ne peut pas avoir un montant payé.")
    for message in tables["team_messages"]:
        if not message["body"].strip() or len(message["body"])>4000 or not message["sender_name"].strip() or len(message["sender_name"])>300:
            raise ValueError("Message d’équipe invalide.")
        try:
            if datetime.fromisoformat(message["created_at"]).tzinfo is None:
                raise ValueError()
        except ValueError:
            raise ValueError("Date de message invalide.") from None
    for recipient in tables["team_message_recipients"]:
        if recipient["read_at"]:
            try:
                if datetime.fromisoformat(recipient["read_at"]).tzinfo is None:
                    raise ValueError()
            except ValueError:
                raise ValueError("Date de lecture invalide.") from None
    stock_ids={item["id"] for item in tables["stock"]}
    repair_ids={repair["id"] for repair in tables["repairs"]}
    from .pickup import validate_contact_record
    for contact in tables["pickup_contacts"]:
        validate_contact_record(contact)
        if contact["repair_id"] not in repair_ids:
            raise ValueError("Dossier de suivi client invalide.")
    for order in tables["orders"]:
        if order["kind"] not in ("stock","repair") or not 1<=order["qty"]<=1000000 or not 0<=order["unit_cost"]<=100000000:
            raise ValueError("Commande invalide.")
        if order["kind"]=="stock":
            if order["stock_id"] not in stock_ids or order["repair_id"] is not None:
                raise ValueError("Article de commande invalide.")
        elif order["stock_id"] is not None or (order["repair_id"] is not None and order["repair_id"] not in repair_ids) or not order["label"].strip():
            raise ValueError("Pièce de réparation invalide.")
        if len(order["label"])>300 or len(order["reference"])>100 or len(order["supplier"])>300 or not order["state"].strip() or len(order["state"])>100:
            raise ValueError("Détail de commande invalide.")
        for key in ("created_at","received_at"):
            try:
                if key=="created_at" or order[key]:
                    datetime.fromisoformat(order[key])
            except ValueError:
                raise ValueError("Date de commande invalide.") from None
    settings={r["key"]:r["value"] for r in tables["settings"]}
    if "ui_language" not in settings:
        tables["settings"].append({"key":"ui_language","value":"fr"})
        settings["ui_language"]="fr"
    if set(settings)!=set(DEFAULTS) or settings["language"] not in ("fr","en") or settings["ui_language"] not in ("fr","en"):
        raise ValueError("Paramètres invalides.")
    amount(settings["hourly_rate"])
    for key in ("tps","tvq"):
        amount(settings[key],Decimal("100"))
    for table in TABLES:
        for row in tables[table]:
            for key,value in row.items():
                if type(value) is int and (key=="id" or key.endswith("_id")) and value<=0:
                    raise ValueError("Identifiant invalide.")
            for flag in ("done","approved","confirmed_costs","danger","active"):
                if flag in row and row[flag] not in (0,1):
                    raise ValueError("État invalide.")
    # An account ID alone is not portable: user 3 can be somebody else in a
    # different workshop. Retain user references only for this workshop's own
    # exports. Legacy/foreign exports restore the work but leave it unassigned.
    local_workshop=connection.execute("SELECT value FROM workshop_meta WHERE key='workshop_id'").fetchone()["value"]
    same_workshop=source_workshop is not None and source_workshop==local_workshop
    user_ids={row["id"] for row in connection.execute("SELECT id FROM users")}
    for table,keys in USER_REFERENCES.items():
        for row in tables[table]:
            for key in keys:
                if key in row and row[key] is not None:
                    if row[key]<=0:
                        raise ValueError("Identifiant de compte invalide.")
                    if not same_workshop or row[key] not in user_ids:
                        row[key]=None
                        if table=="tasks" and key=="owner_user_id":
                            row["owner"]=""
    # Join rows have non-null account foreign keys. Filter them, rather than
    # replacing their user_id with NULL. Rebuild old single-owner exports only
    # after their account IDs have been checked against this workshop.
    for table,parent_table,parent_key,legacy_key in (
        ("task_assignees","tasks","task_id","owner_user_id"),
        ("daily_assignees","daily_templates","template_id","assigned_user_id")):
        if table in legacy_assignments:
            tables[table]=[{parent_key:row["id"],"user_id":row[legacy_key]} for row in tables[parent_table] if row[legacy_key] is not None]
        else:
            tables[table]=[row for row in tables[table] if same_workshop and row["user_id"] in user_ids]
    if not same_workshop:
        # Internal messages are private to the source team. Numeric IDs cannot
        # safely identify their recipients in another workshop.
        tables["team_messages"]=[]
        tables["team_message_recipients"]=[]
    else:
        tables["team_message_recipients"]=[row for row in tables["team_message_recipients"] if row["user_id"] in user_ids]
    if any(c["language"] not in ("fr","en") for c in tables["clients"]):
        raise ValueError("Langue client invalide.")
    from .catalog import GUIDES
    for run in tables["guide_runs"]:
        if run["guide_key"] not in GUIDES or not 0<=run["step"]<=len(GUIDES[run["guide_key"]]["steps"]):
            raise ValueError("Guide invalide.")
    photos=payload.get("photos",{})
    if not isinstance(photos,dict):
        raise ValueError("Photos invalides.")
    new_photos={}
    try:
        for old_name,data in photos.items():
            if not re.fullmatch(r"[a-f0-9]{32}\.jpg",old_name) or not isinstance(data,str) or len(data)>8*1024*1024:
                raise ValueError("Photo invalide.")
            new_photos[old_name]=save_photo(base64.b64decode(data,validate=True))
        for record in (*tables["repairs"],*tables["intakes"],*tables["repair_photos"],*tables["price_product_photos"]):
            if record["photo"] and record["photo"] not in new_photos:
                raise ValueError("Une photo manque dans la sauvegarde.")
            record["photo"]=new_photos.get(record["photo"],"")
        # Rebuild derived comparison features from validated private images.
        # A backup cannot substitute a descriptor to influence a price match.
        from .price_visual import feature_text
        for reference in tables["price_product_photos"]:
            reference["feature"]=feature_text(Path(current_app.config["UPLOAD_FOLDER"])/reference["photo"])
        # Les suppressions et insertions sont atomiques ; échec = anciennes données intactes.
        with connection:
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            from .square_terminal import assert_restore_safe
            assert_restore_safe(connection)
            connection.execute("DELETE FROM square_payment_attempts")
            # Draft carts refer to catalogue entries replaced by the restore.
            connection.execute("DELETE FROM shopping_carts")
            for table in reversed(TABLES):
                connection.execute(f"DELETE FROM {table}")
            for table in TABLES:
                for row in tables[table]:
                    columns=list(row)
                    connection.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                                       [row[k] for k in columns])
            if connection.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Liens entre dossiers invalides.")
    except (sqlite3.Error,OSError,ValueError) as error:
        connection.rollback()
        for name in new_photos.values():
            discard_photo(name)
        raise ValueError("Sauvegarde invalide ; les données existantes ont été conservées.") from error
