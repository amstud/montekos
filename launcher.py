"""One Windows entry point for PC and phone access to the atelier."""
import sys

import run


MODES = {
    "1": ["--lan", "--https"],
    "2": [],
    "3": ["--lan"],
    "5": ["--tailscale"],
}


def choose_mode():
    default = "5"
    print("\nMONTEK OS")
    print("5. HTTPS automatique privé — Tailscale (recommandé)")
    print("1. HTTPS local avec certificat à approuver (ancien mode)")
    print("2. PC uniquement (HTTP local)")
    print("3. Réseau en HTTP, sans caméra QR sur téléphone")
    print("4. Informations réseau et adresse montek.os")
    print("0. Quitter")
    while True:
        choice = input(f"Votre choix [Entrée = {default}] : ").strip() or default
        if choice in (*MODES, "0", "4"):
            return choice
        print("Choisissez 5, 1, 2, 3, 4 ou 0.")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args:
            # Preserve run.py options for shortcuts and existing scripts.
            return run.main(args)
        while True:
            choice = choose_mode()
            if choice == "0":
                return 0
            if choice == "4":
                run.main(["--network-info"])
                continue
            if choice == "1":
                print("\nPC et téléphone : même réseau privé. Connectez-vous avec votre compte atelier.")
                print("Sur le téléphone, suivez d'abord le lien de configuration affiché")
                print("pour approuver le certificat local, puis ouvrez l'adresse HTTPS.")
            elif choice == "3":
                print("\nPC et téléphone : même réseau privé. Connectez-vous avec votre compte atelier.")
                print("La caméra QR sur téléphone nécessite le mode 5 ou 1 (HTTPS).")
            elif choice == "5":
                print("\nTailscale doit être installé sur le PC et le téléphone, connectés au même compte.")
                print("Le certificat HTTPS est géré automatiquement. L’accès reste privé à votre réseau Tailscale.")
                print("Connectez-vous ensuite avec votre compte atelier.")
            print("Gardez cette fenêtre ouverte. Ctrl+C pour arrêter.")
            return run.main(MODES[choice].copy())
    except (KeyboardInterrupt, EOFError):
        print("\nMontek OS arrêté.")
        return 0
    except Exception as error:
        print(f"\nDémarrage impossible : {error}", file=sys.stderr)
        print("Arrêtez l'ancien serveur avec Ctrl+C et réessayez.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
