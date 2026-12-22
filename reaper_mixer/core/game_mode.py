"""
Jeu au premier plan ? REKA passe alors en mode léger (animations coupées,
affichage ralenti) pour laisser le processeur et la carte graphique au jeu. Le
son n'est pas concerné : Voicemeeter, les effets et le Muet synchronisé avec
Discord marchent comme d'habitude.

Windows n'annonce pas « un jeu est lancé » : toutes les deux secondes, on
regarde la fenêtre au premier plan. C'est un jeu si elle couvre tout son écran,
sans cadre (plein écran, ou fenêtré sans bordure), et n'appartient ni au bureau
de Windows, ni à une application connue pour se mettre en plein écran sans être
un jeu (navigateur, lecteur vidéo, présentation…). Un jeu dans une fenêtre
ordinaire n'est donc pas reconnu.

Rien n'est lu ni modifié dans le jeu : seulement la place de sa fenêtre et le
nom de son programme, demandés à Windows.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

CHECK_MS = 2000               # fenêtre au premier plan regardée toutes les 2 s
D3D_FULL_SCREEN = 3           # QUNS_RUNNING_D3D_FULL_SCREEN (SHQueryUserNotificationState)
Rect = tuple[int, int, int, int]        # gauche, haut, droite, bas

# Bureau, barre des tâches, menu Démarrer, vue des tâches (Alt+Tab) : jamais un jeu
SHELL_CLASSES = frozenset(("progman", "workerw", "shell_traywnd", "shell_secondarytraywnd",
                           "xamlexplorerhostislandwindow", "multitaskingviewframe",
                           "foregroundstaging", "windows.ui.core.corewindow"))
# Programmes souvent en plein écran, qui ne sont pas des jeux (sans « .exe »)
NOT_GAMES = frozenset((
    "explorer", "lockapp", "logonui", "searchhost", "startmenuexperiencehost",
    "chrome", "msedge", "firefox", "opera", "opera_gx", "brave", "vivaldi", "zen", "librewolf",
    "vlc", "mpc-hc", "mpc-hc64", "mpc-be64", "mpv", "potplayermini64", "wmplayer",
    "microsoft.media.player", "video.ui", "netflix", "plex", "plex htpc", "kodi", "stremio",
    "discord", "spotify", "deezer", "obs64", "streamlabs obs", "teams", "ms-teams", "zoom",
    "powerpnt", "soffice.bin", "acrobat", "acrord32", "photoshop", "code", "devenv", "windowsterminal",
    "mstsc", "vmware", "virtualboxvm", "reaper", "fl64", "fl", "editor",
    "voicemeeter", "voicemeeterpro", "voicemeeter8", "voicemeeter8x64", "reka", "reka-host"))


@dataclass(frozen=True)
class Foreground:
    """Fenêtre au premier plan, telle que Windows la décrit."""

    window: Rect
    screen: Rect
    program: str = ""         # « eldenring.exe » ; "" si Windows refuse de le dire (anti-triche)
    window_class: str = ""
    framed: bool = False      # barre de titre ou bord redimensionnable
    exclusive: bool = False   # Direct3D en plein écran exclusif, d'après Windows
    own: bool = False         # une fenêtre de REKA


def is_game(front: Foreground | None) -> bool:
    if front is None or front.own or front.window_class.lower() in SHELL_CLASSES:
        return False
    if front.exclusive:
        return True
    if front.framed:
        return False
    program = front.program.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
    if program in NOT_GAMES:
        return False
    left, top, right, bottom = front.window
    screen_left, screen_top, screen_right, screen_bottom = front.screen
    return (screen_right > screen_left and left <= screen_left and top <= screen_top
            and right >= screen_right and bottom >= screen_bottom)


def read_foreground() -> Foreground | None:
    """Fenêtre au premier plan, None s'il n'y en a pas (ou hors de Windows)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    import win32api
    import win32con
    import win32gui
    import win32process

    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return None
    _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
    monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
    program = ""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD))
    handle = kernel32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                program = buffer.value
        finally:
            kernel32.CloseHandle(handle)
    state = ctypes.c_int(0)
    known = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0
    return Foreground(window=tuple(win32gui.GetWindowRect(hwnd)),
                      screen=tuple(win32api.GetMonitorInfo(monitor)["Monitor"]),
                      program=program, window_class=win32gui.GetClassName(hwnd),
                      framed=bool(style & (win32con.WS_THICKFRAME | win32con.WS_DLGFRAME)),
                      exclusive=known and state.value == D3D_FULL_SCREEN, own=pid == os.getpid())


class GameWatcher(QObject):
    """Signale l'arrivée d'un jeu au premier plan, et son départ."""

    changed = Signal(bool)

    def __init__(self, read: Callable[[], Foreground | None] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._read = read or read_foreground
        self._playing = False
        self._failed = False
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.check)

    @property
    def playing(self) -> bool:
        return self._playing

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        """Option coupée : retour immédiat à l'affichage normal."""
        self._timer.stop()
        self._set(False)

    def check(self) -> None:
        try:
            playing = is_game(self._read())
            self._failed = False
        except Exception as exc:          # fenêtre fermée entre deux appels, par exemple
            if not self._failed:
                log.info("Fenêtre au premier plan illisible : %s", exc)
            self._failed, playing = True, False
        self._set(playing)

    def _set(self, playing: bool) -> None:
        if playing != self._playing:
            self._playing = playing
            self.changed.emit(playing)
