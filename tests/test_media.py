import os
import subprocess
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg
import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from pillow_heif import register_heif_opener

from icloud_albums.convert import convert
from icloud_albums.metadata import read_media
from icloud_albums.models import NO_WINDOW, OTHER, PHOTO, VIDEO, MediaItem

register_heif_opener()


def make_exif(orientation: int = 1) -> bytes:
    exif = Image.Exif()
    exif[274] = orientation
    exif[306] = "2026:08:12 14:00:00"  # DateTime, doit céder le pas à DateTimeOriginal
    exif.get_ifd(0x8769)[36867] = "2026:08:12 14:32:05"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (48.0, 51.0, 23.76)
    gps[3], gps[4] = "W", (2.0, 21.0, 8.0)
    return exif.tobytes()


def make_photo(path: Path, orientation: int = 1) -> Path:
    image = Image.new("RGB", (40, 20), "red")  # paysage
    image.putpixel((0, 0), (0, 0, 255))
    image.save(path, exif=make_exif(orientation))
    return path


def make_video(path: Path, *metadata: str) -> Path:
    args = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=1"]
    if path.suffix == ".mov":
        args += ["-movflags", "use_metadata_tags"]  # écrit les clés com.apple.quicktime.* telles quelles
    for entry in metadata:
        args += ["-metadata", entry]
    subprocess.run(args + [str(path)], check=True, capture_output=True, creationflags=NO_WINDOW)
    return path


def test_read_ignored_file_returns_none(tmp_path):
    assert read_media(tmp_path / "IMG_0001.HEIC.part") is None
    assert read_media(tmp_path / "Thumbs.db") is None


def test_unknown_format_is_kept_with_file_date(tmp_path):
    path = tmp_path / "IMG_0001.DNG"
    path.write_bytes(b"pas une image lisible")
    os.utime(path, (1786530725, 1786530725))
    item = read_media(path)
    assert item.kind == OTHER and item.taken_at == datetime.fromtimestamp(1786530725)
    output = convert(item, tmp_path, "out", False)
    assert output.name == "out.dng" and output.read_bytes() == path.read_bytes()


@pytest.mark.parametrize("name", ["a.jpg", "a.heic"])
def test_read_photo_date_and_gps(tmp_path, name):
    path = tmp_path / name
    make_photo(path)
    item = read_media(path)
    assert item.kind == PHOTO
    assert item.taken_at == datetime(2026, 8, 12, 14, 32, 5)
    assert item.lat == pytest.approx(48.8566, abs=1e-4)
    assert item.lon == pytest.approx(-2.3522, abs=1e-4)  # ouest : négatif


def test_read_photo_with_empty_gps_rationals_has_no_position(tmp_path):
    exif = Image.Exif()
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (IFDRational(0, 0),) * 3
    gps[3], gps[4] = "E", (IFDRational(0, 0),) * 3
    path = tmp_path / "nofix.jpg"
    Image.new("RGB", (4, 4)).save(path, exif=exif.tobytes())
    item = read_media(path)
    assert item.lat is None and item.lon is None


def test_read_corrupt_file_gives_item_without_metadata(tmp_path):
    path = tmp_path / "broken.JPG"
    path.write_bytes(b"pas une image")
    item = read_media(path)
    assert (item.taken_at, item.lat, item.lon) == (None, None, None)


def test_read_video_prefers_local_creationdate(tmp_path):
    path = make_video(
        tmp_path / "v.mov",
        "creation_time=2026-08-12T12:32:05Z",
        "com.apple.quicktime.creationdate=2026-08-12T14:32:05+0200",
        "com.apple.quicktime.location.ISO6709=+48.8566-002.3522+035.000/",
    )
    item = read_media(path)
    assert item.kind == VIDEO
    assert item.taken_at == datetime(2026, 8, 12, 14, 32, 5)
    assert (item.lat, item.lon) == (48.8566, -2.3522)


def test_read_video_falls_back_to_utc_creation_time(tmp_path):
    path = make_video(tmp_path / "v.mp4", "creation_time=2026-08-12T12:32:05Z")
    expected = datetime.fromisoformat("2026-08-12T12:32:05+00:00").astimezone().replace(tzinfo=None)
    assert read_media(path).taken_at == expected


def test_convert_jpeg_is_copied_untouched(tmp_path):
    source = make_photo(tmp_path / "a.jpg")
    taken_at = datetime(2026, 8, 12, 14, 32, 5)
    output = convert(MediaItem(source, PHOTO, taken_at, None, None), tmp_path, "out", False)
    assert output == tmp_path / "out.jpg"
    assert output.read_bytes() == source.read_bytes()
    assert datetime.fromtimestamp(output.stat().st_mtime) == taken_at


def test_convert_heic_keeps_exif_and_orientation(tmp_path):
    source = make_photo(tmp_path / "a.heic", orientation=6)  # à tourner : 40x20 -> 20x40
    output = convert(MediaItem(source, PHOTO, None, None, None), tmp_path, "out", False)
    with Image.open(output) as image:
        assert image.format == "JPEG"
        assert image.size == (20, 40)
        assert image.getexif().get(274, 1) == 1  # pas de double rotation à l'affichage
    assert read_media(output).taken_at == datetime(2026, 8, 12, 14, 32, 5)
    assert read_media(output).lat is not None


def test_convert_png_drops_xmp_too_long_for_jpeg(tmp_path):
    source = tmp_path / "a.png"
    Image.new("RGB", (40, 20)).save(source, exif=make_exif(), xmp=b"<x>" + b"a" * 70000 + b"</x>")
    output = convert(MediaItem(source, PHOTO, None, None, None), tmp_path, "out", False)
    assert output == tmp_path / "out.jpg"
    assert read_media(output).taken_at == datetime(2026, 8, 12, 14, 32, 5)


@pytest.mark.parametrize("size, description", [((10, 70000), ""), ((40, 20), "x" * 70000)])
def test_photo_that_jpeg_cannot_hold_is_kept_as_is(tmp_path, size, description):
    source = tmp_path / "a.png"
    exif = Image.Exif()
    exif[270] = description
    Image.new("RGB", size).save(source, exif=exif.tobytes())
    output = convert(MediaItem(source, PHOTO, None, None, None), tmp_path, "out", False)
    assert output == tmp_path / "out.png"
    assert output.read_bytes() == source.read_bytes()
    assert not list(tmp_path.glob("*.partial*"))


@pytest.mark.parametrize("reencode", [False, True])
def test_convert_mov_to_mp4(tmp_path, reencode):
    source = make_video(tmp_path / "v.mov", "com.apple.quicktime.creationdate=2026-08-12T14:32:05+0200")
    item = read_media(source)
    output = convert(item, tmp_path, "out", reencode)
    assert output == tmp_path / "out.mp4" and output.stat().st_size > 0
    assert read_media(output).kind == VIDEO
    assert read_media(output).taken_at == datetime(2026, 8, 12, 14, 32, 5)  # date locale conservée
    assert not list(tmp_path.glob("*.partial*"))


def test_convert_failure_leaves_no_partial_file(tmp_path):
    source = tmp_path / "broken.mov"
    source.write_bytes(b"pas une video")
    with pytest.raises(Exception):
        convert(MediaItem(source, VIDEO, None, None, None), tmp_path, "out", True)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["broken.mov"]


def test_mov_that_mp4_cannot_hold_is_kept_as_is(tmp_path):
    source = tmp_path / "broken.mov"
    source.write_bytes(b"pas une video")
    output = convert(MediaItem(source, VIDEO, None, None, None), tmp_path, "out", False)
    assert output.name == "out.mov" and output.read_bytes() == source.read_bytes()
    assert not list(tmp_path.glob("*.partial*"))
