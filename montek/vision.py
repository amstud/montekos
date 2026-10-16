"""Private CLIP image embeddings on the workshop PC, never in the phone.

Only the pinned, hash-verified public model is downloaded. Customer/catalogue
photos stay local. The small derived cache is disposable and excluded from
backups: a restored reference is indexed again from its photograph.
"""
import hashlib
import importlib.util
import json
import math
import os
import threading
import uuid
import time
from http.client import IncompleteRead
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler,Request,build_opener
from urllib.error import HTTPError,URLError
from flask import current_app
from PIL import Image,ImageOps
from .photos import PHOTO_NAME
from .price_visual import foreground_view

MODEL_REPOSITORY="Xenova/clip-vit-base-patch32"
MODEL_REVISION="6ef1ebc8b0766a7a8d11b146462c99cdf74dd22d"
MODEL_SHA256="583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"
MODEL_BYTES=89117001
MODEL_URL=f"https://huggingface.co/{MODEL_REPOSITORY}/resolve/{MODEL_REVISION}/onnx/vision_model_quantized.onnx"
CACHE_VERSION="clip-image-v1-foreground-224"
MEAN=(.48145466,.4578275,.40821073)
STD=(.26862954,.26130258,.27577711)

class VisionUnavailable(RuntimeError):
    pass

class _HTTPSModelRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        parsed=urlsplit(newurl)
        hostname=parsed.hostname or ""
        if parsed.scheme!="https" or not (hostname=="huggingface.co" or hostname.endswith(".huggingface.co")
                or hostname=="hf.co" or hostname.endswith(".hf.co")):
            raise ValueError("La source du modèle n’est pas autorisée.")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def _sha256(path):
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()

def preprocess(image):
    """Official CLIP 224 px centre crop and RGB channel normalization."""
    import numpy as np
    scale=224/min(image.size)
    resized=image.resize(tuple(max(224,round(side*scale)) for side in image.size),Image.Resampling.BICUBIC)
    left=(resized.width-224)//2
    top=(resized.height-224)//2
    cropped=resized.crop((left,top,left+224,top+224))
    try:
        pixels=np.asarray(cropped,dtype=np.float32)/255
        pixels=(pixels-np.asarray(MEAN,dtype=np.float32))/np.asarray(STD,dtype=np.float32)
        return np.ascontiguousarray(pixels.transpose(2,0,1)[None],dtype=np.float32)
    finally:
        resized.close();cropped.close()

def normalize_vector(values):
    values=[float(value) for value in values]
    if len(values)!=512 or not all(math.isfinite(value) for value in values):
        raise ValueError("Empreinte visuelle invalide.")
    norm=math.sqrt(sum(value*value for value in values))
    if norm<1e-8:
        raise ValueError("Empreinte visuelle vide.")
    return [round(value/norm,8) for value in values]

def rank_embeddings(query,references):
    """Cosine retrieval; similar-looking variants require an explicit choice."""
    queries=[normalize_vector(vector) for vector in query]
    scores={}
    for reference in references:
        try:
            vectors=[normalize_vector(vector) for vector in reference["vectors"]]
            score=max(sum(a*b for a,b in zip(left,right)) for left in queries for right in vectors)
            product_id=int(reference["product_id"])
        except (ValueError,TypeError,KeyError):
            continue
        scores[product_id]=max(scores.get(product_id,-1),score)
    return sorted(scores.items(),key=lambda item:item[1],reverse=True)

class VisionEngine:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.model=self.folder/"models"/"clip-vision-quantized.onnx"
        self.cache=self.folder/"vision-cache"
        self._lock=threading.RLock()
        self._inference_lock=threading.Lock()
        self._session_lock=threading.Lock()
        self._verify_lock=threading.Lock()
        self._session=None
        self._verified_stat=None
        self._worker=None
        self._progress={"state":"idle","percent":0,"message":""}

    @staticmethod
    def dependencies():
        return all(importlib.util.find_spec(name) is not None for name in ("numpy","onnxruntime"))

    def _verified(self):
        with self._verify_lock:
            return self._verify_model()

    def _verify_model(self):
        try:
            info=self.model.stat()
        except FileNotFoundError:
            return False
        key=(info.st_size,info.st_mtime_ns)
        if key==self._verified_stat:
            return True
        if info.st_size!=MODEL_BYTES or _sha256(self.model)!=MODEL_SHA256:
            return False
        self._verified_stat=key
        return True

    def status(self):
        with self._lock:
            result=dict(self._progress)
        busy=result["state"] in ("downloading","indexing")
        # Hashing or opening ONNX must never hold the progress lock. A phone
        # polling during model initialization used to wait behind that work.
        installed=self._verified() if not busy else False
        deps=self.dependencies()
        result.update(installed=installed,available=installed and deps and result["state"]!="error",dependencies=deps,
                      model="CLIP · traitement local",size_mb=round(MODEL_BYTES/1000000))
        if not busy and result["state"]!="error":
            result["state"]="ready" if installed and deps else "missing"
        return result

    def _update(self,**values):
        with self._lock:
            self._progress.update(values)

    def _get_session(self):
        with self._session_lock:
            if self._session is not None:
                return self._session
            if not self.dependencies() or not self._verified():
                raise VisionUnavailable("Installez la reconnaissance avancée depuis le catalogue.")
            try:
                import onnxruntime as ort
                options=ort.SessionOptions()
                options.intra_op_num_threads=max(1,min(2,os.cpu_count() or 1))
                options.inter_op_num_threads=1
                options.enable_mem_pattern=False
                options.log_severity_level=3
                model=ort.InferenceSession(str(self.model),sess_options=options,providers=["CPUExecutionProvider"])
                if len(model.get_inputs())!=1 or model.get_inputs()[0].name!="pixel_values":
                    raise ValueError("Format du modèle incompatible.")
                if "image_embeds" not in [item.name for item in model.get_outputs()]:
                    raise ValueError("Sortie du modèle incompatible.")
            except Exception as error:
                self._update(state="error",message="Le moteur visuel n’a pas pu démarrer. Relancez installer.bat.")
                raise VisionUnavailable("Le moteur visuel est indisponible.") from error
            self._session=model
            return model

    def _download(self):
        self.model.parent.mkdir(parents=True,exist_ok=True)
        # A deterministic private partial is resumable after a dropped Wi-Fi
        # connection or a PC restart. It is never used before the full hash.
        temporary=self.model.with_name("clip-"+MODEL_SHA256[:16]+".part")
        complete=False
        try:
            opener=build_opener(_HTTPSModelRedirect())
            for attempt in range(3):
                total=temporary.stat().st_size if temporary.exists() else 0
                if total>MODEL_BYTES:
                    temporary.unlink();total=0
                if total==MODEL_BYTES:
                    break
                headers={"User-Agent":"Montek-OS/local-vision","Accept-Encoding":"identity","Cache-Control":"no-cache"}
                if total:
                    headers["Range"]=f"bytes={total}-"
                req=Request(MODEL_URL,headers=headers)
                try:
                    with opener.open(req,timeout=45) as response:
                        status=getattr(response,"status",None) or 200
                        if status==206:
                            expected=f"bytes {total}-{MODEL_BYTES-1}/{MODEL_BYTES}"
                            if response.headers.get("Content-Range")!=expected:
                                raise ValueError("La taille du modèle téléchargé est incorrecte.")
                        elif status==200:
                            total=0 # Server ignored Range: restart, never append a full file.
                        else:
                            raise ValueError("La source du modèle n’est pas autorisée.")
                        with temporary.open("ab" if total else "wb") as output:
                            while True:
                                chunk=response.read(256*1024)
                                if not chunk:
                                    break
                                total+=len(chunk)
                                if total>MODEL_BYTES:
                                    raise ValueError("La taille du modèle téléchargé est incorrecte.")
                                output.write(chunk)
                                self._update(state="downloading",percent=min(89,round(total/MODEL_BYTES*89)))
                    if total!=MODEL_BYTES:
                        raise IncompleteRead(b"",MODEL_BYTES-total)
                    break
                except (URLError,OSError,TimeoutError,IncompleteRead) as error:
                    if isinstance(error,HTTPError) and error.code not in (403,408,429,500,502,503,504):
                        raise
                    if attempt==2:
                        raise
                    self._update(message="Connexion interrompue · reprise du téléchargement…")
                    time.sleep(.5*(attempt+1))
            if temporary.stat().st_size!=MODEL_BYTES or _sha256(temporary)!=MODEL_SHA256:
                temporary.unlink(missing_ok=True)
                raise ValueError("Le contrôle d’intégrité du modèle a échoué.")
            temporary.replace(self.model)
            self._verified_stat=None
            complete=True
        except ValueError:
            temporary.unlink(missing_ok=True)
            raise
        finally:
            # Keep only bounded, interrupted network transfers for a retry.
            # Integrity/format failures must start from zero on the next click.
            if complete or (temporary.exists() and temporary.stat().st_size>=MODEL_BYTES):
                temporary.unlink(missing_ok=True)

    def embed_photo(self,path,cache=True):
        path=Path(path)
        if cache:
            key=hashlib.sha256((CACHE_VERSION+MODEL_SHA256+_sha256(path)).encode("ascii")).hexdigest()
            target=self.cache/(key+".json")
            try:
                cached=json.loads(target.read_text(encoding="utf-8"))
                if cached["version"]==CACHE_VERSION and cached["model"]==MODEL_SHA256 and 1<=len(cached["vectors"])<=3:
                    return [normalize_vector(vector) for vector in cached["vectors"]]
            except (OSError,ValueError,TypeError,KeyError):
                pass
        # One decoder and one CPU inference at a time, even with several phones.
        with self._inference_lock:
            session=self._get_session()
            with Image.open(path) as source:
                source.thumbnail((512,512))
                image=ImageOps.exif_transpose(source).convert("RGB")
            crop,mask=foreground_view(image)
            square=ImageOps.pad(image,(512,512),color="white",method=Image.Resampling.BICUBIC)
            rotated=crop.rotate(90,expand=True)
            views=[square,crop,rotated]
            vectors=[]
            try:
                for view in views:
                    output=session.run(["image_embeds"],{"pixel_values":preprocess(view)})[0]
                    vectors.append(normalize_vector(output.reshape(-1)))
            except Exception as error:
                raise VisionUnavailable("La reconnaissance est occupée. Réessayez ou choisissez dans la liste.") from error
            finally:
                image.close()
                for view in views:
                    view.close()
                if mask is not None:
                    mask.close()
            if not cache:
                return vectors
            self.cache.mkdir(parents=True,exist_ok=True)
            temporary=target.with_name(key+"-"+uuid.uuid4().hex+".part")
            try:
                temporary.write_text(json.dumps({"version":CACHE_VERSION,"model":MODEL_SHA256,"vectors":vectors},separators=(",",":")),encoding="utf-8")
                temporary.replace(target)
            except OSError:
                # Cache errors never prevent a correct result; it can be rebuilt.
                temporary.unlink(missing_ok=True)
            return vectors

    def rank_photo(self,path,references,photo_folder):
        if not self.status()["available"]:
            raise VisionUnavailable("La reconnaissance avancée n’est pas encore installée.")
        # Queries disappear when the request ends; only catalogue references
        # have a reusable, derived embedding on disk.
        query=self.embed_photo(path,cache=False)
        embeddings=[]
        for row in references:
            name=row["photo"]
            if not PHOTO_NAME.fullmatch(name or ""):
                continue
            try:
                vectors=self.embed_photo(Path(photo_folder)/name)
            except (OSError,ValueError):
                continue
            embeddings.append({"product_id":row["product_id"],"vectors":vectors})
        return rank_embeddings(query,embeddings)

    def install_async(self,references,photo_folder):
        """Deduplicate installs, keep HTTP requests responsive during download."""
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return False
            if not self.dependencies():
                self._update(state="error",message="Relancez installer.bat pour installer le moteur visuel.")
                return False
            names=list(dict.fromkeys(row["photo"] for row in references if PHOTO_NAME.fullmatch(row["photo"] or "")))
            self._update(state="downloading",percent=0,message="Téléchargement du modèle · les photos restent dans l’atelier.")
            def work():
                try:
                    if not self._verified():
                        self._download()
                    self._update(state="indexing",percent=90,message="Préparation des références du catalogue…")
                    self._get_session()
                    for index,name in enumerate(names):
                        path=Path(photo_folder)/name
                        if path.is_file():
                            try:
                                self.embed_photo(path)
                            except (OSError,ValueError,Image.DecompressionBombError):
                                # One damaged restored reference must not make
                                # a verified model appear impossible to install.
                                pass
                        self._update(percent=90+round((index+1)/max(1,len(names))*10))
                    self._update(state="ready",percent=100,message="Reconnaissance avancée prête.")
                except VisionUnavailable:
                    # Preserve the specific dependency/runtime repair message.
                    with self._lock:
                        failed=self._progress["state"]=="error"
                    if not failed:
                        self._update(state="error",message="Le moteur visuel n’a pas pu démarrer. Relancez installer.bat.")
                except Exception:
                    self._update(state="error",message="Installation interrompue. Vérifiez Internet et relancez l’installation du modèle.")
            self._worker=threading.Thread(target=work,name="montek-vision-install",daemon=True)
            self._worker.start()
            return True

def engine():
    app=current_app._get_current_object()
    if "vision_engine" not in app.extensions:
        folder=app.config.get("VISION_FOLDER") or str(Path(app.config["DATABASE"]).parent)
        app.extensions["vision_engine"]=VisionEngine(folder)
    return app.extensions["vision_engine"]
