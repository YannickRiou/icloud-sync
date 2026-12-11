import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings

from .models import NO_WINDOW, PHOTO, SYNC_AUTH_REQUIRED, SYNC_DONE, VIDEO, Config, MediaItem

# Codes de sortie de --sync (0 = succès).
EXIT_FAILED, EXIT_AUTH_REQUIRED, EXIT_NO_SETTINGS = 1, 2, 3


def close_splash() -> None:
    """Ferme l'image de démarrage de l'exécutable Windows (voir albums_icloud.spec)."""
    try:
        import pyi_splash  # n'existe que dans l'exécutable construit avec cet écran
    except ImportError:
        return
    pyi_splash.close()


def main() -> None:
    if sys.argv[1:2] in (["--sync"], ["--autotest"]):
        close_splash()  # pas de fenêtre dans ces deux modes
    if sys.argv[1:2] == ["--sync"]:
        sys.exit(run_headless_sync())
    if sys.argv[1:2] == ["--autotest"]:  # diagnostic de l'exe empaqueté
        sys.exit(autotest(Path(sys.argv[2])))

    from PySide6.QtWidgets import QApplication

    from .gui import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    close_splash()
    sys.exit(app.exec())


def run_headless_sync() -> int:
    """Synchronisation sans fenêtre, avec les réglages enregistrés par la fenêtre."""
    from . import pipeline

    settings = QSettings("AlbumsICloud", "AlbumsICloud")
    apple_id = str(settings.value("apple_id", "") or "").strip()
    folder = str(settings.value("folder", "") or "").strip()
    if not apple_id or not folder:
        _warn("Réglages absents : ouvrez l'application une fois pour les enregistrer.")
        return EXIT_NO_SETTINGS

    config = Config(apple_id, Path(folder), settings.value("reencode", False, type=bool))
    try:
        config.library_dir.mkdir(parents=True, exist_ok=True)
        journal = open(config.library_dir / "_journal.txt", "w", encoding="utf-8", buffering=1)
    except OSError as error:  # ex. disque absent : pas de journal possible
        _warn(f"Photothèque inaccessible : {error}")
        return EXIT_FAILED
    with journal:

        def log(message: str) -> None:
            journal.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {message}\n")

        log("Synchronisation planifiée démarrée.")
        try:
            result = pipeline.run_sync(config, log, lambda done, total, stage: None, lambda: False)
        except Exception:
            log("Erreur inattendue :\n" + traceback.format_exc())
            return EXIT_FAILED
        if result == SYNC_AUTH_REQUIRED:
            log("SESSION ICLOUD EXPIRÉE : ouvrez l'application et cliquez sur « Se connecter à iCloud ».")
            return EXIT_AUTH_REQUIRED
        log("Synchronisation terminée." if result == SYNC_DONE else f"Synchronisation en échec ({result}).")
        return 0 if result == SYNC_DONE else EXIT_FAILED


def _warn(message: str) -> None:
    if sys.stderr:  # absent dans l'exe sans console
        print(message, file=sys.stderr)


def autotest(report: Path) -> int:
    """Vérifie que ffmpeg, pillow-heif, la table des villes et icloudpd sont utilisables ; écrit le bilan dans `report`."""
    import subprocess

    import imageio_ffmpeg
    import pillow_heif
    from PIL import Image

    from . import albums, convert, downloader

    work = Path(tempfile.mkdtemp(prefix="autotest_"))

    def heic() -> str:
        source = work / "a.heic"
        pillow_heif.from_pillow(Image.new("RGB", (64, 64), "red")).save(source)
        return convert.convert(MediaItem(source, PHOTO, None, None, None), work, "photo", False).name

    def mov() -> str:
        source = work / "a.mov"
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1",
             "-c:v", "libx264", str(source)],
            check=True, capture_output=True, creationflags=NO_WINDOW,
        )
        return convert.convert(MediaItem(source, VIDEO, None, None, None), work, "video", False).name

    def geocode() -> str:
        return albums._city_names({(48.14, 11.58)})[(48.14, 11.58)]  # attendu : Munich

    def icloudpd() -> str:
        result = subprocess.run(
            [downloader._icloudpd(), "--version"], capture_output=True, text=True, check=True,
            creationflags=NO_WINDOW,
        )
        return result.stdout.strip()

    def trousseau() -> str:
        import keyring

        return type(keyring.get_keyring()).__name__

    lines, failed = [], False
    for name, check in (("heic->jpg", heic), ("mov->mp4", mov), ("geocodage", geocode), ("icloudpd", icloudpd),
                        ("trousseau", trousseau)):
        try:
            lines.append(f"OK   {name} : {check()}")
        except Exception as error:
            failed = True
            # stderr du sous-processus, quand il y en a un : c'est lui qui explique l'échec
            lines.append(f"FAIL {name} : {error!r} {getattr(error, 'stderr', '') or ''}")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    main()
