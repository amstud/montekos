"""Private HTTPS through Tailscale Serve; no public tunnel or phone CA install.

Only the launcher may configure Serve, after it has bound its own backend.
The application setup page uses ``status_info`` for read-only diagnostics.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path


DEFAULT_PORT = 5000
DOWNLOAD_URL = "https://tailscale.com/download"
HTTPS_SETUP_URL = "https://login.tailscale.com/admin/dns"
CONFIG_PATH = Path(__file__).resolve().parent / "instance" / "private_https.json"
MAX_JSON_BYTES = 262144


class PrivateHTTPSError(ValueError):
    pass


def tailscale_path():
    """Find an installed CLI, without downloading or modifying anything."""
    detected = shutil.which("tailscale")
    if detected:
        return detected
    if os.name == "nt":
        roots = (os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles"))
        for root in roots:
            if root:
                candidate = Path(root) / "Tailscale" / "tailscale.exe"
                if candidate.is_file():
                    return str(candidate)
    return None


def valid_hostname(value):
    host = str(value or "").rstrip(".").lower()
    if (len(host) > 253 or not host.endswith(".ts.net") or
            not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}ts\.net", host)):
        raise PrivateHTTPSError("Le nom HTTPS Tailscale de cet ordinateur n’est pas disponible.")
    return host


def valid_port(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1024 <= value <= 65535:
        raise PrivateHTTPSError("Le port privé doit être compris entre 1024 et 65535.")
    return value


def load_configuration(path=None):
    try:
        data = json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("enabled") is not True:
            return None
        return {"enabled": True, "hostname": valid_hostname(data.get("hostname")),
                "port": valid_port(data.get("port"))}
    except (OSError, ValueError, TypeError):
        return None


def configured():
    return load_configuration() is not None


def _json_command(executable, arguments):
    try:
        result = subprocess.run([executable, *arguments], shell=False,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=5, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PrivateHTTPSError("Tailscale ne répond pas. Ouvrez Tailscale sur le PC et vérifiez sa connexion.") from error
    if result.returncode:
        raise PrivateHTTPSError("Tailscale n’est pas prêt. Ouvrez son application et connectez ce PC à votre compte.")
    if len(result.stdout.encode("utf-8")) > MAX_JSON_BYTES:
        raise PrivateHTTPSError("La réponse de Tailscale est trop grande. Vérifiez son installation.")
    try:
        data = json.loads(result.stdout.lstrip("\ufeff") or "{}")
    except ValueError as error:
        raise PrivateHTTPSError("La réponse de Tailscale n’est pas reconnue. Mettez Tailscale à jour.") from error
    if not isinstance(data, dict):
        raise PrivateHTTPSError("La réponse de Tailscale n’est pas reconnue. Mettez Tailscale à jour.")
    return data


def _node_status(executable):
    data = _json_command(executable, ["status", "--json"])
    own = data.get("Self")
    if data.get("BackendState") != "Running" or not isinstance(own, dict) or own.get("Online") is False:
        raise PrivateHTTPSError("Connectez ce PC à Tailscale, puis réessayez le mode 5.")
    host = valid_hostname(own.get("DNSName"))
    domains = data.get("CertDomains") or []
    https_enabled = isinstance(domains, list) and host in {
        str(name).rstrip(".").lower() for name in domains if isinstance(name, str)}
    return host, https_enabled


def _serve_state(configuration, hostname, port):
    """Refuse an occupied HTTPS listener; preserve unrelated ports/services."""
    target = f"http://127.0.0.1:{valid_port(port)}"
    host_port = f"{valid_hostname(hostname)}:443"
    if set(configuration) - {"TCP", "Web", "AllowFunnel", "Foreground", "Services"}:
        raise PrivateHTTPSError("La configuration Tailscale Serve n’est pas reconnue ; elle n’a pas été modifiée.")
    tcp, web, funnel, foreground = ({} if configuration.get(key) is None else configuration[key]
                                   for key in ("TCP", "Web", "AllowFunnel", "Foreground"))
    if any(not isinstance(section, dict) for section in (tcp, web, funnel, foreground)):
        raise PrivateHTTPSError("La configuration Tailscale Serve n’est pas reconnue ; elle n’a pas été modifiée.")
    for cfg in foreground.values():
        if not isinstance(cfg, dict):
            raise PrivateHTTPSError("La configuration Tailscale Serve n’est pas reconnue ; elle n’a pas été modifiée.")
        sections = [{} if cfg.get(key) is None else cfg[key] for key in ("TCP", "Web", "AllowFunnel")]
        if any(not isinstance(section, dict) for section in sections):
            raise PrivateHTTPSError("La configuration Tailscale Serve n’est pas reconnue ; elle n’a pas été modifiée.")
        if "443" in sections[0] or any(str(key).endswith(":443") for section in sections[1:] for key in section):
            raise PrivateHTTPSError("Le port HTTPS Tailscale 443 est déjà utilisé par un service temporaire.")
    if any(str(key).endswith(":443") and enabled for key, enabled in funnel.items()):
        raise PrivateHTTPSError("Le port HTTPS Tailscale 443 utilise un accès public. Montek exige un accès privé ; aucune configuration n’a été modifiée.")
    relevant_web = {key: value for key, value in web.items() if str(key).endswith(":443")}
    if not relevant_web and "443" not in tcp:
        return "empty"
    if tcp.get("443") != {"HTTPS": True} or set(relevant_web) != {host_port}:
        raise PrivateHTTPSError("Le port HTTPS Tailscale 443 est déjà utilisé. Sa configuration n’a pas été remplacée.")
    server = relevant_web[host_port]
    if not isinstance(server, dict) or server.get("Handlers") != {"/": {"Proxy": target}}:
        raise PrivateHTTPSError("Tailscale Serve pointe déjà vers un autre service ou port. Arrêtez ce service ou reprenez le port Montek précédent.")
    return "ready"


def status_info(port=None):
    """Sanitized, read-only setup information; no CLI tokens or peer details."""
    stored = load_configuration()
    port = valid_port(port if port is not None else (stored or {}).get("port", DEFAULT_PORT))
    executable = tailscale_path()
    info = {"installed": bool(executable), "connected": False, "https_enabled": False,
            "hostname": "", "url": "", "serve_ready": False, "conflict": False,
            "port": port, "download_url": DOWNLOAD_URL, "setup_url": HTTPS_SETUP_URL,
            "message": "Installez Tailscale sur le PC et le téléphone, puis connectez-les au même compte."}
    if not executable:
        return info
    try:
        host, https_enabled = _node_status(executable)
        info.update(connected=True, hostname=host, url=f"https://{host}", https_enabled=https_enabled)
        if not https_enabled:
            info["message"] = "Activez HTTPS dans la page DNS de Tailscale, puis choisissez le mode 5 dans lancer.bat."
        else:
            info["message"] = "Choisissez le mode 5 dans lancer.bat pour activer l’accès HTTPS privé."
        config = _json_command(executable, ["serve", "status", "--json"])
        try:
            info["serve_ready"] = _serve_state(config, host, port) == "ready"
        except PrivateHTTPSError as error:
            info.update(conflict=True, message=str(error))
        if info["serve_ready"] and https_enabled:
            info["message"] = "Accès HTTPS privé configuré. Gardez Montek et Tailscale ouverts sur le PC."
    except PrivateHTTPSError as error:
        info["message"] = str(error)
    return info


def prepare_connection(port=None):
    """Read-only preflight; the caller must bind Montek before enabling Serve."""
    stored = load_configuration()
    port = valid_port(port if port is not None else (stored or {}).get("port", DEFAULT_PORT))
    executable = tailscale_path()
    if not executable:
        raise PrivateHTTPSError(f"Installez Tailscale sur ce PC : {DOWNLOAD_URL}\nConnectez le PC et le téléphone au même compte, puis réessayez le mode 5.")
    host, https_enabled = _node_status(executable)
    if not https_enabled:
        raise PrivateHTTPSError(f"Activez HTTPS dans Tailscale : {HTTPS_SETUP_URL}\nTailscale demande votre accord pour publier le nom du PC dans le registre des certificats ; choisissez un nom sans information sensible. Puis relancez le mode 5.")
    _serve_state(_json_command(executable, ["serve", "status", "--json"]), host, port)
    return {"executable": executable, "hostname": host, "port": port, "url": f"https://{host}"}


def enable_connection(connection, path=None):
    """Enable only this node's HTTPS 443 after the caller binds its backend.

    Re-read the daemon state immediately before mutation. No --yes, reset,
    Funnel, untrusted upstream or disabled certificate verification is used.
    """
    executable = connection["executable"]
    host, https_enabled = _node_status(executable)
    port = valid_port(connection["port"])
    if host != connection["hostname"] or not https_enabled:
        raise PrivateHTTPSError("La connexion Tailscale a changé. Relancez le mode 5.")
    current = _json_command(executable, ["serve", "status", "--json"])
    if _serve_state(current, host, port) != "ready":
        try:
            result = subprocess.run([executable, "serve", "--bg", "--https=443", f"http://127.0.0.1:{port}"],
                shell=False, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PrivateHTTPSError(f"Tailscale n’a pas terminé l’activation. Vérifiez HTTPS et les autorisations Serve sur {HTTPS_SETUP_URL}, puis relancez le mode 5.") from error
        if result.returncode:
            raise PrivateHTTPSError("Tailscale Serve n’a pas pu démarrer. Ouvrez Tailscale et, si Windows le demande, lancez lancer.bat en administrateur ; vérifiez les autorisations de votre réseau Tailscale.")
    verified = _json_command(executable, ["serve", "status", "--json"])
    if _serve_state(verified, host, port) != "ready":
        raise PrivateHTTPSError("L’accès HTTPS privé n’a pas été confirmé. Aucun lien d’atelier n’est annoncé.")
    destination = Path(path or CONFIG_PATH)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = destination.with_suffix(".tmp")
    pending.write_text(json.dumps({"enabled": True, "hostname": host, "port": port}), encoding="utf-8")
    pending.replace(destination)
    return f"https://{host}"


class PrivateHTTPSProxy:
    """Accept the exact Serve host on loopback; never trust forwarded headers."""
    def __init__(self, application, hostname):
        self.application = application
        self.hostname = valid_hostname(hostname)

    def __call__(self, environ, start_response):
        if (environ.get("REMOTE_ADDR") not in ("127.0.0.1", "::1") or
                environ.get("HTTP_HOST", "").lower() not in (self.hostname, self.hostname + ":443") or
                environ.get("HTTP_TAILSCALE_FUNNEL_REQUEST")):
            start_response("400 Bad Request", [("Content-Type", "text/plain; charset=utf-8"),
                                              ("Cache-Control", "no-store")])
            return ["Ouvrez l’adresse HTTPS privée affichée par Montek.".encode("utf-8")]
        environ["wsgi.url_scheme"] = "https"
        environ["SERVER_NAME"] = self.hostname
        environ["SERVER_PORT"] = "443"
        environ["montek.private_proxy"] = True
        return self.application(environ, start_response)
