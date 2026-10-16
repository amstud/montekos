# Facturer l’utilisation de Montek OS

Le module **Facturation des boutiques** permet à l’éditeur de Montek OS de tenir
la liste de ses boutiques abonnées, d’émettre leurs factures mensuelles et de
suivre leurs règlements. Il est distinct des factures de réparation, du panier
et des encaissements Square d’un atelier.

## Tarif appliqué

Pour chaque boutique et chaque mois terminé :

```text
abonnement HT = maximum de (69,00 $CA ; encaissements mensuels HT × 1 %)
total à régler = abonnement HT + taxes configurées
```

Les encaissements retenus correspondent aux paiements réellement reçus pendant
le mois, espèces comprises, hors taxes et après déduction des remboursements du
mois. La référence d’un rapprochement vérifié est obligatoire. Les statuts
« payé » des dossiers de réparation ne constituent pas une preuve bancaire et
ne sont pas utilisés pour calculer l’abonnement.

Si les remboursements dépassent les encaissements du mois, saisissez le solde
négatif réel. Il reste conservé sur la facture ; la commission calculée est
alors de zéro et l’abonnement minimum reste de 69 $CA avant taxes.

| Encaissements HT nets du mois | Abonnement avant taxes |
| --- | --- |
| 0,00 $ | 69,00 $ |
| −500,00 $ | 69,00 $ |
| 5 000,00 $ | 69,00 $ |
| 6 900,00 $ | 69,00 $ |
| 10 000,00 $ | 100,00 $ |
| 30 000,00 $ | 300,00 $ |

Le minimum de 69 $ est inclus dans ce calcul : il ne s’ajoute pas au 1 %.
Il s’applique aussi à un mois sans encaissement. Il n’y a aucun plafond.
La commission et les taxes sont arrondies au centime selon l’arrondi usuel,
avec les demis arrondis vers le haut. Les calculs sont effectués en centimes.

## Activer l’espace de l’éditeur

Ce module est désactivé par défaut. Activez-le uniquement sur l’instance que
vous utilisez pour gérer les abonnements de vos boutiques, avec une session
administrateur. Un administrateur d’un atelier ayant accès à cette même
instance pourrait consulter toutes les boutiques abonnées : utilisez une
instance et une base dédiées à l’éditeur.

Sous Linux ou dans Codespaces, depuis le dossier du projet :

```bash
MONTEK_OWNER_BILLING=1 .venv/bin/python -m flask --app montek:create_app run --host=0.0.0.0 --port=5000
```

Sous PowerShell :

```powershell
$env:MONTEK_OWNER_BILLING = "1"
.\.venv\Scripts\python.exe -m flask --app montek:create_app run --host=0.0.0.0 --port=5000
```

Ajoutez la variable `MONTEK_OWNER_BILLING=1` aux paramètres du service si vous
utilisez un autre lanceur. Connectez-vous avec un compte administrateur, puis
ouvrez **Réglages > Facturation Montek OS**, ou `/owner-billing`.
L’activation ne crée aucune facture automatiquement.

Les routes restent réservées à une session administrateur authentifiée, même
sur une installation de test où `AUTH_REQUIRED` est désactivé. Les techniciens,
l’accueil, les managers et l’espace client n’ont pas accès à ce module.
La connexion devient obligatoire pour toute l’instance dès que le module est
activé ou que des coordonnées d’émetteur ou des données de facturation y sont
enregistrées. Cette protection reste active après désactivation du module,
y compris pour les comptes et le téléchargement de la base complète.
Ne l’activez pas sur les installations des boutiques pour collecter leurs
encaissements : cette version gère la facturation depuis votre instance.

## Première facture

1. Dans **Vos coordonnées d’émetteur**, enregistrez votre nom ou raison sociale,
   votre courriel et votre adresse de facturation.
2. Configurez la TPS et la TVQ seulement si vous êtes inscrit et devez les
   percevoir. Les taux sont initialement à zéro. Chaque taux supérieur à zéro
   exige son numéro d’inscription correspondant. Chaque taxe est calculée
   séparément sur l’abonnement HT.
3. Dans **Boutiques abonnées**, ajoutez les coordonnées de la boutique facturée.
4. Rapprochez ses encaissements par carte et espèces avec ses remboursements
   et ses relevés. Conservez les pièces qui justifient le montant hors taxes.
5. Sélectionnez un **mois terminé**, la boutique, les encaissements nets vérifiés
   et une référence permettant de retrouver votre rapprochement.
6. Facultativement, indiquez une échéance. Par défaut, elle est fixée au 15 du
   mois suivant le mois facturé, ou à 15 jours après l’émission si cette date
   est plus tardive.
7. Créez la facture. Son numéro, ses montants, ses coordonnées et ses taux sont
   alors conservés. Modifier ensuite l’émetteur ou la boutique ne réécrit pas
   les factures existantes.

Une seule facture non annulée est autorisée par boutique et par mois.
Une facture déjà payée compte également dans cette limite. Cela évite de
facturer deux fois le même abonnement. Aucun traitement mensuel automatique
n’est livré : créez les factures après avoir vérifié chaque période.

## Faire régler la facture

Le logiciel produit une facture et suit son paiement. Pour encaisser, utilisez
votre propre compte marchand Square ou Stripe :

1. Créez chez votre prestataire un lien de paiement pour le **total exact** de
   la facture, taxes comprises. Ajoutez le numéro de facture comme référence
   lorsque le prestataire le permet. Les frais et conditions sont ceux de
   votre prestataire.
2. Dans la facture Montek OS, collez ce lien dans **Lien de paiement**. Seuls
   les liens HTTPS vers les hôtes autorisés suivants sont acceptés :
   `square.link`, `squareup.com`, `checkout.square.site`, `buy.stripe.com`,
   `checkout.stripe.com` et `invoice.stripe.com`.
3. Ouvrez **Imprimer / PDF**, puis **Imprimer / Enregistrer en PDF**. Dans la
   fenêtre du navigateur, choisissez **Enregistrer au format PDF**. Vérifiez
   le document, puis transmettez vous-même le PDF et le lien à la boutique.
   N’envoyez pas l’URL interne `/owner-billing` : elle exige votre accès admin.
4. Après réception, vérifiez l’encaissement réel dans votre compte de paiement
   ou sur votre relevé bancaire. Saisissez sa référence et sa date dans
   **Enregistrer un règlement**, tapez `CONFIRMER`, puis marquez la facture
   payée. La date doit être comprise entre l’émission et aujourd’hui, selon
   le fuseau horaire de l’atelier (`America/Toronto` par défaut).

Aucun numéro de carte n’est saisi ni stocké par ce module. Aucun compte
Square/Stripe n’est nécessaire pour tester la création et l’impression des
factures. L’application n’appelle pas ces prestataires pour vérifier un lien,
son montant ou son règlement. Ajouter le lien, l’ouvrir ou créer une facture ne
débite aucune carte et n’envoie aucun courriel. Une facture marquée payée
reflète votre confirmation manuelle après rapprochement.

Les boutiques continuent à encaisser leurs propres clients sur leurs propres
comptes. Cette version n’installe ni connexion OAuth aux boutiques, ni collecte
automatique de leurs ventes, ni prélèvement récurrent, ni relance automatique.
Ces intégrations pourront être ajoutées séparément.

## Corrections, historique et export

- Une facture **à payer** peut être annulée en indiquant un motif et en tapant
  `ANNULER`. Elle reste visible et peut être réimprimée avec son état annulé.
  Une nouvelle facture pour le même mois peut ensuite la remplacer.
- Avant d’annuler une facture ou de retirer ou remplacer son lien de paiement,
  désactivez l’ancien lien directement dans votre compte Square ou Stripe.
  Ces actions dans Montek OS ne désactivent pas le lien chez le prestataire :
  il pourrait encore permettre de régler l’ancienne facture.
- Une facture **payée** ne peut pas être annulée dans ce module. Aucun avoir
  ni remboursement n’est généré. Une correction comptable ou un remboursement
  doit être traité avec votre prestataire et votre comptabilité.
- Une boutique mise **inactive** garde ses factures mais ne peut plus recevoir
  de nouvelles factures. La mise en inactivité n’annule aucun abonnement auprès
  d’un prestataire et ne rembourse rien.
- La création, la modification du lien, le règlement et l’annulation sont
  consignés dans l’historique de la facture avec leur date et leur auteur.
- **Exporter le suivi CSV** télécharge toutes les factures, y compris celles
  annulées, avec leur période, leurs montants, leurs références et leur état.
  Le CSV sert au suivi et ne remplace pas une sauvegarde de la base.

## Sauvegardes et installation existante

Les tables de facturation sont ajoutées automatiquement au démarrage. Elles
cohabitent avec les tables existantes sans modifier les données de réparation.
Avant une mise à jour, gardez une sauvegarde de votre dossier `instance`.

La **sauvegarde complète SQLite** dans **Réglages > Base de données** comprend
les boutiques, les factures, l’émetteur et l’historique. L’export JSON historique
des dossiers, clients, stock, tâches et photos **n’inclut pas** cette facturation
de l’éditeur. Une restauration de cet export JSON ne permet donc pas de
reconstituer vos factures Montek OS. Utilisez la sauvegarde SQLite complète
pour protéger ces données et contrôlez la restauration sur une copie.

Les changements de coordonnées et de taux ne réécrivent pas les factures déjà
émises. Le PDF doit être conservé et transmis après vérification de la facture.
