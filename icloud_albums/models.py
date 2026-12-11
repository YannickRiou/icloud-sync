"""Types partagés par tous les modules. Ne pas y mettre de logique."""

import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# Option `creationflags` des sous-processus : pas de console qui clignote sous Windows.
# La constante n'existe pas sur Linux et macOS, où 0 convient.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

PHOTO = "photo"
VIDEO = "video"
OTHER = "other"  # format non converti (DNG, GIF…) : copié tel quel dans son album

# Résultats possibles d'un téléchargement ou d'une synchronisation complète.
SYNC_DONE = "done"
SYNC_AUTH_REQUIRED = "auth_required"  # session iCloud absente ou expirée
SYNC_FAILED = "failed"
SYNC_STOPPED = "stopped"  # interrompu par l'utilisateur

# Étapes d'une synchronisation, dans l'ordre ; troisième argument de on_progress.
STAGE_DOWNLOAD = "Téléchargement"
STAGE_METADATA = "Lecture des dates et lieux"
STAGE_ALBUMS = "Regroupement en albums"
STAGE_CONVERT = "Conversion et rangement"
STAGES = [STAGE_DOWNLOAD, STAGE_METADATA, STAGE_ALBUMS, STAGE_CONVERT]


@dataclass
class MediaItem:
    """Un fichier original téléchargé depuis iCloud, avec ses métadonnées."""

    source: Path
    kind: str  # PHOTO ou VIDEO
    taken_at: datetime | None  # heure locale de prise de vue, sans fuseau
    lat: float | None
    lon: float | None


@dataclass
class Config:
    apple_id: str
    library_dir: Path  # dossier qui contient les albums finaux
    reencode_videos: bool = False  # False : MOV -> MP4 sans perte (remux)

    @property
    def originals_dir(self) -> Path:
        """Cache des originaux : évite à icloudpd de tout retélécharger."""
        return self.library_dir / "_originaux"

    @property
    def cookie_dir(self) -> Path:
        return self.library_dir / "_session"

    @property
    def download_complete_flag(self) -> Path:
        """Présent si le dernier téléchargement est allé au bout : la suivante peut être incrémentale."""
        return self.library_dir / "_telechargement_complet"

    @property
    def state_file(self) -> Path:
        return self.library_dir / "_etat.json"
