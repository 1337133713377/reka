"""
REKA — point d'entrée.

Séquence de démarrage :
  1. Lecture de config.json (défauts + copie utilisateur dans %APPDATA%) ;
     au premier lancement, menu de sélection de l'édition de Voicemeeter et
     du moteur d'effets (REAPER, FL Studio, Equalizer APO ou aucun) ; si
     demandé, choix du projet REAPER à ouvrir
  2. Lancement + masquage de Voicemeeter (Potato ou Banana)
  3. Moteur d'effets : REAPER (pont Lua installé, puis lancement + masquage
     sur le projet) ou FL Studio (lancement + masquage) ; Equalizer APO et
     « aucun » n'ont pas de processus à lancer
  4. Login à l'API Remote de Voicemeeter (nouvel essai toutes les 5 s)
  5. REAPER : attente du pont (battement de cœur)
  6. Affichage de la fenêtre principale, sur l'écran choisi : la console
     REKA ou l'écran Pulse (repris de VoiceConnector). La question est posée
     au premier lancement, puis à chaque démarrage si l'option est cochée

Les étapes 2 à 5 sont bloquantes : elles tournent dans un QThread pendant
qu'un écran de chargement reste affiché et réactif.

À la fermeture : sauvegarde de la config, arrêt propre des contrôleurs,
puis arrêt des processus lancés par l'app.

Options :
  --demo            interface avec des moteurs simulés (sans Voicemeeter ni REAPER)
  --host MOTEUR     en démo : moteur d'effets à simuler (reaper, flstudio, apo, none)
  --setup           ouvre le menu de sélection des moteurs avant de démarrer
  --autoconfig      ouvre l'assistant de configuration automatique (installation de
                    Voicemeeter et VB-CABLE, micro et casque, noms des boutons) ; il s'ouvre
                    aussi tout seul au premier lancement, après le menu des moteurs
  --view ÉCRAN      écran principal (console ou pulse), sans poser la question
  --selftest IMAGE  rend la console en démo dans IMAGE puis quitte (vérif de build)
"""

from __future__ import annotations

import argparse
import logging
import os
import platform
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (QLockFile, QObject, QRectF, QThread, Qt, QtMsgType, QTimer, QUrl, Signal,
                            Slot, qInstallMessageHandler)
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QSplashScreen

from core import autosetup, config
from core.app_volume import create_backend
from core.discord_rpc import create_discord_backend
from core.media import create_media_backend
from core.process_manager import (AppNotInstalledError, OtherEditionRunningError, ProcessManager,
                                  ProcessManagerError, StartupAborted,
                                  installed_voicemeeter_kinds, reaper_project)
from core.effects import HOST_NONE, HOST_REAPER, EffectsHost, create_host
from core.listening import ListenController
from core.engine_load import EngineLoadMonitor, create_monitor
from core.updater import UpdateChecker, cleanup_previous, load_build_info
from core.voicemeeter_ctrl import EDITIONS, VoicemeeterController, edition
from ui import interfaces, styles
from ui.main_window import MainWindow, launch_restart

log = logging.getLogger("reaper_mixer")

LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s : %(message)s"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUPS = 3
BRIDGE_PING_TIMEOUT_S = 1.0  # attente d'un battement de cœur du pont
BRIDGE_RETRY_S = 0.5         # pause entre deux attentes
STARTUP_CANCEL_WAIT_MS = 5000
RESTART_WAIT_MS = 45000      # --restart : attente de la fin de l'instance précédente
OLD_EXE_RETRY_MS = 20000     # après une mise à jour : nouvel essai de suppression de l'ancien exe
SHOW_REQUEST_TIMEOUT_MS = 1500  # 2e lancement : demande à l'instance ouverte de s'afficher
CLOSING_WAIT_MS = 20000      # 2e lancement pendant la fermeture de l'instance : on l'attend
WINDOWS_APP_ID = "REKA.Console"


# --------------------------------------------------------------------------- #
# Journalisation et erreurs non gérées
# --------------------------------------------------------------------------- #
def setup_logging() -> Path:
    """Logs dans %APPDATA%/REKA/app.log (rotation 3 × 2 Mo)."""
    log_path = config.app_data_dir() / "app.log"
    formatter = logging.Formatter(LOG_FORMAT)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    file_handler = RotatingFileHandler(
        log_path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # En développement on double dans la console. Dans l'exe --windowed,
    # sys.stderr vaut None : pas de console.
    if sys.stderr is not None:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root.addHandler(console)
    return log_path


def apply_log_level(name: str) -> None:
    level = logging.getLevelName(str(name).upper())
    if not isinstance(level, int):
        log.warning("log_level « %s » invalide, INFO conservé.", name)
        return
    logging.getLogger().setLevel(level)


def install_exception_hooks() -> None:
    """Toute exception non rattrapée (thread principal ou secondaire) finit
    dans app.log au lieu de disparaître silencieusement."""

    def main_hook(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        log.critical("Exception non gérée", exc_info=(exc_type, exc, tb))

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        name = args.thread.name if args.thread else "?"
        log.critical("Exception non gérée dans le thread %s", name,
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = main_hook
    threading.excepthook = thread_hook


def qt_message_handler(mode: QtMsgType, _context, message: str) -> None:
    """Redirige les messages internes de Qt vers le logging Python."""
    level = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }.get(mode, logging.INFO)
    logging.getLogger("qt").log(level, message)


def set_windows_app_id() -> None:
    """Identifiant d'application Windows : la barre des tâches affiche notre
    icône (et pas celle de python.exe en développement)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    except (AttributeError, OSError) as exc:
        log.debug("AppUserModelID non défini : %s", exc)


# --------------------------------------------------------------------------- #
# Écran de chargement
# --------------------------------------------------------------------------- #
class SplashScreen(QSplashScreen):
    """Logo REKA affiché pendant le lancement des moteurs audio."""

    WIDTH, HEIGHT = 540, 310
    LOGO_HEIGHT = 268

    def __init__(self) -> None:
        super().__init__(self._render())
        font = QApplication.font()
        font.setPixelSize(12)
        self.setFont(font)

    def set_status(self, text: str) -> None:
        self.showMessage(text, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                         QColor(styles.TEXT_SECONDARY))

    def mousePressEvent(self, event) -> None:  # noqa: N802 (API Qt)
        # Un clic ferme un QSplashScreen par défaut : on l'ignore, sinon
        # plus rien ne serait visible pendant le démarrage.
        event.accept()

    @classmethod
    def _render(cls) -> QPixmap:
        screen = QApplication.primaryScreen()
        ratio = screen.devicePixelRatio() if screen else 1.0
        pixmap = QPixmap(round(cls.WIDTH * ratio), round(cls.HEIGHT * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(QColor("#0c1013"))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        logo = QPixmap(str(config.resource_path("assets/reka_logo.png")))
        if not logo.isNull():
            logo = logo.scaledToHeight(round(cls.LOGO_HEIGHT * ratio),
                                       Qt.TransformationMode.SmoothTransformation)
            logo.setDevicePixelRatio(ratio)
            width = logo.width() / ratio
            painter.drawPixmap(QRectF((cls.WIDTH - width) / 2, 0, width, cls.LOGO_HEIGHT),
                               logo, QRectF(logo.rect()))
        else:  # ressource manquante : simple titre
            title_font = QApplication.font()
            title_font.setPixelSize(40)
            painter.setFont(title_font)
            painter.setPen(QColor(styles.GREEN_NEON))
            painter.drawText(QRectF(0, 0, cls.WIDTH, cls.LOGO_HEIGHT),
                             Qt.AlignmentFlag.AlignCenter, config.APP_NAME)

        version_font = QApplication.font()
        version_font.setPixelSize(10)
        painter.setFont(version_font)
        painter.setPen(QColor(styles.TEXT_MUTED))
        painter.drawText(QRectF(0, 8, cls.WIDTH - 12, 16),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                         f"v{config.APP_VERSION}")
        painter.drawText(QRectF(12, 8, cls.WIDTH - 24, 16),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         f"par {config.APP_AUTHORS}")
        painter.setPen(QColor(styles.BORDER_COLUMN))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(0.5, 0.5, cls.WIDTH - 1, cls.HEIGHT - 1), 8, 8)
        painter.end()
        return pixmap


# --------------------------------------------------------------------------- #
# Démarrage des moteurs (thread de travail)
# --------------------------------------------------------------------------- #
class StartupTimeout(Exception):
    def __init__(self, what: str, timeout_s: float, hint: str = "") -> None:
        super().__init__(f"Pas de réponse de {what} après {timeout_s:.0f} s.")
        self.hint = hint


class StartupWorker(QThread):
    """Lance Voicemeeter et le moteur d'effets puis attend qu'ils répondent.

    Les contrôleurs sont créés dans le thread principal (affinité Qt) ; ce
    thread n'appelle que leurs méthodes bloquantes de connexion.
    """

    progress = Signal(str)
    failed = Signal(object)  # l'exception
    succeeded = Signal()

    def __init__(self, cfg: dict, processes: ProcessManager,
                 vm: VoicemeeterController, host: EffectsHost,
                 project: str | None = None) -> None:
        super().__init__()
        self._cfg = cfg
        self._processes = processes
        self._vm = vm
        self._host = host
        self._project = project       # None = projet par défaut de la config
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()
        self._processes.abort_startup()

    def run(self) -> None:
        threading.current_thread().name = "startup"
        try:
            self._boot()
        except StartupAborted:
            log.info("Démarrage interrompu.")
        except (ProcessManagerError, StartupTimeout) as exc:
            log.error("Échec du démarrage : %s", exc)  # cas prévus, message explicite
            self.failed.emit(exc)
        except Exception as exc:  # imprévu : trace complète dans le journal
            log.exception("Échec du démarrage")
            self.failed.emit(exc)
        else:
            log.info("Moteurs prêts.")
            self.succeeded.emit()

    def _boot(self) -> None:
        vm_cfg = self._cfg.setdefault("voicemeeter", {})
        reaper_cfg = self._cfg.setdefault("reaper", {})
        host = self._host

        self.progress.emit("Lancement de Voicemeeter…")
        self._processes.start_voicemeeter()

        reused = False
        if host.process_key == "reaper":
            self.progress.emit("Lancement de REAPER…")
            reused = self._processes.start_reaper(prepare=host.prepare_launch, project=self._project)
        elif host.process_key == "flstudio":
            self.progress.emit("Lancement de FL Studio…")
            self._processes.start_flstudio()

        self.progress.emit("Connexion à Voicemeeter…")
        self._retry("l'API Remote de Voicemeeter", self._vm.login,
                    timeout_s=float(vm_cfg.get("login_timeout_s", 30)),
                    interval_s=float(vm_cfg.get("login_retry_s", 5)))

        if host.kind != HOST_REAPER:
            return             # les autres moteurs démarrent avec la fenêtre (thread UI)
        self.progress.emit("Connexion à REAPER…")
        host.start()
        self._retry("REAPER", self._ping_reaper,
                    timeout_s=float(reaper_cfg.get("bridge_timeout_s", 60)),
                    interval_s=BRIDGE_RETRY_S,
                    hint=("Au premier lancement, REAPER peut mettre une minute à analyser "
                          "tes plugins : patiente puis clique sur « Réessayer ». "
                          "Vérifie aussi qu'aucune fenêtre de REAPER (licence, message…) "
                          "n'attend une réponse."))
        if reused:
            self._open_wanted_project()

    def _open_wanted_project(self) -> None:
        """REAPER restait ouvert (session précédente) : il n'a pas reçu le projet
        voulu en argument, on l'ouvre maintenant s'il en a un autre."""
        wanted = reaper_project(self._cfg, self._project)
        current = self._host.project_path
        if wanted is None:
            return

        def same(a: str | Path, b: str | Path) -> bool:
            return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

        if not current or not same(current, wanted):
            log.info("REAPER repris sur « %s » : ouverture du projet voulu (%s).",
                     current or "sans projet", wanted)
            self._host.open_project(wanted)

    def _ping_reaper(self) -> None:
        if not self._host.ping(timeout_s=BRIDGE_PING_TIMEOUT_S):
            raise TimeoutError("le pont REKA ne répond pas encore")

    def _retry(self, what: str, action: Callable[[], object], *,
               timeout_s: float, interval_s: float, hint: str = "") -> None:
        """Répète `action` jusqu'à ce qu'elle réussisse ou que le délai expire."""
        deadline = time.monotonic() + timeout_s
        attempt = 0
        while True:
            attempt += 1
            try:
                action()
                return
            except (StartupAborted, ProcessManagerError):
                raise                      # pas la peine d'insister (autre édition ouverte…)
            except Exception as exc:
                if time.monotonic() + interval_s > deadline:
                    raise StartupTimeout(what, timeout_s, hint) from exc
                log.info("En attente de %s (essai %d) : %s", what, attempt, exc)
            if self._cancel.wait(interval_s):
                raise StartupAborted()


# --------------------------------------------------------------------------- #
# Périphériques choisis dans l'assistant
# --------------------------------------------------------------------------- #
class DeviceAutoApply(QObject):
    """Branche dans Voicemeeter le micro, le casque et VB-CABLE choisis dans l'assistant.

    Voicemeeter donne sa liste de périphériques par devices_changed, émis depuis le thread
    de scrutation : cet objet vit dans le thread principal, donc le signal arrive en file
    et la config n'est jamais écrite depuis le thread de scrutation. Une seule réponse est
    traitée par démarrage ; les périphériques introuvables (VB-CABLE pas encore actif avant
    le redémarrage du PC…) sont retentés aux démarrages suivants (autosetup.finish_apply)."""

    finished = Signal(object)        # liste des problèmes (vide si tout est branché)

    def __init__(self, cfg: dict, vm: VoicemeeterController, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._vm = vm
        self._handled = False

    def start(self) -> bool:
        """Demande la liste des périphériques ; False s'il n'y a rien à appliquer."""
        if not autosetup.has_pending(self._cfg):
            return False
        self._vm.devices_changed.connect(self._on_devices)
        self._vm.request_devices()
        return True

    @Slot(object)
    def _on_devices(self, report) -> None:
        if self._handled:
            return
        self._handled = True
        try:
            self._vm.devices_changed.disconnect(self._on_devices)
        except (RuntimeError, TypeError):
            pass
        assignments, problems = autosetup.plan_assignments(
            self._cfg, report, self._vm.hardware_buses)
        for item in assignments:
            if item.kind == "strip":
                self._vm.set_strip_device(int(item.target), item.driver, item.name)
            else:
                self._vm.set_bus_device(str(item.target), item.driver, item.name)
            log.info("Configuration automatique : %s → %s « %s ».", item.role,
                     item.driver.upper(), item.name)
        for problem in problems:
            log.warning("Configuration automatique : %s", problem)
        autosetup.finish_apply(self._cfg, problems, [item.role for item in assignments])
        save_config_quietly(self._cfg)
        self.finished.emit(problems)


# --------------------------------------------------------------------------- #
# Application
# --------------------------------------------------------------------------- #
class MixerApp:
    """Orchestre démarrage, fenêtre principale et arrêt."""

    def __init__(self, qt_app: QApplication, cfg: dict, log_path: Path) -> None:
        self._qt = qt_app
        self._cfg = cfg
        self._log_path = log_path
        self._processes = ProcessManager(cfg)
        self._vm = VoicemeeterController(cfg)
        self._host = create_host(cfg, self._processes)
        self._listen = ListenController(cfg, self._host)     # écoute au casque (EQ, 3D)
        self._updater = UpdateChecker(cfg, load_build_info())
        self._splash = SplashScreen()
        self._worker: StartupWorker | None = None
        self._window: MainWindow | None = None
        self._autoapply: DeviceAutoApply | None = None
        self._project: str | None = None   # None = projet par défaut
        self._stopped = False

    def start(self) -> None:
        if (self._host.has_projects
                and self._cfg.get("reaper", {}).get("ask_project_on_start", False)):
            self._ask_project()
        self._splash.show()
        self._boot()

    def _ask_project(self) -> None:
        """Choix du projet REAPER avant de lancer les moteurs (option « demander
        à chaque démarrage ») ; Annuler = projet par défaut."""
        from ui.project_dialog import ProjectDialog

        dialog = ProjectDialog(self._cfg, startup=True)
        if dialog.exec():
            self._project = dialog.selected
            save_config_quietly(self._cfg)

    # --------------------------------------------------------------- démarrage
    def _boot(self) -> None:
        self._splash.set_status("Démarrage…")
        self._worker = StartupWorker(self._cfg, self._processes, self._vm, self._host,
                                     project=self._project)
        self._worker.progress.connect(self._splash.set_status)
        self._worker.succeeded.connect(self._on_ready)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_ready(self) -> None:
        try:
            save_config_quietly(self._cfg)  # chemins auto-détectés mémorisés
            self._window = MainWindow(cfg=self._cfg, vm=self._vm,
                                      reaper=self._host, processes=self._processes,
                                      apps=create_backend(self._cfg), updater=self._updater,
                                      media=create_media_backend(self._cfg),
                                      load=create_monitor(self._processes, self._host),
                                      discord=create_discord_backend(self._cfg),
                                      listen=self._listen)
            self._listen.start()      # avant le moteur REKA : ses réglages partent au démarrage
            if self._host.kind != HOST_REAPER:
                self._host.start()    # FL Studio, Equalizer APO : dans le thread UI
        except Exception as exc:
            # Sans fenêtre, l'app tournerait à vide : on prévient et on quitte
            log.exception("Impossible de créer la fenêtre principale")
            self._splash.hide()
            QMessageBox.critical(None, config.APP_NAME,
                                 f"Impossible d'afficher la console :\n{exc}\n\n"
                                 f"Détails dans le journal :\n{self._log_path}")
            self._qt.quit()
            return
        self._window.show()
        self._splash.finish(self._window)
        # À partir d'ici, fermer la fenêtre principale quitte l'application
        self._qt.setQuitOnLastWindowClosed(True)
        self._apply_autoconfig()

    def _apply_autoconfig(self) -> None:
        """Micro, casque et VB-CABLE choisis dans l'assistant, branchés dans Voicemeeter
        (la scrutation tourne depuis la création de la fenêtre)."""
        try:
            self._autoapply = DeviceAutoApply(self._cfg, self._vm, self._window)
            self._autoapply.finished.connect(self._on_autoapply)
            if not self._autoapply.start():
                self._autoapply = None
        except Exception:       # un échec ici ne doit jamais fermer la console
            log.exception("Configuration automatique des périphériques")
            self._autoapply = None

    def _on_autoapply(self, problems: list) -> None:
        if not problems or autosetup.has_pending(self._cfg):
            return                  # tout est branché, ou on réessaiera au prochain démarrage
        QMessageBox.information(
            self._window, config.APP_NAME,
            "Tous les périphériques n'ont pas pu être branchés automatiquement :\n\n"
            + "\n".join(f"• {problem}" for problem in problems)
            + "\n\nChoisis-les à la main dans ⚙ Réglages → Audio, ou relance l'assistant "
              "dans Réglages → Général → « Configuration automatique… ».")

    def _on_failed(self, exc: Exception) -> None:
        self._splash.hide()
        if isinstance(exc, AppNotInstalledError):
            retry = self._ask_missing_app(exc)
        elif isinstance(exc, OtherEditionRunningError):
            retry = self._ask_other_edition(exc)
        else:
            retry = self._ask_retry(exc)
        if retry:
            self._splash.show()
            self._boot()
        else:
            self._qt.quit()

    def _ask_missing_app(self, exc: AppNotInstalledError) -> bool:
        """Popup « application introuvable » : télécharger, localiser ou réessayer."""
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(config.APP_NAME)
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.setText(
            f"<b>{exc.app_name}</b> est introuvable sur ce PC.<br><br>"
            f"Télécharge-le sur <a href='{exc.download_url}'>{exc.download_url}</a>, "
            "installe-le, puis clique sur « Réessayer ».")
        box.setInformativeText(
            f"S'il est déjà installé ailleurs, clique sur « Localiser… » "
            f"et sélectionne {exc.exe_name}.")
        # REAPER / FL Studio absent : un autre moteur d'effets peut convenir
        engines = None
        if exc.config_key in ("reaper", "flstudio"):
            engines = box.addButton("Changer de moteur d'effets…", QMessageBox.ButtonRole.ActionRole)
        # Voicemeeter : une autre édition est peut-être installée (Banana seule…)
        other = None
        if exc.config_key == "voicemeeter":
            current = edition(self._cfg).kind
            others = [kind for kind in installed_voicemeeter_kinds(self._cfg["voicemeeter"].get("path"))
                      if kind != current]
            other = others[0] if others else None
        switch = None
        if other is not None:
            name = EDITIONS[other].label.split(" (")[0]
            box.setInformativeText(f"{name} est installé : REKA peut l'utiliser à la place.")
            switch = box.addButton(f"Utiliser {name}", QMessageBox.ButtonRole.ActionRole)
        download = box.addButton("Télécharger", QMessageBox.ButtonRole.ActionRole)
        locate = box.addButton("Localiser…", QMessageBox.ButtonRole.ActionRole)
        retry = box.addButton("Réessayer", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Quitter", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(switch or download)

        while True:
            box.exec()
            clicked = box.clickedButton()
            if switch is not None and clicked is switch:
                self._switch_edition(other)
                return False
            if engines is not None and clicked is engines:
                if self.choose_engines():
                    self._relaunch("Moteur d'effets enregistré : relance REKA pour l'utiliser.")
                    return False
                continue
            if clicked is download:
                QDesktopServices.openUrl(QUrl(exc.download_url))
                continue  # la popup reste là le temps d'installer
            if clicked is locate:
                path, _ = QFileDialog.getOpenFileName(
                    None, f"Localiser {exc.exe_name}",
                    os.environ.get("ProgramFiles", ""), "Exécutable (*.exe)")
                if not path:
                    continue
                self._cfg.setdefault(exc.config_key, {})["path"] = path
                save_config_quietly(self._cfg)
                log.info("%s localisé manuellement : %s", exc.app_name, path)
                return True
            return clicked is retry

    def _ask_other_edition(self, exc: OtherEditionRunningError) -> bool:
        """Une autre édition de Voicemeeter est ouverte : l'utiliser, ou la fermer
        soi-même puis réessayer."""
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(config.APP_NAME)
        box.setText(str(exc))
        box.setInformativeText(exc.hint)
        switch = None
        if exc.running_kind in EDITIONS:
            name = EDITIONS[exc.running_kind].label.split(" (")[0]
            switch = box.addButton(f"Utiliser {name}", QMessageBox.ButtonRole.ActionRole)
        retry = box.addButton("Réessayer", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Quitter", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(switch or retry)
        box.exec()
        if switch is not None and box.clickedButton() is switch:
            self._switch_edition(exc.running_kind)
            return False
        return box.clickedButton() is retry

    def _switch_edition(self, kind: str) -> None:
        """Passe REKA sur une autre édition de Voicemeeter : config, puis
        redémarrage (les contrôleurs et le projet vierge en dépendent)."""
        log.info("Passage sur l'édition %s de Voicemeeter.", kind)
        self._cfg.setdefault("voicemeeter", {})["kind"] = kind
        save_config_quietly(self._cfg)
        self._relaunch("Édition enregistrée : relance REKA pour l'utiliser.")

    def _relaunch(self, fallback_message: str) -> None:
        if not launch_restart():
            QMessageBox.information(None, config.APP_NAME, fallback_message)

    def choose_engines(self, first_run: bool = False) -> bool:
        """Menu de sélection de l'édition de Voicemeeter et du moteur d'effets.
        True si l'utilisateur a validé (la config est alors enregistrée)."""
        from ui.setup_dialog import SetupDialog

        dialog = SetupDialog(self._cfg, first_run=first_run)
        if not dialog.exec():
            return False
        save_config_quietly(self._cfg)
        return True

    def show_window(self) -> bool:
        """REKA relancée alors qu'elle tourne déjà (cachée près de l'horloge…) :
        on ré-affiche la fenêtre, ou ce qui est à l'écran pendant le démarrage
        (écran de chargement, message d'erreur). False si l'app se ferme."""
        if self._stopped:
            return False
        if self._window is not None:
            self._window.show_from_tray()
            return True
        front = QApplication.activeModalWidget() or (self._splash if self._splash.isVisible() else None)
        if front is not None:
            front.raise_()
            front.activateWindow()
        return True

    def _ask_retry(self, exc: Exception) -> bool:
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(config.APP_NAME)
        box.setText("Le démarrage a échoué.")
        details = [str(exc) or type(exc).__name__]
        hint = getattr(exc, "hint", "")
        if hint:
            details.append(hint)
        details.append(f"Détails dans le journal :\n{self._log_path}")
        box.setInformativeText("\n\n".join(details))
        retry = box.addButton("Réessayer", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Quitter", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(retry)
        box.exec()
        return box.clickedButton() is retry

    # ------------------------------------------------------------------ arrêt
    def shutdown(self) -> None:
        """Appelé une seule fois, sur QApplication.aboutToQuit."""
        if self._stopped:
            return
        self._stopped = True
        log.info("Arrêt en cours…")

        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            if not self._worker.wait(STARTUP_CANCEL_WAIT_MS):
                log.warning("Le thread de démarrage ne s'est pas arrêté à temps.")

        # Ordre important : REAPER se ferme pendant que Voicemeeter (donc le
        # pilote ASIO de l'insert) tourne encore, sinon REAPER afficherait une
        # erreur de carte son en partant.
        _safely(self._host.close, save_project=True)     # sauvegarde du projet REAPER
        _safely(self._listen.close)                       # moteur d'écoute au casque
        _safely(self._vm.release)                         # inserts rendus
        if self._host.process_key:
            _safely(self._processes.stop, self._host.process_key)
        _safely(self._vm.close, shutdown_app=self._processes.will_terminate("voicemeeter"))
        # La fenêtre a écrit son état dans la config (closeEvent)
        _safely(config.save_config, self._cfg)
        _safely(self._processes.shutdown)


def choose_view(cfg: dict, forced: str | None, ask: bool = True) -> str:
    """Écran principal du lancement : --view s'il est donné, sinon la question
    (premier lancement, ou option « Me demander à chaque démarrage »)."""
    ui_cfg = cfg.setdefault("ui", {})
    if forced:
        ui_cfg["view"] = forced
    elif ask and interfaces.should_ask_view(ui_cfg):
        from ui.view_dialog import ViewDialog

        ViewDialog(cfg).exec()
        save_config_quietly(cfg)
    return interfaces.view(ui_cfg)


def run_autoconfig(cfg: dict, first_run: bool) -> bool:
    """Assistant de configuration automatique (avant le démarrage des moteurs).
    False si le PC redémarre pour terminer une installation : REKA doit alors se fermer."""
    from ui.autoconfig_wizard import AutoConfigWizard

    wizard = AutoConfigWizard(cfg, first_run=first_run)
    wizard.exec()
    save_config_quietly(cfg)
    return wizard.outcome != AutoConfigWizard.RESTART


def save_config_quietly(cfg: dict) -> bool:
    """Sauvegarde la config sans jamais interrompre l'application : un fichier
    verrouillé un instant (antivirus, sauvegarde) ne doit pas fermer REKA."""
    try:
        config.save_config(cfg)
        return True
    except OSError as exc:
        log.error("Config non sauvegardée : %s", exc)
        return False


def _safely(func: Callable, *args, **kwargs) -> None:
    """Exécute une étape d'arrêt sans qu'un échec n'empêche les suivantes."""
    try:
        func(*args, **kwargs)
    except Exception:
        log.exception("Erreur pendant l'arrêt (%s)", getattr(func, "__qualname__", func))


# --------------------------------------------------------------------------- #
# Point d'entrée
# --------------------------------------------------------------------------- #
def _instance_name() -> str:
    """Nom du canal local entre deux lancements de REKA (propre à l'utilisateur)."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    return f"{config.APP_NAME}-{user}-show"


def request_show() -> bool:
    """Demande à l'instance déjà ouverte de s'afficher ; True si elle a répondu
    qu'elle s'affiche (False : pas d'instance, ou instance en train de se fermer)."""
    if sys.platform == "win32":
        # Windows ne laisse passer une fenêtre au premier plan que si le
        # processus au premier plan (celui-ci, lancé par l'utilisateur) l'autorise
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
    socket = QLocalSocket()
    socket.connectToServer(_instance_name())
    if not socket.waitForConnected(SHOW_REQUEST_TIMEOUT_MS):
        return False
    socket.write(b"show\n")
    socket.waitForBytesWritten(SHOW_REQUEST_TIMEOUT_MS)
    # La réponse peut déjà être arrivée (tube nommé Windows, lu en arrière-plan
    # pendant l'écriture) : on lit ce qui est là avant d'attendre la suite
    reply = bytes(socket.readAll())
    deadline = time.monotonic() + SHOW_REQUEST_TIMEOUT_MS / 1000
    while b"\n" not in reply and time.monotonic() < deadline:
        socket.waitForReadyRead(100)
        reply += bytes(socket.readAll())
        if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState and not socket.bytesAvailable():
            break
    socket.abort()
    log.info("Instance déjà ouverte : réponse %r", reply)
    return reply.startswith(b"ok")


def listen_for_show_requests(on_show: Callable[[], bool]) -> QLocalServer:
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    name = _instance_name()
    if not server.listen(name):
        QLocalServer.removeServer(name)     # canal resté d'une instance plantée
        if not server.listen(name):
            log.warning("Canal « afficher REKA » indisponible : %s", server.errorString())

    def on_connection() -> None:
        # Toute connexion vaut demande d'affichage (le message n'a pas d'autre sens)
        while server.hasPendingConnections():
            connection = server.nextPendingConnection()
            connection.disconnected.connect(connection.deleteLater)
            connection.write(b"ok\n" if on_show() else b"closing\n")
            connection.flush()
            connection.disconnectFromServer()

    server.newConnection.connect(on_connection)
    return server


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=config.APP_NAME, add_help=False)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--host", choices=("reaper", "reka", "flstudio", "apo", "none"))
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--autoconfig", action="store_true")
    parser.add_argument("--view", choices=tuple(interfaces.VIEWS))
    parser.add_argument("--selftest", metavar="IMAGE")
    parser.add_argument("--restart", action="store_true")  # relance depuis les réglages
    args, _qt_args = parser.parse_known_args(argv[1:])
    return args


def demo_host(cfg: dict, kind: str | None, processes) -> EffectsHost:
    """Moteur d'effets simulé : REAPER par défaut ; les autres sont les vrais
    contrôleurs, branchés sur des données de démo."""
    from core.demo import DemoReaper

    if kind in (None, HOST_REAPER):
        return DemoReaper(cfg)
    cfg.setdefault("effects", {})["host"] = kind
    if kind == "reka":
        from core.reka_host import RekaHostController, demo_launcher
        return RekaHostController(cfg, launcher=demo_launcher(),
                                  chains_file=config.app_data_dir() / "chains-demo.json")
    if kind == "apo":
        demo_dir = config.app_data_dir() / "apo-demo"
        demo_dir.mkdir(parents=True, exist_ok=True)
        cfg.setdefault("apo", {})["config_dir"] = str(demo_dir)
    return create_host(cfg, processes)


def run_demo(app: QApplication, cfg: dict, selftest: str | None, host: str | None = None) -> int:
    """Console avec des moteurs simulés ; avec --selftest, capture puis quitte."""
    from core.app_volume import DemoAppVolumes
    from core.demo import DemoLoad, DemoProcesses, DemoVoicemeeter
    from core.discord_rpc import DemoDiscord, DiscordSettings
    from core.media import DemoMedia

    from core.reka_host import demo_launcher

    vm, processes = DemoVoicemeeter(cfg), DemoProcesses()
    reaper = demo_host(cfg, host, processes)
    load = EngineLoadMonitor(DemoLoad(reaper)) if reaper.kind != HOST_NONE else None
    listen = ListenController(cfg, reaper, launcher=demo_launcher())
    window = MainWindow(cfg=cfg, vm=vm, reaper=reaper, processes=processes, persist=False,
                        apps=DemoAppVolumes(), media=DemoMedia(), load=load,
                        discord=DemoDiscord(DiscordSettings.from_config(cfg)), listen=listen)
    listen.start()
    app.aboutToQuit.connect(listen.close)
    if reaper.kind != HOST_REAPER:
        reaper.start()
    if selftest is None:
        app.setQuitOnLastWindowClosed(True)
        window.show()
        return app.exec()
    return run_selftest(app, cfg, window, vm, reaper, processes, Path(selftest))


def run_selftest(app: QApplication, cfg: dict, window: MainWindow, vm, reaper, processes,
                 image: Path) -> int:
    """Vérifie qu'un build fonctionne : polices, rendu de la console et des
    dialogues. Écrit IMAGE (+ _reglages / _vst) et un rapport IMAGE.txt."""
    from ui.project_dialog import ProjectDialog
    from ui.settings_dialog import SettingsDialog
    from ui.vst_dialog import VstDialog

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)

    report = [f"{config.APP_NAME} {config.APP_VERSION}",
              f"Python {platform.python_version()} — {platform.platform()}",
              f"Plateforme Qt : {app.platformName()}"]
    problems = []
    if styles.DEFAULT_FONT not in QFontDatabase.families():
        problems.append("police Inter non chargée")
    image.parent.mkdir(parents=True, exist_ok=True)
    window.resize(*window.compact_size())   # fenêtre « comme Voicemeeter » par défaut
    window.show()
    pump(1.2)  # quelques niveaux pour remplir les VU
    shots = {image: window}

    settings = SettingsDialog(cfg, processes, reaper, vm, window, persist=False)
    settings.show()
    vst = VstDialog(window.strips[1].strip_name(), reaper, None, [], window)
    vst.show()
    project = ProjectDialog(dict(cfg), current=reaper.project_path, startup=True, parent=window)
    project.show()
    splash = SplashScreen()
    splash.set_status("Lancement de REAPER…")
    splash.show()
    pump(0.4)
    shots[image.with_name(f"{image.stem}_reglages{image.suffix}")] = settings
    shots[image.with_name(f"{image.stem}_vst{image.suffix}")] = vst
    shots[image.with_name(f"{image.stem}_projet{image.suffix}")] = project
    shots[image.with_name(f"{image.stem}_chargement{image.suffix}")] = splash
    def capture(path: Path, widget) -> None:
        if widget.grab().save(str(path)):
            report.append(f"OK  {path.name} ({widget.width()}×{widget.height()})")
        else:
            problems.append(f"capture impossible : {path.name}")

    for path, widget in shots.items():
        capture(path, widget)
    for title, suffix in (("Canaux", "canaux"), ("Interface", "interface_reglages"),
                          ("Apparence", "apparence"),
                          ("Couleurs", "couleurs"), ("À propos", "apropos")):   # autres onglets
        index = next(i for i in range(settings.tabs.count()) if settings.tabs.tabText(i) == title)
        settings.tabs.setCurrentIndex(index)
        pump(0.2)
        capture(image.with_name(f"{image.stem}_{suffix}{image.suffix}"), settings)
    for widget in (settings, vst, project, splash):
        widget.hide()

    # Assistant de configuration automatique : les trois étapes, avec des périphériques simulés
    problems.extend(_selftest_autoconfig(report, pump, capture, image))

    # Volume par application (moteur simulé) : fenêtre « Apps » de la strip Appels
    apps_strip = next((s for s in window.strips if s.apps is not None), None)
    if apps_strip is None:
        problems.append("aucun bouton « Apps » sur les strips virtuelles")
    else:
        window.open_app_mixer(apps_strip.index)
        pump(0.4)
        popup = window._app_mixer
        if popup is None or not popup.rows:
            problems.append("fenêtre « Apps » vide")
        else:
            capture(image.with_name(f"{image.stem}_apps{image.suffix}"), popup)
            popup.close()
            pump(0.1)
    # Charge du moteur d'effets (simulée) : jauges CPU / GPU du Master
    if reaper.kind != HOST_NONE and (window.master.load.isHidden() or not window.master.load.rows()):
        problems.append("jauges CPU / GPU absentes du Master")
    problems.extend(_selftest_app_volume(report))
    problems.extend(_selftest_media(report, window))

    # Mises à jour : infos du build embarquées, fenêtre de mise à jour, accès en ligne
    problems.extend(_selftest_updates(report, window, pump, capture, image))

    # Thème de couleur appliqué à chaud (violet), puis retour au thème d'origine
    ui_cfg = cfg.setdefault("ui", {})
    original = ui_cfg.get("theme", styles.DEFAULT_THEME)
    ui_cfg["theme"] = "violet"
    window.apply_appearance()
    pump(0.4)
    if styles.current_theme() != "violet":
        problems.append("thème de couleur non appliqué")
    capture(image.with_name(f"{image.stem}_theme{image.suffix}"), window)
    ui_cfg["theme"] = original
    window.apply_appearance()

    # Style d'interface appliqué à chaud (Lecteur 2000, canaux en lignes), puis retour
    saved = {key: ui_cfg.get(key) for key in ("interface", "orientation", "density")}
    interfaces.apply_interface(ui_cfg, "retro")
    ui_cfg["orientation"] = interfaces.HORIZONTAL
    window.apply_appearance()
    pump(0.4)
    if styles.INTERFACE.key != "retro" or window.strips[0].orientation() != interfaces.HORIZONTAL:
        problems.append("style d'interface non appliqué")
    capture(image.with_name(f"{image.stem}_interface{image.suffix}"), window)
    for key in interfaces.INTERFACES:       # chaque style se dessine sans erreur
        interfaces.apply_interface(ui_cfg, key)
        window.apply_appearance()
        pump(0.05)
        if window.grab().isNull() or styles.INTERFACE.key != key:
            problems.append(f"style d'interface « {key} » non dessiné")
    for key, value in saved.items():
        if value is None:
            ui_cfg.pop(key, None)
        else:
            ui_cfg[key] = value
    window.apply_appearance()

    # Écran Pulse (repris de VoiceConnector) : patchbay, effets, réglages, puis retour
    original_view = window.view()
    window.set_view(interfaces.PULSE)
    pump(0.6)
    pulse = window.pulse
    if pulse is None or window.views.currentWidget() is not pulse:
        problems.append("écran Pulse non affiché")
    else:
        if len(pulse.patch.rows) != len(window.strips):
            problems.append("patchbay de l'écran Pulse incomplète")
        capture(image.with_name(f"{image.stem}_pulse{image.suffix}"), window)
        for tab in pulse.pages:               # chaque onglet se dessine sans erreur
            pulse.show_tab(tab, remember=False)
            pump(0.05)
            if window.grab().isNull():
                problems.append(f"onglet « {tab} » de l'écran Pulse non dessiné")
    window.set_view(original_view)
    pump(0.1)

    report.extend(f"ERREUR {p}" for p in problems)
    report.append("RÉSULTAT : " + ("ÉCHEC" if problems else "OK"))
    image.with_suffix(".txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    log.info("Auto-test : %s", " | ".join(report))
    return 1 if problems else 0


def _selftest_autoconfig(report: list[str], pump, capture, image: Path) -> list[str]:
    """Assistant de premier lancement : rendu des trois étapes, périphériques virtuels
    filtrés, noms des boutons enregistrés."""
    from ui.autoconfig_wizard import AutoConfigWizard

    fake = autosetup.Devices(
        inputs=(autosetup.Device("Microphone (Blue Yeti)", "in1", True),
                autosetup.Device("Réseau de microphones (Realtek Audio)", "in2"),
                autosetup.Device("CABLE Output (VB-Audio Virtual Cable)", "in3")),
        outputs=(autosetup.Device("Casque (Arctis 7 Game)", "out1", True),
                 autosetup.Device("Haut-parleurs (Realtek Audio)", "out2"),
                 autosetup.Device("CABLE Input (VB-Audio Virtual Cable)", "out3"),
                 autosetup.Device("VoiceMeeter Input (VB-Audio VoiceMeeter VAIO)", "out4")))
    demo_cfg = config.default_config()
    wizard = AutoConfigWizard(demo_cfg, first_run=True, devices=fake,
                              installed=lambda: {"voicemeeter": True, "vbcable": True})
    problems = []
    wizard.show()
    for index, suffix in enumerate(("assistant_1_logiciels", "assistant_2_peripheriques",
                                    "assistant_3_boutons")):
        wizard._go(index)
        pump(0.25)
        if index == 2:
            wizard.name_edits[0].setText("Casque")
            wizard.name_edits[1].setText("Micro")
            pump(0.1)
        capture(image.with_name(f"{image.stem}_{suffix}{image.suffix}"), wizard)
    shown = [wizard.mic_combo.itemText(i) for i in range(wizard.mic_combo.count())] + \
            [wizard.headphone_combo.itemText(i) for i in range(wizard.headphone_combo.count())]
    if any(autosetup.is_virtual_device(text) for text in shown):
        problems.append("assistant : un périphérique virtuel est proposé comme micro ou casque")
    if wizard.mic_combo.currentData() != "Microphone (Blue Yeti)":
        problems.append("assistant : le micro par défaut de Windows n'est pas présélectionné")
    if wizard.headphone_combo.currentData() != "Casque (Arctis 7 Game)":
        problems.append("assistant : le casque par défaut de Windows n'est pas présélectionné")
    wizard.accept()
    saved = autosetup.current_button_names(demo_cfg)
    if saved != ["Casque", "Micro", "Discord", "Obs"]:
        problems.append(f"assistant : noms des boutons non enregistrés ({saved})")
    state = autosetup.settings(demo_cfg)
    if not (state.get("done") is True and state.get("pending") and state.get("obs_cable")):
        problems.append("assistant : choix non enregistrés dans la config")
    report.append("OK  assistant de configuration automatique" if not problems
                  else "ERREUR assistant de configuration automatique")
    return problems


def _selftest_app_volume(report: list[str]) -> list[str]:
    """Sous Windows (exe compris) : le moteur réel du volume par application se charge."""
    if sys.platform != "win32":
        return []
    try:
        from core.app_volume import WindowsAppVolumes
    except Exception as exc:          # module absent de l'exe : vrai problème de build
        return [f"volume par application : {exc}"]
    try:
        backend = WindowsAppVolumes()
        found = [backend.device_name(i) for i in range(3)]
        report.append("OK  volume par application : "
                      f"{sum(1 for name in found if name)} entrée(s) Voicemeeter trouvée(s)")
    except ModuleNotFoundError as exc:
        return [f"volume par application : {exc}"]
    except Exception as exc:          # pas de service audio sur la machine de build
        report.append(f"INFO volume par application : {exc}")
    return []


def _selftest_media(report: list[str], window: MainWindow) -> list[str]:
    """Lecteur du Master (démo) affiché ; sous Windows (exe compris), les modules
    WinRT des contrôles média se chargent et Windows répond."""
    problems = []
    media = window.master.media
    if media.isHidden() or media.info() is None or not media.cover.has_cover():
        problems.append("lecteur de musique absent du Master")
    if sys.platform != "win32":
        return problems
    try:
        from core.media import create_media_backend, probe_media_controls
        import winrt.windows.media.control  # noqa: F401
        import winrt.windows.storage.streams  # noqa: F401
    except Exception as exc:          # module absent de l'exe : vrai problème de build
        return problems + [f"musique en cours : {exc}"]
    if not create_media_backend({}).available:
        problems.append("musique en cours : moteur Windows indisponible")
    try:
        report.append(f"OK  musique en cours : contrôles média de Windows joignables "
                      f"({probe_media_controls()})")
    except Exception as exc:          # pas de session utilisateur sur la machine de build
        report.append(f"INFO musique en cours : {type(exc).__name__}: {exc}")
    return problems


def _selftest_updates(report: list[str], window: MainWindow, pump, capture, image: Path) -> list[str]:
    from core.updater import UpdateInfo, fetch_update, version_url
    from ui.update_dialog import UpdateDialog

    problems = []
    build = load_build_info()
    report.append(f"Build : {build.describe()} — {build.repo} / {build.tag}" if build
                  else "Build : version de développement (pas de build_info.json)")
    if getattr(sys, "frozen", False) and build is None:
        problems.append("build_info.json absent de l'exe")
    fake = UpdateInfo("9.9.9", (build.build if build else 0) + 1, "", "https://example.invalid/REKA.exe",
                      "0" * 64, 1, "Exemple de notes de version", "")
    dialog = UpdateDialog(fake, build, window, self_update=True)
    dialog.show()
    pump(0.3)
    capture(image.with_name(f"{image.stem}_maj{image.suffix}"), dialog)
    dialog.hide()
    url = version_url({}, build)
    if url is not None:               # non bloquant : réseau de la machine de build
        try:
            online = fetch_update(url)
            report.append(f"INFO mise à jour en ligne : {online.describe()}")
        except Exception as exc:
            report.append(f"INFO mise à jour en ligne : {exc}")
    return problems


def main() -> int:
    args = parse_args(sys.argv)
    log_path = setup_logging()
    install_exception_hooks()
    log.info("=== %s %s — Python %s, %s ===", config.APP_NAME, config.APP_VERSION,
             platform.python_version(), platform.platform())

    set_windows_app_id()
    qInstallMessageHandler(qt_message_handler)
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    icon_path = config.resource_path("assets/icon.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    # Pendant le démarrage, fermer une popup ne doit pas quitter l'app
    app.setQuitOnLastWindowClosed(False)

    try:
        cfg = config.load_config()
    except (OSError, ValueError) as exc:
        log.critical("Configuration illisible : %s", exc)
        QMessageBox.critical(None, config.APP_NAME,
                             f"Configuration par défaut illisible :\n{exc}\n\n"
                             "Réinstalle l'application.")
        return 1
    apply_log_level(cfg.get("log_level", "INFO"))
    ui_cfg = cfg.get("ui", {})
    styles.configure(ui_cfg)
    styles.apply_theme(app, float(ui_cfg.get("panel_opacity", 1.0)), ui_cfg.get("theme"))

    if args.demo or args.selftest:
        if args.view:
            cfg.setdefault("ui", {})["view"] = args.view
        return run_demo(app, cfg, args.selftest, args.host)

    # Une seule instance : deux consoles se disputeraient Voicemeeter et REAPER.
    # Après un redémarrage, on laisse à l'ancienne instance le temps de s'arrêter.
    lock = QLockFile(str(config.app_data_dir() / "instance.lock"))
    if not lock.tryLock(RESTART_WAIT_MS if args.restart else 100):
        if request_show():
            return 0              # l'instance ouverte s'est affichée
        # Pas de réponse : elle est sans doute en train de se fermer, on l'attend
        if not lock.tryLock(CLOSING_WAIT_MS):
            QMessageBox.information(None, config.APP_NAME, f"{config.APP_NAME} est déjà ouvert.")
            return 0
    if args.restart:
        cfg = config.load_config()   # relue : l'ancienne instance a pu l'écrire en partant
    # Après une mise à jour : l'ancien exe (encore verrouillé un instant) est supprimé
    if not cleanup_previous():
        QTimer.singleShot(OLD_EXE_RETRY_MS, cleanup_previous)

    # Une config d'avant l'assistant (déjà réglée) ne le rouvre pas toute seule
    autosetup.settle_existing_install(cfg)

    # Premier lancement (ou --setup) : édition de Voicemeeter et moteur d'effets
    if args.setup or not cfg.get("setup_done", False):
        from ui.setup_dialog import SetupDialog

        first_run = not args.setup and not cfg.get("setup_done", False)
        dialog = SetupDialog(cfg, first_run=not args.setup)
        if not dialog.exec():
            lock.unlock()
            return 0
        if first_run:
            autosetup.begin_first_run(cfg)     # reste à faire même si REKA est fermée avant la fin
        save_config_quietly(cfg)

    # Configuration automatique : premier lancement (après le menu des moteurs), ou --autoconfig
    if args.autoconfig or autosetup.needs_first_run(cfg):
        if not run_autoconfig(cfg, first_run=autosetup.needs_first_run(cfg)):
            lock.unlock()
            return 0                  # le PC redémarre : l'assistant reprendra à l'ouverture de session
    choose_view(cfg, args.view, ask=not args.restart)

    mixer = MixerApp(app, cfg, log_path)
    server = listen_for_show_requests(mixer.show_window)
    # Fermeture : plus de réponse aux nouveaux lancements (ils attendront le verrou)
    app.aboutToQuit.connect(server.close)
    app.aboutToQuit.connect(mixer.shutdown)
    mixer.start()
    exit_code = app.exec()

    server.close()
    lock.unlock()
    log.info("=== %s arrêté (code %d) ===", config.APP_NAME, exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
