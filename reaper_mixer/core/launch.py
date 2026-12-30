"""
Lancement de programmes extérieurs depuis REKA.exe, et dossiers temporaires.

REKA.exe est un exe PyInstaller « onefile » : à chaque lancement il s'extrait
dans %TEMP%/_MEIxxxx, puis supprime ce dossier en se fermant. Un programme
lancé par REKA (Voicemeeter, REAPER, navigateur…) hérite de deux réglages qui
pointent vers ce dossier : le dossier de DLL du processus (SetDllDirectory) et
le PATH. Il peut donc y charger ses DLL (VCRUNTIME140.dll…) à la place de
celles de Windows. S'il reste ouvert après REKA, le dossier est verrouillé :
Windows affichait « Failed to remove temporary directory ».

- external_launch() : à placer autour de tout lancement d'un programme extérieur,
  qui ne voit alors plus rien du dossier temporaire ;
- clean_old_bundles() : supprime les dossiers laissés par d'anciennes sessions.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel, QWidget

log = logging.getLogger(__name__)

BUNDLE_PREFIX = "_MEI"
# Présent dans les dossiers de REKA seulement (d'autres logiciels utilisent aussi _MEIxxxx)
BUNDLE_MARK = Path("assets") / "reka_mark.png"
BUNDLE_MIN_AGE_S = 600.0       # plus récent : peut-être un REKA en train de s'extraire
_QT_VARIABLES = ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH")   # écrites par PyInstaller

_lock = threading.RLock()


def bundle_dir() -> Path | None:
    """Dossier temporaire de l'exe, None en développement."""
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else None


def _inside(path: str, folder: Path) -> bool:
    root = os.path.normcase(os.path.abspath(folder))
    target = os.path.normcase(os.path.abspath(path))
    return target == root or target.startswith(root + os.sep)


def _clean_variables(bundle: Path) -> dict[str, str | None]:
    """Variables d'environnement à changer (None = à retirer) pour un programme extérieur."""
    changes: dict[str, str | None] = {}
    entries = os.environ.get("PATH", "").split(os.pathsep)
    kept = [e for e in entries if not e or not _inside(e, bundle)]
    if kept != entries:
        changes["PATH"] = os.pathsep.join(kept)
    for name in _QT_VARIABLES:
        value = os.environ.get(name)
        if value and _inside(value, bundle):
            changes[name] = None
    return changes


def _apply(values: dict[str, str | None]) -> None:
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _get_dll_directory() -> str:
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    ctypes.WinDLL("kernel32").GetDllDirectoryW(len(buffer), buffer)
    return buffer.value


def _set_dll_directory(path: str | None) -> None:
    import ctypes
    ctypes.WinDLL("kernel32").SetDllDirectoryW(ctypes.c_wchar_p(path))


@contextmanager
def external_launch() -> Iterator[None]:
    """Le temps du bloc, un programme lancé n'hérite pas du dossier temporaire de REKA."""
    bundle = bundle_dir()
    if bundle is None:
        yield
        return
    with _lock:
        changes = _clean_variables(bundle)
        saved = {name: os.environ.get(name) for name in changes}
        dll_directory = _get_dll_directory() if sys.platform == "win32" else ""
        _apply(changes)
        if dll_directory:
            _set_dll_directory(None)
        try:
            yield
        finally:
            if dll_directory:
                _set_dll_directory(dll_directory)
            _apply(saved)


def open_url(url: str | QUrl) -> bool:
    """Ouvre une page ou un dossier (navigateur, explorateur) hors du dossier temporaire."""
    with external_launch():
        return QDesktopServices.openUrl(QUrl(url))


def open_links_outside(widget: QWidget) -> None:
    """Les liens cliquables des textes de `widget` s'ouvrent avec open_url()."""
    labels = [widget] if isinstance(widget, QLabel) else widget.findChildren(QLabel)
    for label in labels:
        if label.openExternalLinks():
            label.setOpenExternalLinks(False)
            label.linkActivated.connect(open_url)


def clean_old_bundles(now: float | None = None) -> int:
    """Supprime les dossiers temporaires laissés par d'anciennes sessions de REKA ;
    renvoie le nombre de dossiers entièrement supprimés."""
    current = bundle_dir()
    if current is None:
        return 0
    now = time.time() if now is None else now
    removed = 0
    for folder in current.parent.glob(f"{BUNDLE_PREFIX}*"):
        try:
            if (folder == current or not (folder / BUNDLE_MARK).is_file()
                    or now - folder.stat().st_mtime < BUNDLE_MIN_AGE_S):
                continue
            # Un REKA encore ouvert garde la DLL de Python verrouillée : Windows refuse
            # de la supprimer, et on ne touche alors à rien d'autre dans son dossier
            for dll in folder.glob("python3*.dll"):
                dll.unlink()
        except OSError:
            continue
        removed += _remove_bundle(folder)
    if removed:
        log.info("%d ancien(s) dossier(s) temporaire(s) de REKA supprimé(s).", removed)
    return removed


def _remove_bundle(folder: Path) -> bool:
    """Supprime un dossier abandonné. La marque part en dernier : si un fichier est
    encore verrouillé, le dossier sera reconnu et terminé une prochaine fois."""
    mark = folder / BUNDLE_MARK
    for entry in folder.iterdir():
        if entry == mark.parent:
            continue
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            try:
                entry.unlink()
            except OSError:
                pass
    if any(entry != mark.parent for entry in folder.iterdir()):
        return False
    shutil.rmtree(folder, ignore_errors=True)
    return not folder.exists()


def clean_old_bundles_later() -> None:
    """clean_old_bundles() en arrière-plan (jusqu'à 100 Mo par dossier)."""

    def run() -> None:
        try:
            clean_old_bundles()
        except Exception:              # un ménage raté ne doit jamais gêner REKA
            log.exception("Ménage des anciens dossiers temporaires")

    threading.Thread(target=run, name="old-bundles", daemon=True).start()
