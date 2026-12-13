"""Conversion des originaux en JPG / MP4, écrite via un fichier temporaire puis renommée."""

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import imageio_ffmpeg
from PIL import Image
from pillow_heif import register_heif_opener

from .models import NO_WINDOW, OTHER, PHOTO, MediaItem

register_heif_opener()

# Version de la conversion, notée dans l'état pour chaque fichier produit. À augmenter quand la conversion
# change : les fichiers produits par une version précédente sont refaits depuis l'original à la synchronisation
# suivante. 2 : profil couleur et XMP des photos, date, lieu et toutes les pistes des vidéos, date de création.
VERSION = 2

# Encodeurs H.264 matériels essayés dans l'ordre, réglés pour une qualité proche de libx264 -crf 18.
_HARDWARE_ENCODERS = [
    ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"],  # NVIDIA
    ["-c:v", "h264_qsv", "-global_quality", "19"],  # Intel
    ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "18", "-qp_p", "18"],  # AMD
    ["-c:v", "h264_videotoolbox", "-q:v", "70"],  # macOS
]
_SOFTWARE_ENCODER = ["-c:v", "libx264", "-crf", "18"]

# Toutes les pistes de l'original (vidéo, audio, métadonnées temporisées de l'iPhone…) : sans -map,
# ffmpeg ne garderait qu'une piste vidéo et une piste audio.
_ALL_STREAMS = ["-map", "0", "-c:d", "copy"]
_MEDIA_STREAMS = ["-map", "0:v", "-map", "0:a?"]  # réencodage seulement, si le MP4 refuse une piste de données

# Limites du format JPEG : côté de l'image en pixels, puis blocs EXIF et XMP en octets (un segment de 64 Ko chacun).
_JPEG_MAX_SIDE = 65500
_JPEG_MAX_EXIF = 65533
_JPEG_MAX_XMP = 65504

_encoder_lock = threading.Lock()
_encoder: list[str] | None = None


def convert(item: MediaItem, dest_dir: Path, base_name: str, reencode_video: bool) -> Path:
    """Écrit dest_dir/base_name.jpg, .mp4 ou, pour un format non converti, l'extension d'origine.

    Renvoie ce chemin. Lève une exception en cas d'échec.
    """
    extension = {PHOTO: ".jpg", OTHER: item.source.suffix.lower()}.get(item.kind, ".mp4")
    final = dest_dir / (base_name + extension)
    temporary = dest_dir / (base_name + ".partial" + extension)
    try:
        if item.kind == OTHER:
            shutil.copyfile(item.source, temporary)
        elif item.kind == PHOTO:
            if not _write_photo(item.source, temporary):
                # Le JPEG ne peut pas contenir cette photo : on garde l'original tel quel.
                shutil.copyfile(item.source, temporary)
                final = dest_dir / (base_name + item.source.suffix.lower())
        else:
            try:
                _write_video(item.source, temporary, reencode_video)
            except RuntimeError:
                if reencode_video:
                    raise
                # Le MP4 refuse une piste de l'original : on garde l'original tel quel plutôt que de la perdre.
                shutil.copyfile(item.source, temporary)
                final = dest_dir / (base_name + item.source.suffix.lower())
        os.replace(temporary, final)
    finally:
        temporary.unlink(missing_ok=True)
    if item.taken_at is not None:
        timestamp = item.taken_at.timestamp()
        os.utime(final, (timestamp, timestamp))
        if sys.platform == "win32":
            _set_windows_creation_time(final, timestamp)
    return final


def _set_windows_creation_time(path: Path, timestamp: float) -> None:
    """Date de création affichée par l'Explorateur, que os.utime ne sait pas modifier. Au mieux : un échec
    laisse la date de conversion, sans faire échouer la conversion."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.SetFileTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), wintypes.LPVOID,
                                     wintypes.LPVOID]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    file_write_attributes, open_existing = 0x100, 3
    handle = kernel32.CreateFileW(str(path), file_write_attributes, 0, None, open_existing, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return
    try:
        intervals = int(timestamp * 10_000_000) + 116_444_736_000_000_000  # centaines de ns depuis 1601
        created = wintypes.FILETIME(intervals & 0xFFFFFFFF, intervals >> 32)
        kernel32.SetFileTime(handle, ctypes.byref(created), None, None)
    finally:
        kernel32.CloseHandle(handle)


def _write_photo(source: Path, target: Path) -> bool:
    """Renvoie False, sans rien écrire, si le JPEG ne peut pas contenir la photo (limites de _JPEG_MAX_*)."""
    if source.suffix.lower() in (".jpg", ".jpeg"):
        shutil.copyfile(source, target)
        return True
    try:
        image = Image.open(source)
    except Image.DecompressionBombError:  # plus de 179 mégapixels : Pillow refuse de la décoder
        return False
    # pillow-heif applique déjà la rotation HEIF et remet l'orientation EXIF à 1 : pas de transpose.
    with image:
        exif = image.info.get("exif") or b""  # la clé peut exister avec la valeur None
        xmp = image.info.get("xmp") or b""
        if max(image.size) > _JPEG_MAX_SIDE or len(exif) > _JPEG_MAX_EXIF:
            return False
        image.convert("RGB").save(
            target, "JPEG", quality=95, exif=exif,
            icc_profile=image.info.get("icc_profile"),  # Display P3 des iPhone : sans lui, couleurs ternes
            # Un XMP trop long (retouches, annotations) est abandonné : la date et le lieu sont dans l'EXIF.
            xmp=xmp if len(xmp) <= _JPEG_MAX_XMP else b"",
        )
    return True


def _write_video(source: Path, target: Path, reencode: bool) -> None:
    if source.suffix.lower() == ".mp4":
        shutil.copyfile(source, target)
        return
    # use_metadata_tags : sans lui, le MP4 perd la date locale et le lieu des clés com.apple.quicktime.*
    common = ["-map_metadata", "0", "-movflags", "+faststart+use_metadata_tags", "-f", "mp4", str(target)]
    if not reencode:
        copy = ["-c", "copy"]
        if _video_codec(source) == "hevc":
            copy += ["-tag:v", "hvc1"]  # sans ce tag, les lecteurs Apple refusent le HEVC en MP4
        codecs = [copy]
    else:
        # Encodeur GPU, puis repli sur le CPU : trop de sessions GPU simultanées, format non géré (10 bits)…
        codecs = [[*encoder, "-c:a", "aac"] for encoder in dict.fromkeys(
            (tuple(video_encoder()), tuple(_SOFTWARE_ENCODER)))]
    for codec_args in codecs:
        for streams in (_ALL_STREAMS, _MEDIA_STREAMS) if reencode else (_ALL_STREAMS,):
            result = _run_ffmpeg(["-i", str(source), *streams, *codec_args, *common], check=False)
            if result.returncode == 0:
                return
    raise RuntimeError(f"ffmpeg a échoué : {result.stderr.strip()[-500:]}")


def video_encoder() -> list[str]:
    """Arguments ffmpeg du premier encodeur matériel qui fonctionne, sinon libx264. Testé une fois."""
    global _encoder
    with _encoder_lock:
        if _encoder is None:
            _encoder = next((args for args in _HARDWARE_ENCODERS if _run_ffmpeg(
                ["-f", "lavfi", "-i", "color=black:s=256x256:d=0.1", *args, "-f", "null", "-"], check=False,
            ).returncode == 0), _SOFTWARE_ENCODER)
        return _encoder


def _video_codec(source: Path) -> str | None:
    result = _run_ffmpeg(["-i", str(source)], check=False)
    match = re.search(r"Video:\s*(\w+)", result.stderr)
    return match.group(1) if match else None


def _run_ffmpeg(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-y", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=NO_WINDOW,
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"ffmpeg a échoué : {result.stderr.strip()[-500:]}")
    return result
