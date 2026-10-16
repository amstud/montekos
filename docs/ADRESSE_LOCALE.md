# Adresse privée de l'atelier — Montek OS 0.23

L'adresse conseillée est maintenant **https://nom-du-pc.nom-du-reseau.ts.net**.
Elle est fournie par Tailscale, avec un certificat HTTPS reconnu. Aucun domaine
à acheter, DNS du routeur à modifier ou certificat à installer sur téléphone.

## Activation

Installer [Tailscale](https://tailscale.com/download) sur le PC et le téléphone,
connecter les deux appareils au même compte de l'atelier et activer HTTPS dans
la [page DNS de Tailscale](https://login.tailscale.com/admin/dns). Tailscale demande
l'accord de publier le nom du PC dans le registre des certificats ; choisir un
nom sans information sensible. Ensuite, choisir **5** dans **lancer.bat**.
Le certificat est créé et renouvelé automatiquement par Tailscale Serve.
Voir [CAMERA_DIRECTE.md](CAMERA_DIRECTE.md) pour les étapes complètes.

Le même lien fonctionne sur le PC et le téléphone. Tailscale doit rester connecté
sur les deux appareils ; ses règles d'accès doivent autoriser l'appareil. Le PC
héberge les données : garder Montek ouvert. Le lien ne donne accès qu'au réseau
privé Tailscale ; Montek n'active pas un accès Internet public.

Le nom exact **montek.os** appartient à l'ancien accès DNS local. Il n'est pas une
adresse HTTPS publique certifiable pour cette installation sans domaine détenu.
Pour éviter l'avertissement du navigateur et permettre le QR direct sur téléphone,
utiliser le lien **https://…ts.net** affiché, pas l'ancienne IPv4, `http://montek.os`
ou `https://montek.local` avec un certificat non reconnu.

## Menu de lancement

La distribution contient seulement **installer.bat** pour les dépendances et
**lancer.bat** pour le démarrage. Le choix **5** est HTTPS privé automatique ;
après sa première activation réussie, Entrée le reprend. Le choix **1** conserve
le HTTPS local avec certificat manuel. **2** lance le PC seul en HTTP local,
**3** le HTTP LAN de secours, **4** affiche les informations réseau, **0** quitte.
Les raccourcis existants `lancer.bat --lan --https` restent disponibles.

Le serveur du mode privé écoute uniquement sur **127.0.0.1:5000**, puis Tailscale
Serve fait suivre HTTPS 443 vers ce serveur. Si ce port est occupé, Montek arrête
le démarrage et demande d'arrêter l'ancien serveur. Il ne fait jamais suivre les
requêtes vers un programme inconnu, et ne remplace pas une configuration Serve
qui vise un autre service. L'accès ne s'active pas si HTTPS n'est pas autorisé ou
si Tailscale n'est pas connecté.

Le profil est conservé dans `instance/private_https.json`, sans identifiants.
Toutes les données métier et photos restent dans **instance**. Conserver ce
dossier lors des mises à jour. Les comptes Montek restent nécessaires.

## Accès local existant

**http://montek.local** reste annoncé via mDNS dans le mode LAN **3**. PC et
téléphone doivent partager le même réseau privé ; un Wi-Fi invité isolé ou un VPN
peut empêcher cette résolution. Le port HTTP est 80, puis 5000 si nécessaire.
Sur téléphone, ce HTTP LAN ne permet pas la caméra QR directe.

Le mode **1** annonce `https://montek.local`, port 443 ou 5443, avec l'autorité
locale existante dans `instance/tls`. Sa reconnaissance sur chaque appareil reste
nécessaire. Il n'est pas présenté comme un certificat public automatiquement reconnu.

Pour conserver **montek.os** sur le LAN, choisir **4** pour lire les interfaces,
réserver l'IPv4 du PC par DHCP dans le routeur, puis y créer une entrée DNS A
`montek.os` vers cette IPv4. Le téléphone doit utiliser le DNS de ce routeur.
Montek ne modifie ni DHCP ni DNS. Renommer l'app ou le fichier hosts du PC seul
ne configure pas les téléphones. Le HTTPS privé Tailscale évite ces étapes.

Sources : [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve),
[configuration HTTPS](https://tailscale.com/docs/how-to/set-up-https-certificates),
[référence Serve](https://tailscale.com/docs/reference/tailscale-cli/serve).
