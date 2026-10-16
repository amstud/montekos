# Architecture — version 0.27

Flask/Jinja, JavaScript progressif et SQLite sur le PC de l’atelier. Les navigateurs mobiles accèdent au serveur ; ils ne possèdent pas une base indépendante.

## Démarrage et stockage

`installer.bat` prépare Python ; `lancer.bat` ouvre `launcher.py`. Ce sont les deux seuls BAT distribués. Menu : Tailscale privé (5, par défaut), ancien HTTPS local (1), HTTP PC (2), HTTP réseau (3), informations réseau (4), sortie (0).

`montek/__init__.py` initialise comptes, métier, affectations, quotidien, tables historiques de messagerie, ventes et Square, puis applique CSRF, isolation client et autorisations. Le blueprint de messagerie interne n’est plus enregistré. `db.py` configure WAL, synchronous=FULL, foreign_keys et busy_timeout. Les migrations portent `PRAGMA user_version` à **27**, avec diagnostics techniques multiples et rattachement des photos.

`instance` contient SQLite, photos, clé de session, configurations privées, certificats et modèles/cache éventuels. Ce dossier doit être conservé intégralement pour une mise à jour. Le ZIP exclut instance, `.venv`, secrets et données de test.

## Modules

| Fichiers | Responsabilité |
| --- | --- |
| auth.py, auth_schema.sql, auth_i18n.py | Comptes, sessions, quatre rôles, langue personnelle et récupération Gmail. |
| db.py, schema.sql | Connexions, schéma et migrations métier. |
| core.py | Accueil compact, outils, configuration caméra et état de session. |
| repairs.py, services.py, pickup.py | Dossiers, statuts, devis, prix et suivi de récupération. |
| repair_diagnoses.py | Rapports techniques multiples, migration des anciens diagnostics et liens photo. |
| repair_billing.py | Estimation TTC et paiements manuels distincts diagnostic/réparation. |
| people.py, assignments.py, task_assignments_schema.sql | Clients, tâches et affectations multiples. |
| daily.py, daily_schema.sql | Planning hebdomadaire et validations quotidiennes. |
| team_messages.py, team_messages_schema.sql | Conservation du schéma historique ; aucune route de messagerie enregistrée. |
| intake.py, intake_policy.py, receipts.py | Fiche isolée, consentements, photo, attribution, vérification et reçus. |
| closing_notes.py | Résumé actuel des dossiers et commandes à copier/partager manuellement. |
| photos.py, photo_display.py, signature.py, qr_ids.py | Normalisation, miniatures, tracés et IDs exacts. |
| inventory.py, calendar.py, operations.py | Stock/commandes, échéances, rapports et réglages. |
| price_scan.py, price_visual.py, vision.py | Catalogue et reconnaissance locale. |
| sales.py, sales_schema.sql, cash.py | Paniers, factures et espèces. |
| square_terminal.py, square_schema.sql, square_settings.py | Configuration privée, association et suivi durable des paiements. |
| database.py, backup.py | Contrôle SQLite, copies complètes et JSON métier. |
| private_https.py, local_https.py, lan_address.py | Tailscale privé et anciens modes locaux. |

## Comptes et droits

AUTH_REQUIRED est actif par défaut. Les tests utilisent base/photos temporaires et l’activent explicitement pour les permissions. Le PIN LAN historique reste une compatibilité lorsque l’authentification est désactivée.

La session conserve `user_id` et `auth_version`, sans rôle faisant autorité. Compte actif et permissions sont relus côté serveur ; désactivation, changement de rôle et réinitialisation révoquent les sessions. Les mots de passe utilisent Werkzeug scrypt. Les tentatives de connexion/récupération sont limitées avec clés hachées.

Rôles : `admin`, `manager`, `front_desk`, `technician`. L’accueil possède les fonctions opérationnelles, ventes, rapports et réglages courants. Le manager ajoute `accounts.manage` et `repairs.delete`, sans pouvoir gérer un administrateur ni attribuer son rôle. La suppression exige le numéro du dossier. `database.manage` et `accounts.admin` réservent base, sauvegardes et connexions privées à l’administrateur.

Le technicien possède consultation et travail du dossier : statuts, emplacement, diagnostic/photos et contacts. `quotes.manage` autorise les interventions du devis, leur retrait, l’accord et l’estimation manuelle. Pas de création de fiche, Scan prix, rapports financiers, `repairs.edit`, prix final ou `billing.manage`. Les signatures sont consultables ; un POST de sortie sans champ d’acceptation bénéficie de `repairs.work`. L’acceptation reste protégée ; le handler ne modifie que le type demandé.

`init_auth_schema` étend le CHECK des anciennes bases par reconstruction transactionnelle de users, conservant IDs, hashes, auth_version et références. Les triggers limitant à deux rôles sont retirés. Les anciens managers encore présents restent managers.

`users.ui_language` accepte vide, `fr` ou `en`. Le POST personnel de langue relève de `account.self` et cible exclusivement le compte connecté. `interface_language()` utilise ce choix hors espace client, sinon la langue de boutique ; le rôle technicien peut donc changer sa langue sans modifier les réglages communs.

`init_default_accounts` crée `admin` / `3416` selon le marqueur historique v0.13 ; une installation déjà migrée conserve son mot de passe modifié volontairement. Le retour client demande **9030**.

Gmail est configuré dans `mail-settings.json` ou les variables prévues. Les jetons de récupération sont hachés, personnels, à usage unique et expirent après 30 minutes. Le contrôle SMTP n’envoie pas de message. Aucun secret réel n’est fourni ou exporté.

## Fiche client

L’espace client ne peut atteindre que les routes de sa session. Les identifiants reçus ne permettent pas de consulter une autre fiche.

`completion=customer` exige type, marque, modèle et problème. `completion=staff` conserve les mêmes champs visibles et facultatifs jusqu’à la complétion atelier. Nom/prénom/téléphone restent requis ; courriel facultatif mais validé si fourni. Photo obligatoire à l’envoi et à la réception directe d’un appareil.

`intake_policy.py` définit quatre politiques, leur version et le diagnostic de 35 $. Les quatre cases, son consentement et la signature sont contrôlés côté serveur ; Tout accepter est une aide de saisie. Les anciennes lignes n’obtiennent pas de consentement inventé.

Le brouillon photo appartient à une session et un contexte de formulaire, avec durée limitée. Après erreur, le formulaire peut réutiliser le JPEG préparé ; une nouvelle photo remplace le brouillon précédent. `reviewed_at` suit la vérification des fiches remplies par les clients. `pending_intake_count()` additionne `repair_id IS NULL` et les fiches `completion=customer` non vérifiées ; l’ancien nom `new_self_completed_count()` délègue à ce compteur combiné. Une fiche ne peut compter deux fois.

`intakes.assigned_user_id` associe un membre actif. Le POST exige `repairs.create`, l’ancienne attribution attendue et une fiche encore à traiter, sous verrou. `assigned_intakes_for_user()` limite l’accueil à ses fiches attribuées ; la consultation dédiée contrôle le propriétaire pour un technicien. Complétion et vérification restent réservées à l’accueil ou aux responsables. L’affectation d’une fiche atelier est reprise sur le dossier créé lorsqu’elle reste valide.

## Dossiers et paiements manuels

Les statuts vont de À diagnostiquer à Remis, avec En attente de pièces et Réparation terminée. Annulé clôture une demande sans supprimer ses données ; une section dédiée la sépare des actifs. Les compteurs actifs, échéances et filtres d’attention excluent Remis et Annulé. Les anciens En attente d’accord deviennent En réparation avec événement. L’historique des modules retirés reste sauvegardable.

Les transitions relisent sous verrou le statut attendu. Prêt impose le prix final TTC ; Remis la signature de sortie ou confirmation explicite. Modifier un prix déjà Prêt demande confirmation, garde statut et suivi, invalide l’ancienne sortie et journalise l’acteur.

Lors d’une transition effective vers Remis, `transition_status` marque la
réparation payée pour le prix final et conserve la date existante si ce montant
était déjà payé. Le diagnostic n’est pas modifié. Une correction manuelle ultérieure
reste possible avec `billing.manage` ; un enregistrement sans changement de statut
ne réapplique pas la règle. La migration ne marque pas les anciens Remis comme
payés et aucun appel de processeur de paiement n’accompagne cette convention.

`repair_billing.py` sépare `estimated_price`, diagnostic payé et réparation payée. `repair_paid_amount` est comparé au montant actuel ; un paiement ancien ne règle pas automatiquement un nouveau prix. Le POST des paiements exige le montant attendu et `billing.manage`. Le POST d’estimation utilise `quotes.manage` et l’ancienne estimation attendue ; il refuse les champs de paiement ou prix final, y compris ceux d’une requête forgée. Ces contrôles ne débitent aucune carte. Le reçu utilise l’estimation saisie, sinon le devis disponible ; le prix final est prioritaire pour le montant de réparation. Diagnostic de 35 $ et états restent distincts.

`repair_diagnoses` conserve chaque rapport technique, son auteur, ses dates et
une révision contrôlée à la modification. `repair_photos.diagnostic_id` rattache
chaque photo au rapport de son propre dossier. La migration réunit les anciennes
zones texte en un premier rapport conservé et y rattache les photos de diagnostic
existantes. Les redémarrages ne recréent pas ces rapports. Créer un diagnostic et
modifier un ancien rapport sont des actions distinctes ; la vue de compatibilité
du dossier garde le rapport le plus récent. Les appareils Remis ou Annulé sont
consultables sans modification des diagnostics. L’ancienne table `diagnoses`
désigne le prédiagnostic retiré et reste distincte de `repair_diagnoses`.

`pickup_contacts` conserve échanges notés, résultats, auteur et passage annoncé. Préparer un texte ne crée pas un contact envoyé. Prêt est revalidé sous verrou avant enregistrement et l’historique reste conservé entre cycles.

## Accueil et affectations

L’accueil calcule quatre indicateurs : actifs, actifs attribués au compte, prêts et attention. Attention réunit retards hors Prêt et urgences des dossiers actifs sans doublons. Les tâches personnelles et les fiches attribuées sont affichées dans leurs sections, avec le nombre de tâches restantes. Une requête agrégée fournit à la petite tuile Commandes en cours le nombre de pièces et de réassorts non reçus ; l’accès suit `inventory.view`.

`task_assignees(task_id,user_id)` et `daily_assignees(template_id,user_id)` ont PK composées et références en cascade. Les affectations simples sont migrées une fois ; les colonnes historiques gardent le premier membre. Les comptes sélectionnés sont validés et dédupliqués côté serveur.

`people.task_scope()` et `daily_summary()` limitent l’accueil aux affectations explicites du compte courant, administrateur inclus. `/tasks` montre l’équipe ; `/daily` utilise `daily_summary(all_tasks=True)`. Les techniciens traitent leurs tâches et celles non attribuées, avec lecture seule des autres. Leur modification ne retire pas silencieusement les autres personnes attribuées.

`weekday_mask` représente lundi à dimanche sur sept bits. `daily_completions` est unique par `(template_id,work_date)` avec auteur et UTC. Le jour suit America/Toronto ; date/planning sont revérifiés après verrou. INSERT OR IGNORE évite les doublons. Une tâche partagée possède une validation par journée. Les compteurs personnels et d’équipe sont distincts.

Les tables historiques `team_messages` et `team_message_recipients` sont conservées pour les migrations et sauvegardes, sans blueprint ni lien actif. Les anciens chemins de messagerie retournent 404 et ne modifient pas ces tables.

## Notes de fermeture

`closing_notes.py` lit les dossiers et commandes en cours et produit un texte modifiable, limité aux 100 premiers éléments de chaque catégorie avec indication de la limite. La date choisie est validée et sert au titre ; aucun historique quotidien figé n’est créé ou relu. Authentification et isolation client s’appliquent à la route.

`closing-notes.js` ne partage rien au chargement. Copier agit sur le presse-papiers après clic ; Partager appelle la feuille native après clic, ou propose la copie si elle manque. Le lien WhatsApp ouvre son interface, sans groupe présélectionné, authentification intégrée ou envoi automatique. Le texte doit être relu avant que l’utilisateur choisisse son destinataire.

## Rapports quotidiens imprimables

`operations.report_print` lit `/reports/print?date=YYYY-MM-DD&paper=56|58|80` et
réutilise `report_data` sur une période strictement journalière. Le jour est borné
de 1900 à aujourd’hui selon le fuseau de l’atelier, America/Toronto par défaut ;
les timestamps munis d’un décalage sont convertis avant regroupement. Depuis les
vues semaine/mois/année, le bouton annonce explicitement le jour d’ancrage imprimé.
Le droit `reports.view` et l’isolation de session client restent applicables.

`_daily_sales` additionne les snapshots de factures accessoires du même jour,
avec TPS/TVQ historiques et arrondi espèces, sans recalculer leurs taxes. Les
factures Square Sandbox sont exclues avec comptage explicite. Les prix finaux des
réparations remises sont séparés de ces factures et ne sont pas assimilés à des
encaissements. Aucune somme globale fusionnant ces deux ensembles n’est produite.
Le document interne n’imprime pas les coordonnées clients et n’est pas une facture
client ou un rapprochement de terminal. `report_receipt.html` prépare trois
copies et partage `receipt.css`/`receipt.js` pour largeurs et marges.

## Ventes et Square

Montants en centimes et pourcentages en Decimal ; les totaux navigateur ne font pas autorité. Le panier par compte possède révision et clé de finalisation. Une mutation périmée est refusée ; une finalisation répétée renvoie la même facture.

L’article libre possède une identité de ligne et nom/prix HT/quantité validés sans créer un produit catalogue. La modification de prix concerne le snapshot de vente. Quantités, rabais avant taxes, frais taxables, TPS et TVQ sont recalculés. La facture conserve ses montants après modification du catalogue.

`cash.py` calcule payable aux 5 cents après taxes, reçu et monnaie. Une somme insuffisante bloque la facture. Les coupures proposées restent à l’écran ; l’impression montre les montants seulement.

`square-settings.json` conserve la configuration privée. API côté serveur avec TLS vérifié et hôtes officiels fixes. Configuration : `accounts.admin` ; paiement : `price.scan`.

`square_payment_attempts` fige propriétaire, panier/révision, montants, référence et clé d’idempotence avant appel réseau. UNKNOWN/PENDING/IN_PROGRESS/CANCEL_REQUESTED/VERIFYING bloque mutations et restauration métier. Actualiser reprend la même demande. La facture attend checkout COMPLETED et paiements concordants vérifiés ; une réponse tardive ne doit pas effacer un nouveau panier.

La facture conserve provider, checkout, paiements et environnement. Sandbox reste TEST avec terminal virtuel CAD. Production demande application Developer, jeton, établissement et association. Aucun accès réel ni paiement physique n’est configuré ou vérifié par la distribution. Voir SQUARE.md et VALIDATION.md.

## Interface, photos et reçus

`theme-init.js` applique la préférence avant les styles : clair à partir de la largeur tablette, sombre sur petit écran. `tablet.css` porte orange, surfaces unies, espacements tactiles et adaptations portrait/paysage. `navigation.js` gère le rail et les boutons sans geste de glissement ; le volet conserve une courte transition sans flou.

La liste Appareils utilise `repair-list.css` pour augmenter la lisibilité tout en
gardant les quatre groupes d’informations. Le bouton Filtres ouvre les champs de
recherche, statut, priorité, attribution et tri. Le filtre urgent inclut les
retards actifs hors Prêt sans modifier `repairs.priority` ; les autres filtres
correspondent aux valeurs stockées. Un éditeur d’estimation s’ouvre au clic sur
À établir ou sur le montant, avec Enregistrer/Annuler et retour vers la liste
filtrée. Le prix final conserve la priorité et le serveur contrôle les permissions.

`repair-picker.js` ajoute une recherche locale aux sélecteurs `repair_id` existants, avec correspondance sans accents, huit résultats au plus et commandes clavier. Le select original reste la valeur soumise et la liste complète de secours. Une recherche non confirmée efface l’ancien ID et demande un résultat ; liste et QR mettent aussi à jour le champ de recherche. Aucun choix ne soumet le formulaire.

Le panier utilise une animation d’opacité de 100 ms uniquement si l’API existe et si les mouvements ne sont pas réduits. Fermer rend immédiatement la navigation et le défilement ; seule la bulle de lancement peut ensuite recevoir un retour visuel. Les animations précédentes sont annulées et un événement close natif retardé ne peut déverrouiller un volet rouvert. Aucun transform de conteneur global n’est ajouté.

`dialog-compat.js` prépare les dialogues avant les consommateurs. Il conserve l’API native si disponible, sinon fournit des méthodes locales et un portail placé dans body à l’ouverture seulement. Le repli contrôle focus, fond, fermeture, défilement et VisualViewport ; le panier et le menu gardent leur propre verrou de défilement. `dialog-compat.css` masque explicitement les dialogues fermés et couvre l’absence de inert natif. Le sélecteur QR enregistre aussi son dialogue créé dynamiquement. `form-compat.js` ajoute requestSubmit seulement si absent et passe par un bouton de soumission pour préserver validation et événements. Ces correctifs n’ajoutent pas de migration métier.

L’éditeur de signature est placé dans un portail au niveau du document pour échapper aux contextes de transformation, avec actions visibles. Sur tablette, il utilise une fenêtre plein écran dans l’application. Sur petit écran seulement, le plein écran natif et l’orientation paysage sont tentés ; le repli CSS transforme aussi les points pour conserver le tracé horizontal. `signature.py` valide et produit les SVG.

Le PC normalise l’original photo, avec conversions limitées : JPEG orienté jusqu’à 1280 pixels, aperçu jusqu’à 640. Le navigateur ne transforme pas l’original dans un grand canvas. Un verrou partagé, le décodage réduit et la fermeture explicite des images limitent les allocations simultanées ; l’upload utilise son flux préparé au lieu d’ajouter des copies complètes inutiles. Formats malformés ou trop lourds sont refusés. Le catalogue accepte jusqu’à huit références ; ONNX local est optionnel et téléchargé explicitement.

Le téléchargement du modèle comporte trois tentatives sur les erreurs réseau prévues, avec reprise HTTP Range depuis un fichier partiel privé borné. Une réponse complète qui ignore Range redémarre le fichier au lieu de l’ajouter. Taille et SHA-256 sont vérifiés avant remplacement du modèle installé ; les erreurs d’intégrité suppriment le partiel, sans remplacer l’ancien modèle. Le suivi d’état reprend après reconnexion. Une référence photo endommagée est ignorée individuellement lors de l’indexation.

QR continu : BarcodeDetector ou jsQR, flux libéré à la fermeture. Les IDs restent des chaînes exactes jusqu’à 9223372036854775807, sans limite à quatre chiffres ni arrondi JavaScript.

`thermal_receipt.html` inclut trois exemplaires aux identifiants distincts, avec signatures/QR SVG et sans photos ; `sales_invoice.html` prépare aussi trois copies. Le libellé du bouton est Imprimer et le nombre de copies du navigateur reste à un. Une copie s’affiche à l’écran et les trois sont disponibles à l’impression. Largeur/sauts suivent le papier ; la zone physique dépend du pilote.

## Sauvegardes et réseau

La copie complète utilise `Connection.backup()` et inclut WAL validé, comptes hachés, données, tentatives Square et photos référencées. Les données temporaires d’authentification/récupération sont retirées. Secrets, réglages privés, certificats et modèles sont exclus.

Le JSON métier inclut affectations multiples, messages/lectures historiques, factures, consentements, paiements manuels et diagnostics techniques multiples avec photos, sans comptes ni tentatives Square. Relations, révisions, auteurs et montants sont validés. Un rattachement photo vers un diagnostic d’un autre dossier est refusé. Les liens comptes restent limités à l’atelier d’origine et aux comptes existants ; les messages privés ne sont pas transférés à un atelier étranger. Formats anciens et affectations simples restent acceptés. Un paiement Square non résolu bloque la restauration transactionnellement.

Restaurer SQLite serveur arrêté avec ses réglages privés correspondants. Garder instance complet pour les mises à jour ou reprises de paiements. Ne pas effacer une tentative incertaine pour recommencer.

Tailscale lie Montek à la boucle locale avant Serve et certificat reconnu, sans activer Funnel. Installation/connexion PC et mobile, MagicDNS/HTTPS restent une préparation initiale. L’adaptateur ne donne pas les droits PC local aux utilisateurs distants. Les anciens HTTPS/mDNS et DNS local restent séparés.

La distribution vise l’accès privé. VALIDATION.md distingue tests automatisés, contrôles de dimensions navigateur, simulations et essais physiques encore à réaliser sur Safari/iPad, imprimante et terminal.


## Ajouts 0.26

repairs.priority utilise low/normal/high/urgent, normal par défaut. La migration
depuis une colonne absente conserve les urgences dérivées des tâches une seule
fois. Le diagnostic offert utilise diagnostic_waived ; son effet dépend d’un
montant de réparation positif et d’un dossier non annulé. Les sauvegardes valident
ces champs et fournissent des valeurs prudentes aux anciennes versions.
Les changements de priorité, attribution et diagnostic offert relisent les valeurs
attendues sous transaction pour éviter les écrasements. Aucun geste de navigation
ne partage les pointeurs du canevas de signature. Les mouvements restent limités
à de courtes transitions de couleur/opacité, sans transformation du conteneur global.
