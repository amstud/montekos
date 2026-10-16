"""Staff accessory-price catalogue and private local reference-photo scanning."""
import base64
import io
import json
from decimal import Decimal
from pathlib import Path
from flask import Blueprint,abort,current_app,flash,jsonify,redirect,render_template,request,url_for
from PIL import Image
from .db import get_db,settings
from .forms import text,integer
from .services import amount,cents,now,rounded
from .photos import save_upload,discard_photo,PHOTO_NAME
from .photo_display import photo_response
from .price_visual import closest_product,photo_features,feature_text,ranked_products
from .vision import engine,VisionUnavailable
from .i18n import ENGLISH,translate
from .vision_i18n import VISION_ENGLISH

ENGLISH.update(VISION_ENGLISH)

bp=Blueprint("price_scan",__name__)
MAX_REFERENCES=8

def catalogue_tax_rates():
    config=settings()
    return {key:amount(config[key],Decimal("100")) for key in ("tps","tvq")}

def price_breakdown(price,rates):
    """Stored catalogue prices are pre-tax cents; each tax rounds separately."""
    if isinstance(price,bool) or not isinstance(price,int) or not 0<=price<=100000000:
        raise ValueError("Indiquez un montant positif et valide.")
    tps_rate=amount(rates["tps"],Decimal("100"))
    tvq_rate=amount(rates["tvq"],Decimal("100"))
    tps=rounded(Decimal(price)*tps_rate/100)
    tvq=rounded(Decimal(price)*tvq_rate/100)
    return {"subtotal":price,"tps":tps,"tvq":tvq,"total":price+tps+tvq,
            "tps_rate":format(tps_rate,"f"),"tvq_rate":format(tvq_rate,"f")}

def priced_product(row,rates):
    result=dict(row)
    result["pricing"]=price_breakdown(result["price"],rates)
    return result

def products(rates=None):
    rates=catalogue_tax_rates() if rates is None else rates
    rows=get_db().execute("""SELECT p.*,COUNT(r.id) AS photo_count FROM price_products p
        LEFT JOIN price_product_photos r ON r.product_id=p.id GROUP BY p.id
        ORDER BY p.category COLLATE NOCASE,p.name COLLATE NOCASE,p.id""").fetchall()
    return [priced_product(row,rates) for row in rows]

def product(record_id):
    row=get_db().execute("SELECT * FROM price_products WHERE id=?",(record_id,)).fetchone()
    if row is None:
        abort(404)
    return row

def discard_unlinked(name):
    # Restored backups can intentionally share one photograph between records.
    # Removing a catalogue reference must preserve every remaining attachment.
    for table in ("repairs","intakes","repair_photos","price_product_photos"):
        if get_db().execute(f"SELECT 1 FROM {table} WHERE photo=? LIMIT 1",(name,)).fetchone():
            return
    discard_photo(name)

def add_references(product_id,saved):
    uploads=[upload for upload in request.files.getlist("photos") if upload.filename]
    current=get_db().execute("SELECT COUNT(*) FROM price_product_photos WHERE product_id=?",(product_id,)).fetchone()[0]
    if len(uploads)>4 or current+len(uploads)>MAX_REFERENCES:
        raise ValueError("Ajoutez au maximum 8 photos de référence par produit, 4 à la fois.")
    for upload in uploads:
        name=save_upload(upload,required=True)
        saved.append(name)
        feature=feature_text(Path(current_app.config["UPLOAD_FOLDER"])/name)
        get_db().execute("INSERT INTO price_product_photos(product_id,photo,feature,created_at) VALUES(?,?,?,?)",
                         (product_id,name,feature,now()))

def catalogue_context(**extra):
    rates=catalogue_tax_rates()
    refs=get_db().execute("SELECT * FROM price_product_photos ORDER BY id").fetchall()
    return dict(title="Catalogue des prix",products=products(rates),references=refs,vision=engine().status(),
                tax_rates={key:format(value,"f") for key,value in rates.items()},**extra)

def reference_rows():
    """Upgrade disposable v1 descriptors lazily, preserving existing backups."""
    rows=[dict(row) for row in get_db().execute("SELECT * FROM price_product_photos ORDER BY id")]
    changed=[]
    for row in rows:
        try:
            feature=json.loads(row["feature"])
            if feature.get("robust",{}).get("v")==2:
                continue
            if not PHOTO_NAME.fullmatch(row["photo"] or ""):
                continue
            row["feature"]=feature_text(Path(current_app.config["UPLOAD_FOLDER"])/row["photo"])
            changed.append((row["feature"],row["id"]))
        except (OSError,ValueError,TypeError):
            continue
    if changed:
        with get_db():
            get_db().executemany("UPDATE price_product_photos SET feature=? WHERE id=?",changed)
    return rows

def scan_preview(path):
    """The result page displays a thumbnail, never a full phone photograph."""
    with Image.open(path) as source:
        source.draft("RGB",(480,480))
        source.thumbnail((480,480))
        output=io.BytesIO()
        source.save(output,"JPEG",quality=76)
        return "data:image/jpeg;base64,"+base64.b64encode(output.getvalue()).decode("ascii")

@bp.get("/prices/vision/status")
def vision_status():
    status=engine().status()
    status["message"]=translate(status["message"])
    return jsonify(status)

@bp.post("/prices/vision/install")
def vision_install():
    started=engine().install_async(reference_rows(),current_app.config["UPLOAD_FOLDER"])
    status=engine().status()
    if request.accept_mimetypes.best=="application/json":
        status["message"]=translate(status["message"])
        return jsonify(status),202 if started else 200
    flash(status["message"] or "La reconnaissance avancée est déjà prête.","error" if status["state"]=="error" else "success")
    return redirect(url_for("price_scan.catalog",_anchor="photo-recognition"))

def product_values():
    price=text("price",True,30)
    return text("name",True,300),text("category",maximum=100),text("sku",maximum=100),cents(price)

@bp.route("/prices/catalog",methods=["GET","POST"])
def catalog():
    saved=[]
    if request.method=="POST":
        try:
            values=product_values()
            with get_db():
                product_id=get_db().execute("INSERT INTO price_products(name,category,sku,price,created_at) VALUES(?,?,?,?,?)",(*values,now())).lastrowid
                add_references(product_id,saved)
            flash("Produit et prix enregistrés.","success")
            return redirect(url_for("price_scan.catalog"))
        except (ValueError,OSError) as error:
            get_db().rollback()
            for name in saved:
                discard_photo(name)
            message=str(error) if isinstance(error,ValueError) else "Le produit n’a pas pu être enregistré. Réessayez."
            return render_template("price_catalog.html",**catalogue_context(error=message,form=request.form)),422
    return render_template("price_catalog.html",**catalogue_context())

@bp.post("/prices/catalog/<int:product_id>/edit")
def edit(product_id):
    product(product_id)
    saved=[]
    try:
        values=product_values()
        with get_db():
            get_db().execute("UPDATE price_products SET name=?,category=?,sku=?,price=? WHERE id=?",(*values,product_id))
            add_references(product_id,saved)
    except (ValueError,OSError):
        get_db().rollback()
        for name in saved:
            discard_photo(name)
        raise
    flash("Produit et prix enregistrés.","success")
    return redirect(url_for("price_scan.catalog"))

@bp.post("/prices/catalog/<int:product_id>/remove")
def remove(product_id):
    product(product_id)
    names=[row["photo"] for row in get_db().execute("SELECT photo FROM price_product_photos WHERE product_id=?",(product_id,))]
    with get_db():
        get_db().execute("DELETE FROM price_products WHERE id=?",(product_id,))
    for name in names:
        discard_unlinked(name)
    flash("Produit retiré du catalogue.","success")
    return redirect(url_for("price_scan.catalog"))

@bp.post("/prices/catalog/<int:product_id>/photos/<int:photo_id>/remove")
def remove_photo(product_id,photo_id):
    row=get_db().execute("SELECT * FROM price_product_photos WHERE product_id=? AND id=?",(product_id,photo_id)).fetchone()
    if row is None:
        abort(404)
    with get_db():
        get_db().execute("DELETE FROM price_product_photos WHERE id=?",(photo_id,))
    discard_unlinked(row["photo"])
    return redirect(url_for("price_scan.catalog"))

@bp.get("/prices/photos/<int:photo_id>")
def photo(photo_id):
    row=get_db().execute("SELECT photo FROM price_product_photos WHERE id=?",(photo_id,)).fetchone()
    if row is None or not PHOTO_NAME.fullmatch(row["photo"]):
        abort(404)
    return photo_response(row["photo"])

@bp.route("/prices/scan",methods=["GET","POST"])
def scan():
    rates=catalogue_tax_rates()
    selected=None
    suggestion=None
    candidates=[]
    recognition="visual"
    preview=""
    attempted=False
    error=""
    name=""
    if request.method=="POST":
        try:
            if request.form.get("action")=="select":
                selected=priced_product(product(integer("product_id",1)),rates)
            else:
                attempted=True
                name=save_upload(request.files.get("photo"),required=True)
                path=Path(current_app.config["UPLOAD_FOLDER"])/name
                preview=scan_preview(path)
                features=photo_features(path)
                references=reference_rows()
                ranked=[]
                match=None
                if features["quality"]>=10:
                    try:
                        semantic=engine().rank_photo(path,references,current_app.config["UPLOAD_FOLDER"])
                        recognition="advanced"
                        ranked=[record_id for record_id,similarity in semantic[:3] if similarity>=.65]
                        if semantic and semantic[0][1]>=.87 and (len(semantic)==1 or semantic[0][1]-semantic[1][1]>=.06):
                            match=semantic[0][0]
                    except VisionUnavailable:
                        match=closest_product(features,references)
                        ranked=[record_id for record_id,score in ranked_products(features,references)[:3] if score["distance"]<=.24]
                if match is not None:
                    suggestion=priced_product(product(match),rates)
                for record_id in ranked:
                    candidate=priced_product(product(record_id),rates)
                    candidate["reference_id"]=next((row["id"] for row in references if row["product_id"]==record_id),None)
                    candidates.append(candidate)
        except ValueError as problem:
            error=str(problem)
        finally:
            discard_photo(name)
    return render_template("price_scan.html",title="Scan prix",products=products(rates),selected=selected,
                           suggestion=suggestion,candidates=candidates,recognition=recognition,vision=engine().status(),
                           preview=preview,attempted=attempted,error=error),422 if error else 200
