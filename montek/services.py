from datetime import datetime
from contextlib import nullcontext
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import abort
from .db import get_db, settings
from .signature import validate_signature
STATUSES = ("À diagnostiquer","En réparation","En attente de pièces","Réparation terminée","Prêt","Remis","Annulé")
DEVICE_TYPES = (
    ("desktop", "Ordinateur fixe", "device"),
    ("laptop", "Laptop / portable", "laptop"),
    ("tablet", "Tablette", "tablet"),
    ("phone", "Téléphone", "phone"),
    ("console", "Console", "console"),
    ("other", "Autre appareil", "tools"),
)
DEVICE_LABELS = {key: label for key, label, _ in DEVICE_TYPES}
DEVICE_ICONS = {key: symbol for key, _, symbol in DEVICE_TYPES}

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def one(table, record_id):
    if table not in {"repairs","clients","stock","orders","tasks","guide_runs","intakes"}:
        raise ValueError("Table non autorisée")
    if type(record_id) is not int or not 1<=record_id<=2**63-1:
        abort(404)
    row = get_db().execute(f"SELECT * FROM {table} WHERE id=?",(record_id,)).fetchone()
    if row is None:
        abort(404)
    return row

def event(repair_id, description):
    get_db().execute("INSERT INTO events(repair_id,description,created_at) VALUES(?,?,?)",
                     (repair_id,description,now()))

def amount(value, maximum=Decimal("1000000")):
    try:
        result = Decimal(str(value or "0"))
        if not result.is_finite() or not 0 <= result <= maximum:
            raise ValueError()
        return result
    except (InvalidOperation,ValueError):
        raise ValueError("Indiquez un montant positif et valide.") from None

def rounded(value):
    return int(value.quantize(Decimal("1"),rounding=ROUND_HALF_UP))

def cents(value):
    return rounded(amount(value)*100)

def money(value):
    return f"{Decimal(value)/100:,.2f} $".replace(","," ").replace(".",",")

def quote(repair, items=None):
    if items is None:
        items = get_db().execute("SELECT * FROM quote_items WHERE repair_id=? ORDER BY id",
                                 (repair["id"],)).fetchall()
    subtotal = sum(i["part"]+i["shipping"]+i["labor"]+i["other"]-i["credit"] for i in items)
    tps = rounded(Decimal(subtotal)*amount(repair["tax_tps"],Decimal("100"))/100)
    tvq = rounded(Decimal(subtotal)*amount(repair["tax_tvq"],Decimal("100"))/100)
    return {"items":items,"subtotal":subtotal,"tps":tps,"tvq":tvq,"total":subtotal+tps+tvq}

def item_costs(form):
    part,shipping,other,credit = [cents(form.get(k)) for k in ("part","shipping","other","credit")]
    hours = amount(form.get("hours"),Decimal("1000"))
    rate = amount(form.get("rate"))
    labor = rounded(hours*rate*100)
    if credit > part+shipping+labor+other:
        raise ValueError("Le crédit dépasse le montant de cette intervention.")
    return {"part":part,"shipping":shipping,"other":other,"credit":credit,"labor":labor,
            "hours":str(hours),"rate":cents(rate)}

def add_item(repair_id,label,costs,source=""):
    with get_db():
        if not get_db().in_transaction:
            get_db().execute('BEGIN IMMEDIATE')
        repair = one("repairs",repair_id)
        if repair["status"] in ("Remis", "Annulé"):
            raise ValueError("Ce dossier est clôturé.")
        get_db().execute("""
            INSERT INTO quote_items(repair_id,label,part,shipping,labor,other,credit,hours,rate,source)
            VALUES(?,?,?,?,?,?,?,?,?,?)
        """,(repair_id,label,costs["part"],costs["shipping"],costs["labor"],costs["other"],
             costs["credit"],costs["hours"],costs["rate"],source))
        invalidate_quote(repair_id)
        event(repair_id,f"Devis modifié : {label}. Prix final à confirmer.")

def invalidate_quote(repair_id):
    """Cost edits invalidate the final amount without forcing an approval stage."""
    get_db().execute("""UPDATE repairs SET approved=0,
        status=CASE WHEN status='Prêt' THEN 'En réparation' ELSE status END,
        final_price=NULL,estimated_price=NULL,repair_paid=0,repair_paid_at='',repair_paid_amount=NULL,
        exit_signature='',exit_signed_at='',handover_override='' WHERE id=?""",(repair_id,))

def diagnosis_report(repair):
    """Keep the three legacy diagnosis fields readable in the single report editor."""
    return "\n\n".join(repair[key] for key in ("diagnosis_tests","diagnosis","diagnosis_action") if repair[key])

def client_for(name,contact,language="fr"):
    existing = get_db().execute("SELECT id FROM clients WHERE name=? AND contact=?",(name,contact)).fetchone()
    return existing["id"] if existing else get_db().execute(
        "INSERT INTO clients(name,contact,language) VALUES(?,?,?)",(name,contact,language)).lastrowid

def personal_info(data,required=True):
    fields={key:str(data.get(key,"")).strip() for key in ("last_name","first_name","phone","email","address")}
    if any(len(value)>(500 if key=="address" else 300) for key,value in fields.items()):
        raise ValueError("Une coordonnée est trop longue.")
    if required and any(not fields[key] for key in ("last_name","first_name","phone","email")):
        raise ValueError("Indiquez le nom, le prénom, le téléphone et l’e-mail.")
    if fields["phone"] and len(re.sub(r"\D","",fields["phone"]))<5:
        raise ValueError("Indiquez un numéro de téléphone valide.")
    if fields["email"] and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",fields["email"]):
        raise ValueError("Indiquez une adresse e-mail valide.")
    fields["name"]=" ".join(filter(None,(fields["first_name"],fields["last_name"])))
    fields["contact"]=" · ".join(filter(None,(fields["phone"],fields["email"])))
    return fields

def structured_client(fields,language="fr"):
    existing=get_db().execute("SELECT id FROM clients WHERE name=? AND contact=?",
                              (fields["name"],fields["contact"])).fetchone()
    if existing:
        client_id=existing["id"]
        get_db().execute("UPDATE clients SET last_name=?,first_name=?,phone=?,email=?,address=? WHERE id=?",
                         (*[fields[k] for k in ("last_name","first_name","phone","email","address")],client_id))
        return client_id
    return get_db().execute("""INSERT INTO clients(name,contact,language,last_name,first_name,phone,email,address)
        VALUES(?,?,?,?,?,?,?,?)""",(fields["name"],fields["contact"],language,
        *[fields[k] for k in ("last_name","first_name","phone","email","address")])).lastrowid

def create_repair(data,commit=True):
    config = settings()
    with get_db() if commit else nullcontext():
        client_id = int(data["client_id"]) if data.get("client_id") else client_for(data["client"],data["contact"])
        client = one("clients",client_id)
        received_at=data.get("received_at") or now()
        signature=validate_signature(data.get("acceptance_signature",""))
        result = get_db().execute("""
            INSERT INTO repairs(client,contact,model,problem,accessories,location,due,created_at,
                                client_id,external_ref,serial,tax_tps,tax_tvq,device_type,brand,intake_at,
                                acceptance_signature,acceptance_signed_at,photo)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,(client["name"],client["contact"],data["model"],data["problem"],data["accessories"],
             data["location"],data["due"],received_at,client_id,data.get("external_ref",""),
             data.get("serial",""),config["tps"],config["tvq"],
             data.get("device_type","other"),data.get("brand",""),received_at,signature,
             data.get("acceptance_signed_at") or now() if signature else "",data.get("photo","") ))
        event(result.lastrowid,"Appareil reçu — dossier créé")
        if data.get("photo"):
            event(result.lastrowid,"Photo jointe à la réception")
        return result.lastrowid

class StatusRequirements(ValueError):
    """A transition needs a price or explicit unsigned-handover confirmation."""

class PriceConfirmationRequired(StatusRequirements):
    """Ready prices are changed through the explicit confirmation form."""

class PriceConflict(ValueError):
    """The ready status or displayed price changed before confirmation."""

def update_ready_price(repair_id,form):
    connection=get_db()
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    repair=one("repairs",repair_id)
    if repair["status"]!="Prêt" or form.get("expected_status")!="Prêt":
        raise PriceConflict("Cet appareil n’est plus prêt. Rechargez le dossier avant de modifier le prix.")
    expected=str(form.get("expected_price",""))
    expected_matches=expected=="" if repair["final_price"] is None else bool(re.fullmatch(r"[0-9]{1,9}",expected)) and int(expected)==repair["final_price"]
    if not expected_matches:
        raise PriceConflict("Le prix a été modifié entre-temps. Vérifiez le prix actuel puis confirmez à nouveau.")
    entered=str(form.get("final_price","")).strip()
    if not entered:
        raise ValueError("Indiquez le nouveau prix final.")
    price=cents(entered)
    if price==repair["final_price"]:
        return False
    if form.get("confirm_price")!="yes":
        raise ValueError("Confirmez la modification du prix de cet appareil prêt.")
    connection.execute("""UPDATE repairs SET final_price=?,repair_paid=0,repair_paid_at='',repair_paid_amount=NULL,exit_signature='',exit_signed_at='',handover_override=''
        WHERE id=?""",(price,repair_id))
    from .auth import current_user
    actor=current_user()
    previous=money(repair["final_price"]) if repair["final_price"] is not None else "—"
    event(repair_id,f"Prix final modifié : {previous} → {money(price)} · {actor['name'] if actor else 'Équipe'}")
    return True

def transition_status(repair,status,expected,form):
    # Read after obtaining the write lock, including same-status saves. A price
    # edited by a colleague must not be overwritten with the earlier row.
    if not get_db().in_transaction:
        get_db().execute("BEGIN IMMEDIATE")
    repair=one("repairs",repair["id"])
    if status not in STATUSES:
        raise ValueError("Statut invalide.")
    if expected!=repair["status"]:
        raise ValueError("Ce statut a changé. Rechargez la page.")
    price=repair["final_price"]
    if "final_price" in form and str(form.get("final_price","")).strip():
        price=cents(form["final_price"])
    price_changed=price!=repair["final_price"]
    if price_changed:
        from .auth import can
        if not can("repairs.edit"):
            abort(403,"Votre rôle ne permet pas de modifier le prix final.")
    if status in ("Prêt","Remis") and price is None:
        raise StatusRequirements("Indiquez le prix final avant de marquer l’appareil prêt.")
    if repair["status"]=="Prêt" and price_changed:
        raise PriceConfirmationRequired("Confirmez la modification du prix de cet appareil prêt.")
    new_signature=validate_signature(form.get("exit_signature",""))
    signature=new_signature or ("" if price_changed else repair["exit_signature"])
    signed_at=now() if new_signature else "" if price_changed else repair["exit_signed_at"]
    override="" if price_changed else repair["handover_override"]
    stamp=repair["handed_over_at"]
    if status=="Remis" and (status!=repair["status"] or price_changed):
        if not signature and form.get("confirm_handover")!="yes":
            raise StatusRequirements("La signature de sortie manque. Signez ou confirmez la remise sans signature.")
        stamp=now() if status!=repair["status"] else stamp
        override="" if signature else now()
    if status!=repair["status"]:
        from .pickup import local_now
        ready_at=local_now().isoformat(timespec="seconds") if status=="Prêt" else repair["ready_at"]
        result=get_db().execute("""UPDATE repairs SET status=?,final_price=?,exit_signature=?,exit_signed_at=?,
            handed_over_at=?,handover_override=?,ready_at=? WHERE id=? AND status=?""",
            (status,price,signature,signed_at,stamp,override,ready_at,repair["id"],expected))
        if not result.rowcount:
            raise ValueError("Ce statut a changé. Rechargez la page.")
        event(repair["id"],f"Statut : {repair['status']} → {status}")
        if status=="Remis" and not signature:
            event(repair["id"],"Remise sans signature de sortie confirmée par l’équipe")
    elif price!=repair["final_price"] or signature!=repair["exit_signature"]:
        get_db().execute("UPDATE repairs SET final_price=?,exit_signature=?,exit_signed_at=?,handover_override=? WHERE id=?",
                         (price,signature,signed_at,override,repair["id"]))
        if price_changed:
            event(repair["id"],"Prix final modifié — signature de sortie à renouveler" if not signature else "Prix final et signature de sortie enregistrés")
            if status=="Remis" and not signature:
                event(repair["id"],"Remise sans signature de sortie confirmée par l’équipe")
    if price_changed:
        get_db().execute("""UPDATE repairs SET repair_paid=0,repair_paid_at='',repair_paid_amount=NULL
            WHERE id=? AND repair_paid_amount IS NOT ?""", (repair["id"],price))
    if status == 'Remis' and repair['status'] != 'Remis':
        # Handover records the repair as paid by workshop convention. This is a
        # local payment record only; it does not initiate a card transaction.
        # A later correction on a collected repair must remain untouched when
        # the same status is simply saved again.
        paid_at = (repair['repair_paid_at'] if repair['repair_paid']
                   and repair['repair_paid_amount'] == price and repair['repair_paid_at']
                   else stamp or now())
        get_db().execute('UPDATE repairs SET repair_paid=1,repair_paid_at=?,repair_paid_amount=? WHERE id=?',
                         (paid_at, price, repair['id']))
        if not repair['repair_paid'] or repair['repair_paid_amount'] != price:
            event(repair['id'], 'Réparation indiquée payée à la remise')

class PickupUnavailable(ValueError):
    """The device left the ready stage before the contact was saved."""

def pickup_history(repair):
    from .pickup import contact_description,local_now,local_stamp
    contacts=[dict(row) for row in get_db().execute("SELECT * FROM pickup_contacts WHERE repair_id=? ORDER BY id DESC",(repair["id"],))]
    for contact in contacts:
        contact["description"]=contact_description(contact)
        contact["display_at"]=local_stamp(contact["contact_at"]).isoformat(timespec="seconds")
        contact["display_promised"]=local_stamp(contact["promised_at"]).isoformat(timespec="seconds") if contact["promised_at"] else ""
    cycle=[c for c in contacts if not repair["ready_at"] or local_stamp(c["created_at"])>=local_stamp(repair["ready_at"])]
    calls=sorted((c for c in cycle if c["kind"] in ("call_out","call_in")),key=lambda c:(local_stamp(c["contact_at"]),c["id"]),reverse=True)
    promise=next((c for c in cycle if c["promise_updated"]),None)
    confirmed=any(c["kind"]=="message" or c["outcome"]=="answered" for c in cycle)
    summary={"notified":confirmed,"last_call":calls[0] if calls else None,
             "promised_at":promise["display_promised"] if promise else "",
             "contact_default":local_now().strftime("%Y-%m-%dT%H:%M")}
    return contacts,summary

def record_pickup_contact(repair_id,form):
    from .auth import current_user
    from .pickup import contact_values,contact_description
    connection=get_db()
    # The status check and journal write must see the same state, including
    # when another technician hands over the device while this form is open.
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    repair=one("repairs",repair_id)
    if repair["status"]!="Prêt":
        raise PickupUnavailable("Cet appareil n’est plus prêt à remettre. Le suivi n’a pas été enregistré.")
    values=contact_values(form,repair)
    actor=current_user()
    values.update(repair_id=repair_id,creator_user_id=actor["id"] if actor else None,created_by=actor["name"] if actor else "Équipe")
    columns=list(values)
    result=connection.execute(f"INSERT INTO pickup_contacts({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",tuple(values[key] for key in columns))
    event(repair_id,contact_description(values)+f" · {values['created_by']}")
    return result.lastrowid

def move_stock(stock_id,delta,reason):
    with get_db():
        result = get_db().execute("UPDATE stock SET qty=qty+? WHERE id=? AND qty+?>=0",
                                 (delta,stock_id,delta))
        if not result.rowcount:
            raise ValueError("Stock insuffisant pour cette sortie.")
        get_db().execute("INSERT INTO stock_moves(stock_id,delta,reason,created_at) VALUES(?,?,?,?)",
                         (stock_id,delta,reason,now()))

def receive_order(order_id):
    connection=get_db()
    with connection:
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
        order = one("orders",order_id)
        stamp=now()
        result = connection.execute("UPDATE orders SET state='Reçue',received_at=? WHERE id=? AND state<>'Reçue'",(stamp,order_id))
        if not result.rowcount:
            raise ValueError("Cette commande est déjà reçue.")
        if order["kind"]=="stock":
            result=connection.execute("UPDATE stock SET qty=qty+? WHERE id=?",(order["qty"],order["stock_id"]))
            if not result.rowcount:
                raise ValueError("L’article de cette commande est introuvable.")
            connection.execute("INSERT INTO stock_moves(stock_id,delta,reason,created_at) VALUES(?,?,?,?)",
                (order["stock_id"],order["qty"],f"Commande #{order_id} reçue",stamp))
        elif order["repair_id"] is not None:
            event(order["repair_id"],f"Pièce reçue pour la commande #{order_id} : {order['label']} × {order['qty']}")
        return order["kind"]

def prepare_message(repair,kind,language,detail=""):
    total = money(quote(repair)["total"])
    name,model,number = repair["client"],repair["model"],repair["id"]
    ready_fr=f"Votre {model} est prêt à être récupéré à {settings()['shop']}."
    ready_en=f"Your {model} is ready for pickup at {settings()['shop']}."
    if repair["final_price"] is not None:
        ready_fr+=f" Le prix final est de {money(repair['final_price'])}, taxes comprises."
        ready_en+=f" The final price is {repair['final_price']/100:,.2f} CAD, including taxes."
    ready_fr+=" Contactez-nous pour convenir de votre passage."
    ready_en+=" Please contact us to arrange your pickup."
    fr = {"retard":f"La réparation de votre {model} prend plus de temps que prévu.",
          "devis":f"Le devis estimé pour votre {model} est de {total}, taxes comprises. Merci de confirmer votre accord.",
          "pret":ready_fr,
          "recuperation":f"Vous pouvez récupérer votre {model} à la boutique. Contactez-nous pour convenir du passage.",
          "remboursement":f"Concernant votre demande de remboursement pour votre {model}, voici les informations."}
    en = {"retard":f"The repair of your {model} is taking longer than expected.",
          "devis":f"The estimated quote for your {model} is {total} CAD, including taxes. Please confirm your approval.",
          "pret":ready_en,
          "recuperation":f"Please contact us to arrange pickup of your {model}.",
          "remboursement":f"Regarding your refund request for your {model}, here is the information."}
    intro = f"Bonjour {name}," if language=="fr" else f"Hello {name},"
    return f"{intro}\n\n{(fr if language=='fr' else en)[kind]}\n{detail}\n\n#{number:04d} · {settings()['shop']}"

def diagnostic_result(symptom,answers,danger):
    if danger:
        return "Arrêter les tests. Ne plus alimenter l’appareil. Faire examiner les signes de dommage par un technicien qualifié."
    known = sum(a!="Non vérifié" for a in answers)
    hints = []
    if symptom == "Ne charge pas":
        if answers[0] == "Oui": hints.append("chargeur vérifié : comparer ensuite connecteur et détection de batterie")
        if answers[1] == "Oui": hints.append("connecteur visiblement endommagé : examen du connecteur prioritaire")
        if answers[2] == "Non": hints.append("batterie non détectée : vérifier sa détection avant toute commande")
    elif symptom == "Ne démarre pas":
        if answers[0] == "Oui": hints.append("activité présente : distinguer démarrage et absence d’affichage")
        if answers[1] == "Non": hints.append("alimentation non concluante : contrôler la compatibilité et le test")
    elif symptom == "Lent / bloque":
        if answers[0] == "Non": hints.append("symptôme absent après redémarrage : surveiller sa réapparition")
        if answers[1] == "Non": hints.append("espace disponible insuffisant : vérifier le stockage sans effacer les données")
        if answers[2] == "Oui": hints.append("symptôme lié à une application : vérifier cette application")
    elif symptom == "Écran / affichage":
        if answers[1] == "Oui": hints.append("affichage externe fonctionnel : contrôler l’affichage local")
        if answers[2] == "Oui": hints.append("défaut avant le système : ne pas conclure à une cause logicielle")
    elif symptom == "Surchauffe":
        if answers[0] == "Oui": hints.append("chauffe au repos : consigner charge système et température observée")
        if answers[1] == "Non": hints.append("ventilation obstruée : examen de la ventilation prioritaire")
        if answers[2] == "Non": hints.append("ventilateur non observé : confirmer son fonctionnement")
    elif symptom == "Réseau":
        if answers[0] == "Oui": hints.append("réseau utilisable par un autre appareil : vérifier l’appareil concerné")
        if answers[1] == "Oui": hints.append("fonctionne sur un autre réseau : contrôler le réseau d’origine")
        if answers[2] == "Non": hints.append("adaptateur non reconnu : vérifier sa détection")
    observations = " Observations : " + "; ".join(hints) + "." if hints else ""
    hypotheses = {"Ne démarre pas":"alimentation, chargeur ou circuit d’alimentation",
                  "Ne charge pas":"chargeur, câble, connecteur ou batterie",
                  "Lent / bloque":"stockage, charge logicielle ou température",
                  "Écran / affichage":"écran, connexion vidéo ou affichage externe",
                  "Surchauffe":"ventilation, poussière ou charge de travail",
                  "Réseau":"configuration, connexion ou adaptateur"}
    return (f"{known}/3 observations renseignées. Pistes à vérifier : {hypotheses[symptom]}.{observations} "
            "Ces observations ne confirment aucune panne. Un test technique reste nécessaire.")
