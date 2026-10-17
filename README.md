# Montek OS 0.28

Pour tester depuis GitHub dans le navigateur : [guide GitHub Codespaces et tests](docs/TESTER_SUR_GITHUB.md).
Une configuration Codespaces et des tests automatiques GitHub Actions sont fournis.
GitHub Pages ne peut pas exécuter le serveur Python de Montek OS.

Pour facturer les boutiques abonnées à Montek OS : [facturation mensuelle de l’éditeur](docs/FACTURATION_MONTEK.md).
Ce module administrateur, désactivé par défaut, calcule 1 % des encaissements HT avec un minimum de 69 $CA par mois et permet un suivi manuel des règlements.

Application web pour les dossiers de réparation, fiches clients, signatures, tâches, catalogue, panier et factures. La base et les photos restent sur le PC serveur ; téléphones et tablettes ouvrent la même application dans leur navigateur.

La v0.28 permet de **modifier une échéance après sa définition**, directement dans l’en-tête du dossier : cliquer sur la date ou sur **Modifier**, choisir la nouvelle date puis **Enregistrer**. L’accueil, les managers et les administrateurs disposent de cette action ; le technicien consulte la date. La modification est conservée dans l’historique et actualise les échéances du calendrier. Une page périmée ne remplace pas une modification plus récente. Cette version conserve le schéma SQLite **27**.

La v0.27 rend la liste Appareils plus lisible avec des textes agrandis et des filtres réunis dans un bouton. Cliquer sur **À établir** ou sur l’estimation ouvre sa saisie directement depuis la ligne. Elle ajoute le paiement de réparation automatique au passage à **Remis**, une petite tuile des commandes sur l’accueil, le rapport quotidien imprimable et plusieurs diagnostics par appareil. Après mise à jour, fermer l’ancien onglet Safari puis rouvrir Montek.

La liste **Appareils** regroupe maintenant numéro de dossier, client et contact,
appareil et problème, statut, priorité, technicien, emplacement, échéance et montant.
Elle se réorganise sur tablette et téléphone. Le compteur **Appareils en cours**
est bleu. Dans le dossier, les boutons **Marquer payé / Marquer non payé** sont
visibles directement, séparément pour le diagnostic et la réparation. Le montant
de réparation affiché privilégie le prix final, puis l’estimation. Ces actions
enregistrent un suivi manuel et ne débitent aucune carte. Les droits de paiement
restent réservés à l’accueil, aux managers et aux administrateurs.

Les dossiers possèdent quatre priorités : **Faible / Normale / Haute / Urgente**
(Low / Normal / High / Urgent en anglais). La recherche reste visible, avec un bouton
**Filtres** pour le statut, la priorité, l’attribution et le tri. **Urgente** inclut aussi les appareils actifs
en retard hors Prêt, sans changer leur priorité enregistrée ; les filtres Normale, Faible et
Haute restent disponibles. Les lignes utilisent mieux la largeur et des textes
plus grands, sans retirer d’information. Le filtre par équipier et les tris échéance, priorité
ou équipier facilitent le suivi ; l’attribution reste modifiable après création,
dans le dossier ou depuis la liste, pour les rôles autorisés.

Dans **Estimation et paiements**, **Offrir le diagnostic avec la réparation**
permet d’afficher le diagnostic offert sur le reçu quand une réparation d’un
montant positif est prévue. Cette décision est manuelle et ne rembourse rien.
Un diagnostic déjà noté payé demande d’abord de corriger son suivi de paiement.
Si la réparation est annulée ou n’a plus de montant positif, l’offre est suspendue :
le diagnostic redevient 35 $. Le consentement initial signé reste conservé.

## Installer

1. Extraire entièrement `Montek-OS-Web-v0.28.zip` dans un nouveau dossier.
2. Installer Python 3.10 ou plus, puis ouvrir `montek-web`.
3. Exécuter **installer.bat**, puis **lancer.bat**. Ce sont les deux seuls BAT livrés.
4. Pour commencer sur le PC, choisir **2**, ouvrir `http://127.0.0.1:5000` et utiliser **admin / 3416**.
5. Dans **Réglages > Équipe**, créer les comptes des membres.

Garder la fenêtre du serveur ouverte. Internet est nécessaire pour l’installation des dépendances. Un mot de passe changé volontairement sur une installation déjà migrée reste conservé. Le code de retour de l’espace client vers l’atelier est **9030**.

Pour une installation existante : arrêter le serveur, sauvegarder et copier **tout le dossier instance** dans la nouvelle version. Ne pas copier l’ancien `.venv`. Voir [MISE_A_JOUR.txt](MISE_A_JOUR.txt).

## Tablettes et apparence

La couleur principale est orange. Le thème clair utilise des surfaces unies, sans dégradés. Ordinateurs et tablettes démarrent en clair ; les petits écrans démarrent en sombre. La préférence enregistrée reste prioritaire.

Sur tablette, le menu gauche se réduit à un rail d’icônes avec son bouton. Les gestes de glissement ne changent plus les menus. Le bouton de menu en haut à droite et **Tous les outils** ouvrent les outils. Pendant une signature plein écran, le tracé ne peut pas actionner les menus. Le panier possède une fermeture accessible et un contenu défilant. L’éditeur de signature garde ses actions visibles en portrait et paysage ; le tracé enregistré reste à l’endroit.

L’accueil présente quatre compteurs : **Appareils en cours**, **Mes appareils**, **À surveiller** et **Prêts à remettre**. À surveiller regroupe retards et urgences, sans compter deux fois un appareil. Une petite tuile **Commandes en cours** donne le nombre de pièces et de réassorts à suivre, avec un accès aux commandes. Les tâches personnelles et les fiches attribuées au compte apparaissent en dessous. Les boutons de filtre et de choix des équipiers sont centrés. Les mouvements restent discrets : ouverture du panier par opacité sur 100 ms, fermeture immédiate, sans bloquer la navigation ; la préférence de réduction des mouvements est respectée.

La compatibilité des fenêtres Safari et des formulaires reste disponible. Recherche et calendrier sont cachés au chargement, même si le navigateur n’a pas de dialogues natifs.

Les contrôles Chromium portent sur des largeurs de 390, 834, 1194 et 1440 pixels, avec simulation de certaines API absentes des anciens Safari. Ils ne constituent pas un essai WebKit ou sur un iPad physique. Le détail figure dans [VALIDATION.md](docs/VALIDATION.md).

## Comptes et rôles

| Rôle | Accès |
| --- | --- |
| Technicien | Consulte dossiers, clients et stock ; travaille sur statuts, emplacement, diagnostic, devis et estimation manuelle ; suit les contacts clients, recueille la signature de sortie et consulte ses fiches attribuées. Pas de création de fiche client/appareil, Scan prix, rapports de revenus, prix final, états de paiement ou gestion des comptes. |
| Accueil / réception | Droits du technicien, création et modification des dossiers et clients, catalogue, Scan prix, panier, commandes, rapports et réglages courants de boutique. Pas de gestion des comptes ni des connexions privées. |
| Manager | Droits de l’accueil, gestion des membres hors administrateurs et suppression d’un dossier en confirmant son numéro. Peut gérer les autres managers ; ne peut ni modifier un administrateur ni attribuer ce rôle. |
| Administrateur | Contrôle complet, dont comptes, connexions Gmail/Square, base et sauvegardes. |

Les droits sont contrôlés côté serveur ; l’interface masque aussi les actions indisponibles. Chaque membre, technicien compris, choisit sa **langue personnelle** et change son mot de passe dans **Mon compte**. La langue est conservée par compte, avec la langue de boutique comme valeur par défaut. La déconnexion est disponible dans le volet des outils. Les comptes d’équipe demandent un courriel pour la récupération ; le courriel d’un client reste facultatif.

L’administrateur configure Gmail dans **Réglages > Récupération par courriel** : adresse d’envoi, mot de passe d’application Google et adresse HTTPS accessible au destinataire. Vérifier la connexion n’envoie pas de message. Une récupération peut ensuite envoyer un lien personnel à usage unique valable 30 minutes. Aucun compte Gmail réel n’est livré.

## Fiche client et reçus

Le nom, le prénom et le téléphone sont obligatoires ; le courriel est facultatif. Les dates d’entrée et de sortie sont enregistrées automatiquement aux étapes correspondantes.

- **Moi-même** : type, marque, modèle et problème sont requis.
- **L’atelier** : les mêmes champs restent visibles et peuvent être renseignés, sans bloquer l’envoi ; l’équipe complète ensuite la fiche.
- Une **photo de l’appareil**, les **quatre politiques du magasin**, l’acceptation du **diagnostic de 35 $** et la signature sont requises. **Tout accepter** coche les consentements proposés ; la signature reste à tracer.

La photo est aussi obligatoire à la réception d’un nouvel appareil par l’atelier. Les anciennes données sans photo restent conservées. Après une erreur de validation, la photo client peut rester disponible dans son brouillon de session.

Le badge **Fiche client** additionne les fiches qui restent à compléter par l’atelier et celles remplies par les clients mais pas encore vérifiées. L’accueil ou un responsable attribue une fiche à un membre actif : elle apparaît sur son accueil. Le technicien consulte uniquement les fiches qui lui sont attribuées, sans pouvoir les compléter ou les vérifier. La complétion ou la vérification retire le signalement sans supprimer les informations.

**Imprimer** prépare trois exemplaires du reçu ou de la facture. Laisser **Copies = 1** dans le navigateur : les trois copies sont déjà dans le document. Choisir 80, 58 ou 56 mm, échelle 100 %, sans en-têtes ni pieds de page. Les reçus présentent détails, signatures et QR, sans photos. Après remise, la signature de sortie ou la mention de remise confirmée sans signature apparaît.

## Dossiers, estimation et suivi

Statuts : **À diagnostiquer → En réparation → En attente de pièces → Réparation terminée → Prêt → Remis**. Le choix direct reste possible. **Prêt** exige un prix final TTC ; **Remis** exige aussi une signature de sortie ou une confirmation explicite. Diagnostic technique et devis restent facultatifs. Prédiagnostic et guide sont retirés de l’interface.

Lors d’un passage vers **Remis**, le suivi de réparation devient **Payé** pour le prix
final courant. Le diagnostic garde son propre état. L’équipe ayant les droits de
paiement peut ensuite remettre la réparation **Non payée** en cas d’exception ;
enregistrer à nouveau le même statut Remis ne réactive pas le paiement. Cette
convention de suivi ne déclenche aucun débit et ne certifie pas un encaissement bancaire.

Un appareil peut avoir **plusieurs diagnostics techniques**. Choisir **Nouveau
diagnostic** pour en ajouter un, ou **Modifier ce diagnostic** sur le rapport
concerné. Chaque diagnostic garde ses photos ; modifier un ancien rapport ne
remplace pas les autres. Les anciens rapports et leurs pièces jointes sont migrés
en conservant leur contenu. Les dossiers remis ou annulés restent en consultation.

**Annulé** permet de clôturer une demande abandonnée sans la supprimer. Les dossiers annulés ont leur section dans Appareils ; ils sont exclus des compteurs actifs, échéances et dossiers à traiter.

**Estimation et paiements** conserve une estimation **taxes comprises**, puis deux suivis distincts : **Diagnostic : payé/non payé** et **Réparation : payée/non payée**. Le diagnostic est de **35 $**, ou indiqué **Offert avec la réparation** quand cette option est active. Ces informations figurent sur le reçu. Ces cases enregistrent un suivi manuel et ne débitent aucune carte. Le paiement de réparation est comparé au montant actuel.

Le technicien peut ajouter ou retirer une intervention du devis, enregistrer l’accord et saisir une estimation TTC manuelle. Ces droits ne donnent pas accès au prix final ni aux états de paiement.

Dans Appareils, cliquer sur **À établir** ou sur le montant estimé ouvre un petit
formulaire à cet endroit. **Enregistrer** applique l’estimation TTC, **Annuler**
referme la saisie. Le prix final reste prioritaire lorsqu’il existe.

Un prix final déjà Prêt se modifie avec confirmation, sans perdre statut ni suivi des appels. Si le prix change, une signature de sortie existante doit être renouvelée.

Le dossier privilégie statut, emplacement et échéance, avec un petit QR et une miniature de photo. Après passage à Prêt, préparer un message ou noter l’appel effectué/reçu, son résultat, l’heure et le passage annoncé. Préparer un texte n’enregistre pas un envoi réel. La messagerie interne a été retirée de l’interface ; ses anciennes données restent conservées et sauvegardables.

## Tâches

L’accueil montre seulement les tâches **explicitement attribuées à votre compte**, même administrateur. Les tâches non attribuées et celles des autres membres se consultent dans **Tâches** et **Liste quotidienne**.

Accueil, managers et administrateurs peuvent sélectionner plusieurs personnes et les jours de répétition. Une répétition partagée possède une seule validation pour l’équipe et pour la journée. Les techniciens consultent toutes les tâches et traitent les leurs et celles non attribuées. Le jour suit **America/Toronto**.

Pour relier un dossier à une tâche, saisir un client, un appareil ou un numéro dans la recherche, choisir dans les résultats, utiliser la liste ou scanner le QR. Le choix remplit le champ sans soumettre le formulaire.

## Notes de fermeture

Dans **Tous les outils > Notes de fermeture**, générer un résumé des dossiers et commandes en cours, le relire et le compléter, puis **Copier le résumé** ou **Partager…**. Le groupe WhatsApp se choisit manuellement. Montek ne connecte aucun groupe et n’envoie aucun message automatiquement.

Le résumé reflète l’état actuel de l’atelier. La date choisie change son titre ; elle ne consulte pas un historique quotidien figé.

## Rapports et impression quotidienne

Les rapports gardent leur calendrier et leurs vues jour, semaine, mois, année et
période personnalisée. **Imprimer le rapport** ouvre le rapport du jour précisé
sous le bouton, même depuis une vue mensuelle. Sélectionner un jour du calendrier
pour changer ce jour.

Le document de caisse propose **56, 58 ou 80 mm** et prépare **trois copies** :
laisser Copies = 1 dans le navigateur. Il présente réceptions, remises et prix
finaux TTC des appareils remis, puis les factures accessoires du jour séparément,
avec leurs TPS/TVQ enregistrées et l’arrondi espèces éventuel. Les factures Square
Sandbox sont exclues et signalées. Les montants de remise ne constituent pas un
relevé d’encaissement ; ce rapport interne ne remplace pas une facture client.

## Scan prix, panier et Square

Le scan compare une photo au catalogue local, avec confirmation de l’article ou sélection manuelle. Les produits conservent prix CAD **hors taxes** et photos de référence ; l’affichage calcule TPS et TVQ. Le modèle avancé se télécharge sur le PC avec trois tentatives réseau, reprise après coupure et contrôle SHA-256 avant installation ; un modèle déjà installé reste intact si le nouveau téléchargement échoue. Le suivi reprend après reconnexion et les références photo endommagées sont écartées. La précision dépend des références et articles réels.

Les originaux photo sont préparés sur le serveur en JPEG orienté jusqu’à 1280 pixels, avec aperçus jusqu’à 640 pixels. Le téléphone affiche cet aperçu sans convertir l’original dans un grand canvas ; les ressources et conversions simultanées sont limitées. Un fichier trop lourd ou non pris en charge peut demander une image plus petite.

Le panier accepte un **article libre** avec nom/prix/quantité et la **modification du prix unitaire HT** d’une ligne existante. Ces changements concernent cette vente ; le catalogue reste intact. Quantités, rabais avant taxes, frais taxables et taxes sont recalculés côté serveur. La facture conserve les montants validés.

En espèces, saisir les coupures ou le montant reçu. Le payable est arrondi aux 5 cents après taxes et la monnaie est calculée. La facture imprime les montants reçu et rendu, sans liste des coupures rendues.

**Square Terminal reste à activer** : créer une application [Square Developer](https://developer.squareup.com/apps), saisir le jeton Production dans **Réglages > Square Terminal**, choisir l’établissement canadien en CAD, associer le terminal et activer la liaison. Sandbox utilise un terminal virtuel avec factures TEST. Aucun compte, jeton ou terminal réel n’est configuré dans le ZIP.

Avec Square activé, la facture attend la confirmation du paiement. Une tentative incertaine conserve son panier verrouillé : **Actualiser le paiement** reprend le suivi. Ne pas supprimer cette tentative pour recommencer un encaissement. [Guide Square](docs/SQUARE.md).

## Accès HTTPS sur téléphone ou tablette

Le choix **5** de `lancer.bat` prépare Tailscale Serve privé. Installer [Tailscale](https://tailscale.com/download) sur PC et appareils mobiles, les connecter au même compte, puis activer une fois **MagicDNS** et **HTTPS** dans la [page DNS](https://login.tailscale.com/admin/dns). Ouvrir l’adresse HTTPS `…ts.net` affichée. Le certificat est géré automatiquement ; aucun certificat local à installer sur le téléphone. Garder Tailscale connecté et Montek ouvert sur le PC.

Le lanceur conserve aussi ancien HTTPS local (1), HTTP PC (2), HTTP réseau de secours (3), informations réseau (4) et sortie (0). Entrée choisit 5. HTTP réseau ne permet pas le QR en direct sur téléphone. `montek.os` et `montek.local` concernent l’ancien mode local, pas l’adresse Tailscale. Voir [CAMERA_DIRECTE.md](docs/CAMERA_DIRECTE.md) et [ADRESSE_LOCALE.md](docs/ADRESSE_LOCALE.md).

## Données et documentation

La copie complète administrateur contient SQLite, comptes et photos référencées. Elle exclut secrets, certificats, réglages privés et modèles. Le JSON métier conserve les données opérationnelles, y compris les diagnostics multiples et leurs photos, sans remplacer les comptes ; affectations et messages liés aux comptes sont limités à l’atelier d’origine. Une restauration métier est bloquée pendant un paiement Square non résolu. Le schéma SQLite est en version **27**.

Conserver **instance intégralement**, dont SQLite, photos, clé de session, `square-settings.json`, `mail-settings.json`, `private_https.json`, `tls` et modèles. Le ZIP ne contient aucune donnée réelle ni secret.

[DEMARRAGE.txt](DEMARRAGE.txt) · [MISE_A_JOUR.txt](MISE_A_JOUR.txt) · [Fonctionnalités](docs/FONCTIONNALITES.md) · [Architecture](docs/ARCHITECTURE.md) · [Validation](docs/VALIDATION.md) · [Bibliothèques](THIRD_PARTY_NOTICES.md)

Tests : `.venv\Scripts\python.exe -m unittest discover -s tests -v`.
