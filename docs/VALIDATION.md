# Validation de Montek OS 0.28

## Vérification du dépôt GitHub avec la facturation de l’éditeur

Le 17 octobre 2026, après intégration de la v0.28 et conservation des ajouts du
dépôt, **686 tests Python** passent : les 648 tests de la version et les 38 tests
de facturation de l’éditeur. Les **16 fichiers de tests JavaScript** passent avec
`node --test tests/test_*.js`. Les dépendances sont inchangées.

Sur une base temporaire, Chromium confirme la connexion administrateur,
l’enregistrement d’une échéance, le refus d’un ancien onglet avec une réponse
409 et la conservation de sa saisie, ainsi que l’accès à la facturation de
l’éditeur. L’accueil, le dossier avec son éditeur de date ouvert, les réglages et
la facturation ne débordent pas à 390 pixels de large. Aucune erreur JavaScript
n’a été observée. Les données de l’atelier n’ont pas servi à ces essais.

Les sections suivantes conservent les résultats documentés dans l’archive
fournie ; les autres mesures qui y figurent n’ont pas toutes été réexécutées
pendant cette intégration.

## Validation de la version 0.28

Le 17 octobre 2026, **648 tests Python** passent, dont 13 nouveaux sur la date
d’échéance. Les **28 suites JavaScript** et la structure de **391 pages HTML**
passent également, avec quatre rôles et deux langues.
Le schéma SQLite reste en version **27**.

L’ajout concerne la modification d’échéance depuis l’en-tête d’un dossier après
création : droits `repairs.edit` inchangés pour accueil, manager et administrateur,
consultation pour technicien, tous statuts, historique et calendrier actualisés.
Les contrôles portent aussi sur les dates invalides, les formulaires périmés et
l’absence de modification des autres informations du dossier.

Sur une base temporaire fictive, l’échéance d’un dossier a été déplacée du
11 au 24 octobre : la liste l’affiche et le calendrier passe de 0 à 1 dossier
sur le 24, et de 1 à 0 sur le 11. Le formulaire et Enregistrer ont été vérifiés
dans Chromium à 1194 × 752, 834 × 1112 et 390 × 844. Le téléphone affiche le
formulaire dans le flux de la page, sans débordement horizontal ni bouton masqué.
Ces essais de formats ne constituent pas un test Safari sur iPad physique.
Les données de l’atelier n’ont pas été utilisées.

## Validation antérieure de la version 0.27

Les résultats ci-dessous sont conservés comme historique de la v0.27 ; ils ne
constituent pas les résultats de la v0.28.

Le 15 octobre 2026, **635 tests Python**, **28 suites JavaScript** et la structure
de **391 pages HTML** passent, avec les quatre rôles et les deux langues.
Les pages sont vérifiées sans ID dupliqué, label orphelin ni formulaire imbriqué.
Les essais utilisent des comptes, images, bases et paiements Square fictifs.

## Ajouts de la version 0.27

- Filtres Appareils réunis dans un bouton, avec textes de liste agrandis et
  informations conservées. Le filtre Urgente inclut les retards actifs hors Prêt
  sans modifier les priorités stockées ; les filtres Normale, Faible et Haute
  restent distincts. Attribution, tri et recherche gardent leurs paramètres.
- Saisie d’estimation au clic sur À établir ou sur le montant estimé, annulation
  et enregistrement depuis la ligne ; contrôle du rôle et de l’estimation attendue.
- Au passage effectif vers Remis, suivi de réparation Payée au prix final courant,
  avec diagnostic inchangé. Correction manuelle ultérieure et enregistrement du
  même statut conservent cette correction. Les anciens Remis ne sont pas réécrits
  à la migration. Aucun paiement bancaire n’est déclenché.
- Petite tuile des commandes non reçues sur l’accueil, séparant pièces et réassorts.
  Centrage du bouton Copier le résumé des notes de fermeture.
- Rapport quotidien thermique : même date Toronto que `report_data`, 56/58/80 mm,
  trois copies, versions française/anglaise, permissions et isolation client.
  Remises et factures accessoires restent séparées, sans addition incohérente des
  prix finaux et des factures. Les taxes historiques et l’arrondi espèces sont
  conservés ; les factures Square Sandbox sont exclues. Dates invalides/futures
  et papier non pris en charge sont refusés. Aucun nom ou contact client imprimé.
- Diagnostics techniques multiples : création distincte, modification du rapport
  choisi, photos rattachées à leur diagnostic, auteur, dates et conflits de révision.
  Migration des anciennes zones texte et des photos, sauvegardes JSON/SQLite,
  rejet des photos reliées à un diagnostic d’un autre dossier. Consultation seule
  pour les diagnostics des appareils remis ou annulés. Schéma SQLite **27**.

Les cinq nouveaux tests de rapport et les douze tests existants de période passent
ensemble. Le rapport représente des prix finaux et factures enregistrés, pas un
relevé d’encaissements réels. Les tests de facturation ne débitent aucun terminal.

## Contrôles visuels de la version 0.27

Les essais ont couvert Chromium aux formats **390 × 844**, **834 × 1112**,
**1194 × 752** et **1440 × 900**, avec menus développés ou réduits, filtres,
estimation dans la ligne, commandes et impression quotidienne.
À 1194 × 752, quatre groupes d’informations restent visibles avec le volet ouvert
ou réduit ; les lignes courtes mesurent 132–135 px, avec noms de 16 px et détails
de 12–13 px. À 834 × 1112, la liste passe sur deux colonnes. Aucun débordement
horizontal n’a été détecté dans ces contrôles. Le statut Réparation terminée
reste entier lorsque le volet est ouvert.

Le filtre Urgente retrouve un appareil de priorité Normale en retard ; une
estimation de 120 $ s’enregistre depuis la ligne en conservant le filtre. À
390 × 844, le panneau s’arrête à 761 px, au-dessus de la navigation à 777 px,
et ses actions restent accessibles par défilement. La petite tuile des deux
commandes fictives tient dans l’en-tête de l’accueil sans débordement.

Deux diagnostics ont été créés dans le même dossier, puis le premier modifié :
le second rapport est conservé. Une remise à 129 $ marque la réparation payée ;
elle peut ensuite être corrigée à Non payé puis Payé, sans changer le diagnostic.
Le bouton Copier le résumé utilise un alignement centré horizontal et vertical.
Le rapport du jour affiche la remise séparément des accessoires ; ses trois
copies sont présentes et le papier de 56 mm ne déborde pas. Aucun envoi ou
impression physique n’a été lancé. Aucune erreur de console relevée sur ces parcours.
Le serveur de prévisualisation peut simuler l’absence des API de dialogue et de
soumission de certains anciens Safari. Ces injections restent dans le serveur de
test et ne sont pas distribuées.

Ce contrôle ne constitue pas un essai WebKit ou sur Safari/iPad physique. La caméra,
la mémoire réelle, les gestes, le clavier et les marges de l’imprimante restent
à confirmer sur le matériel de l’atelier. Les résultats ci-dessous des fonctions
antérieures décrivent leur couverture de régression ; les mesures visuelles de la
v0.26 ne sont pas utilisées comme nouvelles mesures de la v0.27.

## Régressions : priorités, attribution, signature et diagnostic offert

23 nouveaux tests Python couvrent quatre priorités persistantes, filtres et tris,
réattribution après création, autorisations et conflits entre deux pages ouvertes,
diagnostic offert et migrations/sauvegardes. Les tests de navigation et signature
chargent les deux scripts ensemble et vérifient les gestes en portrait/paysage,
rotation pendant le tracé, annulation de pointeur, clic final et retour des boutons.

Lors des contrôles visuels de la version précédente :

- À 1440 × 900, les lignes courtes mesurent environ 101–102 px. Les informations
  restent présentes ; un contenu plus long peut augmenter cette hauteur.
- Le changement de priorité depuis la liste et le filtre par technicien fonctionnent.
  Une réattribution vers Reception enlève le dossier de l’ancien filtre et le fait
  apparaître sous le nouveau membre, sans changer le statut ou les paiements.
- À 834 × 1112, le statut Réparation terminée reste lisible sur une ligne et ses
  commandes restent tactiles. Aucun débordement horizontal détecté. Le menu de
  droite reste accessible à 390 × 844.
- Un tracé dans la signature de sortie, puis une rotation vers 1194 × 752, gardent
  le rail replié et les outils fermés. Terminer reste accessible (hauteur 48 px).
  Après fermeture de la signature, le bouton des outils ouvre et ferme son volet.
- Sur un dossier fictif, une estimation de 120 $ autorise le diagnostic offert.
  Le dossier, la liste et le reçu affichent Offert ; le reçu conserve trois copies,
  le diagnostic de 35 $ barré et 0 $, sans modifier le paiement de réparation.

Le rail n’écoute plus les gestes de glissement. Les contrôles restent explicites.
Les transitions portent sur les couleurs et une faible variation d’opacité, sur
100 ms environ, et sont désactivées pendant la signature ou avec mouvements réduits.
Le serveur de test simule encore l’absence des API de dialogue/soumission de
certains anciens Safari ; ce contrôle Chromium ne remplace pas l’iPad physique.

## Liste Appareils et paiements directs

19 nouveaux tests couvrent les informations de liste et les contrôles de paiement.
Le prix final prime sur l’estimation manuelle, puis sur le devis TTC calculé ; un
montant inconnu reste distinct de zéro. Les indicateurs de diagnostic et réparation
restent indépendants. La priorité est conservée sur le dossier ; une ancienne
urgence issue d’une tâche n’est reprise qu’à la première migration de cette colonne.
Les prix de devis sont calculés avec les mêmes règles de taxes, sans requête par ligne.

Le POST de paiement ne modifie que le suivi choisi et vérifie état, date et montant
sous transaction. Une requête périmée ne remplace pas un encaissement récent.
Les essais couvrent aussi prix nul/inconnu, aller-retour payé/non payé, idempotence,
champs financiers parasites, CSRF, sessions client et droits des quatre rôles.
L’ancien formulaire global exige désormais les états et dates attendus des deux
paiements : une ancienne page ouverte ne peut plus les écraser.

Lors du précédent contrôle visuel, le compteur actif est bleu et la liste présente ses
quatre groupes sur ordinateur en 1440 × 900. Elle se réorganise en 834 × 1112,
avec ou sans menu développé, et en 390 × 844 sans débordement horizontal.
Les statuts sur tablette mesurent au moins 44 px de haut. Le dossier fictif 10000
est passé de Non payé à Payé puis à Non payé, en gardant le diagnostic payé et
le prix final de 129 $ inchangés ; l’estimation de 145 $ reste secondaire.
Les boutons de paiement restent accessibles en portrait.

## Fonctions vérifiées

- Compteur combinant les fiches à compléter par l’atelier et celles complétées
  par le client qui restent à vérifier ; assignation à un membre actif,
  protection contre une affectation périmée et affichage personnel sur l’accueil.
- Droits des quatre rôles, accès en lecture à sa fiche assignée pour le
  technicien, langue personnelle persistante sans modifier celle de l’atelier.
- Devis et estimation manuelle par le technicien, paiements et prix final
  protégés contre les requêtes forgées ; annulation des mentions de paiement
  de réparation lorsque le montant estimé change, diagnostic conservé séparément.
- Statut Annulé, devis fermés sur les dossiers annulés ou remis, exclusion des
  dossiers annulés des travaux actifs, alertes et échéances ; sauvegarde/restauration.
- Recherche de dossier dans les tâches : texte, clavier, liste existante et QR
  synchronisés ; une recherche non résolue ne conserve pas un ancien dossier caché.
- Notes de fermeture générées depuis l’état actuel des dossiers et commandes,
  texte modifiable, copie et partage explicites ; aucun envoi automatique.
- Suppression des routes et liens de la messagerie interne. Les anciennes tables
  restent conservées pour ne pas perdre les données des sauvegardes antérieures.
- Reçus en trois exemplaires avec un bouton intitulé Imprimer ; commandes,
  photos, signatures, tâches récurrentes, panier libre, espèces, migrations,
  sécurité des formulaires et contrats Square simulés conservés.

## Photos et reconnaissance avancée

Les tests couvrent les limites de fichiers et de pixels, l’orientation EXIF,
les images incorrectes, la réduction serveur et les réponses des aperçus.
Le navigateur conserve une photo normalisée en 1280 px et affiche un aperçu
serveur de 640 px, sans décoder l’original dans un canvas sur le téléphone.
Une image fictive de 12 mégapixels a produit un aperçu chargé de 480 × 640 px
dans le navigateur de test, sans erreur console.

Le téléchargement du modèle est testé avec interruptions, reprise HTTP Range,
réponses incompatibles, sommes SHA incorrectes, fichier partiel, concurrence,
ancien modèle valide et références du catalogue endommagées. Le suivi de
progression reprend après une erreur réseau. Les trois tentatives ne remplacent
pas la validation de taille et SHA du modèle final.
Ces essais de téléchargement utilisent un réseau simulé ; aucun modèle distant
complet n’a été téléchargé pour cette validation.

## Interface tablette et compatibilité

Un serveur temporaire a désactivé HTMLDialogElement, showModal, close et
requestSubmit dans son HTML de test et forcé les dialogues visibles par défaut.
Ces injections ne sont pas distribuées dans l’application.

Dans ce navigateur Chromium, en **834 × 1112** puis **1194 × 752** :

- L’accueil affiche les cartes compactes, les fiches assignées et les seules
  tâches quotidiennes du compte connecté ; urgences et retards sont réunis.
- Les deux boutons de filtre Appareils ont un centrage horizontal et vertical,
  une hauteur de 44 px et aucun débordement. Les cases d’assignation des tâches
  mesurent 18 × 18 px ; leur libellé est centré.
- Une recherche iPhone sélectionne le dossier 10000 dans le champ existant.
- Le panier s’ouvre, garde son bouton Fermer accessible après rotation en
  paysage, se ferme et rend la navigation utilisable. Le volet Tous les outils
  reste utilisable avec le repli de dialogue.
- Le technicien ne voit ni Scan prix ni la création de fiche ; Mon compte permet
  d’enregistrer l’anglais, puis le dossier présente les actions de devis et
  d’estimation. Les contrôles de paiement restent absents.
- Les notes de fermeture affichent le résumé sans ouvrir ni contacter WhatsApp.

Les suites JavaScript vérifient aussi le focus, les fonds et le défilement des
dialogues, les fermetures/réouvertures rapides, une API d’animation absente ou
défaillante, le réglage de réduction des animations et les décalages du clavier.
L’ouverture du panier utilise une variation d’opacité de 100 ms ; sa fermeture
libère immédiatement la page. Les transitions générales restent limitées aux
couleurs et à une courte variation d’opacité.

Il s’agit d’une simulation de capacités manquantes dans Chromium, pas d’un essai
sur WebKit ni sur un iPad ou Android physique. Caméra, mémoire réelle, clavier,
gestes, impression thermique et reconnaissance avec le catalogue de l’atelier
restent à confirmer sur les appareils utilisés.

## Distribution et données

Schéma version **27**. Garder le dossier **instance intégralement** lors de la
mise à jour. Fermer puis rouvrir l’ancien onglet ; Tous les outils affiche v0.27.
Le ZIP est contrôlé pour sa compilation Python, son manifeste, ses fichiers
requis et son CRC ; son SHA-256 est calculé lors de la préparation.
Il exclut instance, bases/photos réelles, secrets, modèles, certificats,
environnement Python et serveur de test. Seuls installer.bat et lancer.bat sont livrés.

Aucun courriel, SMS, message WhatsApp, débit réel, configuration réseau ou donnée
de l’atelier n’a été envoyé ou modifié pendant ces validations. Gmail, Square et
Tailscale nécessitent toujours leurs propres réglages et essais réels.
