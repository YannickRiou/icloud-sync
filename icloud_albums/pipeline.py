"""Enchaîne téléchargement, lecture des métadonnées, classement et conversion.

L'état (`_etat.json`) garde les métadonnées de chaque original déjà vu et
l'emplacement du fichier converti. À chaque synchronisation, les albums sont
recalculés sur l'ensemble de la photothèque : un fichier déjà converti est
simplement déplacé si son album a changé.
"""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import albums, convert, downloader, metadata
from .models import (
    STAGE_ALBUMS, STAGE_CONVERT, STAGE_DOWNLOAD, STAGE_METADATA, SYNC_DONE, SYNC_STOPPED, Config, MediaItem,
)

LogFn = Callable[[str], None]
ProgressFn = Callable[[int, int, str], None]  # (fait, total, étape) ; total 0 = durée inconnue
StopFn = Callable[[], bool]


def run_sync(config: Config, on_log: LogFn, on_progress: ProgressFn, should_stop: StopFn) -> str:
    """Synchronisation complète. Renvoie une des constantes SYNC_* de models."""
    config.originals_dir.mkdir(parents=True, exist_ok=True)
    on_log("Téléchargement des nouveautés depuis iCloud…")
    on_progress(0, 0, STAGE_DOWNLOAD)
    status = downloader.download(
        config, on_log, lambda done, total: on_progress(done, total, STAGE_DOWNLOAD), should_stop
    )
    if status != SYNC_DONE:
        return status
    return organize(config, on_log, on_progress, should_stop)


def organize(config: Config, on_log: LogFn, on_progress: ProgressFn, should_stop: StopFn) -> str:
    """Classe et convertit les originaux déjà présents sur le disque."""
    state = _load_state(config.state_file)

    on_log("Lecture des métadonnées des nouveaux fichiers…")
    on_progress(0, 0, STAGE_METADATA)
    new_files = [
        path for path in sorted(config.originals_dir.rglob("*"))
        if path.is_file() and path.relative_to(config.originals_dir).as_posix() not in state
    ]
    for done, path in enumerate(new_files, start=1):
        if should_stop():
            break  # l'arrêt est constaté par la boucle de conversion, après enregistrement de l'état
        key = path.relative_to(config.originals_dir).as_posix()
        on_progress(done, len(new_files), STAGE_METADATA)
        item = metadata.read_media(path)
        if item is None:  # ni photo ni vidéo
            continue
        state[key] = {
            "kind": item.kind,
            "taken_at": item.taken_at.isoformat() if item.taken_at else None,
            "lat": item.lat,
            "lon": item.lon,
            "output": None,  # chemin du fichier converti, relatif à la photothèque
        }

    items = {key: _to_item(config, key, entry) for key, entry in state.items()}
    on_log(f"Calcul des albums pour {len(items)} fichiers…")
    on_progress(0, 0, STAGE_ALBUMS)
    plan = albums.plan_albums(list(items.values()))

    status = SYNC_DONE
    for done, (key, item) in enumerate(items.items(), start=1):
        if should_stop():
            status = SYNC_STOPPED
            break
        entry = state[key]
        album_dir = config.library_dir / plan[item.source]
        if entry["output"] is None:
            try:
                album_dir.mkdir(parents=True, exist_ok=True)
                output = convert.convert(item, album_dir, _base_name(item), config.reencode_videos)
                entry["output"] = output.relative_to(config.library_dir).as_posix()
            except Exception as error:  # un fichier illisible ne doit pas bloquer les autres
                on_log(f"Échec de conversion de {key} : {error}")
        else:
            current = config.library_dir / entry["output"]
            # Fichier absent : supprimé ou rangé ailleurs par l'utilisateur, on n'y touche pas.
            if current.exists() and current.parent != album_dir:
                album_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(current, album_dir / current.name)
                entry["output"] = (album_dir / current.name).relative_to(config.library_dir).as_posix()
        on_progress(done, len(items), STAGE_CONVERT)

    _save_state(config.state_file, state)
    _remove_empty_albums(config.library_dir)
    on_log("Synchronisation interrompue." if status == SYNC_STOPPED else "Synchronisation terminée.")
    return status


def _base_name(item: MediaItem) -> str:
    """Nom du fichier final sans extension, ex. 2026-08-12_14h32m05_IMG_1234."""
    if item.taken_at is None:
        return item.source.stem
    return f"{item.taken_at.strftime('%Y-%m-%d_%Hh%Mm%S')}_{item.source.stem}"


def _to_item(config: Config, key: str, entry: dict) -> MediaItem:
    taken_at = datetime.fromisoformat(entry["taken_at"]) if entry["taken_at"] else None
    return MediaItem(config.originals_dir / key, entry["kind"], taken_at, entry["lat"], entry["lon"])


def _load_state(state_file: Path) -> dict:
    if not state_file.exists():
        return {}
    return json.loads(state_file.read_text(encoding="utf-8"))


def _save_state(state_file: Path, state: dict) -> None:
    state_file.write_text(json.dumps(state, indent=1), encoding="utf-8")


def _remove_empty_albums(library_dir: Path) -> None:
    for folder in library_dir.iterdir():
        if folder.is_dir() and not folder.name.startswith("_") and not any(folder.iterdir()):
            folder.rmdir()
