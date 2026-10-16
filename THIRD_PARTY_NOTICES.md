# Bibliothèques

- Flask et dépendances : licences BSD/MIT selon paquet ; distribuées via pip.
- qrcode 8.2 : licence BSD, projet https://github.com/lincolnloop/python-qrcode.
- Pillow 12.3.0 : licence HPND, projet https://python-pillow.org/.
- cryptography 50.0.2 : licence Apache-2.0 OR BSD-3-Clause, selon les métadonnées installées.
  Certificats HTTPS locaux ; projet https://cryptography.io/.
- cffi 2.1.1 : licence MIT-0, selon les métadonnées installées ; dépendance de cryptography.
- pycparser 3.11 : licence BSD-3-Clause, selon les métadonnées installées ; dépendance de cffi.
- pillow-heif 1.8.0 : licence BSD-3-Clause, selon les métadonnées de la distribution installée.
  Utilisé pour ouvrir les photos HEIC/HEIF sur le serveur local.
- zeroconf 0.151.5 : licence LGPL-2.1-or-later, selon le champ License-Expression
  des métadonnées de la distribution installée. Utilisé pour annoncer montek.local via mDNS.
- ifaddr 0.2.0 : licence MIT, dépendance de zeroconf pour découvrir les interfaces réseau.
  Projet https://github.com/pydron/ifaddr ; métadonnées https://pypi.org/project/ifaddr/0.2.0/.
- jsQR 1.4.0 : licence Apache 2.0, copyright 2017 Cosmo Wolfe.
  Projet https://github.com/cozmo/jsQR.
  Fichier embarqué dans montek/static/js/jsQR.js.
  Texte de licence conservé dans montek/static/js/jsQR-LICENSE.txt.
Les licences des paquets Python et de leurs composants sont livrées par leurs distributions installées.
Ces paquets sont installés par pip avec installer.bat ; le ZIP ne contient pas de dossier .venv.
Conserver les fichiers de licence de leurs distributions avec toute redistribution des dépendances.

Ajouts de la version 0.12 : numpy (calculs d’empreintes), ONNX Runtime CPU (inférence locale)
et tzdata (journées de l’atelier sous Windows). Leurs licences sont incluses dans les distributions pip.
Le modèle optionnel est l’encodeur d’images quantifié Xenova/clip-vit-base-patch32,
dérivé de [OpenAI CLIP](https://github.com/openai/CLIP), dont le dépôt utilise
la [licence MIT](https://github.com/openai/CLIP/blob/main/LICENSE), copyright 2021 OpenAI.
Les poids sont téléchargés à la demande depuis le dépôt public, puis vérifiés par SHA-256.
Ils ne sont pas redistribués dans ce ZIP.
[Fiche de la conversion ONNX](https://huggingface.co/Xenova/clip-vit-base-patch32)
et [configuration de préparation des images](https://huggingface.co/Xenova/clip-vit-base-patch32/blob/main/preprocessor_config.json).
