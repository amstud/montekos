# Tester Montek OS depuis GitHub

Montek OS utilise un serveur Python/Flask, une base SQLite et des fichiers photo.
GitHub Pages héberge des fichiers statiques : il ne peut pas exécuter cette application.

## Ouvrir l'application avec GitHub Codespaces

1. Sur le dépôt, cliquer sur **Code > Codespaces > Create codespace on main**.
2. Attendre la création de l'environnement et la fin de l'installation des dépendances.
3. Dans le terminal de Codespaces, à la racine du dépôt, lancer :

   ```bash
   .venv/bin/python -m flask --app montek:create_app run --host=0.0.0.0 --port=5000
   ```

4. Dans l'onglet **Ports**, ouvrir le port **5000** avec **Open in Browser**.
   Conserver sa visibilité **Private** : l'accès demande une connexion GitHub autorisée.
5. Sur une installation neuve, se connecter avec **admin / 3416**, puis changer
   le mot de passe dans **Mon compte**. Utiliser des données fictives pour les essais.

Le lien fourni par Codespaces utilise HTTPS. L'autorisation caméra reste à accorder
dans le navigateur. Arrêter le serveur avec `Ctrl+C`, puis arrêter le Codespace
après utilisation. L'usage dépend des quotas et de la facturation du compte GitHub.

Les données et photos se trouvent dans `instance/`, ignoré par Git. Elles ne sont
pas envoyées au dépôt. Elles restent dans le Codespace tant qu'il est conservé,
mais sont perdues s'il est supprimé : exporter une sauvegarde depuis l'application
avant de le supprimer. Codespaces sert ici aux essais, pas à un hébergement permanent.

## Exécuter les tests automatiques

Le workflow **Tests Montek OS**, visible dans l'onglet **Actions**, exécute les tests
Python et JavaScript à chaque push et pull request. Il peut aussi être lancé avec
**Run workflow**. Ces tests ne créent pas de site web accessible au public.

Pour les exécuter soi-même depuis la racine du dépôt :

```bash
.venv/bin/python -m unittest discover -s tests -v
node --test tests/test_*.js
```

Les tests JavaScript utilisent Node.js 24 et ses modules intégrés ; aucun `npm install`
n'est nécessaire.

## Tester sur son ordinateur

Sous Windows, suivre les instructions `installer.bat` et `lancer.bat` du README.
Sous Linux ou macOS, depuis la racine du dépôt :

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run.py
```

Ouvrir ensuite `http://127.0.0.1:5000` sur cet ordinateur.

## Fonctions nécessitant une configuration supplémentaire

Les connexions Square, l'envoi Gmail et l'accès Tailscale nécessitent leurs propres
comptes et réglages. Les tests automatisés simulent ces services ; ils ne valident
pas un paiement ou un courriel réel. Le scan visuel avancé télécharge séparément
son modèle à la demande. L'application de base démarre sans configurer ces services.

Pour un accès permanent, prévoir un hébergement Python avec HTTPS, un serveur WSGI
de production et un stockage persistant pour tout le dossier `instance/` (base,
photos, clé de session et paramètres). Les lanceurs fournis servent au développement
ou à l'usage local ; ne pas publier le serveur de développement Flask sur Internet.
