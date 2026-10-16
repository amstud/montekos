"""Customer kiosk intake. Its receipt and QR are scoped to the current session."""
import hashlib
import hmac
import io
import secrets
import time
from pathlib import Path
from datetime import date,timedelta
import qrcode
import qrcode.image.svg
from flask import Blueprint,abort,current_app,flash,redirect,render_template,request,send_file,session,url_for
from .db import get_db,settings
from .forms import text,date_value
from .services import one,now,event,personal_info,structured_client,create_repair,DEVICE_LABELS
from .signature import validate_signature
from .photos import save_upload,discard_photo,PHOTO_NAME
from .photo_display import photo_response
from .auth import can, require_access, current_user
from .intake_policy import POLICIES, POLICY_VERSION, validate_consent
from .intake_i18n import INTAKE_ENGLISH
from .i18n import ENGLISH

ENGLISH.update(INTAKE_ENGLISH)

bp=Blueprint("intake",__name__)

def legacy_pin():
    return None if current_app.config.get("AUTH_REQUIRED",True) else current_app.config["LAN_PIN"]

def _digest(value):
    return hmac.new(str(current_app.secret_key).encode("utf-8"),value.encode("utf-8"),hashlib.sha256).hexdigest()

def _customer():
    if not session.get("customer_mode"):
        abort(403)

def staff_return_code():
    code=str(current_app.config.get("CUSTOMER_RETURN_CODE", "9030"))
    session["customer_return_digest"]=_digest(code)
    return code

def _details(data,required=True):
    result={k:str(data.get(k,"")).strip() for k in ("device_type","brand","model","serial","problem","accessories")}
    if not required and not result["device_type"]:
        result["device_type"]="other"
    if result["device_type"] not in DEVICE_LABELS:
        raise ValueError("Choisissez un type d’appareil.")
    if required and any(not result[k] for k in ("brand","model","problem")):
        raise ValueError("Indiquez la marque, le modèle et le problème rencontré.")
    if any(len(v)>5000 for v in result.values()) or any(len(result[k])>300 for k in ("brand","model","serial")):
        raise ValueError("Une information de l’appareil est trop longue.")
    return result

def _personal(data):
    fields=personal_info(data,required=False)
    if any(not fields[key] for key in ("last_name","first_name","phone")):
        raise ValueError("Indiquez le nom, le prénom et le téléphone.")
    return fields

def _draft(context):
    draft=session.get("intake_photo_draft",{})
    valid=(isinstance(draft,dict) and draft.get("context")==context and
           PHOTO_NAME.fullmatch(str(draft.get("name",""))) and
           type(draft.get("at")) in (int,float) and time.time()-draft["at"]<86400)
    if valid and (Path(current_app.config["UPLOAD_FOLDER"])/draft["name"]).is_file():
        return draft["name"]
    return ""

def _discard_draft():
    draft=session.pop("intake_photo_draft",{})
    if isinstance(draft,dict):
        discard_photo(draft.get("name",""))

def _prepare_photo(context,existing=""):
    draft=_draft(context)
    if not draft and session.get("intake_photo_draft"):
        # A draft belongs to one form. Switching to another intake must not
        # silently drop the old session reference and leave its JPEG behind.
        _discard_draft()
    upload=request.files.get("photo")
    if upload and upload.filename:
        name=save_upload(upload)
        _discard_draft()
        session["intake_photo_draft"]={"context":context,"name":name,"at":time.time()}
        return name
    if draft:
        return draft
    if existing and PHOTO_NAME.fullmatch(existing) and (Path(current_app.config["UPLOAD_FOLDER"])/existing).is_file():
        return existing
    raise ValueError("Une photo de l’appareil est obligatoire.")

PENDING_INTAKE_SQL = "(i.repair_id IS NULL OR (i.completion='customer' AND i.reviewed_at=''))"


def pending_intake_count():
    if not can("repairs.create"):
        return 0
    return get_db().execute("SELECT COUNT(*) FROM intakes i WHERE " + PENDING_INTAKE_SQL).fetchone()[0]


def new_self_completed_count():
    """Compatibility name: the header now counts both kinds of pending intake."""
    return pending_intake_count()


def assigned_intakes_for_user(user_id):
    if type(user_id) is not int or user_id <= 0:
        return []
    return get_db().execute("""SELECT i.*,u.name AS assigned_name,r.status AS repair_status
        FROM intakes i JOIN users u ON u.id=i.assigned_user_id AND u.active=1
        LEFT JOIN repairs r ON r.id=i.repair_id WHERE i.assigned_user_id=? AND """ +
        PENDING_INTAKE_SQL + " ORDER BY i.received_at,i.id",(user_id,)).fetchall()


def _team():
    return get_db().execute("SELECT id,name FROM users WHERE active=1 ORDER BY name COLLATE NOCASE,id").fetchall()


def _intake_with_assignee(intake_id):
    row=get_db().execute("""SELECT i.*,u.name AS assigned_name,u.active AS assigned_active
        FROM intakes i LEFT JOIN users u ON u.id=i.assigned_user_id WHERE i.id=?""",(intake_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def _pending(row):
    return row["repair_id"] is None or (row["completion"]=="customer" and not row["reviewed_at"])

def _form_context(data=None,error=None):
    return dict(title="Fiche client",mode="customer",intake=data,received_at=now(),error=error,
                policies=POLICIES,draft_photo_url=url_for("intake.draft_photo") if _draft("new") else "")

@bp.get("/intakes")
def index():
    return_code=staff_return_code()
    return render_template("intakes.html",title="Fiche client",
        intakes=get_db().execute("SELECT i.*,u.name AS assigned_name,u.active AS assigned_active FROM intakes i LEFT JOIN users u ON u.id=i.assigned_user_id WHERE i.repair_id IS NULL ORDER BY i.received_at,i.id").fetchall(),
        self_completed=get_db().execute("SELECT i.*,u.name AS assigned_name,u.active AS assigned_active FROM intakes i LEFT JOIN users u ON u.id=i.assigned_user_id WHERE i.repair_id IS NOT NULL AND i.completion='customer' AND i.reviewed_at='' ORDER BY i.received_at,i.id").fetchall(),
        team=_team(),return_code=return_code,pin_required=False)


@bp.post("/intakes/<int:intake_id>/assign")
def assign(intake_id):
    require_access("repairs.create")
    if session.get("customer_mode"):
        abort(403)
    value=request.form.get("assigned_user_id","").strip()
    expected=request.form.get("expected_assignee")
    if expected is None or (expected and (len(expected)>19 or not expected.isascii() or not expected.isdecimal() or not 0<int(expected)<=2**63-1)):
        raise ValueError("L’attribution de cette fiche a changé. Actualisez la page.")
    if value and (len(value)>19 or not value.isascii() or not value.isdecimal() or not 0<int(value)<=2**63-1):
        raise ValueError("Choisissez un membre actif de l’équipe.")
    user_id=int(value) if value else None
    expected_id=int(expected) if expected else None
    with get_db():
        get_db().execute("BEGIN IMMEDIATE")
        row=one("intakes",intake_id)
        if not _pending(row):
            abort(409)
        if row["assigned_user_id"]!=expected_id:
            raise ValueError("L’attribution de cette fiche a changé. Actualisez la page.")
        if user_id is not None and not get_db().execute("SELECT 1 FROM users WHERE id=? AND active=1",(user_id,)).fetchone():
            raise ValueError("Choisissez un membre actif de l’équipe.")
        get_db().execute("UPDATE intakes SET assigned_user_id=? WHERE id=?",(user_id,intake_id))
    flash("Attribution de la fiche enregistrée.","success")
    return redirect(url_for("intake.index"))


@bp.get("/intakes/<int:intake_id>/assigned")
def assigned(intake_id):
    require_access("repairs.work")
    if session.get("customer_mode"):
        abort(403)
    row=_intake_with_assignee(intake_id)
    user=current_user()
    if not can("repairs.create") and (not user or row["assigned_user_id"]!=user["id"]):
        abort(404)
    if not _pending(row):
        abort(404)
    return render_template("intake_assigned.html",title="Fiche client attribuée",intake=row)

@bp.post("/intake/start")
def start():
    kind=text("kind") or "intake"
    if kind not in ("intake","exit"):
        raise ValueError("Formulaire client invalide.")
    require_access("repairs.work" if kind=="exit" else "repairs.create")
    if kind=="exit":
        staff_return_code()
    elif not legacy_pin() and not session.get("customer_return_digest"):
        return redirect(url_for("intake.index"))
    repair=None
    if kind=="exit":
        repair=one("repairs",request.form.get("repair_id",type=int))
        if repair["status"]=="Remis":
            raise ValueError("Le dossier est clôturé.")
    session.pop("customer_receipt_intake",None)
    session.pop("customer_handover_repair",None)
    session["customer_mode"]=True
    _discard_draft()
    if repair:
        session["customer_handover_repair"]=repair["id"]
        return redirect(url_for("intake.handover"))
    return redirect(url_for("intake.form"))

@bp.route("/intake",methods=["GET","POST"])
def form():
    if not session.get("customer_mode"):
        return redirect(url_for("intake.index"))
    if session.get("customer_handover_repair"):
        return redirect(url_for("intake.handover"))
    if session.get("customer_receipt_intake"):
        return redirect(url_for("intake.receipt"))
    if request.method=="POST":
        try:
            new_photo=_prepare_photo("new")
            fields=_personal(request.form)
            completion=text("completion",True)
            if completion not in ("customer","staff"):
                raise ValueError("Choisissez qui complète la fiche appareil.")
            details=_details(request.form,required=completion=="customer")
            validate_consent(request.form)
            signature=validate_signature(request.form.get("acceptance_signature",""),required=True)
            received_at=now()
            language=settings().get("ui_language","fr")
            with get_db():
                repair_id=None
                if completion=="customer":
                    client_id=structured_client(fields,language)
                    repair_id=create_repair({**details,"client_id":client_id,"accessories":details["accessories"],
                        "location":"Réception","due":(date.today()+timedelta(days=3)).isoformat(),
                        "received_at":received_at,"acceptance_signature":signature,"acceptance_signed_at":received_at,
                        "photo":new_photo},commit=False)
                intake_id=get_db().execute("""INSERT INTO intakes(last_name,first_name,phone,email,address,language,
                    device_type,brand,model,serial,problem,accessories,acceptance_signature,acceptance_signed_at,
                    received_at,repair_id,photo,completion,policy_version,policies_accepted_at,
                    diagnostic_consent,policy_1,policy_2,policy_3,policy_4) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (*[fields[k] for k in ("last_name","first_name","phone","email","address")],language,
                    *[details[k] for k in ("device_type","brand","model","serial","problem","accessories")],
                    signature,received_at,received_at,repair_id,new_photo,completion,POLICY_VERSION,received_at,
                    1,1,1,1,1)).lastrowid
            session.pop("intake_photo_draft",None)
            session["customer_receipt_intake"]=intake_id
            return redirect(url_for("intake.receipt"))
        except ValueError as error:
            get_db().rollback()
            return render_template("intake.html",**_form_context(request.form,str(error))),422
        except BaseException:
            _discard_draft()
            raise
    return render_template("intake.html",**_form_context())

@bp.get("/intake/draft-photo")
def draft_photo():
    _customer()
    name=_draft("new")
    if not name:
        abort(404)
    response=photo_response(name)
    response.headers["Cache-Control"]="private, no-store"
    return response

@bp.post("/intakes/<int:intake_id>/review")
def review(intake_id):
    require_access("repairs.create")
    intake=one("intakes",intake_id)
    if intake["completion"]!="customer":
        abort(409)
    with get_db():
        get_db().execute("UPDATE intakes SET reviewed_at=? WHERE id=? AND reviewed_at=''",(now(),intake_id))
    flash("Fiche client vérifiée.","success")
    return redirect(url_for("intake.index"))

@bp.get("/intake/receipt")
def receipt():
    _customer()
    intake_id=session.get("customer_receipt_intake")
    if not intake_id:
        return redirect(url_for("intake.form"))
    intake=one("intakes",intake_id)
    repair=one("repairs",intake["repair_id"]) if intake["repair_id"] else None
    return render_template("intake_receipt.html",title="Fiche enregistrée",intake=intake,repair=repair,
        acceptance_signed=bool(intake["acceptance_signature"]))

@bp.get("/intake/qr")
def qr_image():
    _customer()
    intake=one("intakes",session.get("customer_receipt_intake"))
    if not intake["repair_id"]:
        abort(404)
    stream=io.BytesIO()
    qrcode.make(f"MONTEK:DEVICE:{intake['repair_id']}",image_factory=qrcode.image.svg.SvgPathImage).save(stream)
    stream.seek(0)
    return send_file(stream,mimetype="image/svg+xml")

@bp.get("/intake/photo")
def photo_image():
    _customer()
    intake=one("intakes",session.get("customer_receipt_intake"))
    name=intake["photo"]
    if not PHOTO_NAME.fullmatch(name):
        abort(404)
    response=photo_response(name)
    response.headers["Cache-Control"]="private, no-store"
    return response

@bp.route("/intakes/<int:intake_id>/complete",methods=["GET","POST"])
def complete(intake_id):
    intake=_intake_with_assignee(intake_id)
    if intake["repair_id"]:
        return redirect(url_for("repairs.detail",repair_id=intake["repair_id"]))
    if request.method=="POST":
        try:
            new_photo=_prepare_photo("complete:"+str(intake_id),intake["photo"])
            details=_details(request.form)
            due=date_value()
            location=text("location",maximum=300) or "Réception"
            with get_db():
                # Serialize completion so two staff submissions cannot create two dossiers.
                get_db().execute("BEGIN IMMEDIATE")
                current=one("intakes",intake_id)
                if current["repair_id"]:
                    _discard_draft()
                    return redirect(url_for("repairs.detail",repair_id=current["repair_id"]))
                signature=validate_signature(current["acceptance_signature"] or request.form.get("acceptance_signature",""),required=True)
                fields=_personal(dict(current))
                client_id=structured_client(fields,current["language"])
                signed_at=current["acceptance_signed_at"] or now()
                repair_id=create_repair({**details,"client_id":client_id,"location":location,"due":due,
                    "received_at":current["received_at"],"acceptance_signature":signature,"acceptance_signed_at":signed_at,
                    "photo":new_photo or current["photo"]},commit=False)
                if current["assigned_user_id"] and get_db().execute("SELECT 1 FROM users WHERE id=? AND active=1",(current["assigned_user_id"],)).fetchone():
                    get_db().execute("UPDATE repairs SET assigned_user_id=? WHERE id=?",(current["assigned_user_id"],repair_id))
                get_db().execute("""UPDATE intakes SET device_type=?,brand=?,model=?,serial=?,problem=?,accessories=?,
                    acceptance_signature=?,acceptance_signed_at=?,repair_id=?,photo=? WHERE id=?""",
                    (*[details[k] for k in ("device_type","brand","model","serial","problem","accessories")],
                     signature,signed_at,repair_id,new_photo or current["photo"],intake_id))
            session.pop("intake_photo_draft",None)
            flash("Fiche complétée et dossier créé.","success")
            return redirect(url_for("repairs.detail",repair_id=repair_id))
        except ValueError as error:
            get_db().rollback()
            return render_template("intake_complete.html",title="Compléter la fiche client",intake=intake,
                team=_team(),form=request.form,error=str(error),draft_photo=_draft("complete:"+str(intake_id)),default_due=(date.today()+timedelta(days=3)).isoformat()),422
        except BaseException:
            _discard_draft()
            raise
    return render_template("intake_complete.html",title="Compléter la fiche client",intake=intake,team=_team(),draft_photo=_draft("complete:"+str(intake_id)),
        default_due=(date.today()+timedelta(days=3)).isoformat())

@bp.route("/intake/exit",methods=["GET","POST"])
def exit():
    _customer()
    if request.method=="POST":
        code=text("return_code",True,100)
        required=legacy_pin()
        valid=secrets.compare_digest(str(current_app.config.get("CUSTOMER_RETURN_CODE", "9030")),code)
        if valid:
            repair_id=session.get("customer_handover_repair")
            _discard_draft()
            for key in ("customer_mode","customer_receipt_intake","customer_handover_repair","customer_return_digest"):
                session.pop(key,None)
            if required:
                session["lan_access"]=True
            if can("repairs.create"):
                return redirect(url_for("intake.index"))
            return redirect(url_for("repairs.detail",repair_id=repair_id) if repair_id else url_for("repairs.index"))
        return render_template("intake_exit.html",title="Retour à l’équipe",pin_required=False,
            error="Code incorrect."),422
    return render_template("intake_exit.html",title="Retour à l’équipe",pin_required=False)

@bp.route("/intake/handover",methods=["GET","POST"])
def handover():
    _customer()
    repair_id=session.get("customer_handover_repair")
    if not repair_id:
        return redirect(url_for("intake.form"))
    repair=one("repairs",repair_id)
    if request.method=="POST":
        if repair["status"]=="Remis":
            abort(409)
        try:
            signature=validate_signature(request.form.get("signature",""),required=True)
            with get_db():
                get_db().execute("UPDATE repairs SET exit_signature=?,exit_signed_at=? WHERE id=?",
                                 (signature,now(),repair_id))
                event(repair_id,"Signature de sortie enregistrée par le client")
            return redirect(url_for("intake.handover"))
        except ValueError as error:
            return render_template("intake_handover.html",title="Signature de sortie",repair=repair,error=str(error)),422
    return render_template("intake_handover.html",title="Signature de sortie",repair=repair,
        signed=bool(repair["exit_signature"]))
