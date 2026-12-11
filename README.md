<div align="center">

<img src="icloud_albums/icone.png" width="96" alt="">

# Albums iCloud

**Vos photos iCloud sur votre disque, converties en JPG et MP4, rangées en albums par date et par lieu.**

[![Build](https://github.com/YannickRiou/icloud-sync/actions/workflows/build.yml/badge.svg)](https://github.com/YannickRiou/icloud-sync/actions/workflows/build.yml)

<img src="docs/capture.png" width="420" alt="Fenêtre d'Albums iCloud pendant une synchronisation : téléchargement et conversion en parallèle, temps restant estimé">

</div>

## En bref

| | |
|---|---|
| **Lecture seule** | Rien n'est modifié ni supprimé dans iCloud. |
| **Qualité d'origine** | Originaux téléchargés en pleine taille. HEIC converti en JPG (qualité 95), MOV converti en MP4 sans perte. |
| **Métadonnées conservées** | Date de prise de vue, fuseau, lieu, profil couleur et XMP des photos ; date, lieu et toutes les pistes des vidéos. Date des fichiers réglée sur la prise de vue. |
| **Mises à jour sans effort** | Quand une nouvelle version améliore la conversion, les fichiers déjà convertis sont refaits automatiquement depuis les originaux, sans nouveau téléchargement. |
| **Aucun fichier oublié** | Les formats non convertis (DNG, GIF…) sont copiés tels quels. Un MOV que le MP4 ne peut pas contenir entièrement est gardé en MOV. Un bilan vérifie à la fin que chaque original a sa copie. |
| **Live Photos** | Seule la photo est gardée, pas la petite vidéo associée. |
| **Noms datés** | `2026-08-12_14h32m05_IMG_1234.jpg` |
| **Albums automatiques** | Voyages, journées marquantes et reste du mois, avec le nom de la ville en français. |
| **Récurrent** | Chaque synchronisation ne télécharge que les nouveautés. Une synchronisation quotidienne peut tourner sans fenêtre. |
| **Hors ligne** | Les lieux sont trouvés dans une table embarquée. Vos positions ne sont envoyées à aucun service. |

## Installation

### Exécutable

Téléchargez le fichier de votre système dans les [Releases](https://github.com/YannickRiou/icloud-sync/releases), placez-le dans un dossier stable, puis lancez-le. Aucune installation de Python n'est nécessaire.

- L'ouverture prend 10 à 20 secondes : l'exécutable se décompresse à chaque lancement. Sous Windows, un écran de démarrage s'affiche pendant ce temps.
- Le fichier n'est pas signé. Windows SmartScreen ou macOS Gatekeeper peuvent demander une confirmation au premier lancement.
- L'outil est développé et essayé sous Windows. Les exécutables Linux et macOS sont produits par l'intégration continue et n'ont pas été essayés en conditions réelles.

### Depuis les sources (Windows)

1. Installez Python 3.11 ou plus récent, en cochant « Add python.exe to PATH ».
2. Lancez `installer.bat`, puis `lancer.bat`.

`construire_exe.bat` produit l'exécutable dans `dist\`.

## Utilisation

1. **Compte iCloud** : saisissez votre identifiant Apple et votre mot de passe, puis cliquez sur « Se connecter ». Une boîte de dialogue demande le code de vérification reçu sur vos appareils Apple.
2. **Photothèque** : choisissez le dossier qui recevra les albums.
3. **Synchroniser** : la timeline indique l'étape en cours et le temps restant estimé.

```
Téléchargement  →  Lecture des dates et lieux  →  Regroupement en albums  →  Conversion et rangement
      └──────── conversion dès l'arrivée de chaque fichier ────────┘
```

La conversion commence pendant le téléchargement, dans le dossier provisoire `_en_cours`. Les albums ne peuvent être calculés qu'une fois toute la photothèque connue : les fichiers déjà convertis y sont alors simplement déplacés. Photos et vidéos sont converties en parallèle, sans saturer le processeur. Si l'option de réencodage des vidéos est cochée, la carte graphique est utilisée quand elle le permet (NVIDIA, Intel, AMD, Mac).

Après une première synchronisation complète, les suivantes s'arrêtent dès qu'elles retrouvent 100 fichiers consécutifs déjà téléchargés, au lieu de parcourir toute la photothèque iCloud.

La session iCloud dure plusieurs semaines. Quand elle expire, l'outil demande de se reconnecter : le mot de passe est déjà enregistré, seul le code de vérification est à saisir.

Si la « Protection avancée des données » est activée sur le compte, autorisez l'accès aux données iCloud sur le web dans les réglages de l'iPhone.

## Comment sont formés les albums

| Dossier | Contenu |
|---|---|
| `2026-08-10 au 2026-08-19 Lisbonne, Porto` | Un voyage : photos prises à plus de 80 km du domicile, regroupées tant que moins de 3 jours les séparent. |
| `2026-07-14 Toulouse` | Une journée d'au moins 8 photos près du domicile. |
| `2026-07 Divers` | Le reste du mois. |
| `Sans date` | Fichiers sans date de prise de vue (captures d'écran, images reçues). |

- Le **domicile** est déduit automatiquement : c'est le lieu où des photos ont été prises le plus grand nombre de jours.
- Une **journée** commence à 4 h du matin, pour qu'une soirée ne soit pas coupée en deux.
- Le **lieu** est la commune la plus proche. En proche banlieue, c'est donc la commune qui apparaît et non la grande ville voisine.
- Les albums sont **recalculés à chaque synchronisation**. Une photo déjà convertie est simplement déplacée si son album change.

Les seuils sont des constantes en tête de [`icloud_albums/albums.py`](icloud_albums/albums.py).

## Synchronisation quotidienne

L'option crée une tâche « Albums iCloud » dans le Planificateur de tâches Windows. La synchronisation tourne alors sans fenêtre, si la session Windows est ouverte. Si le poste était éteint à l'heure prévue, elle démarre à l'ouverture de session suivante.

Avec l'exécutable, l'écran de démarrage apparaît quelques secondes au lancement de la synchronisation, puis disparaît.

Le déroulement est écrit dans `_journal.txt`, à la racine de la photothèque. Si l'exécutable est déplacé, désactivez puis réactivez l'option.

Cette option n'existe que sous Windows.

## Confidentialité et sécurité

- **iCloud en lecture seule** : le téléchargement passe par [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader), lancé sans aucune option de suppression.
- **Mot de passe** : il est conservé dans le Gestionnaire d'identification de Windows, chiffré et lié à votre compte Windows. Il n'est écrit dans aucun fichier de l'outil. Un simple hachage ne conviendrait pas, car il faut pouvoir présenter le vrai mot de passe à Apple. Le lien « Oublier » l'efface.
- **Sur votre disque** : l'outil n'écrit que dans le dossier de la photothèque.

## Contenu de la photothèque

| Élément | Rôle |
|---|---|
| Dossiers d'albums | Vos photos et vidéos converties. |
| `_originaux` | Cache des originaux. Le supprimer force un nouveau téléchargement complet. |
| `_session` | Session iCloud. |
| `_etat.json` | Mémoire de ce qui a déjà été traité. |
| `_en_cours` | Fichiers convertis pendant le téléchargement, en attente de leur album. Vidé à la fin de la synchronisation. |
| `_telechargement_complet` | Indique que le dernier téléchargement est allé au bout : le suivant peut s'arrêter aux nouveautés. |
| `_journal.txt` | Journal de la dernière synchronisation automatique. |

À savoir :

- La photothèque occupe environ deux fois la taille des photos, à cause du cache des originaux.
- Un fichier supprimé d'un album n'est pas recréé à la synchronisation suivante.
- Un fichier déplacé à la main hors de son album n'est plus suivi par l'outil.

## Développement

```
python -m pip install -r requirements.txt pytest
python -m pytest tests -q
python albums_icloud.pyw
```

| Fichier | Rôle |
|---|---|
| `icloud_albums/downloader.py` | Pilote icloudpd et le trousseau. |
| `icloud_albums/metadata.py` | Lit la date et la position des photos et vidéos. |
| `icloud_albums/albums.py` | Classe en albums et nomme les lieux. |
| `icloud_albums/convert.py` | Convertit en JPG et MP4. |
| `icloud_albums/pipeline.py` | Enchaîne les étapes et tient l'état à jour. |
| `icloud_albums/gui.py` | Fenêtre. |
| `icloud_albums/scheduler.py` | Tâche planifiée Windows. |
| `outils/` | Scripts qui régénèrent la table des villes et les icônes. |

L'intégration continue ([`.github/workflows/build.yml`](.github/workflows/build.yml)) lance les tests et construit un exécutable pour Windows, Linux et macOS à chaque envoi. Un tag `v*` publie les trois fichiers dans une Release.

## Crédits

- Téléchargement : [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader).
- Noms de lieux : [GeoNames](https://www.geonames.org/), licence CC BY 4.0.
