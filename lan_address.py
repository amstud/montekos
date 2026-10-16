"""Local LAN discovery and a temporary mDNS announcement for the atelier."""
import ipaddress
import json
import os
import re
import socket
import subprocess

DEFAULT_NAME = "montek.os"
MDNS_NAME = "montek.local"
DEFAULT_PIN = "12468"

# Read physical adapters only; this command changes no network setting.
WINDOWS_NETWORK_COMMAND = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$items = @(Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' } | ForEach-Object {
    $adapter = $_
    $config = Get-NetIPConfiguration -InterfaceIndex $adapter.ifIndex
    if ($config.IPv4DefaultGateway) {
        $metric = (Get-NetIPInterface -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4).InterfaceMetric
        foreach ($address in $config.IPv4Address) {
            [PSCustomObject]@{
                name = $adapter.Name
                address = $address.IPAddress
                gateway = $config.IPv4DefaultGateway.NextHop
                mac = $adapter.MacAddress
                metric = $metric
            }
        }
    }
})
ConvertTo-Json -InputObject $items -Compress
"""


def private_ipv4(value):
    """Accept RFC1918 LAN addresses, not loopback, link-local or CGNAT."""
    try:
        address = ipaddress.IPv4Address(str(value))
    except ipaddress.AddressValueError:
        return False
    return any(address in network for network in (
        ipaddress.IPv4Network("10.0.0.0/8"),
        ipaddress.IPv4Network("172.16.0.0/12"),
        ipaddress.IPv4Network("192.168.0.0/16"),
    ))


def network_interfaces():
    """Read active physical LAN adapters, ordered by route metric."""
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_NETWORK_COMMAND],
                capture_output=True, text=True, encoding="utf-8", timeout=8, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            decoded = json.loads(result.stdout.lstrip("\ufeff") or "[]")
            records = decoded if isinstance(decoded, list) else [decoded]
            items, seen = [], set()
            for record in records:
                if not isinstance(record, dict):
                    continue
                address, gateway = record.get("address"), record.get("gateway")
                if not private_ipv4(address) or not private_ipv4(gateway) or address in seen:
                    continue
                mac = str(record.get("mac") or "")
                items.append({
                    "name": str(record.get("name") or "Réseau"),
                    "address": address, "gateway": gateway,
                    "mac": mac if re.fullmatch(r"(?:[0-9A-Fa-f]{2}[-:]){5}[0-9A-Fa-f]{2}", mac) else "",
                    "metric": int(record.get("metric") or 9999),
                })
                seen.add(address)
            if items:
                return sorted(items, key=lambda item: (item["metric"], item["name"]))
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            pass
    # If physical discovery fails, do not silently publish a hostname on an
    # unknown VPN interface. Direct candidate URLs remain available to the user.
    try:
        addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return [
        {"name": "Adresse à vérifier", "address": address, "gateway": "", "mac": "", "metric": 9999}
        for address in sorted(set(addresses)) if private_ipv4(address)
    ]


def local_url(host, port, scheme="http"):
    default_port = 443 if scheme == "https" else 80
    return f"{scheme}://{host}" if port == default_port else f"{scheme}://{host}:{port}"


def local_name(value):
    name = value.strip().lower().rstrip(".")
    labels = name.split(".")
    if len(name) > 253 or len(labels) < 2 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in labels
    ):
        raise ValueError("MONTEK_HOST doit être un nom DNS, par exemple montek.os.")
    return name


def port_available(host, port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((host, port))
        return True
    except OSError:
        return False


def choose_port(lan=False, requested=None, secure=False):
    if requested is not None and not 1 <= requested <= 65535:
        raise ValueError("Le port doit être compris entre 1 et 65535.")
    host = "0.0.0.0" if lan else "127.0.0.1"
    candidates = [requested] if requested is not None else ([443, 5443] if secure else ([80, 5000] if lan else [5000]))
    for port in candidates:
        if port_available(host, port):
            return port
    ports = ", ".join(str(port) for port in candidates)
    raise ValueError(f"Port(s) {ports} déjà utilisé(s). Fermez l'ancien serveur ou choisissez --port PORT.")


class LocalAnnouncement:
    def __init__(self, publisher, service):
        self.publisher, self.service = publisher, service
        self.closed = False

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.publisher.unregister_service(self.service)
        except Exception:
            # A lost Wi-Fi connection must not prevent closing the engine.
            pass
        finally:
            self.publisher.close()


def announce_local_name(interfaces, port, scheme="http"):
    """Start mDNS while this server runs. Return (announcement, error text)."""
    addresses = list(dict.fromkeys(
        item["address"] for item in interfaces
        if item.get("gateway") and private_ipv4(item.get("address"))
    ))
    if not addresses:
        return None, "Carte Wi-Fi/Ethernet physique non détectée ; utilisez l'adresse directe."
    try:
        from zeroconf import IPVersion, ServiceInfo, Zeroconf
    except ImportError:
        return None, "Composant du nom local manquant : relancez installer.bat."
    publisher = None
    try:
        service_type = "_https._tcp.local." if scheme == "https" else "_http._tcp.local."
        service = ServiceInfo(
            service_type, f"Montek OS.{service_type}",
            addresses=[socket.inet_aton(address) for address in addresses],
            port=port, properties={"path": "/"}, server=f"{MDNS_NAME}.",
        )
        publisher = Zeroconf(interfaces=addresses, ip_version=IPVersion.V4Only)
        # Keep one stable name; never rename it silently to Montek OS-2.
        publisher.register_service(service, allow_name_change=False)
        return LocalAnnouncement(publisher, service), None
    except Exception:
        if publisher is not None:
            try:
                publisher.close()
            except Exception:
                pass
        return None, "Annonce du nom local indisponible (réseau ou nom déjà utilisé) ; utilisez l'adresse directe."


def print_network_details(name, port, detailed=False, interfaces=None):
    interfaces = network_interfaces() if interfaces is None else interfaces
    for item in interfaces:
        print(f"Adresse directe sur {item['name']} : {local_url(item['address'], port)}", flush=True)
    if not interfaces:
        print("Adresse Wi-Fi non détectée. Connectez cet ordinateur au réseau de l'atelier.", flush=True)
    if not detailed:
        print(f"Option {name} : lancer.bat, choix 4, explique le DNS du routeur.", flush=True)
        return
    print(f"\nNom automatique du lanceur : {local_url(MDNS_NAME, port)} (mDNS sur le Wi-Fi).", flush=True)
    print(f"Autre nom souhaité : {local_url(name, port)} (DNS local du routeur à configurer).", flush=True)
    print("\nConfiguration unique dans le routeur de l'atelier :", flush=True)
    if len(interfaces) > 1:
        print("Choisissez la carte utilisée sur le même réseau que le téléphone.", flush=True)
    for item in interfaces:
        print(f"\nCarte : {item['name']}", flush=True)
        print(f"IPv4 à réserver : {item['address']}", flush=True)
        if item["mac"]:
            print(f"Adresse MAC pour la réservation DHCP : {item['mac']}", flush=True)
        if item["gateway"]:
            print(f"Administration du routeur : http://{item['gateway']}", flush=True)
        print(f"Enregistrement DNS local A : {name} -> {item['address']}", flush=True)
    print("\n1. Réservez cette IPv4 pour cet ordinateur dans la rubrique DHCP du routeur.", flush=True)
    print(f"2. Ajoutez le nom DNS local {name} vers l'IPv4 réservée.", flush=True)
    print("3. Le téléphone doit utiliser le Wi-Fi et le DNS de ce routeur.", flush=True)
    print(f"4. Ouvrez lancer.bat, choix 3, puis {local_url(name, port)} (HTTP).", flush=True)
    print("Pour la caméra QR sur téléphone : choix 1 (HTTPS), puis suivez le lien de configuration.", flush=True)
    print("Ce diagnostic ne modifie ni Windows ni le routeur. Voir docs/ADRESSE_LOCALE.md.", flush=True)
