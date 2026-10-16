"""Validate and normalize uploaded photos before linking them to a dossier."""
import io
import re
import threading
import uuid
from contextlib import ExitStack
from pathlib import Path
from PIL import Image,ImageOps,UnidentifiedImageError
from flask import Blueprint,current_app,jsonify,request,send_file
from .i18n import translate

try:
    from pillow_heif import register_heif_opener
except ImportError:
    # JPEG/PNG/WebP still work before an existing installation updates its dependencies.
    pass
else:
    # draft() may use a compatible embedded thumbnail without allocating the
    # native 48 MP image. Depth/auxiliary images are not dossier photographs.
    register_heif_opener(thumbnails=True,depth_images=False,aux_images=False,decode_threads=1)

bp=Blueprint("photos",__name__)

PHOTO_NAME=re.compile(r"[a-f0-9]{32}\.jpg")
MAX_PHOTO_BYTES=5*1024*1024
MAX_SOURCE_BYTES=24*1024*1024
MAX_PHOTO_PIXELS=64*1000*1000
MAX_DECODE_PIXELS=16*1000*1000
MAX_PHOTO_SIDE=1280
# Shared with existing-photo thumbnail generation. Even separate browser tabs
# cannot simultaneously allocate several native image decoders on this server.
PHOTO_PROCESSING_LOCK=threading.RLock()

class _PhotoResolutionError(ValueError):
    pass

def _managed_image(resources,image):
    # Pillow Image.__exit__ does not destroy a converted image's pixel core.
    resources.callback(image.close)
    return image

def _source_stream(data,max_bytes,resources):
    """Use Werkzeug's spooled upload directly instead of copying its whole file."""
    if isinstance(data,(bytes,bytearray,memoryview)):
        if len(data)>max_bytes:
            raise ValueError("La photo est trop grande. Choisissez une image plus petite.")
        return resources.enter_context(io.BytesIO(data))
    data.seek(0,io.SEEK_END)
    size=data.tell()
    data.seek(0)
    if size>max_bytes:
        raise ValueError("La photo est trop grande. Choisissez une image plus petite.")
    return data

def normalize_photo(data,max_bytes=MAX_PHOTO_BYTES,*,max_side=MAX_PHOTO_SIDE):
    """Return a small, metadata-free JPEG; raw phone files never leave this server."""
    with PHOTO_PROCESSING_LOCK,ExitStack() as resources:
        stream=_source_stream(data,max_bytes,resources)
        try:
            source=_managed_image(resources,Image.open(stream))
        except MemoryError:
            raise ValueError("La photo est trop grande. Choisissez une image plus petite.") from None
        except (UnidentifiedImageError,OSError,Image.DecompressionBombError,ValueError):
            raise ValueError("Le fichier n’est pas une photo prise en charge.") from None
        if source.width*source.height>MAX_PHOTO_PIXELS:
            raise ValueError("Image trop grande.")
        try:
            # Decode large JPEGs at a reduced size when their decoder supports it.
            scale=min(1,max_side/max(source.size))
            target=tuple(max(1,int(side*scale)) for side in source.size)
            source.draft("RGB",target)
            if source.format=="HEIF" and source.width*source.height>MAX_DECODE_PIXELS:
                # A phone may embed only a 640 px thumbnail. The HEIF plugin
                # verifies its crop/orientation before selecting it in draft().
                scale=min(1,640/max(source.size))
                source.draft("RGB",tuple(max(1,int(side*scale)) for side in source.size))
            # PNG/WebP/HEIF without a suitable thumbnail do not support reduced
            # decoding. Check *decoder* dimensions before thumbnail() calls load.
            if source.width*source.height>MAX_DECODE_PIXELS:
                raise _PhotoResolutionError("Cette image dépasse 16 mégapixels. Prenez une photo en résolution standard ou choisissez une image JPEG.")
            source.thumbnail((max_side,max_side),reducing_gap=3.0)
            ImageOps.exif_transpose(source,in_place=True)
            image=source
            if image.mode in ("RGBA","LA") or "transparency" in image.info:
                rgba=_managed_image(resources,image.convert("RGBA"))
                mask=_managed_image(resources,rgba.getchannel("A"))
                image=_managed_image(resources,Image.new("RGB",rgba.size,"white"))
                image.paste(rgba,mask=mask)
            elif image.mode!="RGB":
                image=_managed_image(resources,image.convert("RGB"))
            output=resources.enter_context(io.BytesIO())
            image.save(output,"JPEG",quality=85)
            normalized=output.getvalue()
        except MemoryError:
            raise ValueError("La photo est trop grande. Choisissez une image plus petite.") from None
        except _PhotoResolutionError:
            raise
        except (OSError,ValueError,Image.DecompressionBombError,EOFError,RuntimeError):
            raise ValueError("Le fichier n’est pas une photo prise en charge.") from None
    if len(normalized)>MAX_PHOTO_BYTES:
        raise ValueError("La photo doit faire moins de 5 Mo.")
    return normalized

@bp.post("/photos/normalize")
def normalize():
    """CSRF/session protection is applied by the app before this in-memory conversion."""
    upload=request.files.get("photo")
    if not upload or not upload.filename:
        return jsonify(error=translate("Choisissez une photo.")),422
    try:
        # Preview conversion is performed here as well. Some iPads exhaust
        # Safari's shared canvas budget even for a small new canvas; a valid
        # photograph must not depend on that browser-side allocation.
        side=640 if request.args.get("preview")=="1" else MAX_PHOTO_SIDE
        image=normalize_photo(upload.stream,max_bytes=MAX_SOURCE_BYTES,max_side=side)
    except ValueError as error:
        return jsonify(error=translate(str(error))),422
    return send_file(io.BytesIO(image),mimetype="image/jpeg",download_name="photo.jpg",max_age=0)

def save_photo(data):
    return _save_normalized(normalize_photo(data))

def _save_normalized(data):
    name=uuid.uuid4().hex+".jpg"
    target=Path(current_app.config["UPLOAD_FOLDER"])/name
    try:
        target.write_bytes(data)
    except OSError:
        target.unlink(missing_ok=True)
        raise
    return name

def save_upload(upload,required=False):
    if not upload or not upload.filename:
        if required:
            raise ValueError("Choisissez une photo.")
        return ""
    return _save_normalized(normalize_photo(upload.stream,max_bytes=MAX_SOURCE_BYTES))

def discard_photo(name):
    # Only a generated basename can be removed, always inside the private photo folder.
    if name and PHOTO_NAME.fullmatch(name):
        (Path(current_app.config["UPLOAD_FOLDER"])/name).unlink(missing_ok=True)
