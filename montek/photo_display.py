"""Small, private previews for saved photos; originals stay available unchanged."""
import io
from contextlib import ExitStack
from pathlib import Path

from flask import abort, current_app, request, send_file, send_from_directory
from PIL import Image, UnidentifiedImageError

from .photos import PHOTO_NAME, PHOTO_PROCESSING_LOCK

PREVIEW_SIDE = 640


def photo_response(name):
    # Callers retain their dossier/session checks before passing a generated name.
    if not PHOTO_NAME.fullmatch(name or ""):
        abort(404)
    if request.args.get("preview") != "1":
        return send_from_directory(current_app.config["UPLOAD_FOLDER"], name)
    path = Path(current_app.config["UPLOAD_FOLDER"]) / name
    if not path.is_file():
        abort(404)
    try:
        with PHOTO_PROCESSING_LOCK, ExitStack() as resources:
            source = Image.open(path)
            resources.callback(source.close)
            # Saved photos are oriented, metadata-free JPEGs. draft also
            # avoids decoding a full legacy image just for a small gallery.
            if source.format != "JPEG":
                abort(415)
            source.draft("RGB", (PREVIEW_SIDE, PREVIEW_SIDE))
            source.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), reducing_gap=3.0)
            image = source.convert("RGB")
            resources.callback(image.close)
            output = io.BytesIO()
            image.save(output, "JPEG", quality=76)
            output.seek(0)
    except (UnidentifiedImageError, OSError, ValueError, MemoryError, Image.DecompressionBombError):
        abort(422)
    # No new client-photo files or cache entries are written to instance.
    return send_file(output, mimetype="image/jpeg", max_age=0)
