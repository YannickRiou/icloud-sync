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
import shlex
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

# Entrée du trousseau lue par icloudpd (constante KEYRING_SYSTEM de son code).
_KEYRING_SERVICE = "pyicloud://icloud-password"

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


def authenticate(config: Config) -> None:
    """Ouvre une console où l'utilisateur saisit le code de vérification à deux facteurs.

    Le mot de passe vient du trousseau ; s'il n'y est pas, icloudpd le demande dans la console.
    """
    command = [
        _icloudpd(), "--auth-only", *_session_args(config),
        "--password-provider", "keyring", "--password-provider", "console", "--mfa-provider", "console",
    ]
    if sys.platform == "win32":
        quoted = " ".join(f'"{part}"' for part in command)
        # `/s /c "..."` : cmd ne retire que les guillemets externes, pas ceux des chemins.
        # `pause` garde la console ouverte jusqu'à l'appui sur une touche.
        script = (
            f"{quoted} && (echo. & echo Connexion réussie.) "
            "|| (echo. & echo La connexion a échoué.) & pause"
        )
        subprocess.Popen(f'cmd /s /c "{script}"', creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif sys.platform == "darwin":
        # Terminal.app exécute la commande dans une nouvelle fenêtre.
        shell_command = shlex.join(command).replace("\\", "\\\\").replace('"', '\\"')
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "{shell_command}"',
                          "-e", 'tell application "Terminal" to activate'])
    else:
        terminal = shutil.which("x-terminal-emulator") or shutil.which("gnome-terminal") or shutil.which("xterm")
        if terminal is None:
            raise FileNotFoundError("Aucun terminal trouvé pour saisir le code de vérification.")
        # `read` garde le terminal ouvert pour lire le résultat.
        subprocess.Popen([terminal, "-e", "sh", "-c", f"{shlex.join(command)}; echo; echo 'Entrée pour fermer'; read _"])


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
        if announced:
            total = int(announced.group(1))
        elif total and any(marker in line for marker in _FILE_DONE_MARKERS):
            done = min(done + 1, total)
            on_progress(done, total)

    if should_stop():
        _kill_tree(process)
        return SYNC_STOPPED
    if process.wait() == 0:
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
