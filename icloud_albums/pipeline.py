"""Enchaîne téléchargement, lecture des métadonnées, classement et conversion.

L'état (`_etat.json`) garde les métadonnées de chaque original déjà vu et
l'emplacement du fichier converti. À chaque synchronisation, les albums sont
recalculés sur l'ensemble de la photothèque : un fichier déjà converti est
simplement déplacé si son album a changé.

Les originaux sont convertis dès leur arrivée, pendant le téléchargement, dans
le dossier provisoire `_en_cours` : les albums ne peuvent être calculés qu'une
fois toute la photothèque connue. Le classement final se fait ensuite par
déplacement, ce qui est instantané sur un même disque.
"""

import json
import os
import shutil
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import albums, convert, downloader, metadata
from .models import (
    STAGE_ALBUMS, STAGE_CONVERT, STAGE_DOWNLOAD, STAGE_METADATA, SYNC_DONE, SYNC_STOPPED, VIDEO,
    Config, MediaItem,
)

LogFn = Callable[[str], None]
ProgressFn = Callable[[int, int, str], None]  # (fait, total, étape) ; total 0 = durée inconnue
StopFn = Callable[[], bool]

# Conversions simultanées, réglées pour ne pas surcharger le CPU (des threads en trop le ralentissent) :
# - photos : pillow-heif décode déjà chaque HEIC sur plusieurs threads, d'où un cœur sur deux ;
#   plafond à 8 car une photo de 48 Mpx décodée occupe environ 150 Mo ;
# - vidéos : libx264 occupe à lui seul tous les cœurs, une seule à la fois ; un encodeur GPU ou un
#   simple changement de conteneur sollicite peu le CPU, deux à la fois (les cartes grand public
#   limitent le nombre d'encodages GPU simultanés).
PHOTO_WORKERS = max(1, min(8, (os.cpu_count() or 2) // 2))

PENDING_DIR = "_en_cours"  # conversions faites pendant le téléchargement, en attente de leur album
SCAN_SECONDS = 5
VERIFY_PREFIX = "Vérification : "  # début du bilan, repéré par la fenêtre pour le mettre en valeur  # intervalle de recherche des fichiers arrivés pendant le téléchargement


def run_sync(config: Config, on_log: LogFn, on_progress: ProgressFn, should_stop: StopFn) -> str:
    """Synchronisation complète. Renvoie une des constantes SYNC_* de models."""
    config.originals_dir.mkdir(parents=True, exist_ok=True)
    state = _load_state(config.state_file)
    converter = _Converter(config, on_log)
    try:
        status = _download_and_convert(config, state, converter, on_log, on_progress, should_stop)
        if status == SYNC_DONE:
            status = _organize(config, state, converter, on_log, on_progress, should_stop)
            if status == SYNC_DONE:
                _verify(config, state, on_log)
            on_log("Synchronisation interrompue." if status == SYNC_STOPPED else "Synchronisation terminée.")
        else:  # les conversions déjà lancées sont gardées, elles seront rangées à la prochaine synchronisation
            converter.cancel()
            while converter.pending:
                converter.collect(state, timeout=None)
    finally:
        converter.close()
        _save_state(config.state_file, state)
    _remove_empty_albums(config.library_dir)
    return status


def _download_and_convert(config: Config, state: dict, converter: "_Converter", on_log: LogFn,
                          on_progress: ProgressFn, should_stop: StopFn) -> str:
    """Télécharge dans un thread et lance la conversion de chaque fichier arrivé.

    icloudpd écrit dans un fichier `.part` puis le renomme une fois complet : un fichier à son nom final
    est toujours entier, et les `.part` sont ignorés par la lecture des métadonnées.
    """
    on_log("Téléchargement des nouveautés depuis iCloud…")
    on_progress(0, 0, STAGE_DOWNLOAD)
    outcome: list = []

    def download():
        try:
            outcome.append(downloader.download(
                config, on_log, lambda done, total: on_progress(done, total, STAGE_DOWNLOAD), should_stop))
        except BaseException as error:  # relancée dans le thread principal
            outcome.append(error)

    thread = threading.Thread(target=download, daemon=True)
    thread.start()
    pending_dir = config.library_dir / PENDING_DIR
    while thread.is_alive():
        thread.join(SCAN_SECONDS)
        for key in _read_new_files(config, state, should_stop):
            converter.submit(key, _to_item(config, key, state[key]), pending_dir)
        converter.collect(state, timeout=0)
        if converter.submitted:  # affichée à côté du téléchargement, voir Timeline.run_alongside
            on_progress(converter.submitted - len(converter.pending), converter.submitted, STAGE_CONVERT)
    if isinstance(outcome[0], BaseException):
        raise outcome[0]
    return outcome[0]


def _organize(config: Config, state: dict, converter: "_Converter", on_log: LogFn, on_progress: ProgressFn,
              should_stop: StopFn) -> str:
    """Calcule les albums, range les fichiers déjà convertis et convertit les autres."""
    on_log("Lecture des métadonnées des nouveaux fichiers…")
    on_progress(0, 0, STAGE_METADATA)
    _read_new_files(config, state, should_stop, lambda done, total: on_progress(done, total, STAGE_METADATA))

    items = {key: _to_item(config, key, entry) for key, entry in state.items()}
    on_log(f"Calcul des albums pour {len(items)} fichiers…")
    on_progress(0, 0, STAGE_ALBUMS)
    plan = albums.plan_albums(list(items.values()))

    in_progress = set(converter.pending.values())
    outdated = 0
    for key, item in items.items():
        entry = state[key]
        album_dir = config.library_dir / plan[item.source]
        converter.targets[key] = album_dir  # une conversion en cours y sera déplacée à la fin
        if key in in_progress:
            continue
        if entry["output"] is None:
            if not should_stop():
                converter.submit(key, item, album_dir)
            continue
        current = config.library_dir / entry["output"]
        # Fichier absent : supprimé ou rangé ailleurs par l'utilisateur, on n'y touche pas.
        if current.exists() and entry.get("version", 1) < convert.VERSION and not should_stop():
            converter.replaces[key] = current  # remplacé une fois la nouvelle conversion réussie
            converter.submit(key, item, album_dir)
            outdated += 1
        elif current.exists() and current.parent != album_dir:
            album_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(current, album_dir / current.name)
            entry["output"] = (album_dir / current.name).relative_to(config.library_dir).as_posix()

    if outdated:
        on_log(f"{outdated} fichiers convertis par une version précédente : reconversion depuis les originaux.")
    total, done = len(converter.pending), 0
    on_progress(done, total, STAGE_CONVERT)
    status = SYNC_DONE
    while True:
        if status == SYNC_DONE and should_stop():
            # Les conversions en cours vont jusqu'au bout et sont enregistrées ; les autres sont annulées.
            status = SYNC_STOPPED
            converter.cancel()
        if not converter.pending:
            return status
        done += converter.collect(state, timeout=None)
        on_progress(done, total, STAGE_CONVERT)


class _Converter:
    """Deux files de conversion, photos et vidéos, réglées pour ne pas surcharger le CPU (voir PHOTO_WORKERS)."""

    def __init__(self, config: Config, on_log: LogFn):
        self.config, self.on_log = config, on_log
        self.photos = ThreadPoolExecutor(PHOTO_WORKERS)
        self.videos: ThreadPoolExecutor | None = None  # créée à la première vidéo : l'encodeur décide du nombre
        self.pending: dict[Future, str] = {}  # conversion -> clé de l'original
        self.targets: dict[str, Path] = {}  # clé -> album, une fois les albums calculés
        self.replaces: dict[str, Path] = {}  # clé -> ancien fichier converti, à supprimer s'il change de nom
        self.submitted = 0

    def submit(self, key: str, item: MediaItem, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        if item.kind != VIDEO:  # photos, et simples copies des formats non convertis
            pool = self.photos
        else:
            if self.videos is None:
                workers = 2
                if self.config.reencode_videos:
                    encoder = convert.video_encoder()[1]
                    self.on_log(f"Encodeur vidéo : {encoder}")
                    workers = 1 if encoder == "libx264" else 2
                self.videos = ThreadPoolExecutor(workers)
            pool = self.videos
        future = pool.submit(convert.convert, item, folder, _base_name(item), self.config.reencode_videos)
        self.pending[future] = key
        self.submitted += 1

    def collect(self, state: dict, timeout: float | None) -> int:
        """Enregistre les conversions terminées, en attendant au plus `timeout` s la première. Renvoie leur nombre."""
        if not self.pending:
            return 0
        finished, _ = wait(self.pending, timeout=timeout, return_when=FIRST_COMPLETED)
        for future in finished:
            key = self.pending.pop(future)
            if future.cancelled():
                continue
            try:
                output = future.result()
            except Exception as error:  # un fichier illisible ne doit pas bloquer les autres
                self.on_log(f"Échec de conversion de {key} : {error}")
                continue
            target = self.targets.get(key)
            if target is not None and output.parent != target:  # convertie avant le calcul des albums
                target.mkdir(parents=True, exist_ok=True)
                output = Path(shutil.move(output, target / output.name))
            previous = self.replaces.pop(key, None)
            if previous is not None and previous != output:  # autre album, ou MOV gardé au lieu du MP4
                previous.unlink(missing_ok=True)
            state[key]["output"] = output.relative_to(self.config.library_dir).as_posix()
            state[key]["version"] = convert.VERSION
        return len(finished)

    def cancel(self) -> None:
        for future in self.pending:
            future.cancel()

    def close(self) -> None:
        for pool in (self.photos, self.videos):
            if pool is not None:
                pool.shutdown(cancel_futures=True)


def _read_new_files(config: Config, state: dict, should_stop: StopFn,
                    on_progress: Callable[[int, int], None] | None = None) -> list[str]:
    """Lit les métadonnées des originaux absents de l'état, les y ajoute et renvoie leurs clés."""
    new_files = [path for path in _original_files(config) if _key(config, path) not in state]
    added = []
    # En parallèle : chaque vidéo lance un ffmpeg, chaque photo est une lecture disque.
    with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
        for done, (path, item) in enumerate(zip(new_files, pool.map(metadata.read_media, new_files)), start=1):
            if should_stop():
                pool.shutdown(cancel_futures=True)
                break
            if on_progress:
                on_progress(done, len(new_files))
            if item is None:  # fichier ignoré, dont les .part en cours de téléchargement
                continue
            key = _key(config, path)
            state[key] = {
                "kind": item.kind,
                "taken_at": item.taken_at.isoformat() if item.taken_at else None,
                "lat": item.lat,
                "lon": item.lon,
                "output": None,  # chemin du fichier converti, relatif à la photothèque
            }
            added.append(key)
    return added


def _verify(config: Config, state: dict, on_log: LogFn) -> None:
    """Contrôle que chaque original de `_originaux` a sa copie dans les albums ; bilan dans le journal."""
    missing = []
    originals = _original_files(config)
    for path in originals:
        key = _key(config, path)
        entry = state.get(key)
        if entry is None:
            reason = "pas encore lu"
        elif entry["output"] is None:
            reason = "échec de conversion"
        elif not (config.library_dir / entry["output"]).exists():
            reason = "copie supprimée ou déplacée hors de la photothèque"
        else:
            continue
        missing.append(f"{key} : {reason}")
    count = f"{len(originals):,}".replace(",", " ")
    if not missing:
        on_log(f"{VERIFY_PREFIX}{count} originaux, tous présents dans les albums.")
        return
    on_log(f"{VERIFY_PREFIX}{len(missing)} original(aux) sur {count} sans copie dans les albums :")
    for line in missing:
        on_log(f"  {line}")


def _original_files(config: Config) -> list[Path]:
    return [path for path in sorted(config.originals_dir.rglob("*")) if path.is_file() and not metadata.is_ignored(path)]


def _key(config: Config, path: Path) -> str:
    """Clé d'un original dans l'état : son chemin relatif à `_originaux`."""
    return path.relative_to(config.originals_dir).as_posix()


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
        removable = not folder.name.startswith("_") or folder.name == PENDING_DIR
        if folder.is_dir() and removable and not any(folder.iterdir()):
            folder.rmdir()
