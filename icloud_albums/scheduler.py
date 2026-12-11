"""Tâche quotidienne du Planificateur Windows qui lance la synchronisation sans fenêtre.

Passe par `schtasks` : la tâche appartient à l'utilisateur courant, sans droits administrateur.
"""

import re
import subprocess
import sys
from pathlib import Path

from .models import NO_WINDOW

TASK_NAME = "Albums iCloud"
_MAX_COMMAND_LENGTH = 261  # limite de /TR dans schtasks


def is_enabled(task_name: str = TASK_NAME) -> bool:
    if sys.platform != "win32":
        return False
    return _schtasks("/Query", "/TN", task_name).returncode == 0


def enable(time_hhmm: str, task_name: str = TASK_NAME) -> None:
    """Crée ou remplace la tâche quotidienne, à l'heure « HH:MM »."""
    if sys.platform != "win32":
        raise RuntimeError("La synchronisation automatique n'est disponible que sous Windows.")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time_hhmm):
        raise RuntimeError(f"Heure invalide : « {time_hhmm} » (attendu HH:MM).")
    command = subprocess.list2cmdline(_sync_command())
    if len(command) > _MAX_COMMAND_LENGTH:
        raise RuntimeError(
            f"Le chemin de l'application est trop long pour le Planificateur de tâches "
            f"({len(command)} caractères, maximum {_MAX_COMMAND_LENGTH}). "
            "Déplacez l'application dans un dossier plus court."
        )
    # Passé en liste : subprocess protège les guillemets de la commande pour schtasks.
    result = _schtasks("/Create", "/TN", task_name, "/TR", command, "/SC", "DAILY", "/ST", time_hhmm, "/F")
    if result.returncode != 0:
        raise RuntimeError(f"Impossible de créer la tâche planifiée : {_message(result)}")
    # Par défaut la tâche ne tourne ni sur batterie ni après une heure manquée (PC éteint) :
    # schtasks ne sait pas régler ces deux points, PowerShell oui.
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"Set-ScheduledTask -TaskName '{task_name}' -Settings (New-ScheduledTaskSettingsSet "
         "-StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries)"],
        capture_output=True, creationflags=NO_WINDOW,
    )


def disable(task_name: str = TASK_NAME) -> None:
    if not is_enabled(task_name):
        return
    result = _schtasks("/Delete", "/TN", task_name, "/F")
    if result.returncode != 0:
        raise RuntimeError(f"Impossible de supprimer la tâche planifiée : {_message(result)}")


def _sync_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--sync"]
    # pythonw.exe : pas de console ; le .pyw fonctionne quel que soit le dossier courant.
    launcher = Path(__file__).resolve().parent.parent / "albums_icloud.pyw"
    return [str(Path(sys.executable).with_name("pythonw.exe")), str(launcher), "--sync"]


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["schtasks", *args], capture_output=True, text=True, encoding="oem", errors="replace",
        creationflags=NO_WINDOW,
    )


def _message(result: subprocess.CompletedProcess) -> str:
    return (result.stderr or result.stdout).strip()
