import argparse
import os
import sys
from pathlib import Path
from montek import create_app
from lan_address import DEFAULT_NAME, DEFAULT_PIN, MDNS_NAME, announce_local_name, choose_port, local_name, local_url, network_interfaces, print_network_details


def private_main(port=None):
    """Bind our own loopback backend before configuring private Serve."""
    from werkzeug.serving import make_server
    from private_https import PrivateHTTPSError, PrivateHTTPSProxy, prepare_connection, enable_connection
    connection = prepare_connection(port)
    app_config = {"LAN_PIN": None, "PRIVATE_HTTPS": True, "SESSION_COOKIE_SECURE": True,
                  "PREFERRED_URL_SCHEME": "https", "EXTERNAL_HTTPS_URL": connection["url"],
                  "CAMERA_HTTPS_URL": connection["url"]}
    app = create_app(app_config)
    application = PrivateHTTPSProxy(app, connection["hostname"])
    try:
        # Binding first prevents sharing an unknown process already using this port.
        listener = make_server("127.0.0.1", connection["port"], application, threaded=True)
    except (OSError, SystemExit) as error:
        raise PrivateHTTPSError(f"Le port Montek {connection['port']} est occupé. Arrêtez l’ancien serveur avec Ctrl+C, puis relancez le mode 5.") from error
    try:
        address = enable_connection(connection)
        print(f"Montek OS — HTTPS privé : {address}", flush=True)
        print("Ouvrez cette même adresse sur le PC et le téléphone, avec Tailscale connecté.", flush=True)
        print("Connectez-vous avec votre compte atelier. Aucun certificat à installer sur le téléphone.", flush=True)
        print("Gardez cette fenêtre et Tailscale ouverts. Ctrl+C pour arrêter Montek.", flush=True)
        listener.serve_forever()
    finally:
        listener.server_close()
    return 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--lan", action="store_true", help="Accès téléphone/tablette sur le même réseau")
    parser.add_argument("--https", action="store_true", help="Caméra QR en direct : HTTPS local avec certificat à approuver sur le téléphone")
    parser.add_argument("--tailscale", action="store_true", help="HTTPS privé automatique avec Tailscale, sans certificat à installer")
    parser.add_argument("--port", type=int, help="Port HTTP (LAN : 80, puis 5000 si 80 est occupé ; local : 5000)")
    parser.add_argument("--network-info", action="store_true", help="Afficher les réglages DNS/DHCP à saisir dans le routeur")
    args = parser.parse_args(argv)
    if args.tailscale:
        if args.lan or args.https or args.network_info:
            parser.error("--tailscale s’utilise seul, éventuellement avec --port.")
        return private_main(args.port)
    if args.https and not args.lan:
        parser.error("Utilisez --lan avec --https. Sur le PC, localhost permet déjà la caméra.")
    try:
        name = local_name(os.environ.get("MONTEK_HOST", DEFAULT_NAME))
        if args.network_info:
            if args.port is not None and not 1 <= args.port <= 65535:
                raise ValueError("Le port doit être compris entre 1 et 65535.")
            print_network_details(name, args.port or 80, detailed=True)
            return 0
        port = choose_port(args.lan, args.port, secure=True) if args.https else choose_port(args.lan, args.port)
    except ValueError as error:
        parser.error(str(error))
    announcement = None
    setup_server = None
    app_config = {"LAN_PIN": DEFAULT_PIN if args.lan else None}
    ssl_context = None
    if args.https:
        from local_https import SetupServer, ensure_certificate
        interfaces = network_interfaces()
        try:
            tls = ensure_certificate(Path(__file__).parent / "instance/tls",
                                     [name, MDNS_NAME] + [item["address"] for item in interfaces])
            ssl_context = tls["context"]
            announcement, message = announce_local_name(interfaces, port, scheme="https")
            host = MDNS_NAME if announcement else (interfaces[0]["address"] if interfaces else "127.0.0.1")
            app_config.update(SESSION_COOKIE_SECURE=True, CAMERA_HTTPS_URL=local_url(host, port, "https"),
                              CAMERA_PUBLIC_CERT=tls["public_certificate"], CAMERA_CERT_FINGERPRINT=tls["fingerprint"],
                              CAMERA_CERT_NAME=tls["name"])
            setup_server = SetupServer(app_config)
            app_config["CAMERA_SETUP_URL"] = local_url(host, setup_server.port)
        except Exception:
            if announcement:
                announcement.close()
            if setup_server:
                setup_server.close()
            raise
        print(f"Sur le PC, se connecter avec admin / 3416 : {local_url('127.0.0.1', port, 'https')}", flush=True)
        print(f"Configuration caméra sur téléphone : {app_config['CAMERA_SETUP_URL']}", flush=True)
        print(f"Puis ouvrir l'atelier : {app_config['CAMERA_HTTPS_URL']}", flush=True)
        print(f"Certificat : {tls['name']}\nEmpreinte SHA-256 : {tls['fingerprint']}", flush=True)
        print("Installez et approuvez ce certificat sur le téléphone avant d'utiliser la caméra.", flush=True)
        if not announcement:
            print(message, flush=True)
        for item in interfaces:
            print(f"Adresse HTTPS directe : {local_url(item['address'], port, 'https')}", flush=True)
        if port != 443:
            print(f"Port HTTPS : {port}. Gardez :{port} dans l'adresse.", flush=True)
    elif args.lan:
        print(f"Sur le PC, se connecter avec admin / 3416 : {local_url('127.0.0.1', port)}", flush=True)
        if args.port is None and port != 80:
            print("Le port 80 est occupé : démarrage sur 5000. Le lien comporte donc :5000.", flush=True)
        interfaces = network_interfaces()
        announcement, message = announce_local_name(interfaces, port)
        if announcement:
            print(f"Sur le téléphone : {local_url(MDNS_NAME, port)} (nom annoncé sur le réseau local)", flush=True)
        else:
            print(message, flush=True)
        print_network_details(name, port, interfaces=interfaces)
        print("Ordinateur et téléphone : même réseau privé de l'atelier.", flush=True)
    else:
        print(f"Montek OS : {local_url('127.0.0.1', port)}", flush=True)
    try:
        app = create_app(app_config)
        options = {"host": "0.0.0.0" if args.lan else "127.0.0.1", "port": port, "debug": False}
        if ssl_context:
            options["ssl_context"] = ssl_context
        app.run(**options)
    finally:
        if announcement:
            announcement.close()
        if setup_server:
            setup_server.close()
    return 0


if __name__ == "__main__":
    main()
