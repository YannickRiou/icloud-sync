"""Conversion des originaux en JPG / MP4, écrite via un fichier temporaire puis renommée."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import imageio_ffmpeg
from PIL import Image
from pillow_heif import register_heif_opener

from .models import NO_WINDOW, PHOTO, MediaItem

register_heif_opener()


def convert(item: MediaItem, dest_dir: Path, base_name: str, reencode_video: bool) -> Path:
    """Écrit dest_dir/base_name.jpg ou .mp4 et renvoie ce chemin. Lève une exception en cas d'échec."""
    extension = ".jpg" if item.kind == PHOTO else ".mp4"
    final = dest_dir / (base_name + extension)
    temporary = dest_dir / (base_name + ".partial" + extension)
    try:
        if item.kind == PHOTO:
            _write_photo(item.source, temporary)
        else:
            _write_video(item.source, temporary, reencode_video)
        os.replace(temporary, final)
    finally:
        temporary.unlink(missing_ok=True)
    if item.taken_at is not None:
        timestamp = item.taken_at.timestamp()
        os.utime(final, (timestamp, timestamp))
    return final


def _write_photo(source: Path, target: Path) -> None:
    if source.suffix.lower() in (".jpg", ".jpeg"):
        shutil.copyfile(source, target)
        return
    # pillow-heif applique déjà la rotation HEIF et remet l'orientation EXIF à 1 : pas de transpose.
    with Image.open(source) as image:
        image.convert("RGB").save(
            target, "JPEG", quality=95,
            exif=image.info.get("exif") or b"",  # la clé peut exister avec la valeur None icc_profile=image.info.get("icc_profile"),
        )


def _write_video(source: Path, target: Path, reencode: bool) -> None:
    if source.suffix.lower() == ".mp4":
        shutil.copyfile(source, target)
        return
    if reencode:
        codec_args = ["-c:v", "libx264", "-crf", "18", "-c:a", "aac"]
    else:
        codec_args = ["-c", "copy"]
        if _video_codec(source) == "hevc":
            codec_args += ["-tag:v", "hvc1"]  # sans ce tag, les lecteurs Apple refusent le HEVC en MP4
    _run_ffmpeg(["-i", str(source), *codec_args, "-map_metadata", "0", "-movflags", "+faststart",
                 "-f", "mp4", str(target)])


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
