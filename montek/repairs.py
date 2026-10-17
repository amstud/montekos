import io
import re
from datetime import date,timedelta
from urllib.parse import urlsplit
import qrcode
import qrcode.image.svg
from flask import Blueprint,abort,current_app,flash,jsonify,redirect,render_template,request,send_file,url_for
from .db import get_db,settings
from .auth import require_access
from .forms import text,date_value
from .services import one,event,create_repair,quote,item_costs,add_item,invalidate_quote,diagnosis_report,prepare_message,STATUSES,DEVICE_LABELS,transition_status,StatusRequirements,now
from .signature import validate_signature
from .photos import save_upload,discard_photo
from .photo_display import photo_response
from .qr_ids import parse_repair_id,normalize_repair_id
from .services import pickup_history,record_pickup_contact,PickupUnavailable
from .services import update_ready_price,PriceConflict,PriceConfirmationRequired,cents
from .i18n import ENGLISH
from .pickup_i18n import ENGLISH as PICKUP_ENGLISH
ENGLISH.update(PICKUP_ENGLISH)
from .repair_diagnoses import reports_for_repair,DiagnosisConflict,ENGLISH as DIAGNOSES_ENGLISH
ENGLISH.update(DIAGNOSES_ENGLISH)

bp=Blueprint("repairs",__name__)
PRIORITIES={"low":"Faible","normal":"Normale","high":"Haute","urgent":"Urgente"}

def status_return(repair_id,value):
    try:
        target=urlsplit(value)
        if not target.scheme and not target.netloc and target.path in ("/","/repairs",f"/repairs/{repair_id}"):
            return target.path+("?"+target.query if target.query else "")
    except ValueError:
        pass
    return url_for("repairs.detail",repair_id=repair_id)

@bp.get("/repairs")
def index():
    from .auth import current_user
    user=current_user()
    mine=request.args.get("mine")=="1" and user is not None
    q=request.args.get("q","").strip()
    status=request.args.get("status","")
    active=request.args.get("active")=="1"
    late=request.args.get("late")=="1"
    attention=request.args.get('attention')=='1'
    priority=request.args.get('priority','all').strip() or 'all'
    if priority not in ('all','low','normal','high','urgent'):
        raise ValueError("Choisissez une priorité valide.")
    today=date.today().isoformat()
    assigned=request.args.get('assigned','all').strip() or 'all'
    sort=request.args.get('sort','due').strip() or 'due'
    if sort not in ('due','priority','assigned'):
        raise ValueError("Choisissez un tri valide.")
    assigned_id=None
    if assigned not in ('all','unassigned'):
        if not assigned.isdecimal() or not 1<=int(assigned)<=2**63-1:
            raise ValueError("Choisissez un membre de l’équipe valide.")
        assigned_id=int(assigned)
        if not get_db().execute("SELECT 1 FROM users WHERE id=?",(assigned_id,)).fetchone():
            raise ValueError("Choisissez un membre de l’équipe valide.")
        assigned=str(assigned_id)
    order={
        'due':'r.due,r.id DESC',
        'priority':"CASE WHEN r.priority='urgent' OR (r.due<'"+today+"' AND r.status NOT IN ('Prêt','Remis','Annulé')) THEN 0 WHEN r.priority='high' THEN 1 WHEN r.priority='normal' THEN 2 ELSE 3 END,r.due,r.id DESC",
        'assigned':"CASE WHEN r.assigned_user_id IS NULL THEN 1 ELSE 0 END,COALESCE(u.name,'') COLLATE NOCASE,r.due,r.id DESC",
    }[sort]
    due=request.args.get("due","").strip()
    if due:
        try:
            if date.fromisoformat(due).isoformat()!=due:
                raise ValueError()
        except ValueError:
            raise ValueError("Choisissez une date valide.") from None
    # Join the compact list metadata in one query. Aggregating quote lines before
    # joining keeps one row per repair and avoids a separate query for each price.
    rows=get_db().execute("""
        SELECT r.*,COALESCE(u.name,'') AS assigned_name,
            (r.priority='urgent') AS urgent,
            COALESCE(qi.item_count,0) AS quote_item_count,
            COALESCE(qi.part,0) AS part,COALESCE(qi.shipping,0) AS shipping,
            COALESCE(qi.labor,0) AS labor,COALESCE(qi.other,0) AS other,COALESCE(qi.credit,0) AS credit
        FROM repairs r LEFT JOIN users u ON u.id=r.assigned_user_id
        LEFT JOIN (SELECT repair_id,COUNT(*) AS item_count,SUM(part) AS part,SUM(shipping) AS shipping,
            SUM(labor) AS labor,SUM(other) AS other,SUM(credit) AS credit FROM quote_items GROUP BY repair_id) qi ON qi.repair_id=r.id
        WHERE (r.client LIKE ? OR r.model LIKE ? OR r.brand LIKE ? OR CAST(r.id AS TEXT)=? OR r.external_ref LIKE ? OR r.contact LIKE ?)
        AND (?='' OR r.status=?) AND (?=0 OR r.status NOT IN ('Remis','Annulé'))
        AND (?=0 OR (r.due<? AND r.status NOT IN ('Prêt','Remis','Annulé')))
        AND (?='' OR (r.due=? AND r.status NOT IN ('Remis','Annulé')))
        AND (?=0 OR r.assigned_user_id=?)
        AND (?<>'unassigned' OR r.assigned_user_id IS NULL)
        AND (? IS NULL OR r.assigned_user_id=?)
        AND (?='all' OR (?='urgent' AND r.status NOT IN ('Remis','Annulé') AND
            (r.priority='urgent' OR (r.due<? AND r.status<>'Prêt'))) OR (?<>'urgent' AND r.priority=?))
        AND (?=0 OR (r.status NOT IN ('Remis','Annulé') AND ((r.due<? AND r.status<>'Prêt') OR r.priority='urgent' OR r.id IN (SELECT repair_id FROM tasks WHERE done=0 AND priority='urgent'))))
        ORDER BY CASE WHEN r.status='Remis' THEN 1 WHEN r.status='Annulé' THEN 2 ELSE 0 END,"""+order,
        (f"%{q}%",f"%{q}%",f"%{q}%",q,f"%{q}%",f"%{q}%",status,status,active,late,today,due,due,mine,user["id"] if user else None,assigned,assigned_id,assigned_id,priority,priority,today,priority,priority,attention,today)).fetchall()
    rows=[dict(row) for row in rows]
    for row in rows:
        row['list_overdue']=row['due']<today and row['status'] not in ('Prêt','Remis','Annulé')
        estimate=row['estimated_price']
        if estimate is None and row['quote_item_count']:
            estimate=quote(row,items=[row])['total']
        row['list_amount']=row['final_price'] if row['final_price'] is not None else estimate
        row['list_amount_is_final']=row['final_price'] is not None
        row['list_paid']=bool(row['repair_paid'] and row['list_amount'] is not None and row['repair_paid_amount']==row['list_amount'])
        row['list_diagnostic_waived']=bool(row['diagnostic_waived'] and row['status']!='Annulé'
            and row['list_amount'] is not None and row['list_amount']>0 and not row['diagnostic_paid'])
    active_rows=[row for row in rows if row["status"] not in ("Remis","Annulé")]
    cancelled=[row for row in rows if row['status']=='Annulé']
    handed_over=sorted((row for row in rows if row["status"]=="Remis"),
        key=lambda row:(row["handed_over_at"] or row["created_at"],row["id"]),reverse=True)
    team=get_db().execute("SELECT id,name,active FROM users ORDER BY name COLLATE NOCASE,id").fetchall()
    navigation_filters={key:request.args[key] for key in ('q','status','priority','active','late','attention','due','assigned','sort') if request.args.get(key)}
    applied_filters=sum((bool(status),priority!='all',assigned!='all',sort!='due',bool(due),active,late,attention))
    return render_template("repairs.html",title="Réparations",repairs=active_rows,handed_over=handed_over,
        active_repairs=active_rows,handed_over_repairs=handed_over,cancelled_repairs=cancelled,search=q,status_filter=status,due_filter=due,mine=mine,
        team=team,priority_labels=PRIORITIES,priority_filter=priority,assigned_filter=assigned,sort_filter=sort,navigation_filters=navigation_filters,
        applied_filter_count=applied_filters)

@bp.post("/repairs/<int:repair_id>/status")
def change_status(repair_id):
    repair=one("repairs",repair_id)
    status=text("status",True)
    expected=text("expected_status",True)
    return_to=status_return(repair_id,text("return_to",maximum=2000))
    try:
        with get_db():
            transition_status(repair,status,expected,request.form)
    except PriceConfirmationRequired as error:
        return price_page(one("repairs",repair_id),request.form,str(error)),422
    except StatusRequirements as error:
        return render_template("status_change.html",title="Confirmer le statut",repair=repair,
            target_status=status,expected_status=expected,quote=quote(repair),
            return_to=return_to,error=str(error)),422
    if status=="Prêt" and repair["status"]!="Prêt":
        flash("Appareil prêt. Préparez un message ou notez un appel pour prévenir le client.","success")
        return redirect(url_for("repairs.detail",repair_id=repair_id)+"#pickup-followup")
    flash("Statut enregistré.","success")
    return redirect(return_to)

def price_page(repair,form=None,error=""):
    return render_template("repair_price.html",title="Modifier le prix final",repair=repair,
        price_form=form or {},error=error)

@bp.route("/repairs/<int:repair_id>/price",methods=["GET","POST"])
def change_price(repair_id):
    repair=one("repairs",repair_id)
    if request.method=="GET":
        if repair["status"]!="Prêt":
            return price_page(repair,error="Le prix final peut être modifié lorsque l’appareil est prêt."),409
        return price_page(repair)
    try:
        with get_db():
            changed=update_ready_price(repair_id,request.form)
    except ValueError as error:
        return price_page(one("repairs",repair_id),request.form,str(error)),409 if isinstance(error,PriceConflict) else 422
    flash("Prix final modifié." if changed else "Le prix final est inchangé.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

@bp.route("/repairs/new",methods=["GET","POST"])
def reception():
    clients=get_db().execute("SELECT * FROM clients ORDER BY name").fetchall()
    default_due=(date.today()+timedelta(days=3)).isoformat()
    if request.method=="POST":
        new_photo=""
        try:
            data={key:text(key,key in ("model","problem")) for key in
                  ("client","contact","model","problem","accessories","location","external_ref","serial","client_id","device_type","brand")}
            data["device_type"]=data["device_type"] or "other"
            if data["device_type"] not in DEVICE_LABELS:
                raise ValueError("Choisissez un type d’appareil valide.")
            if "brand" in request.form and not data["brand"]:
                raise ValueError("Indiquez la marque de l’appareil.")
            if not data["client_id"] and not data["client"]:
                raise ValueError("Indiquez un client ou choisissez une fiche existante.")
            if data["client_id"]:
                one("clients",int(data["client_id"]))
            data["due"]=date_value()
            data["location"]=data["location"] or "Réception"
            new_photo=save_upload(request.files.get("photo"))
            if not new_photo:
                raise ValueError("Ajoutez une photo de l’appareil pour créer le dossier.")
            estimated_price=cents(request.form["estimated_price"]) if request.form.get("estimated_price", "").strip() else None
            with get_db():
                repair_id=create_repair({**data,"photo":new_photo},commit=False)
                get_db().execute("UPDATE repairs SET estimated_price=? WHERE id=?", (estimated_price,repair_id))
        except ValueError as error:
            get_db().rollback()
            discard_photo(new_photo)
            return render_template("reception.html",title="Recevoir un appareil",clients=clients,
                default_due=default_due,form=request.form,error=str(error)),422
        except BaseException:
            discard_photo(new_photo)
            raise
        flash("Dossier créé.","success")
        return redirect(url_for("repairs.detail",repair_id=repair_id))
    return render_template("reception.html",title="Recevoir un appareil",
        clients=clients,default_due=default_due)

@bp.get("/repairs/<int:repair_id>/summary")
def summary(repair_id):
    repair=one("repairs",repair_id)
    return jsonify({"id":str(repair["id"]),**{key:repair[key] for key in ("client","model","brand","status","location","contact")}})


@bp.post("/repairs/<int:repair_id>/delete")
def delete(repair_id):
    require_access("repairs.delete")
    if request.form.get("confirm_repair_id") != str(repair_id):
        raise ValueError("Confirmez la suppression en saisissant le numéro du dossier.")
    connection=get_db()
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        repair=one("repairs",repair_id)
        photo_names={repair["photo"]}
        for table in ("intakes","repair_photos"):
            photo_names.update(row["photo"] for row in connection.execute(f"SELECT photo FROM {table} WHERE repair_id=?",(repair_id,)))
        for table in ("tasks","orders","guide_runs"):
            connection.execute(f"UPDATE {table} SET repair_id=NULL WHERE repair_id=?",(repair_id,))
        for table in ("intakes","repair_photos","repair_diagnoses","quote_items","events","pickup_contacts","diagnoses"):
            connection.execute(f"DELETE FROM {table} WHERE repair_id=?",(repair_id,))
        connection.execute("DELETE FROM repairs WHERE id=?",(repair_id,))
    for name in photo_names-{''}:
        if not any(connection.execute(f"SELECT 1 FROM {table} WHERE photo=?",(name,)).fetchone() for table in ("repairs","intakes","repair_photos","price_product_photos")):
            discard_photo(name)
    flash("Dossier supprimé. Les coordonnées du client sont conservées.","success")
    return redirect(url_for("repairs.index"))

@bp.get("/repairs/<int:repair_id>")
def detail(repair_id):
    repair=one("repairs",repair_id)
    return repair_page(repair)

def location_choices():
    known=get_db().execute("SELECT DISTINCT location FROM repairs WHERE location<>'' ORDER BY location COLLATE NOCASE LIMIT 50").fetchall()
    return list(dict.fromkeys(["Réception","Atelier","Stock","Prêt à remettre","Client",*[row["location"] for row in known]]))

def repair_page(repair,**context):
    repair_id=repair["id"]
    assigned=get_db().execute("SELECT name FROM users WHERE id=?",(repair["assigned_user_id"],)).fetchone()
    pickup_contacts,pickup_summary=pickup_history(repair)
    from .repair_billing import billing_summary
    return render_template("repair.html",title=repair["model"],repair=repair,quote=quote(repair),billing=billing_summary(repair),
        assigned_name=assigned["name"] if assigned else "",
        location_choices=location_choices(),
        pickup_contacts=pickup_contacts,pickup_summary=pickup_summary,
        team=get_db().execute("SELECT id,name,active FROM users WHERE active=1 OR id=? ORDER BY name COLLATE NOCASE,id",(repair['assigned_user_id'],)).fetchall(),
        priority_labels=PRIORITIES,
        events=get_db().execute("SELECT * FROM events WHERE repair_id=? ORDER BY id DESC",(repair_id,)).fetchall(),
        diagnosis_report=diagnosis_report(repair),diagnosis_photos=diagnostic_photos(repair_id),
        technical_diagnoses=reports_for_repair(repair_id),**context)

@bp.post("/repairs/<int:repair_id>/pickup-contact")
def pickup_contact(repair_id):
    one("repairs",repair_id)
    try:
        with get_db():
            record_pickup_contact(repair_id,request.form)
    except ValueError as error:
        return repair_page(one("repairs",repair_id),pickup_error=str(error),pickup_form=request.form),409 if isinstance(error,PickupUnavailable) else 422
    flash("Suivi client enregistré.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id)+"#pickup-followup")

@bp.post("/repairs/<int:repair_id>/location")
def change_location(repair_id):
    repair=one("repairs",repair_id)
    try:
        location=text("location",True,300)
        expected=request.form.get("expected_location")
        if expected is None or len(expected)>300:
            raise ValueError("Rechargez le dossier avant de modifier l’emplacement.")
        if any(ord(char)<32 or ord(char)==127 for char in location):
            raise ValueError("Indiquez un emplacement sur une seule ligne.")
    except ValueError as error:
        return repair_page(repair,location_error=str(error),location_input=request.form.get("location","")[:300]),422
    with get_db():
        changed=get_db().execute("UPDATE repairs SET location=? WHERE id=? AND location=?",(location,repair_id,expected))
        if changed.rowcount and location!=expected:
            event(repair_id,f"Déplacement : {expected or '—'} → {location}")
    if not changed.rowcount:
        return repair_page(one("repairs",repair_id),location_error="L’emplacement a été modifié entre-temps. Vérifiez l’emplacement actuel puis enregistrez à nouveau.",location_input=location),409
    flash("Emplacement enregistré.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

class DueDateConflict(ValueError):
    pass


def check_due_snapshot(repair,expected):
    if expected!=repair['due']:
        raise DueDateConflict("L’échéance a été modifiée entre-temps. Vérifiez la date actuelle puis enregistrez à nouveau.")


def record_due_change(repair,due):
    if due!=repair['due']:
        event(repair['id'],f"Échéance modifiée : {repair['due']} → {due}")


@bp.post("/repairs/<int:repair_id>/due")
def change_due(repair_id):
    require_access('repairs.edit')
    repair=one('repairs',repair_id)
    try:
        due=request.form.get('due','').strip()
        if date.fromisoformat(due).isoformat()!=due:
            raise ValueError()
    except ValueError:
        return repair_page(repair,due_error="Choisissez une date d’échéance valide.",due_input=request.form.get('due','')[:20]),422
    expected=request.form.get('expected_due')
    if expected is None or len(expected)>20:
        return repair_page(repair,due_error="Rechargez le dossier avant de modifier l’échéance.",due_input=due),422
    connection=get_db()
    try:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            repair=one('repairs',repair_id)
            check_due_snapshot(repair,expected)
            connection.execute('UPDATE repairs SET due=? WHERE id=?',(due,repair_id))
            record_due_change(repair,due)
    except DueDateConflict as error:
        return repair_page(one('repairs',repair_id),due_error=str(error),due_input=due),409
    flash("Échéance enregistrée.","success")
    return redirect(url_for('repairs.detail',repair_id=repair_id))

@bp.get("/diagnostics")
def assessments():
    rows=get_db().execute("SELECT * FROM repairs WHERE status<>'Remis' ORDER BY due,id DESC").fetchall()
    return render_template("assessments.html",title="Diagnostics",repairs=rows,
        pending=sum(r["diagnostic_state"]=="pending" for r in rows),
        completed=sum(r["diagnostic_state"]=="completed" for r in rows))

@bp.post("/repairs/<int:repair_id>/assign")
def assign(repair_id):
    from .auth import can,current_user
    if not can("tasks.manage"):
        abort(403)
    value=text("assigned_user_id",maximum=20)
    expected=request.form.get('expected_assignee')
    return_to=status_return(repair_id,text('return_to',maximum=2000))
    connection=get_db()
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        repair=one('repairs',repair_id)
        if repair['status'] in ('Remis','Annulé'):
            abort(409,description="Le dossier est clôturé.")
        if expected is None or expected!=str(repair['assigned_user_id'] or ''):
            abort(409,description="L’attribution a été modifiée entre-temps. Rechargez le dossier.")
        member=None
        if value:
            if not value.isdecimal() or not 1<=int(value)<=2**63-1:
                raise ValueError("Choisissez un compte actif de l’équipe.")
            member=connection.execute("SELECT id,name,active FROM users WHERE id=?",(int(value),)).fetchone()
            if not member or (not member['active'] and member['id']!=repair['assigned_user_id']):
                raise ValueError("Choisissez un compte actif de l’équipe.")
        member_id=member['id'] if member else None
        if member_id!=repair['assigned_user_id']:
            connection.execute("UPDATE repairs SET assigned_user_id=? WHERE id=?",(member_id,repair_id))
            actor=current_user()
            event(repair_id,f"Affectation : {member['name'] if member else 'Équipe'} · {actor['name'] if actor else 'Équipe'}")
    flash("Dossier enregistré.","success")
    return redirect(return_to)

@bp.post('/repairs/<int:repair_id>/priority')
def change_priority(repair_id):
    require_access('repairs.work')
    priority=text('priority',True,20)
    if priority not in PRIORITIES:
        raise ValueError("Choisissez une priorité valide.")
    expected=request.form.get('expected_priority')
    return_to=status_return(repair_id,text('return_to',maximum=2000))
    connection=get_db()
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        repair=one('repairs',repair_id)
        if repair['status'] in ('Remis','Annulé'):
            abort(409,description="Le dossier est clôturé.")
        if expected!=repair['priority']:
            abort(409,description="La priorité a été modifiée entre-temps. Rechargez le dossier.")
        if priority!=repair['priority']:
            connection.execute('UPDATE repairs SET priority=? WHERE id=?',(priority,repair_id))
            event(repair_id,f"Priorité : {PRIORITIES[repair['priority']]} → {PRIORITIES[priority]}")
    flash("Priorité enregistrée.","success")
    return redirect(return_to)

@bp.post("/repairs/<int:repair_id>/update")
def update(repair_id):
    repair=one("repairs",repair_id)
    status=text("status",True)
    has_location="location" in request.form
    location=text("location",True,300) if has_location else repair["location"]
    device_type=text("device_type") or repair["device_type"]
    if device_type not in DEVICE_LABELS:
        raise ValueError("Type d’appareil invalide.")
    diagnosis=text("diagnosis") if "diagnosis" in request.form else repair["diagnosis"]
    due=date_value()
    brand=text("brand",maximum=300) if "brand" in request.form else repair["brand"]
    model=text("model",True,300) if "model" in request.form else repair["model"]
    problem=text("problem",True) if "problem" in request.form else repair["problem"]
    try:
        with get_db():
            get_db().execute('BEGIN IMMEDIATE')
            current=one('repairs',repair_id)
            if 'expected_due' in request.form:
                check_due_snapshot(current,request.form['expected_due'])
            transition_status(repair,status,request.form.get("expected_status",repair["status"]),request.form)
            get_db().execute("""UPDATE repairs SET location=CASE WHEN ? THEN ? ELSE location END,
                due=?,diagnosis=?,device_type=?,brand=?,model=?,problem=? WHERE id=?""",
                            (has_location,location,due,diagnosis,device_type,brand,model,problem,repair_id))
            record_due_change(current,due)
            if "diagnosis" in request.form and diagnosis:
                get_db().execute("UPDATE repairs SET diagnostic_state='completed' WHERE id=?",(repair_id,))
            if has_location and location!=repair["location"]:
                event(repair_id,f"Déplacement : {repair['location']} → {location}")
    except DueDateConflict as error:
        return repair_page(one('repairs',repair_id),due_error=str(error),due_input=due),409
    except PriceConfirmationRequired as error:
        return price_page(one("repairs",repair_id),request.form,str(error)),422
    except StatusRequirements as error:
        return render_template("status_change.html",title="Confirmer le statut",repair=repair,
            target_status=status,expected_status=repair["status"],quote=quote(repair),
            return_to=url_for("repairs.detail",repair_id=repair_id),error=str(error)),422
    if status=="Prêt" and repair["status"]!="Prêt":
        flash("Appareil prêt. Préparez un message ou notez un appel pour prévenir le client.","success")
        return redirect(url_for("repairs.detail",repair_id=repair_id)+"#pickup-followup")
    flash("Dossier enregistré.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

@bp.route("/repairs/<int:repair_id>/signatures",methods=["GET","POST"])
def signatures(repair_id):
    repair=one("repairs",repair_id)
    if request.method=="GET":
        from .intake import staff_return_code
        return render_template("signatures.html",title="Signatures du client",repair=repair,
            return_code=staff_return_code(),pin_required=False)
    kind=text("kind",True)
    if kind not in ("acceptance","exit"):
        raise ValueError("Type de signature invalide.")
    if repair["status"]=="Remis":
        raise ValueError("Le dossier est clôturé.")
    signature=validate_signature(text("signature",True,100000),required=True)
    with get_db():
        get_db().execute(f"UPDATE repairs SET {kind}_signature=?,{kind}_signed_at=? WHERE id=?",
                         (signature,now(),repair_id))
        event(repair_id,"Signature d’acceptation enregistrée" if kind=="acceptance" else "Signature de sortie enregistrée")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

@bp.route("/repairs/<int:repair_id>/diagnosis",methods=["GET","POST"])
def diagnosis(repair_id):
    repair=one("repairs",repair_id)
    reports=reports_for_repair(repair_id)
    # Explicit IDs select an existing report. An empty ID in the modern form
    # creates another report; old clients without this field edit the latest.
    modern=request.method=='POST' and 'diagnosis_id' in request.form
    selected_value=request.form.get('diagnosis_id') if modern else request.args.get('diagnosis_id')
    creating=request.args.get('new')=='1' if request.method=='GET' else modern and selected_value==''
    selected=None
    if selected_value:
        if not selected_value.isdecimal() or not 1<=int(selected_value)<=2**63-1:
            raise ValueError('Diagnostic introuvable pour cet appareil.')
        selected=next((row for row in reports if row['id']==int(selected_value)),None)
        if selected is None:
            abort(404)
    elif not creating:
        selected=reports[0] if reports else None

    def editor(error='',status=200):
        report=request.form.get('diagnosis','') if request.method=='POST' else selected['report'] if selected else ''
        return render_template('technical_diagnosis.html',title='Diagnostic technique',repair=one('repairs',repair_id),
            diagnosis_report=report,diagnosis_photos=diagnostic_photos(repair_id,selected['id']) if selected else [],
            selected_diagnosis=selected,technical_diagnoses=reports_for_repair(repair_id),error=error),status

    if request.method=="POST":
        if repair["status"] in ('Remis','Annulé'):
            raise ValueError("Le dossier est clôturé.")
        saved_photos=[]
        try:
            report=text("diagnosis",True,20000)
            # Legacy forms can still post their old fields; the new single editor
            # already contains all of them and stores the complete report once.
            tests=text("diagnosis_tests") if "diagnosis_tests" in request.form else ""
            action=text("diagnosis_action") if "diagnosis_action" in request.form else ""
            complete_report='\n\n'.join(value for value in (tests,report,action) if value)
            if len(complete_report)>20000:
                raise ValueError('Une valeur est trop longue.')
            expected_revision=request.form.get('expected_revision','')
            if modern and (not expected_revision.isdecimal() or len(expected_revision)>10):
                raise ValueError('Rechargez le diagnostic avant de le modifier.')
            uploads=[upload for upload in request.files.getlist("photos") if upload.filename]
            if len(uploads)>4:
                raise ValueError("Joignez au maximum 4 photos à la fois.")
            for upload in uploads:
                saved_photos.append(save_upload(upload,required=True))
            with get_db():
                connection=get_db()
                connection.execute('BEGIN IMMEDIATE')
                if one('repairs',repair_id)['status'] in ('Remis','Annulé'):
                    raise ValueError("Le dossier est clôturé.")
                current=connection.execute('SELECT * FROM repair_diagnoses WHERE repair_id=? ORDER BY id DESC LIMIT 1',(repair_id,)).fetchone()
                # Legacy clients always target the current latest report.
                target=selected if modern else current
                stamp=now()
                if target is not None:
                    fresh=connection.execute('SELECT * FROM repair_diagnoses WHERE id=? AND repair_id=?',(target['id'],repair_id)).fetchone()
                    if fresh is None:
                        raise DiagnosisConflict('Ce diagnostic a été modifié. Rechargez la page avant de continuer.')
                    if modern and fresh['revision']!=int(expected_revision):
                        raise DiagnosisConflict('Ce diagnostic a été modifié. Rechargez la page avant de continuer.')
                    diagnostic_id=fresh['id']
                    connection.execute('UPDATE repair_diagnoses SET report=?,updated_at=?,revision=revision+1 WHERE id=?',
                        (complete_report,stamp,diagnostic_id))
                else:
                    if modern and int(expected_revision)!=0:
                        raise DiagnosisConflict('Ce diagnostic a été modifié. Rechargez la page avant de continuer.')
                    from .auth import current_user
                    author=current_user()
                    diagnostic_id=connection.execute('''INSERT INTO repair_diagnoses
                        (repair_id,report,author_user_id,author_name,created_at,updated_at) VALUES(?,?,?,?,?,?)''',
                        (repair_id,complete_report,author['id'] if author else None,author['name'] if author else '',stamp,stamp)).lastrowid
                latest=connection.execute('SELECT id,report FROM repair_diagnoses WHERE repair_id=? ORDER BY id DESC LIMIT 1',(repair_id,)).fetchone()
                # The compatibility fields describe the newest report, even
                # when an older report has just been edited.
                legacy=(report,tests,action) if latest['id']==diagnostic_id else (latest['report'],'','')
                connection.execute('''UPDATE repairs SET diagnosis=?,diagnosis_tests=?,diagnosis_action=?,
                    diagnostic_state='completed' WHERE id=?''',(*legacy,repair_id))
                for name in saved_photos:
                    connection.execute("INSERT INTO repair_photos(repair_id,kind,photo,created_at,diagnostic_id) VALUES(?,'diagnosis',?,?,?)",
                        (repair_id,name,stamp,diagnostic_id))
                event(repair_id,'Diagnostic technique modifié' if target else 'Diagnostic technique ajouté')
                if saved_photos:
                    event(repair_id,f"Photos de diagnostic jointes : {len(saved_photos)}")
        except BaseException as error:
            get_db().rollback()
            for name in saved_photos:
                discard_photo(name)
            if not isinstance(error,ValueError):
                raise
            return editor(str(error),409 if isinstance(error,DiagnosisConflict) else 422)
        flash("Diagnostic enregistré.","success")
        return redirect(url_for("repairs.detail",repair_id=repair_id))
    return editor()

def diagnostic_photos(repair_id,diagnostic_id=None):
    return get_db().execute("""SELECT * FROM repair_photos WHERE repair_id=? AND kind='diagnosis'
        AND (? IS NULL OR diagnostic_id=?) ORDER BY id""",(repair_id,diagnostic_id,diagnostic_id)).fetchall()

@bp.get("/repairs/<int:repair_id>/diagnosis/photos/<int:photo_id>")
def diagnosis_photo_file(repair_id,photo_id):
    one("repairs",repair_id)
    photo=get_db().execute("""SELECT p.* FROM repair_photos p LEFT JOIN repair_diagnoses d ON d.id=p.diagnostic_id
        WHERE p.id=? AND p.repair_id=? AND p.kind='diagnosis'
        AND (p.diagnostic_id IS NULL OR d.repair_id=p.repair_id)""",(photo_id,repair_id)).fetchone()
    if not photo or not re.fullmatch(r"[a-f0-9]{32}\.jpg",photo["photo"]):
        abort(404)
    return photo_response(photo["photo"])

@bp.post("/repairs/<int:repair_id>/workflow")
def workflow(repair_id):
    repair=one("repairs",repair_id)
    if repair["status"] in ('Remis','Annulé'):
        raise ValueError("Le dossier est clôturé.")
    stage=text("stage",True)
    action=text("action",True)
    if stage!="diagnostic" or action not in ("skip","resume"):
        raise ValueError("Étape invalide.")
    with get_db():
        # Reprendre une étape conserve le rapport existant.
        state="skipped" if action=="skip" else "completed" if diagnosis_report(repair) else "pending"
        get_db().execute("UPDATE repairs SET diagnostic_state=? WHERE id=?",(state,repair_id))
        event(repair_id,f"Diagnostic : {'étape passée' if action=='skip' else 'étape reprise'}")
    flash("Étape passée." if action=="skip" else "Étape reprise.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id,_anchor="quote-editor" if action=="skip" else None))

@bp.post("/repairs/<int:repair_id>/items")
def item(repair_id):
    reject_quote_payment_fields()
    add_item(repair_id,text("label",True,300),item_costs(request.form),text("source",maximum=1000))
    flash("Devis recalculé. Prix final à confirmer.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

@bp.post("/repairs/<int:repair_id>/items/<int:item_id>/remove")
def remove(repair_id,item_id):
    reject_quote_payment_fields()
    with get_db():
        get_db().execute('BEGIN IMMEDIATE')
        if one("repairs",repair_id)["status"] in ('Remis','Annulé'):
            raise ValueError("Le dossier est clôturé.")
        if not get_db().execute("DELETE FROM quote_items WHERE id=? AND repair_id=?",(item_id,repair_id)).rowcount:
            abort(404)
        invalidate_quote(repair_id)
        event(repair_id,"Intervention retirée. Prix final à confirmer.")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

@bp.post("/repairs/<int:repair_id>/approve")
def approve(repair_id):
    reject_quote_payment_fields()
    with get_db():
        get_db().execute('BEGIN IMMEDIATE')
        repair=one("repairs",repair_id)
        if repair["status"] in ('Remis','Annulé') or repair["approved"]:
            raise ValueError("Ce dossier est clôturé ou cet accord est déjà enregistré.")
        if not quote(repair)["items"]:
            raise ValueError("Ajoutez une intervention au devis.")
        get_db().execute("""UPDATE repairs SET approved=1,
            status=CASE WHEN status IN ('À diagnostiquer','En attente d’accord') THEN 'En réparation' ELSE status END
            WHERE id=?""",(repair_id,))
        event(repair_id,"Accord client enregistré manuellement")
    flash("Accord enregistré.","success")
    return redirect(url_for("repairs.detail",repair_id=repair_id))

def reject_quote_payment_fields():
    if any(key == 'final_price' or key.startswith(('diagnostic_paid','repair_paid')) for key in request.form):
        abort(403)

@bp.get("/repairs/<int:repair_id>/quote")
def print_quote(repair_id):
    repair=one("repairs",repair_id)
    from .repair_billing import billing_summary
    return render_template("quote.html",title="Devis à imprimer",repair=repair,quote=quote(repair),billing=billing_summary(repair))

@bp.post("/repairs/<int:repair_id>/photo")
def photo(repair_id):
    one("repairs",repair_id)
    name=save_upload(request.files.get("photo"),required=True)
    try:
        with get_db():
            get_db().execute("UPDATE repairs SET photo=? WHERE id=?",(name,repair_id))
            event(repair_id,"Photo ajoutée")
    except BaseException:
        discard_photo(name)
        raise
    return redirect(url_for("repairs.detail",repair_id=repair_id))

@bp.get("/photos/<filename>")
def photo_file(filename):
    if not re.fullmatch(r"[a-f0-9]{32}\.jpg",filename):
        abort(404)
    return photo_response(filename)

@bp.get("/messages")
def messages():
    repair_id=request.args.get("repair_id",type=int)
    repair=one("repairs",repair_id) if repair_id else None
    language=request.args.get("language") or (one("clients",repair["client_id"])["language"] if repair else settings()["language"])
    kind=request.args.get("kind","devis")
    if language not in ("fr","en") or kind not in ("retard","devis","pret","recuperation","remboursement"):
        abort(400)
    content=prepare_message(repair,kind,language,request.args.get("detail","")[:5000]) if repair else ""
    from .message_composer import compose_links
    subject=("Appareil prêt" if language=="fr" else "Ready for pickup") if kind=="pret" else ("Votre dossier" if language=="fr" else "Your repair")
    subject+=f" · {settings()['shop']} · #{repair['id']:04d}" if repair else ""
    composer=compose_links(one("clients",repair["client_id"]),content,subject) if repair else {}
    return render_template("messages.html",title="Messages clients",repair=repair,content=content,
        repairs=get_db().execute("SELECT * FROM repairs ORDER BY id DESC").fetchall(),language=language,kind=kind,
        composer=composer,compose_subject=subject)

@bp.get("/qr")
def qr():
    return render_template("qr.html",title="QR codes",repair_id=request.args.get("repair_id",type=int))

@bp.get("/qr/image")
def qr_image():
    payload=request.args.get("payload","")
    if len(payload)>200 or not payload.startswith(("MONTEK:DEVICE:","MONTEK:LOCATION:")):
        abort(400)
    if payload.startswith("MONTEK:DEVICE:"):
        try:
            payload="MONTEK:DEVICE:"+normalize_repair_id(payload[len("MONTEK:DEVICE:"):])
        except ValueError:
            abort(400)
    stream=io.BytesIO()
    qrcode.make(payload,image_factory=qrcode.image.svg.SvgPathImage).save(stream)
    stream.seek(0)
    return send_file(stream,mimetype="image/svg+xml")

@bp.get("/repairs/<int:repair_id>/label")
def label(repair_id):
    repair=one("repairs",repair_id)
    return render_template("label.html",title="Étiquette appareil",repair=repair)

@bp.post("/qr/resolve")
def resolve():
    from urllib.parse import unquote
    payload=text("payload",True,200)
    if re.fullmatch(r"MONTEK:DEVICE:[0-9]+",payload):
        repair_id=parse_repair_id(payload.rsplit(":",1)[1])
        one("repairs",repair_id)
        return redirect(url_for("repairs.detail",repair_id=repair_id))
    if payload.startswith("MONTEK:LOCATION:"):
        repair_id=parse_repair_id(text("repair_id",True,200))
        repair=one("repairs",repair_id)
        location=unquote(payload[len("MONTEK:LOCATION:"):]).strip()
        if not location or len(location)>100:
            raise ValueError("Emplacement invalide.")
        with get_db():
            get_db().execute("UPDATE repairs SET location=? WHERE id=?",(location,repair_id))
            event(repair_id,f"Déplacement par QR : {repair['location']} → {location}")
        return redirect(url_for("repairs.detail",repair_id=repair_id))
    raise ValueError("Ce QR code n’appartient pas à Montek.")
