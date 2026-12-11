"""Enveloppe autour de l'outil en ligne de commande `icloudpd`.

Le mot de passe iCloud est conservé dans le Gestionnaire d'identification de
Windows (chiffré, lié au compte Windows), sous l'entrée qu'icloudpd lit avec
`--password-provider keyring`. Il n'est écrit nulle part ailleurs. icloudpd
garde ensuite un cookie de session dans `config.cookie_dir`.
"""

import gzip
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

import keyring
import keyring.errors

from .models import NO_WINDOW, SYNC_AUTH_REQUIRED, SYNC_DONE, SYNC_FAILED, SYNC_STOPPED, Config

# Textes d'icloudpd 1.36 indiquant une session absente, expirée ou à valider.
_AUTH_MARKERS = ("no password was provided", "no longer valid", "two-factor", "2fa")

# Début du texte par lequel icloudpd 1.36 demande le code (ou l'indice d'un appareil pour un SMS).
_CODE_PROMPT = "Please enter two-factor authentication code"

# Entrée du trousseau lue par icloudpd (constante KEYRING_SYSTEM de son code).
_KEYRING_SERVICE = "pyicloud://icloud-password"

# Téléchargement incrémental : icloudpd parcourt la photothèque de la plus récemment ajoutée à la plus
# ancienne et s'arrête après ce nombre de fichiers consécutifs déjà présents.
_UNTIL_FOUND = 100

# Lignes du journal d'icloudpd 1.36 qui servent à suivre l'avancement.
_TOTAL_LINE = re.compile(r"Downloading (\d+) original")
_FILE_DONE_MARKERS = (" Downloaded ", " already exists", " deduplicated")


def _keyring_user(apple_id: str) -> str:
    return apple_id.strip().lower()  # icloudpd met l'identifiant en minuscules


def has_password(apple_id: str) -> bool:
    return bool(apple_id.strip()) and keyring.get_password(_KEYRING_SERVICE, _keyring_user(apple_id)) is not None


def save_password(apple_id: str, password: str) -> None:
    keyring.set_password(_KEYRING_SERVICE, _keyring_user(apple_id), password)


def forget_password(apple_id: str) -> None:
    try:
        keyring.delete_password(_KEYRING_SERVICE, _keyring_user(apple_id))
    except keyring.errors.PasswordDeleteError:
        pass  # déjà absent


def _icloudpd() -> str:
    """Chemin d'icloudpd : celui livré dans l'exécutable, sinon celui installé avec Python."""
    name = "icloudpd.exe" if sys.platform == "win32" else "icloudpd"
    if getattr(sys, "frozen", False):
        # Livré compressé (voir albums_icloud.spec) : sous macOS, PyInstaller modifie tout
        # binaire embarqué tel quel, et icloudpd ne démarre plus. On l'extrait au premier usage.
        # icloudpd est lui aussi un exécutable PyInstaller : sous macOS, le lanceur de l'application
        # définit DYLD_LIBRARY_PATH, et icloudpd chargerait alors le Python de l'application.
        os.environ.pop("DYLD_LIBRARY_PATH", None)
        target = Path(sys._MEIPASS) / name
        if not target.exists():
            with gzip.open(Path(sys._MEIPASS) / "icloudpd.gz") as packed, open(target, "wb") as unpacked:
                shutil.copyfileobj(packed, unpacked)
            target.chmod(0o755)
        return str(target)
    candidate = Path(sys.executable).with_name(name)
    if candidate.exists():
        return str(candidate)
    found = shutil.which("icloudpd")
    if found is None:
        raise FileNotFoundError("icloudpd est introuvable : réinstallez l'application.")
    return found


def _session_args(config: Config) -> list[str]:
    config.cookie_dir.mkdir(parents=True, exist_ok=True)
    return ["--username", config.apple_id, "--cookie-directory", str(config.cookie_dir)]


def authenticate(config: Config, ask_code: Callable[[], str | None], on_log: Callable[[str], None]) -> bool:
    """Ouvre la session iCloud ; `ask_code` fournit le code de vérification, ou None pour annuler.

    Le mot de passe vient du trousseau (enregistré avant l'appel). Retourne True si la session est ouverte.
    """
    command = [
        _icloudpd(), "--auth-only", *_session_args(config),
        "--password-provider", "keyring", "--mfa-provider", "console",
    ]
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
        start_new_session=sys.platform != "win32",
    )
    # Le prompt du code n'est pas terminé par un retour à la ligne : on lit caractère par caractère.
    pending = ""
    while char := process.stdout.read(1):
        if char == "\n":
            on_log(pending.rstrip())
            pending = ""
            continue
        pending += char
        if pending.endswith(": ") and _CODE_PROMPT in pending:
            code = ask_code()
            if code is None:
                _kill_tree(process)
                return False
            process.stdin.write(code + "\n")  # le code n'est jamais journalisé
            process.stdin.flush()
            pending = ""
    if pending:
        on_log(pending.rstrip())
    return process.wait() == 0


def download(
    config: Config,
    on_log: Callable[[str], None],
    on_progress: Callable[[int, int], None],  # (fichiers traités, total annoncé)
    should_stop: Callable[[], bool],
) -> str:
    # Aucune option de suppression (--delete-after-download, --keep-icloud-recent-days,
    # --delete-list) : icloudpd ne fait que lire la photothèque iCloud.
    # Trousseau seul, stdin fermé : si la session a expiré et qu'un code est exigé,
    # icloudpd échoue tout de suite au lieu d'attendre une saisie.
    command = [
        _icloudpd(), *_session_args(config),
        "--directory", str(config.originals_dir),
        "--size", "original", "--skip-live-photos", "--folder-structure", "none",
        "--no-progress-bar", "--password-provider", "keyring",
    ]
    # Seulement après un téléchargement complet : un téléchargement interrompu laisse des trous
    # derrière les fichiers récents déjà présents, que --until-found ne verrait pas.
    incremental = config.download_complete_flag.exists()
    if incremental:
        command += ["--until-found", str(_UNTIL_FOUND)]
    config.download_complete_flag.unlink(missing_ok=True)
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
        start_new_session=sys.platform != "win32",
    )
    auth_required = False
    done = total = 0
    for line in _read_lines(process, should_stop):
        on_log(line)
        auth_required = auth_required or any(marker in line.lower() for marker in _AUTH_MARKERS)
        announced = _TOTAL_LINE.search(line)
        if announced and not incremental:  # en incrémental, le total annoncé n'est pas ce qui sera parcouru
            total = int(announced.group(1))
        elif total and any(marker in line for marker in _FILE_DONE_MARKERS):
            done = min(done + 1, total)
            on_progress(done, total)

    if should_stop():
        _kill_tree(process)
        return SYNC_STOPPED
    if process.wait() == 0:
        config.download_complete_flag.touch()
        return SYNC_DONE
    return SYNC_AUTH_REQUIRED if auth_required else SYNC_FAILED


def _kill_tree(process: subprocess.Popen) -> None:
    """Arrête icloudpd ET son processus enfant.

    Le binaire icloudpd est un lanceur qui démarre le vrai programme dans un second
    processus : `process.kill()` seul laisserait ce dernier télécharger en arrière-plan.
    """
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        os.killpg(process.pid, signal.SIGTERM)  # groupe créé par start_new_session
    process.wait()


def _read_lines(process: subprocess.Popen, should_stop: Callable[[], bool]):
    """Relaie les lignes de sortie ; s'arrête si l'arrêt est demandé."""
    lines: queue.Queue = queue.Queue()

    def pump():
        for line in process.stdout:
            lines.put(line.rstrip())
        lines.put(None)  # fin de sortie

    threading.Thread(target=pump, daemon=True).start()
    while not should_stop():
        try:
            line = lines.get(timeout=0.2)
        except queue.Empty:
            continue
        if line is None:
            return
        yield line
