"""
Configuration automatique du premier lancement.

Ce module n'a aucune dépendance graphique : l'assistant (ui/autoconfig_wizard.py)
et le démarrage (main.py) s'en servent, et les tests le pilotent avec des faux.

Ce qu'il fait
  - installe ce qui manque : Voicemeeter (l'édition choisie) et VB-CABLE. Les
    installateurs sont téléchargés sur vb-audio.com (adresses relues sur les pages
    officielles, avec des liens connus en secours), leur signature VB-Audio est
    vérifiée, puis ils sont lancés en administrateur (demande UAC de Windows) ;
  - liste les micros et casques Windows, sans les périphériques virtuels ;
  - affecte ces choix à Voicemeeter une fois qu'il tourne : micro → entrée 1,
    casque → sortie du casque (A1), VB-CABLE → sortie du bouton OBS ;
  - renomme les quatre boutons d'envoi (voicemeeter.routing[i].label).

Ce que disent les pages officielles de VB-Audio (relues le 12/12/2026) : lancer
l'installateur en administrateur, puis redémarrer le PC. Elles ne documentent aucune
option d'installation silencieuse.
  - Voicemeeter : son installateur s'ouvre, l'utilisateur clique sur « Install ».
  - VB-CABLE : on lui passe « -i -h » (installer, masqué), options utilisées par des
    projets tiers (winget, scripts) mais PAS documentées par VB-Audio : elles peuvent
    être ignorées, et Windows peut demander de confirmer le pilote. La fenêtre n'est donc
    jamais masquée par REKA : si les options sont ignorées, l'installateur reste visible.
  - Dans les deux cas : redémarrage du PC ensuite.
  - VB-CABLE A+B et C+D n'ont pas de lien de téléchargement direct (boutique).
Jamais testé sous Windows depuis l'environnement de développement de cette fonction :
voir NOUVEAUTES.md pour la liste de ce qui reste à confirmer sur un vrai PC.

Les écritures vers Voicemeeter passent par VoicemeeterController.set_strip_device /
set_bus_device : elles se font après le démarrage des moteurs (voir main.py).
"""

from __future__ import annotations

import contextlib
import fnmatch
import logging
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

log = logging.getLogger(__name__)

STATE_KEY = "autoconfig"          # section de config.json
USER_AGENT = "REKA-autoconfig"
DOWNLOAD_TIMEOUT_S = 30
PAGE_TIMEOUT_S = 15
SIGNATURE_TIMEOUT_S = 60
INSTALL_TIMEOUT_S = 15 * 60       # l'installateur de Voicemeeter attend un clic : on patiente
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024
MAX_EXTRACT_BYTES = 600 * 1024 * 1024
MAX_PAGE_BYTES = 2 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
NO_WINDOW = 0x08000000            # CREATE_NO_WINDOW : pas de console qui clignote
RUNONCE_NAME = "REKA-autoconfig"

# Applications virtuelles de VB-Audio : jamais proposées comme micro ou casque
VIRTUAL_MARKERS = ("voicemeeter", "vb-audio", "vb audio", "virtual cable", "cable input",
                   "cable output", "hi-fi cable")
DRIVER_PREFERENCE = ("wdm", "mme", "ks")      # pilotes essayés, dans l'ordre

MIC_STRIP = 0                     # entrée matérielle 1 de la console : « Microphone »
OBS_ROUTE = 3                     # 4e bouton d'envoi : celui d'OBS (bus A2 par défaut)
MAX_APPLY_ATTEMPTS = 3            # nouveaux essais si un périphérique n'est pas (encore) vu

BUTTON_NAME_MAX = 12
DEFAULT_BUTTON_NAMES = ("Monitor", "Mic Out", "Discord", "Obs")
SIMPLE_BUTTON_NAMES = ("Casque", "Micro", "Discord", "OBS")
BUTTON_HINTS = (
    "Ce que tu entends : ton casque ou tes enceintes.",
    "Ton micro pour les applications (jeux, appels…) : à choisir comme micro dans l'appli.",
    "Un second micro virtuel, par exemple pour Discord.",
    "Ce que capture OBS pour ton stream ou tes vidéos (via VB-CABLE).",
)


class AutoSetupError(Exception):
    """Erreur présentable telle quelle à l'utilisateur."""


class Cancelled(Exception):
    """L'utilisateur a annulé l'installation."""


class ElevationDenied(AutoSetupError):
    """La demande d'autorisation administrateur (UAC) a été refusée."""


# --------------------------------------------------------------------------- #
# Ce qu'il faut installer
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Package:
    key: str
    name: str
    page_url: str                       # page officielle : liens lus ici, ouverte en secours
    link_pattern: str                   # forme d'un lien de téléchargement valable
    fallback_urls: tuple[str, ...]      # liens connus, si la page est illisible
    installer_patterns: tuple[str, ...]  # installateur dans l'archive (minuscules)
    silent_args: str | None = None      # None : l'installateur s'ouvre normalement


_BASE = "https://download.vb-audio.com/Download_CABLE/"

# Liens de secours : ceux des pages officielles au 12/12/2026. Le nom de l'exécutable dans
# l'archive n'a pas pu être inspecté : après les noms attendus, tout « *setup*.exe » de
# l'archive est accepté (son seul contenu est le paquet ; la signature est vérifiée avant).
PACKAGES: dict[str, Package] = {
    "potato": Package(
        "potato", "Voicemeeter Potato", "https://vb-audio.com/Voicemeeter/potato.htm",
        r"Voicemeeter8Setup[^/]*\.(?:zip|exe)$",
        (_BASE + "Voicemeeter8Setup_v3130.zip",),
        ("voicemeeter8setup*.exe", "*setup*.exe")),
    "banana": Package(
        "banana", "Voicemeeter Banana", "https://vb-audio.com/Voicemeeter/banana.htm",
        r"VoicemeeterSetup_v2\d*\.zip$",
        (_BASE + "VoicemeeterSetup_v2130.zip",),
        ("voicemeeterprosetup*.exe", "voicemeetersetup*.exe", "*setup*.exe")),
    "vbcable": Package(
        "vbcable", "VB-CABLE", "https://vb-audio.com/Cable/",
        r"VBCABLE_Driver_Pack\d+\.zip$",
        (_BASE + "VBCABLE_Driver_Pack46.zip", _BASE + "VBCABLE_Driver_Pack43.zip"),
        ("vbcable_setup_x64.exe", "vbcable_setup*.exe"),
        silent_args="-i -h"),
}


def voicemeeter_package(kind: str) -> Package:
    return PACKAGES.get(str(kind).lower(), PACKAGES["potato"])


@dataclass(frozen=True)
class InstallOutcome:
    key: str
    name: str
    ok: bool
    message: str = ""
    reboot: bool = False        # redémarrage du PC nécessaire
    page_url: str = ""          # page officielle, pour installer à la main
    unverified: bool = False    # signature VB-Audio non confirmée : rien n'a été lancé


# --------------------------------------------------------------------------- #
# Détection
# --------------------------------------------------------------------------- #
def voicemeeter_installed(kind: str, configured: str | None = None) -> bool:
    from core.process_manager import installed_voicemeeter_kinds

    try:
        return str(kind).lower() in installed_voicemeeter_kinds(configured)
    except Exception as exc:          # détection seulement : jamais bloquante
        log.warning("Détection de Voicemeeter impossible : %s", exc)
        return False


def vbcable_installed(output_names: Iterable[str] = ()) -> bool:
    """VB-CABLE : son périphérique de sortie est là, ou le programme figure dans
    la liste des programmes installés (le périphérique n'apparaît parfois
    qu'après le redémarrage du PC)."""
    if any("cable input" in name.lower() for name in output_names):
        return True
    return _uninstall_entry_exists(("vb-audio virtual cable", "vb-cable", "vbcable"),
                                   ("vbaudiovac",))


def _uninstall_entry_exists(display_markers: Sequence[str], key_markers: Sequence[str]) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
    except ImportError:
        return False
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                try:
                    sub_name = winreg.EnumKey(root, index)
                except OSError:
                    break
                if any(marker in sub_name.lower() for marker in key_markers):
                    return True
                try:
                    with winreg.OpenKey(root, sub_name) as sub:
                        display = str(winreg.QueryValueEx(sub, "DisplayName")[0]).lower()
                except OSError:
                    continue
                if any(marker in display for marker in display_markers):
                    return True
    return False


# --------------------------------------------------------------------------- #
# Périphériques audio Windows
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Device:
    name: str
    id: str = ""
    default: bool = False       # périphérique par défaut de Windows


@dataclass(frozen=True)
class Devices:
    inputs: tuple[Device, ...] = ()     # micros (capture)
    outputs: tuple[Device, ...] = ()    # casques, enceintes (lecture)
    available: bool = True              # False : liste impossible (pas Windows, pycaw absent)

    def output_names(self) -> list[str]:
        return [device.name for device in self.outputs]


def is_virtual_device(name: str) -> bool:
    lowered = name.lower()
    return any(marker in lowered for marker in VIRTUAL_MARKERS)


def real_devices(devices: Iterable[Device]) -> list[Device]:
    """Micros et casques physiques : sans Voicemeeter ni VB-CABLE."""
    return [device for device in devices if not is_virtual_device(device.name)]


def pick_default(devices: Sequence[Device], remembered: str = "") -> Device | None:
    """Choix proposé d'office : celui déjà retenu, sinon le défaut de Windows, sinon le premier."""
    if remembered:
        for device in devices:
            if device.name == remembered:
                return device
    for device in devices:
        if device.default:
            return device
    return devices[0] if devices else None


def list_devices() -> Devices:
    """Micros et casques actifs, via Core Audio (pycaw). À appeler depuis le thread
    de l'interface : c'est là que COM est initialisé."""
    if sys.platform != "win32":
        return Devices(available=False)
    try:
        from pycaw.constants import DEVICE_STATE, EDataFlow
        from pycaw.utils import AudioUtilities
    except Exception as exc:
        log.warning("Liste des périphériques audio indisponible : %s", exc)
        return Devices(available=False)

    defaults: dict[int, str] = {}
    with contextlib.suppress(Exception):
        enumerator = AudioUtilities.GetDeviceEnumerator()
        for flow in (EDataFlow.eRender, EDataFlow.eCapture):
            with contextlib.suppress(Exception):
                defaults[flow.value] = str(enumerator.GetDefaultAudioEndpoint(flow.value, 0).GetId())

    lists: dict[int, tuple[Device, ...]] = {}
    try:
        for flow in (EDataFlow.eRender, EDataFlow.eCapture):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")      # propriétés illisibles : sans importance
                found = AudioUtilities.GetAllDevices(flow.value, DEVICE_STATE.ACTIVE.value)
            seen: set[str] = set()
            items = []
            for dev in found:
                name = str(dev.FriendlyName or "").strip()
                if not name or name in seen:
                    continue
                seen.add(name)
                items.append(Device(name, str(dev.id), str(dev.id) == defaults.get(flow.value)))
            lists[flow.value] = tuple(items)
    except Exception as exc:
        log.warning("Périphériques audio illisibles : %s", exc)
        return Devices(available=False)
    return Devices(inputs=lists.get(EDataFlow.eCapture.value, ()),
                   outputs=lists.get(EDataFlow.eRender.value, ()))


# --------------------------------------------------------------------------- #
# Téléchargement
# --------------------------------------------------------------------------- #
_LINK = re.compile(r"""https?://download\.vb-audio\.com/[^\s"'<>\\]+""", re.IGNORECASE)


def _version_key(url: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", url.rsplit("/", 1)[-1]))


def _fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=PAGE_TIMEOUT_S,
                                context=ssl.create_default_context()) as reply:
        return reply.read(MAX_PAGE_BYTES).decode("utf-8", errors="ignore")


def resolve_download_urls(pkg: Package, fetch: Callable[[str], str] | None = None) -> list[str]:
    """Liens à essayer, du plus récent au dernier recours : ceux de la page
    officielle (les versions changent), puis ceux connus. Seul le serveur de
    téléchargement de VB-Audio est accepté, en HTTPS."""
    urls: list[str] = []
    try:
        page = (fetch or _fetch_text)(pkg.page_url)
    except Exception as exc:       # hors ligne, page déplacée : les liens connus restent
        log.info("Page %s illisible (%s) : liens connus utilisés.", pkg.page_url, exc)
    else:
        links = {match.group(0).rstrip(".,;)") for match in _LINK.finditer(page)}
        wanted = [url for url in links if re.search(pkg.link_pattern, url, re.IGNORECASE)]
        urls.extend("https://" + url.split("://", 1)[1]
                    for url in sorted(wanted, key=_version_key, reverse=True))
    for url in pkg.fallback_urls:
        if url not in urls:
            urls.append(url)
    return urls


def _check_magic(path: Path) -> None:
    with open(path, "rb") as source:
        head = source.read(2)
    if head not in (b"PK", b"MZ"):
        raise AutoSetupError("Le serveur n'a pas renvoyé un fichier d'installation.")


def download_file(url: str, dest: Path, progress: Callable[[int, int], None] | None = None,
                  cancel: threading.Event | None = None) -> Path:
    """Télécharge `url` dans `dest` (écrit d'abord en « .part »). `progress(reçu, total)`,
    total valant 0 s'il est inconnu."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S,
                                    context=ssl.create_default_context()) as reply, \
                open(part, "wb") as out:
            total = int(reply.headers.get("Content-Length") or 0)
            if total > MAX_DOWNLOAD_BYTES:
                raise AutoSetupError("Le fichier à télécharger est anormalement gros.")
            received = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                chunk = reply.read(CHUNK_BYTES)
                if not chunk:
                    break
                out.write(chunk)
                received += len(chunk)
                if received > MAX_DOWNLOAD_BYTES:
                    raise AutoSetupError("Le fichier à télécharger est anormalement gros.")
                if progress is not None:
                    progress(received, total)
        _check_magic(part)
        os.replace(part, dest)
    except BaseException:
        with contextlib.suppress(OSError):
            part.unlink()
        raise
    return dest


def extract_zip(archive: Path, dest: Path) -> Path:
    """Extrait l'archive dans `dest` ; refuse tout chemin qui en sortirait."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    try:
        with zipfile.ZipFile(archive) as bundle:
            total = 0
            for info in bundle.infolist():
                target = (root / info.filename).resolve()
                if target != root and root not in target.parents:
                    raise AutoSetupError("Archive invalide (chemin suspect).")
                total += info.file_size
                if total > MAX_EXTRACT_BYTES:
                    raise AutoSetupError("Archive anormalement volumineuse.")
            bundle.extractall(root)
    except zipfile.BadZipFile as exc:
        raise AutoSetupError("Archive téléchargée illisible.") from exc
    return root


def find_installer(root: Path, patterns: Sequence[str]) -> Path | None:
    """Premier fichier qui correspond à un des motifs (dans l'ordre), sans tenir
    compte de la casse."""
    files = sorted(path for path in root.rglob("*") if path.is_file())
    for pattern in patterns:
        for path in files:
            if fnmatch.fnmatch(path.name.lower(), pattern.lower()):
                return path
    return None


# --------------------------------------------------------------------------- #
# Signature de l'installateur
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Signature:
    status: str            # « Valid », « NotSigned », « HashMismatch »…, ou « Unavailable »
    signer: str = ""

    @property
    def trusted(self) -> bool:
        return self.status.lower() == "valid" and is_vb_audio_signer(self.signer)


_SUBJECT_FIELD = re.compile(r'(?:^|,)\s*(CN|O)\s*=\s*(?:"([^"]*)"|([^,]*))', re.IGNORECASE)


def is_vb_audio_signer(subject: str) -> bool:
    """Le nom du certificat (champs CN ou O du sujet) commence par « VB-Audio », ou est
    « Vincent Burel » (l'auteur). Une simple mention ailleurs dans le nom ne suffit pas.
    Ces noms sont ceux que VB-Audio utilise à ma connaissance, sans pouvoir le vérifier
    ici : s'ils différaient, l'installation est refusée par prudence et l'utilisateur peut
    la confirmer lui-même (« Installer quand même »)."""
    for match in _SUBJECT_FIELD.finditer(subject or ""):
        value = re.sub(r"[^a-z0-9]", "", (match.group(2) or match.group(3) or "").lower())
        if value.startswith("vbaudio") or value == "vincentburel":
            return True
    return False


def verify_signature(path: Path, run: Callable = subprocess.run) -> Signature:
    """Signature Authenticode de l'installateur, lue par PowerShell."""
    if sys.platform != "win32":
        return Signature("Unavailable")
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:REKA_CHECK_FILE; "
              "Write-Output $s.Status; Write-Output $s.SignerCertificate.Subject")
    env = dict(os.environ, REKA_CHECK_FILE=str(path))
    try:
        done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                   capture_output=True, text=True, timeout=SIGNATURE_TIMEOUT_S, env=env,
                   creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Signature de %s non vérifiable : %s", path.name, exc)
        return Signature("Unavailable")
    lines = [line.strip() for line in (done.stdout or "").splitlines() if line.strip()]
    return Signature(lines[0] if lines else "Unavailable", lines[1] if len(lines) > 1 else "")


# --------------------------------------------------------------------------- #
# Lancement en administrateur
# --------------------------------------------------------------------------- #
def run_elevated(path: Path, args: str = "", *, cwd: Path | None = None, hidden: bool = False,
                 timeout_s: float = INSTALL_TIMEOUT_S,
                 cancel: threading.Event | None = None) -> int:
    """Lance `path` en administrateur (fenêtre UAC) et attend sa fin ; renvoie son code
    de sortie. Annuler arrête d'attendre sans tuer l'installateur : un pilote à
    moitié installé est pire qu'un pilote installé."""
    if sys.platform != "win32":
        raise AutoSetupError("L'installation automatique n'est possible que sous Windows.")
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):       # SHELLEXECUTEINFOW
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
        ]

    see_mask_nocloseprocess = 0x00000040
    error_cancelled = 1223
    wait_object_0 = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = see_mask_nocloseprocess
    info.lpVerb = "runas"
    info.lpFile = str(path)
    info.lpParameters = args or None
    info.lpDirectory = str(cwd or path.parent)
    info.nShow = 0 if hidden else 1          # SW_HIDE / SW_SHOWNORMAL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == error_cancelled:
            raise ElevationDenied("L'autorisation administrateur a été refusée.")
        raise AutoSetupError(f"Impossible de lancer l'installateur (erreur Windows {error}).")
    handle = info.hProcess
    if not handle:
        return 0
    deadline = time.monotonic() + timeout_s
    try:
        while kernel32.WaitForSingleObject(handle, 500) != wait_object_0:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if time.monotonic() > deadline:
                raise AutoSetupError("L'installateur ne se termine pas : il attend peut-être "
                                     "une réponse dans sa fenêtre.")
        code = wintypes.DWORD(0)
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(handle)


# --------------------------------------------------------------------------- #
# Installation
# --------------------------------------------------------------------------- #
Progress = Callable[[str, "int | None"], None]     # (message, pourcentage ou None)


def _obtain_installer(pkg: Package, work_dir: Path, say: Progress,
                      cancel: threading.Event | None) -> Path:
    """Installateur prêt à lancer : déjà extrait dans `work_dir`, sinon téléchargé."""
    folder = work_dir / pkg.key
    if folder.is_dir():
        known = find_installer(folder, pkg.installer_patterns)
        if known is not None:
            return known
    say(f"Recherche du téléchargement de {pkg.name}…", None)
    last_error = "aucun lien disponible"
    for url in resolve_download_urls(pkg):
        name = url.rsplit("/", 1)[-1] or f"{pkg.key}.zip"
        dest = work_dir / name

        def on_progress(received: int, total: int, label=pkg.name) -> None:
            if total > 0:
                say(f"Téléchargement de {label}… {received // (1024 * 1024)} / "
                    f"{max(1, total // (1024 * 1024))} Mo", min(99, received * 100 // total))
            else:
                say(f"Téléchargement de {label}… {received // (1024 * 1024)} Mo", None)

        try:
            download_file(url, dest, on_progress, cancel)
        except Cancelled:
            raise
        except (OSError, AutoSetupError) as exc:        # URLError et HTTPError sont des OSError
            last_error = str(exc) or type(exc).__name__
            log.info("Téléchargement de %s impossible (%s).", url, last_error)
            continue
        if dest.suffix.lower() == ".zip":
            say(f"Préparation de {pkg.name}…", None)
            extract_zip(dest, folder)
            installer = find_installer(folder, pkg.installer_patterns)
        else:
            installer = dest
        if installer is None:
            raise AutoSetupError(f"L'installateur de {pkg.name} est introuvable dans l'archive.")
        return installer
    raise AutoSetupError("Téléchargement impossible : vérifie ta connexion Internet "
                         f"({last_error}).")


def install_package(pkg: Package, work_dir: Path, *, progress: Progress | None = None,
                    cancel: threading.Event | None = None,
                    detect: Callable[[], bool] | None = None,
                    allow_unverified: bool = False) -> InstallOutcome:
    """Télécharge, vérifie puis lance l'installateur de `pkg` en administrateur.

    `detect()` dit si le programme est détecté une fois l'installateur terminé.
    Sans détection mais avec un code de sortie 0, l'installation est comptée réussie :
    le pilote n'apparaît parfois qu'après le redémarrage du PC.
    Lève Cancelled si l'utilisateur annule ; toute autre erreur est dans le résultat."""
    say = progress or (lambda message, percent=None: None)

    def failure(message: str, **extra) -> InstallOutcome:
        return InstallOutcome(pkg.key, pkg.name, False, message, page_url=pkg.page_url, **extra)

    try:
        installer = _obtain_installer(pkg, work_dir, say, cancel)
        say(f"Vérification de {pkg.name}…", None)
        signature = verify_signature(installer)
        if not signature.trusted and not allow_unverified:
            log.warning("Signature de %s non confirmée : %s / %s", installer.name,
                        signature.status, signature.signer or "—")
            return failure("La signature de VB-Audio n'a pas pu être vérifiée : "
                           "rien n'a été lancé par sécurité.", unverified=True)
        say(f"Installation de {pkg.name}… accepte les demandes de Windows et, si une fenêtre "
            "d'installation s'ouvre, clique sur « Install ».", None)
        # Fenêtre jamais masquée : si les options (« -i -h ») sont ignorées par l'installateur,
        # l'utilisateur le voit au lieu de l'attendre sans fin.
        code = run_elevated(installer, pkg.silent_args or "", cwd=installer.parent,
                            hidden=False, cancel=cancel)
    except Cancelled:
        raise
    except ElevationDenied:
        return failure("L'autorisation administrateur a été refusée : "
                       "relance l'installation et accepte la demande de Windows.")
    except AutoSetupError as exc:
        return failure(str(exc))
    except OSError as exc:
        return failure(f"Installation impossible : {exc}")

    if detect is not None and detect():
        return InstallOutcome(pkg.key, pkg.name, True, "Installé.", reboot=True)
    if code == 0:
        return InstallOutcome(pkg.key, pkg.name, True,
                              "Installation lancée : redémarre le PC pour la terminer.",
                              reboot=True)
    return failure(f"L'installation ne s'est pas terminée (code {code}).")


# --------------------------------------------------------------------------- #
# Redémarrage du PC
# --------------------------------------------------------------------------- #
def resume_command() -> str:
    """Ligne de commande qui relance REKA (exe ou script)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{sys.executable}" "{Path(sys.argv[0]).resolve()}"'


def register_resume_after_reboot() -> bool:
    """REKA se relance tout seul à la prochaine ouverture de session (clé RunOnce de
    l'utilisateur, effacée par Windows après usage) : l'assistant reprend là où il en était."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              r"Software\Microsoft\Windows\CurrentVersion\RunOnce") as key:
            winreg.SetValueEx(key, RUNONCE_NAME, 0, winreg.REG_SZ, resume_command())
    except OSError as exc:
        log.warning("Reprise après redémarrage non enregistrée : %s", exc)
        return False
    return True


def reboot_now(delay_s: int = 20) -> bool:
    """Redémarre le PC dans `delay_s` secondes (« shutdown /a » l'annule)."""
    if sys.platform != "win32":
        return False
    try:
        subprocess.run(["shutdown.exe", "/r", "/t", str(int(delay_s)), "/c",
                        "REKA redémarre le PC pour terminer l'installation de Voicemeeter."],
                       check=True, timeout=15, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Redémarrage du PC impossible : %s", exc)
        return False
    return True


# --------------------------------------------------------------------------- #
# Noms des boutons d'envoi
# --------------------------------------------------------------------------- #
def clean_button_name(text: str, fallback: str) -> str:
    """Nom prêt pour un bouton : espaces nettoyés, caractères de contrôle retirés,
    BUTTON_NAME_MAX caractères au plus ; `fallback` si rien ne reste."""
    cleaned = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(text))).strip()
    return cleaned[:BUTTON_NAME_MAX].strip() or fallback


def validate_button_names(names: Sequence[str]) -> str | None:
    """Message d'erreur si deux boutons portent le même nom (sans tenir compte de la casse)."""
    cleaned = [clean_button_name(name, DEFAULT_BUTTON_NAMES[i % len(DEFAULT_BUTTON_NAMES)])
               for i, name in enumerate(names)]
    lowered = [name.casefold() for name in cleaned]
    for index, name in enumerate(lowered):
        if name in lowered[:index]:
            return f"Deux boutons s'appellent « {cleaned[index]} » : donne-leur des noms différents."
    return None


def current_button_names(cfg: dict) -> list[str]:
    routing = cfg.get("voicemeeter", {}).get("routing", [])
    names = []
    for index, default in enumerate(DEFAULT_BUTTON_NAMES):
        route = routing[index] if index < len(routing) and isinstance(routing[index], dict) else {}
        names.append(str(route.get("label") or default))
    return names


def apply_button_names(cfg: dict, names: Sequence[str]) -> list[str]:
    """Renomme les boutons d'envoi (voicemeeter.routing[i].label), sans toucher aux bus.
    Renvoie les noms enregistrés."""
    section = cfg.setdefault("voicemeeter", {})
    routing = section.get("routing")
    if not isinstance(routing, list):
        routing = section["routing"] = [{"label": n, "bus": b} for n, b in
                                        zip(DEFAULT_BUTTON_NAMES, ("A1", "B1", "B2", "A2"))]
    saved = []
    for index, route in enumerate(routing):
        if not isinstance(route, dict) or index >= len(names):
            if isinstance(route, dict):
                saved.append(str(route.get("label", "")))
            continue
        fallback = str(route.get("label") or DEFAULT_BUTTON_NAMES[index % len(DEFAULT_BUTTON_NAMES)])
        route["label"] = clean_button_name(names[index], fallback)
        saved.append(route["label"])
    return saved


# --------------------------------------------------------------------------- #
# État dans la config (cfg["autoconfig"])
# --------------------------------------------------------------------------- #
def settings(cfg: dict) -> dict:
    section = cfg.get(STATE_KEY)
    if not isinstance(section, dict):
        section = cfg[STATE_KEY] = {}
    return section


def begin_first_run(cfg: dict) -> None:
    """Premier lancement : l'assistant reste à faire, même si REKA est fermé avant la fin
    (ou si le PC redémarre pour finir les installations)."""
    settings(cfg)["done"] = False


def settle_existing_install(cfg: dict) -> None:
    """Une config d'avant l'assistant (réglages déjà faits) ne doit pas le rouvrir."""
    section = settings(cfg)
    if section.get("done") is None and cfg.get("setup_done"):
        section["done"] = True


def needs_first_run(cfg: dict) -> bool:
    return settings(cfg).get("done") is False


def finish(cfg: dict, *, skipped: bool = False) -> None:
    section = settings(cfg)
    section["done"] = True
    section["skipped"] = bool(skipped)


def save_choices(cfg: dict, *, mic: str, headphones: str, obs_cable: bool) -> None:
    """Retient les périphériques choisis ; ils sont appliqués au prochain démarrage de
    Voicemeeter (voir has_pending / plan_assignments)."""
    section = settings(cfg)
    section.update(mic=str(mic or ""), headphones=str(headphones or ""),
                   obs_cable=bool(obs_cable), pending=True, attempts=0, applied=[])


def has_pending(cfg: dict) -> bool:
    section = settings(cfg)
    return bool(section.get("pending")) and bool(
        section.get("mic") or section.get("headphones") or section.get("obs_cable"))


def finish_apply(cfg: dict, problems: Sequence[str], applied: Sequence[str] = ()) -> None:
    """Fin d'une tentative d'application : on réessaie au prochain démarrage tant qu'un
    périphérique manque (PC pas encore redémarré…), dans la limite de MAX_APPLY_ATTEMPTS.
    `applied` : rôles branchés cette fois ; ils ne sont pas refaits aux essais suivants,
    pour ne pas défaire ce que l'utilisateur a réglé à la main entre-temps."""
    section = settings(cfg)
    section["applied"] = sorted(set(section.get("applied") or []) | set(applied))
    section["attempts"] = int(section.get("attempts", 0)) + 1
    if not problems or section["attempts"] >= MAX_APPLY_ATTEMPTS:
        section["pending"] = False


# --------------------------------------------------------------------------- #
# Affectation des périphériques dans Voicemeeter
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class DeviceAssignment:
    kind: str                # « strip » (entrée de la console) ou « bus » (sortie A1…)
    target: int | str        # index de la strip dans l'UI, ou nom du bus
    driver: str
    name: str                # nom tel que Voicemeeter le connaît
    role: str                # « micro », « casque », « OBS » : pour le journal et les messages


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def match_endpoint(wanted: str, candidates: Iterable):
    """Périphérique de Voicemeeter (objet avec .name et .driver) qui correspond au nom
    Windows `wanted`. Ordre : nom identique, puis nom tronqué par le pilote MME (31
    caractères), puis nom plus long ; à chaque fois WDM d'abord, puis MME, puis KS."""
    target = _norm(wanted)
    if not target:
        return None
    pool = [c for c in candidates if getattr(c, "driver", "") in DRIVER_PREFERENCE]
    pool.sort(key=lambda c: DRIVER_PREFERENCE.index(c.driver))
    rules = (
        lambda name: name == target,
        lambda name: len(name) >= 20 and target.startswith(name),
        lambda name: len(target) >= 20 and name.startswith(target),
    )
    for rule in rules:
        for candidate in pool:
            if rule(_norm(candidate.name)):
                return candidate
    return None


def match_cable_input(candidates: Iterable):
    """Sortie « CABLE Input » de VB-CABLE, vue par Voicemeeter."""
    pool = [c for c in candidates if getattr(c, "driver", "") in DRIVER_PREFERENCE
            and "cable input" in _norm(c.name)]
    pool.sort(key=lambda c: DRIVER_PREFERENCE.index(c.driver))
    return pool[0] if pool else None


def plan_assignments(cfg: dict, report, hardware_buses: Sequence[str]
                     ) -> tuple[list[DeviceAssignment], list[str]]:
    """Affectations à faire dans Voicemeeter d'après les choix de l'assistant et la
    liste de périphériques de `report` (inputs / outputs). Renvoie (affectations,
    problèmes) : un problème par périphérique introuvable."""
    section = settings(cfg)
    vm_cfg = cfg.get("voicemeeter", {})
    assignments: list[DeviceAssignment] = []
    problems: list[str] = []
    done = set(section.get("applied") or [])      # déjà branchés lors d'un essai précédent

    mic = "" if "micro" in done else str(section.get("mic") or "")
    if mic:
        found = match_endpoint(mic, report.inputs)
        if found is None:
            problems.append(f"Micro « {mic} » introuvable dans Voicemeeter.")
        else:
            assignments.append(DeviceAssignment("strip", MIC_STRIP, found.driver, found.name, "micro"))

    headphone_bus = str(vm_cfg.get("headphone_bus", "A1")).upper()
    headphones = "" if "casque" in done else str(section.get("headphones") or "")
    if headphones and headphone_bus in hardware_buses:
        found = match_endpoint(headphones, report.outputs)
        if found is None:
            problems.append(f"Casque « {headphones} » introuvable dans Voicemeeter.")
        else:
            assignments.append(DeviceAssignment("bus", headphone_bus, found.driver, found.name,
                                                "casque"))

    if section.get("obs_cable") and "OBS" not in done:
        routing = vm_cfg.get("routing", [])
        route = routing[OBS_ROUTE] if OBS_ROUTE < len(routing) and isinstance(routing[OBS_ROUTE],
                                                                               dict) else {}
        obs_bus = str(route.get("bus", "A2")).upper()
        if obs_bus in hardware_buses and obs_bus != headphone_bus:
            found = match_cable_input(report.outputs)
            if found is None:
                problems.append("VB-CABLE (CABLE Input) introuvable dans Voicemeeter : "
                                "redémarre le PC si tu viens de l'installer.")
            else:
                assignments.append(DeviceAssignment("bus", obs_bus, found.driver, found.name,
                                                    "OBS"))
    return assignments, problems
