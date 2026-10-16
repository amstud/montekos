"""Per-installation TLS, with a public-certificate-only HTTP setup page."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import ipaddress
import os
import ssl
import threading
from flask import Flask, abort, render_template, send_file
from werkzeug.serving import make_server


def _write(path, data):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)


def ensure_certificate(directory, hosts):
    """Keep a stable local CA; renew only its server certificate when needed."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    ca_path, ca_key_path = directory / "montek-ca.pem", directory / "montek-ca.key"
    cert_path, key_path = directory / "server.pem", directory / "server.key"
    now = datetime.now(timezone.utc)
    if ca_path.exists() != ca_key_path.exists():
        raise ValueError("Certificat local incomplet. Restaurez le dossier instance/tls depuis sa sauvegarde.")
    if ca_path.exists():
        try:
            ca = x509.load_pem_x509_certificate(ca_path.read_bytes())
            ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
            if ca_key.public_key().public_numbers() != ca.public_key().public_numbers():
                raise ValueError("Local certificate key mismatch")
            ca.public_key().verify(ca.signature, ca.tbs_certificate_bytes, padding.PKCS1v15(), ca.signature_hash_algorithm)
            if not ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca or ca.not_valid_after_utc <= now + timedelta(days=90):
                raise ValueError("Local certificate expired")
        except (ValueError, TypeError, x509.ExtensionNotFound) as error:
            raise ValueError("Le certificat local est invalide ou expiré. Restaurez instance/tls ou recréez sa configuration avec votre équipe.") from error
    else:
        ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        serial = x509.random_serial_number()
        identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Montek OS local {serial & 0xFFFFFFFF:08X}")])
        ca = (x509.CertificateBuilder().subject_name(identity).issuer_name(identity)
              .public_key(ca_key.public_key()).serial_number(serial)
              .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
                  key_encipherment=False, data_encipherment=False, key_agreement=False,
                  key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
              .sign(ca_key, hashes.SHA256()))
        _write(ca_key_path, ca_key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        _write(ca_path, ca.public_bytes(serialization.Encoding.PEM))
    names = []
    for host in sorted(set(hosts) | {"localhost", "127.0.0.1"}):
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            names.append(x509.DNSName(host))
    reuse = False
    if cert_path.exists() and key_path.exists():
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            ca.public_key().verify(cert.signature, cert.tbs_certificate_bytes, padding.PKCS1v15(), cert.signature_hash_algorithm)
            reuse = (cert.not_valid_after_utc > now + timedelta(days=7)
                     and cert.not_valid_before_utc <= now
                     and cert.public_key().public_numbers() == key.public_key().public_numbers()
                     and set(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value) == set(names))
        except Exception:
            reuse = False
    if not reuse:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "montek.local")]))
                .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=90))
                .add_extension(x509.SubjectAlternativeName(names), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                    key_encipherment=True, data_encipherment=False, key_agreement=False,
                    key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256()))
        _write(key_path, key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        _write(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert_path), str(key_path))
    fingerprint = ":".join(f"{byte:02X}" for byte in ca.fingerprint(hashes.SHA256()))
    return {"context": context, "public_certificate": ca.public_bytes(serialization.Encoding.DER),
            "fingerprint": fingerprint, "name": ca.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value}


def setup_context(config):
    return {"https_url": config.get("CAMERA_HTTPS_URL"), "setup_url": config.get("CAMERA_SETUP_URL"),
            "fingerprint": config.get("CAMERA_CERT_FINGERPRINT"), "certificate_name": config.get("CAMERA_CERT_NAME"),
            "has_certificate": bool(config.get("CAMERA_PUBLIC_CERT"))}


def public_certificate(config):
    data = config.get("CAMERA_PUBLIC_CERT")
    if not data:
        abort(404)
    return send_file(BytesIO(data), mimetype="application/x-x509-ca-cert", as_attachment=True,
                     download_name="Montek-OS-local.cer", max_age=0)


def setup_application(config):
    """HTTP bootstrap cannot serve dossiers, PIN forms or private files."""
    app = Flask("montek_camera_setup", template_folder=str(Path(__file__).parent / "montek/templates"))
    app.config.update(config)
    @app.get("/")
    @app.get("/camera/setup")
    def setup():
        return render_template("camera_setup.html", **setup_context(app.config))
    @app.get("/camera/certificate")
    def certificate():
        return public_certificate(app.config)
    @app.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    return app


class SetupServer:
    def __init__(self, config, ports=(80, 5080)):
        self.server = None
        for port in ports:
            try:
                self.server = make_server("0.0.0.0", port, setup_application(config), threaded=True)
                self.port = self.server.server_port
                break
            except (OSError, SystemExit):
                continue
        if self.server is None:
            raise ValueError("Les ports de configuration caméra sont occupés (80/5080). Arrêtez l’ancien serveur.")
        self.thread = threading.Thread(target=self.server.serve_forever, name="MontekCameraSetup", daemon=True)
        self.thread.start()
    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=3)
            self.server = None
