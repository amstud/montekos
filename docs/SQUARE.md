# Square Terminal — Montek OS 0.23

La connexion au **Square Terminal autonome avec écran** est intégrée. Montek envoie le total du panier en CAD, suit le paiement et crée la facture après confirmation. Aucun accès Square ni terminal réel n’est fourni dans le ZIP : la configuration se fait avec votre propre compte, dans **Réglages > Square Terminal**.

Les réglages de connexion et leur récupération sont réservés à l’**administrateur**. Les rôles **Accueil / réception**, **Manager** et **Administrateur** peuvent encaisser depuis le panier ; le technicien n’accède pas à Scan prix.

## Connecter le terminal physique

1. Ouvrir [Square Developer](https://developer.squareup.com/apps) avec le compte Square de l’atelier et créer une application.
2. Dans Montek, choisir **Réel (Production)**. Copier le jeton d’accès **Production** de l’application dans **Jeton d’accès Square**, puis **Enregistrer la connexion**. Saisir ce secret uniquement dans Montek, pas dans le chat. Le champ reste vide aux visites suivantes ; le laisser vide conserve le jeton enregistré.
3. Cliquer **Actualiser les établissements**, choisir l’établissement canadien actif en **CAD**, puis enregistrer ce choix. Montek demande de choisir à nouveau l’établissement si le jeton ou l’environnement change.
4. Nommer le terminal et cliquer **Créer le code d’association**. Sur le terminal connecté à Internet, se déconnecter si nécessaire pour retrouver la page de connexion, puis choisir le bouton de code d’appareil et saisir le code créé **dans Montek**. Le code expire après cinq minutes s’il n’est pas utilisé ; en créer un nouveau si nécessaire. Un code du tableau de bord Square ne convient pas à cette intégration. [Appairage officiel](https://developer.squareup.com/docs/terminal-api/quickstart)
5. Cliquer **Vérifier l’association** dans Montek. Une fois le terminal associé, cocher **Activer le paiement Square dans le panier** puis enregistrer.

Le jeton personnel concerne votre propre compte Square. Cette version ne propose pas de connexion OAuth pour plusieurs commerçants. Le terminal physique nécessite **Production** ; il ne s’associe pas au Sandbox.

## Vérifier le parcours en mode test

Choisir **Test (Sandbox)** avec le jeton Sandbox de l’application. Enregistrer, actualiser les établissements, choisir l’établissement canadien en CAD et enregistrer. **Préparer un terminal de test** sélectionne le simulateur CAD prévu par Square ; aucun code n’est à saisir sur le terminal physique. [Valeurs de test Square](https://developer.squareup.com/docs/devtools/sandbox/testing#terminal-api-checkouts)

Après activation, le panier affiche **Tester sur Square**. Les factures portent **MODE TEST · Aucun encaissement réel**. Le mode reste distinct de Production ; changer l’environnement impose de choisir de nouveau les accès et l’établissement appropriés.

## Encaisser et reprendre un paiement

Dans **Scan prix**, ajouter les articles au panier, appliquer les rabais ou frais, puis choisir **Carte** et **Encaisser sur Square**. Le client effectue le paiement sur le terminal. Le panier reste verrouillé pendant la tentative ; la facture apparaît seulement après vérification du paiement confirmé par Square. Les références sont conservées avec la facture.

Le panier accepte aussi un **article libre** avec nom, prix unitaire **hors taxes** et quantité. **Modifier le prix** peut changer une ligne de cette vente sans modifier le catalogue. Montek recalcule le total avec rabais, frais, TPS et TVQ avant de l’envoyer à Square. Ces lignes libres ou prix adaptés suivent la même confirmation et la même protection contre les demandes répétées que les articles du catalogue. Pendant un paiement non résolu, il faut d’abord actualiser ou confirmer l’annulation avant de modifier le panier.

La facture Montek prépare **trois exemplaires** à l’impression. Laisser **Copies = 1** dans le navigateur pour obtenir trois copies, pas neuf. Les reçus éventuellement imprimés par Square Terminal sont distincts de cette impression Montek.

Les cases **Diagnostic payé** et **Réparation payée** d’un dossier sont un suivi manuel séparé : les cocher ne lance pas de paiement Square et ne débite aucune carte.

Montek suit le résultat automatiquement pendant dix minutes. **Actualiser le paiement** permet de reprendre ensuite le suivi, notamment après une interruption réseau ou un redémarrage. Cette action reprend la tentative existante. **Annuler sur le terminal** demande une annulation ; attendre sa confirmation définitive avant de recommencer.

Une annulation pour expiration (**TIMED_OUT**) ou dont le motif reste incertain peut garder le panier verrouillé en vérification : Square pourrait encore confirmer un paiement tardif. Une demande d’annulation ou un délai dépassé ne prouve donc pas qu’aucun montant n’a été encaissé. Après refus ou annulation définitivement confirmé, les articles restent dans le panier. **Réessayer le paiement** vérifie de nouveau la tentative distante avant d’autoriser une nouvelle demande ; un paiement tardivement confirmé ouvre sa facture au lieu d’être encaissé une seconde fois.

Le PC et le terminal ont besoin d’Internet pour joindre Square. Montek interroge Square côté serveur : cette version n’expose pas de webhook public, n’envoie pas les photos à Square et ne synchronise pas les espèces ni le catalogue dans Square. **Espèces** reste le parcours local de Montek. Avec Square désactivé, la carte reste un encaissement sur votre terminal habituel, suivi de la création manuelle de la facture.

## Mise à jour et sauvegarde

Conserver le dossier **instance** complet, en particulier **square-settings.json**, qui contient les accès privés. Ce fichier est exclu du ZIP de distribution, des exports métier JSON et de la sauvegarde complète SQLite ; le sauvegarder séparément dans un emplacement privé.

La copie SQLite complète conserve les tentatives Square et leurs références. Le JSON métier conserve les factures mais pas ces tentatives. Montek refuse une restauration métier tant qu’un paiement attend une confirmation. Résoudre les tentatives avant restauration ; après remise en service d’une copie SQLite, garder les réglages Square correspondants et rapprocher les paiements avant une nouvelle vente. Ne pas effacer une tentative incertaine pour contourner le suivi.

Si **square-settings.json** manque ou devient illisible alors qu’un paiement reste en attente, ouvrir **Réglages > Square Terminal > Rétablir la connexion d’origine**. Saisir le **jeton d’accès exact utilisé pour ce paiement** dans le champ privé : l’environnement, l’établissement et le terminal sont repris de la tentative enregistrée. Un autre jeton, même pour le même compte, ne convient pas à cette reprise. Le formulaire rétablit les réglages sans effacer la tentative ; revenir au panier puis **Actualiser le paiement** avant tout nouvel encaissement. Si plusieurs connexions d’origine incompatibles sont présentes, la récupération automatique est refusée.

L’intégration a été contrôlée avec des réponses simulées. L’association et l’encaissement sur le vrai terminal restent à vérifier avec les accès de l’atelier. [Terminal API](https://developer.squareup.com/docs/terminal-api/overview) · [Jetons d’accès](https://developer.squareup.com/docs/build-basics/access-tokens)
