# Caméra QR et HTTPS privé — Montek OS 0.23

Le bouton QR ouvre le dossier dès que la caméra lit son code. Dans un menu de
sélection, le QR sélectionne le dossier ; le formulaire reste à valider. Le QR
d'un emplacement demande toujours de confirmer le rangement.

## Activer l'accès privé sans certificat à installer

1. Installer [Tailscale](https://tailscale.com/download) sur le PC et le téléphone,
   puis connecter les deux appareils au **même compte Tailscale de l'atelier**.
2. Dans la [page DNS de Tailscale](https://login.tailscale.com/admin/dns), activer
   MagicDNS et **HTTPS Certificates**. Accepter la publication du nom du PC dans
   le registre public des certificats ; choisir un nom de machine sans donnée
   sensible. Cette autorisation appartient au compte Tailscale.
3. Arrêter l'ancien serveur Montek avec Ctrl+C. Ouvrir **lancer.bat**, choisir **5**,
   « HTTPS automatique privé — Tailscale ».
4. Ouvrir sur le PC et le téléphone la même adresse **https://…ts.net** affichée
   par Montek. Garder Tailscale connecté et Montek ouvert sur le PC.
5. Se connecter avec le compte atelier, ouvrir QR et autoriser la caméra.

Tailscale Serve crée et renouvelle le certificat HTTPS. Aucun certificat local
n'est à télécharger, installer ou approuver sur les téléphones. Le certificat
reconnu permet l'accès caméra si le navigateur et l'utilisateur l'autorisent.
L'adresse privée fonctionne aussi en dehors du Wi-Fi de l'atelier tant que les
appareils restent connectés au même réseau Tailscale et que ses règles d'accès
les autorisent. Elle n'est pas publiée comme un site ouvert à tous.

Entrée dans **lancer.bat** choisit ce mode dès le premier lancement.
Si Tailscale est déconnecté, Montek explique comment le reconnecter ; il ne
revient pas discrètement à une adresse HTTP ou à un certificat non reconnu.
Les réglages Caméra affichent le lien et l'état de cet accès privé.

## Ce que le lanceur configure

Montek réserve d'abord son propre serveur sur **127.0.0.1:5000**, puis configure
`tailscale serve --bg --https=443 http://127.0.0.1:5000`. Le serveur métier écoute
uniquement sur le PC ; Tailscale assure l'accès HTTPS privé. Le lanceur vérifie
la configuration avant et après activation et ne remplace pas un autre service
occupant HTTPS 443. Il n'utilise jamais Funnel ni une remise à zéro globale de
Serve. Un autre port est possible avec `lancer.bat --tailscale --port 5001` ;
reprendre le même port aux lancements suivants.

Le profil du lanceur est mémorisé dans `instance/private_https.json` et ne
contient aucun mot de passe. Tailscale garde sa configuration Serve en arrière-
plan après la fermeture de Montek ; sans le serveur Montek, ce lien ne sert
aucun dossier. Pour supprimer le lien, vérifier qu'il s'agit bien de Montek,
puis utiliser `tailscale serve --https=443 off`. Aucun autre service Tailscale
n'est arrêté par Montek.

L'application garde sa connexion administrateur/technicien et ses contrôles
habituels. Un compte Tailscale ne remplace pas un compte Montek.

## Ancien mode HTTPS local

Le choix **1** conserve le HTTPS local existant pour les installations qui
utilisent déjà `instance/tls`. Il demande encore de reconnaître le certificat
local sur chaque appareil. Ce mode est disponible explicitement ; le choix **5**
permet d'éviter cette opération.

Si le certificat local est déjà utilisé : ouvrir le lien de configuration du
serveur, vérifier son nom et son empreinte SHA-256 avec la fenêtre du PC, puis
installer le certificat de son propre atelier. Sous iOS, activer ensuite sa
confiance dans les réglages des certificats. Sous Android, choisir un certificat
d'autorité de certification. Les menus varient selon le modèle du téléphone.
Ne pas passer outre l'avertissement du navigateur ; utiliser l'adresse privée
Tailscale ou un certificat correctement reconnu.

[Instructions Apple](https://support.apple.com/fr-fr/102390),
[instructions Google](https://support.google.com/pixelphone/answer/2844832?hl=fr).

## Lecture et photos

Utiliser la caméra arrière, un QR net, bien éclairé et entièrement visible.
Un code étranger ne bloque pas la lecture suivante. La caméra s'arrête à la
sortie de la page ou du dialogue. Après un refus, autoriser la caméra dans les
réglages du navigateur puis réessayer.

Le lecteur utilise BarcodeDetector avec repli sur jsQR embarqué. Le flux QR est
traité sur le téléphone, sans envoi au PC, avec un seul cadre de 960 pixels
maximum à la fois. Les photos des dossiers sont préparées une à une et réduites
à 1280 pixels, puis affichées par aperçus de 640 pixels pour limiter la mémoire.
Les anciennes photos bénéficient aussi d'un aperçu sans modifier leur original.

Les deux fichiers BAT restent **installer.bat** et **lancer.bat**. Le mode **2**
permet le PC seul sur `http://127.0.0.1:5000` ; ce contexte local permet la caméra
sur le PC. Le mode **3** est le HTTP LAN de secours, sans caméra directe sur
le téléphone. Le mode **4** affiche le diagnostic réseau ; **0** quitte.

La configuration réelle du compte Tailscale et l'autorisation caméra sur un
appareil physique sont à faire par l'atelier. Les tests automatiques simulent
les états Tailscale et vérifient la lecture QR, sans modifier un réseau réel.

Sources : [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve),
[commande Serve](https://tailscale.com/docs/reference/tailscale-cli/serve),
[HTTPS et consentement](https://tailscale.com/docs/how-to/set-up-https-certificates),
[caméra en contexte sécurisé](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia).
