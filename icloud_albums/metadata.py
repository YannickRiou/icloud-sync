"""Lecture de la date de prise de vue et de la position GPS d'une photo ou d'une vidéo."""

import math
import re
import subprocess
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg
from PIL import Image
from pillow_heif import register_heif_opener

from .models import NO_WINDOW, OTHER, PHOTO, VIDEO, MediaItem

register_heif_opener()

PHOTO_EXTENSIONS = {".heic", ".heif", ".jpg", ".jpeg", ".png"}
VIDEO_EXTENSIONS = {".mov", ".mp4", ".m4v"}

# Fichiers qui ne viennent pas d'iCloud : téléchargement en cours d'icloudpd, fichiers système.
_IGNORED_SUFFIXES = {".part"}
_IGNORED_NAMES = {"thumbs.db", "desktop.ini"}

_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825
_DATETIME_ORIGINAL, _DATETIME = 36867, 306


def is_ignored(path: Path) -> bool:
    """Vrai pour un fichier qui n'est pas un original iCloud (voir _IGNORED_SUFFIXES)."""
    return path.name.startswith(".") or path.suffix.lower() in _IGNORED_SUFFIXES or path.name.lower() in _IGNORED_NAMES


def read_media(path: Path) -> MediaItem | None:
    """Renvoie None pour un fichier ignoré. Tout autre format est gardé, sans conversion (OTHER)."""
    if is_ignored(path):
        return None
    extension = path.suffix.lower()
    if extension in PHOTO_EXTENSIONS:
        reader, kind = _read_photo, PHOTO
    elif extension in VIDEO_EXTENSIONS:
        reader, kind = _read_video, VIDEO
    else:
        reader, kind = _read_other, OTHER
    try:
        taken_at, lat, lon = reader(path)
    except Exception:  # fichier illisible : on garde l'item, sans métadonnées
        taken_at = lat = lon = None
    return MediaItem(path, kind, taken_at, lat, lon)


def _read_other(path: Path):
    """EXIF si Pillow sait lire le format (DNG, GIF, WebP, TIFF…), sinon la date posée par icloudpd."""
    try:
        taken_at, lat, lon = _read_photo(path)
    except Exception:
        taken_at = lat = lon = None
    if taken_at is None:  # icloudpd règle la date de modification sur la date de prise de vue iCloud
        taken_at = datetime.fromtimestamp(path.stat().st_mtime)
    return taken_at, lat, lon


def _read_photo(path: Path):
    with Image.open(path) as image:
        exif = image.getexif()
    date_text = exif.get_ifd(_EXIF_IFD).get(_DATETIME_ORIGINAL) or exif.get(_DATETIME)
    taken_at = None
    if date_text:
        try:
            taken_at = datetime.strptime(str(date_text).strip(), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass
    lat = lon = None
    gps = exif.get_ifd(_GPS_IFD)
    if gps.get(2) and gps.get(4):
        lat = _to_degrees(gps[2], gps.get(1))
        lon = _to_degrees(gps[4], gps.get(3))
        if not (math.isfinite(lat) and math.isfinite(lon)):  # GPS sans fix : rationnels 0/0 -> NaN
            lat = lon = None
    return taken_at, lat, lon


def _to_degrees(dms, reference) -> float:
    degrees, minutes, seconds = (float(value) for value in dms)
    value = degrees + minutes / 60 + seconds / 3600
    return -value if reference in ("S", "W") else value


def _read_video(path: Path):
    # `ffmpeg -i` sans sortie affiche les métadonnées sur stderr (et sort en erreur, c'est normal).
    result = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=NO_WINDOW,
    )
    info = result.stderr

    taken_at = None
    local = re.search(r"com\.apple\.quicktime\.creationdate\s*:\s*(\S+)", info)
    utc = re.search(r"creation_time\s*:\s*(\S+)", info)
    if local:
        # Heure murale du lieu de prise de vue : on retire seulement le décalage.
        taken_at = datetime.fromisoformat(local.group(1)).replace(tzinfo=None)
    elif utc:
        taken_at = datetime.fromisoformat(utc.group(1).replace("Z", "+00:00")).astimezone().replace(tzinfo=None)

    lat = lon = None
    position = re.search(r"com\.apple\.quicktime\.location\.ISO6709\s*:\s*([+-][\d.]+)([+-][\d.]+)", info)
    if position:
        lat, lon = float(position.group(1)), float(position.group(2))
    return taken_at, lat, lon
