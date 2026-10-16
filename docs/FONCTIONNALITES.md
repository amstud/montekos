# Fonctionnalités — Montek OS 0.27

## Atelier et tablette

L’accueil présente quatre compteurs : appareils en cours, mes appareils, à surveiller et prêts à remettre. À surveiller réunit retards et urgences, sans doublons. Une petite tuile Commandes en cours affiche le nombre de pièces et de réassorts à suivre. Les tâches personnelles et fiches attribuées figurent dans les sections de travail. Le dossier privilégie statut, emplacement et échéance, avec petit QR et miniature de photo.

L’orange est la couleur principale ; le thème clair utilise des surfaces unies. Sur tablette, le menu gauche se réduit en icônes avec son bouton ; Tous les outils et le bouton en haut à droite ouvrent les outils. Aucun geste de glissement ne commande les menus. Panier et signature disposent d’actions accessibles et de contenus défilants en portrait et paysage. Les boutons Appareils et les choix des équipiers sont centrés. L’ouverture du panier utilise seulement une variation d’opacité de 100 ms ; la fermeture et la navigation sont immédiates. Les animations respectent la réduction des mouvements et leur absence ne bloque aucune fonction.

Les vérifications Chromium aux largeurs 390, 834, 1194 et 1440 pixels simulent certaines API Safari absentes. Ce ne sont pas des essais WebKit ou sur iPad physique. Voir [VALIDATION.md](VALIDATION.md).

## Accès de l’équipe

| Rôle | Fonctions |
| --- | --- |
| Technicien | Dossiers, clients et stock en consultation ; statuts, localisation, diagnostic et photos ; devis, accord et estimation manuelle ; contacts client, sortie et tâches autorisées ; lecture de ses fiches attribuées. |
| Accueil / réception | Droits du technicien plus création/modification des dossiers et clients, catalogue, Scan prix, ventes, commandes, rapports et réglages courants. |
| Manager | Droits de l’accueil plus comptes hors administrateurs et suppression confirmée des dossiers. |
| Administrateur | Tous les accès, dont administrateurs, connexions privées, base et sauvegardes. |

Le technicien ne crée pas de fiche client/appareil, n’utilise pas Scan prix, ne consulte pas les rapports de revenus et ne modifie pas le prix final ni les états de paiement. Il peut gérer les interventions du devis et saisir une estimation TTC manuelle. Sa signature de sortie ne remplace pas l’acceptation. Un manager ne peut ni modifier un administrateur ni attribuer ce rôle.

Les droits sont vérifiés côté serveur. Dans Mon compte, chaque membre, technicien compris, peut choisir sa langue personnelle et changer son mot de passe. Sans choix personnel, la langue de boutique s’applique. La déconnexion reste disponible. La récupération Gmail demande la configuration de l’administrateur et un courriel de compte.

## Fiche client

Nom, prénom et téléphone sont requis ; le courriel est facultatif. **Moi-même** impose type, marque, modèle et problème. **L’atelier** garde les mêmes options visibles, avec saisie facultative jusqu’à la complétion atelier.

Une photo est obligatoire, y compris à la réception directe d’un nouvel appareil. Chacune des quatre politiques de la feuille du magasin possède sa case ; **Tout accepter** facilite la saisie. Le diagnostic de **35 $** demande aussi son consentement, puis la signature d’acceptation. Le serveur conserve la version des politiques et les consentements. Les anciennes fiches restent conservées sans acceptation inventée.

L’éditeur agrandi conserve un tracé à l’endroit. Les dates sont automatiques et le dossier reçoit son QR. Le badge **Fiche client** additionne les fiches à compléter par l’atelier et celles remplies par les clients qui restent à vérifier. L’accueil ou un responsable attribue chaque fiche à un membre actif ; ce membre la retrouve sur son accueil. Le technicien dispose d’une consultation de ses fiches attribuées. Compléter ou vérifier la fiche retire le signalement sans supprimer les données.

L’espace client reste limité à sa fiche, sa photo, son reçu et sa sortie. Retour à l’atelier : **9030**.

## Réparations et prix

À diagnostiquer, En réparation, En attente de pièces, Réparation terminée, Prêt et Remis. Le passage direct reste possible ; Prêt exige un prix final TTC, Remis une signature de sortie ou confirmation explicite. Les anciens dossiers En attente d’accord deviennent En réparation avec historique.

Le statut **Annulé** conserve un dossier abandonné dans une section distincte. Il est exclu des compteurs actifs, des échéances et des dossiers à traiter.

Diagnostic technique et devis sont facultatifs. Un appareil peut recevoir plusieurs diagnostics techniques : Nouveau diagnostic ajoute un rapport, Modifier ce diagnostic met à jour le rapport choisi sans remplacer les autres. Chaque diagnostic garde ses photos. Les anciens rapports sont migrés avec leurs pièces jointes. Les diagnostics des appareils remis ou annulés restent consultables. Prédiagnostic et guide sont retirés de l’interface ; leurs anciennes données restent dans les sauvegardes.

**Estimation et paiements** distingue estimation TTC, diagnostic de 35 $ payé/non payé et réparation payée/non payée. Le reçu les reprend. Ce suivi manuel ne débite aucune carte. Le prix final déjà Prêt peut changer après confirmation ; une ancienne signature de sortie doit être renouvelée et le paiement est comparé au montant actuel.

Dans la liste Appareils, cliquer sur À établir ou sur le montant estimé ouvre une
saisie dans la ligne, avec Enregistrer et Annuler. Le technicien peut modifier
cette estimation ; le prix final et les commandes de paiement gardent leurs droits.

Au passage à Remis, la réparation devient automatiquement Payée au prix final.
Le diagnostic reste distinct. L’équipe disposant des droits de paiement peut
corriger ensuite le suivi en Non payée. Enregistrer le même statut Remis ne
réapplique pas le paiement ; aucune carte n’est débitée par cette convention.

Après Prêt, préparer un message, noter un appel émis/reçu ou message réellement envoyé, son résultat et le passage annoncé. Un appel sans réponse ne marque pas le client comme prévenu. Préparer un texte n’enregistre pas son envoi. L’historique reste conservé après remise.

## Reçus et factures

**Imprimer** prépare trois exemplaires distincts : laisser **Copies = 1** dans le navigateur. Papier 80, 58 ou 56 mm, échelle 100 %, en-têtes et pieds de page désactivés. Les factures du panier proposent aussi A4.

Coordonnées, appareil, dates, estimation, états de paiement, signature et QR figurent sur le reçu, sans photos. Après Remis, la signature de sortie et sa date s’ajoutent ; la confirmation sans signature est indiquée. Le format et la zone imprimable du pilote influencent l’alignement physique.

Rapports propose aussi Imprimer le rapport : rapport quotidien du jour annoncé
sous le bouton, même depuis une période plus large. Le calendrier permet de
choisir un autre jour. Le document thermique 56/58/80 mm prépare trois copies,
sans coordonnées clients. Réceptions, remises et prix finaux TTC sont présentés
avec les factures accessoires du jour séparément. Les taxes des factures sont
déjà comprises ; l’arrondi espèces est conservé et les factures Square Sandbox
sont exclues et signalées. Ce rapport interne ne constitue ni une facture client
ni un relevé d’encaissements du terminal.

## Catalogue, panier et paiement

Le scan propose d’abord la caméra, puis galerie et liste. Les prix du catalogue sont HT ; TPS et TVQ s’affichent séparément et dans le total. Les candidats doivent être confirmés ; aucun prix n’est inventé. Le moteur avancé se télécharge sur le PC, avec trois tentatives réseau, reprise partielle après coupure et contrôle SHA-256. Un ancien modèle installé reste conservé si le téléchargement échoue. Le suivi se reconnecte et une référence photo endommagée ne fait pas échouer tout le catalogue. Tester la précision avec les articles réels.

Les photos sont orientées et réduites sur le serveur jusqu’à 1280 pixels, avec aperçu jusqu’à 640. Le navigateur reçoit l’aperçu au lieu de préparer l’original dans un grand canvas. Les conversions simultanées et ressources de décodage sont limitées ; les fichiers trop lourds ou non pris en charge peuvent être refusés avec demande d’une image plus petite.

Le panier accepte un **article libre** avec nom, prix HT et quantité. **Modifier le prix** concerne seulement une ligne de cette vente, par exemple un câble vendu 20 $ HT au lieu de 15 $ HT ; le catalogue reste intact. Rabais avant taxes, frais taxables, quantités et totaux sont recalculés côté serveur et conservés dans la facture.

Les espèces utilisent coupures ou montant reçu. Le payable est arrondi aux 5 cents après taxes ; la monnaie est calculée. La facture imprime les montants reçu/rendu, sans liste des coupures rendues.

Square Terminal exige les identifiants privés et l’association du terminal de l’administrateur. La liaison réelle n’est pas préconfigurée. Sandbox utilise un terminal virtuel et facture TEST. La facture réelle attend paiement confirmé et vérifié. Une tentative incertaine conserve le panier verrouillé et se reprend avec Actualiser le paiement. Voir [SQUARE.md](SQUARE.md).

## Tâches

Les tâches affichent leur créateur et plusieurs affectations possibles. L’accueil montre seulement celles explicitement attribuées au compte connecté. Tâches et Liste quotidienne montrent toute l’équipe, y compris les tâches non attribuées.

Accueil, managers et administrateurs gèrent affectations et jours de répétition. Les techniciens traitent leurs tâches et celles non attribuées ; les autres sont consultables. Une répétition partagée possède une seule coche par jour pour l’équipe. Le fuseau est America/Toronto et les validations précédentes sont conservées.

Le choix du dossier propose une recherche par client, appareil ou numéro, la liste complète et le QR. Choisir un résultat remplit le champ sans envoyer le formulaire ; une recherche non confirmée ne conserve pas silencieusement l’ancien dossier.

## Notes de fermeture

**Tous les outils > Notes de fermeture** prépare les dossiers et commandes actuellement à suivre. Le texte peut être complété, puis copié ou partagé. Le groupe WhatsApp se choisit manuellement dans WhatsApp ou dans la feuille de partage du navigateur. Aucun groupe n’est connecté et aucun message n’est envoyé automatiquement.

Le bouton Copier le résumé garde son texte et son icône centrés, sur tablette aussi.

La date sélectionnée s’applique au titre du résumé ; les données reflètent l’état actuel de l’atelier, sans consultation d’un historique quotidien figé. La messagerie interne est retirée ; ses anciennes données restent conservées dans les sauvegardes compatibles.

## Outils et données

Stock & commandes distingue réassort et pièces de réparation. Une réception de stock ne s’applique qu’une fois. Les rapports proposent calendrier, jours, semaines, mois, années et périodes personnalisées. Les prix des dossiers remis ne constituent pas un relevé bancaire d’encaissements.

Les QR ouvrent directement un dossier ou complètent un sélecteur. Les numéros dépassent 9999 jusqu’à la borne entière SQLite ; la capacité physique dépend du serveur.

Tailscale fournit HTTPS privé après configuration initiale sur les appareils. SQLite et photos restent sur le PC. L’administrateur contrôle la base et produit les sauvegardes SQLite/comptes/photos ou métier JSON. Conserver **instance complet** pour une mise à jour, car les secrets et configurations privées sont exclus des sauvegardes. Voir [MISE_A_JOUR.txt](../MISE_A_JOUR.txt).

Le schéma est en version 27. Les diagnostics techniques multiples et leurs liens
vers les photos sont inclus dans les sauvegardes ; les anciennes données sont
reprises sans supprimer leurs rapports.


## Liste Appareils et filtres

Les lignes réunissent dossier/client/contact, appareil/problème, suivi et montant.
La présentation s’adapte aux petits écrans avec des textes agrandis et une
meilleure utilisation de la largeur. Le prix final est prioritaire sur l’estimation ;
les deux paiements restent distincts. Les indicateurs de liste ouvrent la section
Estimation et paiements du dossier. Le compteur d’appareils en cours est bleu.

Dans le dossier, Marquer payé et Marquer non payé ne changent que le paiement
choisi. La réparation demande un montant connu ; zéro est accepté. Un changement
concurrent d’état, de date de paiement ou de montant impose de recharger la page.
Ces boutons restent réservés aux rôles disposant des droits de paiement.


## Priorité, attribution et diagnostic offert

Chaque dossier possède une priorité Faible, Normale, Haute ou Urgente. La liste
réunit recherche, statut, priorité, membre et tri dans le bouton Filtres. Les
choix de priorité sont Urgente, Normale, Faible et Haute. Urgente inclut les
dossiers actifs en retard hors Prêt, sans changer leur priorité enregistrée. Le filtre par
membre inclut les non attribués ; le tri porte sur échéance, priorité ou membre.
Les équipes autorisées peuvent changer l’attribution après réception.
Les dossiers clôturés gardent leur historique, sans édition de priorité/attribution.
Les lignes sont compactées en conservant toutes les informations et des commandes
tactiles adaptées aux petits écrans. Le technicien peut modifier la priorité ;
l’attribution reste gérée par l’accueil, les managers et les administrateurs.

Le diagnostic de 35 $ peut être offert manuellement avec une réparation d’un
montant positif. L’option apparaît dans Estimation et paiements pour les rôles
ayant les droits de paiement. Le reçu montre 35 $ barrés, 0 $ et la mention Offert
avec la réparation. Le paiement de réparation ne change pas. Un diagnostic déjà
payé ne peut pas être offert sans corriger d’abord ce suivi ; aucun remboursement
n’est effectué par l’application. Annulation ou montant non positif suspendent
l’offre ; l’atelier peut rétablir explicitement le diagnostic payant.
