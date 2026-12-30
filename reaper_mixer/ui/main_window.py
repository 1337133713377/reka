"""
Fenêtre principale : strips alignés à gauche, panneau master à droite, et le
câblage entre l'interface et les moteurs (Voicemeeter, REAPER, processus).

Fenêtre « comme Voicemeeter » : taille compacte par défaut (strips + master,
sans grand vide), position et taille mémorisées, réduction possible dans la
zone de notification (icône à côté de l'horloge).

Deux écrans principaux (config ui.view) : la console (strips + master) ou
l'écran « Pulse » repris de VoiceConnector (ui/pulse_view.py : patchbay à câbles,
mixeur, matrice, effets, presets, journal). La console reste construite derrière
Pulse : elle garde l'état des strips et le câblage vers les moteurs, que Pulse
reçoit aussi (_pulse_call). On passe de l'un à l'autre à chaud (set_view).

Aussi : volume par application (bouton « Apps » des strips virtuelles),
mode léger quand un jeu est au premier plan (_on_game), couleurs qui suivent la
musique (ui/cover_theme.py), chaînes d'effets à partager (ui/chain_share.py),
mises à jour (vérification au démarrage puis régulière, pill dans le Master),
Discord (Rich Presence, micro synchronisé avec le Muet d'une strip) et
export / import de toute la config dans un fichier .reka.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QProcess, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QGraphicsOpacityEffect, QHBoxLayout,
                               QLabel, QMainWindow, QMenu, QMessageBox, QStackedWidget,
                               QSystemTrayIcon, QWidget)
from shiboken6 import delete as delete_now
from shiboken6 import isValid

from core import backup, config, listening
from core.app_volume import AppVolumeBackend, NullAppVolumes
from core.cover_art import CoverFinder
from core.discord_rpc import (TOKEN_KEYS, DiscordBackend, DiscordSettings, DiscordStatus, MuteLink,
                              Presence, mute_direction, presence_from_config, shown_song, shows_music)
from core.effects import HOST_APO, HOST_NONE, HOST_REAPER, HOST_REKA
from core.engine_load import EngineLoadMonitor
from core.game_mode import GameWatcher
from core.launch import external_launch
from core.media import MediaBackend, MediaInfo, NullMedia
from core.process_manager import installed_voicemeeter_kinds, is_blank_project, reaper_project
from core.updater import UpdateChecker, UpdateInfo
from core.voicemeeter_ctrl import DEFAULT_ROUTING, MixerLevels, MixerParams
from ui import decor, interfaces, styles
from ui.app_mixer import AppMixerPopup
from ui.chain_share import ChainSharing
from ui.cover_theme import CoverTheme
from ui.fx_label_dialog import FxLabelDialog
from ui.fx_pill import format_cost
from ui.master_widget import MasterWidget
from ui.project_dialog import ProjectDialog
from ui.pulse_view import PulseView
from ui.settings_dialog import SettingsDialog
from ui.strip_widget import StripWidget
from ui.update_dialog import UpdateDialog
from ui.vst_dialog import VstDialog

log = logging.getLogger(__name__)

STRIP_GAP = 12
FOCUS_PLUGIN_DELAY_MS = 400
TOAST_MS = 4500
COMPACT_HEIGHT = 860          # hauteur de la fenêtre compacte (comme Voicemeeter)
PULSE_SIZE = (1440, 900)      # taille conseillée de l'écran Pulse
PULSE_MIN_SIZE = (1100, 700)
MIN_HEIGHT = 680
TITLE_BAR_ALLOWANCE = 40      # barre de titre Windows (le cadre n'est connu qu'une fois affiché)
# Augmenté quand la disposition des strips change (0.4 : Intellipan) : la
# taille mémorisée, prévue pour l'ancienne disposition, est alors ignorée.
LAYOUT_VERSION = 2
DEFAULT_DARKNESS = 0.45       # assombrissement de l'image d'arrière-plan
DEFAULT_PANEL_OPACITY = 1.0
APP_COUNT_MS = 2000           # nombre d'applications affiché sur les boutons « Apps »
ENGINE_STATE_MS = 2000        # état des boutons Voicemeeter / REAPER (fenêtre affichée ?)
ENGINE_NAMES = {"voicemeeter": "Voicemeeter", "reaper": "REAPER"}
MEDIA_RESYNC_MS = 1500        # lecture / pause : état relu si l'application n'a pas réagi
MEASURE_WINDOW_MS = 2500      # mesure d'un plugin : durée de chaque relevé (avec, puis sans)
MEASURE_SETTLE_MS = 500       # … et pause après sa désactivation
UPDATE_FIRST_CHECK_MS = 8000  # première vérification des mises à jour après l'ouverture
DEFAULT_UPDATE_HOURS = 6
LIGHT_DISPLAY_S = 0.2         # mode léger (jeu au premier plan) : niveaux redessinés 5 fois/s
LIGHT_SLOWDOWN = 5            # … et relevés d'affichage 5 fois plus espacés
EXPORT_SAVE_MS = 1200         # export : le temps que REAPER enregistre son projet


def background_image_path(cfg: dict) -> Path | None:
    """Image d'arrière-plan choisie (copiée dans %APPDATA%/REKA), ou None."""
    path = config.resolve_path(cfg.get("ui", {}).get("background_image"), base=config.app_data_dir())
    return path if path is not None and path.is_file() else None


def restart_command() -> tuple[str, list[str]]:
    """Commande qui relance REKA (exe ou script), avec --restart pour attendre
    que l'instance actuelle ait fini de s'arrêter."""
    if getattr(sys, "frozen", False):
        return sys.executable, ["--restart"]
    return sys.executable, [str(Path(sys.argv[0]).resolve()), "--restart"]


def launch_restart() -> bool:
    """Lance la nouvelle instance de REKA (détachée) ; l'appelant quitte ensuite."""
    program, args = restart_command()
    # Exe PyInstaller « onefile » : sans cette variable, la nouvelle instance
    # se croirait un sous-processus de celle-ci et réutiliserait son dossier
    # temporaire, supprimé dès que cette instance se ferme.
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    with external_launch():
        result = QProcess.startDetached(program, args)
    # PySide6 renvoie (succès, pid) ; d'autres versions un simple booléen
    started = result[0] if isinstance(result, tuple) else bool(result)
    if not started:
        log.error("Impossible de relancer REKA : %s %s", program, " ".join(args))
        return False
    log.info("Redémarrage de REKA : %s %s", program, " ".join(args))
    return True


def running_config(cfg: dict, vm) -> dict:
    """La config vue par la session en cours : l'édition de Voicemeeter qui
    tourne, même si une autre a été choisie pour le prochain démarrage (le
    projet vierge doit correspondre aux canaux réellement câblés). Les autres
    sections sont partagées : ce qui y est écrit va dans la vraie config."""
    kind = getattr(getattr(vm, "edition", None), "kind", None)
    if not kind or cfg.get("voicemeeter", {}).get("kind") == kind:
        return cfg
    return {**cfg, "voicemeeter": {**cfg.get("voicemeeter", {}), "kind": kind}}


class Background(QWidget):
    """Arrière-plan : image personnalisée (cadrée pour remplir, assombrie), ou
    noir profond avec un halo radial vert très sombre au centre-droit."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image: QPixmap | None = None
        self._scaled: QPixmap | None = None
        self._darkness = DEFAULT_DARKNESS

    def set_image(self, path: Path | None, darkness: float) -> None:
        pixmap = QPixmap(str(path)) if path is not None else None
        self._image = pixmap if pixmap is not None and not pixmap.isNull() else None
        self._darkness = max(0.0, min(0.95, darkness))
        self._scaled = None
        self.update()

    @property
    def has_image(self) -> bool:
        return self._image is not None

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._scaled = None
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(styles.BG_WINDOW))
        w, h = self.width(), self.height()
        if self._image is not None:
            if self._scaled is None:
                self._scaled = self._image.scaled(
                    self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((w - self._scaled.width()) // 2, (h - self._scaled.height()) // 2,
                         self._scaled)
            p.fillRect(self.rect(), styles.color(styles.BG_BLACK, self._darkness))
            return
        decor.paint_background(p, w, h)


class Toast(QLabel):
    """Message discret en bas de la fenêtre, qui s'efface tout seul."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.refresh_style()
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(400)
        self._fade.finished.connect(self._after_fade)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._animate(0.0))
        self.hide()

    def refresh_style(self) -> None:
        self.setStyleSheet(
            f"background: {styles.BG_COLUMN}; border: 1px solid {styles.GREEN_DIM};"
            f"border-radius: {styles.rad(10):g}px; padding: 8px 14px; color: {styles.TEXT_PRIMARY};")

    mirror = None          # appelé avec chaque message (journal de l'écran Pulse)

    def show_message(self, text: str) -> None:
        if callable(self.mirror):
            try:
                self.mirror(text)
            except Exception:
                log.exception("Message non recopié dans le journal")
        self.setText(text)
        width = min(560, self.parentWidget().width() - 40)
        self.setFixedWidth(width)
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 24)
        self.raise_()
        self.show()
        self._animate(1.0)
        self._timer.start(TOAST_MS)

    def _animate(self, target: float) -> None:
        if not styles.animations():               # animations réduites : sans fondu
            self._effect.setOpacity(target)
            self._after_fade()
            return
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(target)
        self._fade.start()

    def _after_fade(self) -> None:
        if self._effect.opacity() <= 0.01:
            self.hide()


class MainWindow(QMainWindow):
    def __init__(self, cfg: dict, vm, reaper, processes, persist: bool = True,
                 apps: AppVolumeBackend | None = None, updater: UpdateChecker | None = None,
                 media: MediaBackend | None = None, load: EngineLoadMonitor | None = None,
                 discord: DiscordBackend | None = None, listen=None,
                 games: GameWatcher | None = None, covers: CoverFinder | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._listen = listen            # écoute au casque (core/listening.ListenController)
        self._discord = discord or DiscordBackend()     # sans moteur : Discord désactivé
        self._mute_link = MuteLink(mute_direction(cfg))
        self._discord_mute: bool | None = None          # micro de Discord, s'il est synchronisé
        self._started_at = int(time.time())
        self._covers = covers            # pochettes du profil Discord (None : logo de REKA seul)
        if covers is not None:
            covers.found.connect(self._show_presence)
        self._keep_state = False         # config importée : l'état de la console n'y est plus écrit
        self._load = load                # charge CPU / GPU du moteur d'effets (None : pas mesurée)
        self._fx_costs: dict[str, float] = {}   # charge mesurée par plugin (% d'un cœur)
        self._measuring = False
        self._restore_measured = None    # réactive le plugin désactivé le temps d'une mesure
        self._persist = persist          # False en mode démo : la config n'est pas touchée
        self._vm = vm
        self._reaper = reaper
        self._processes = processes
        self._apps = apps or NullAppVolumes()
        self._media = media or NullMedia()
        self._cover_theme = CoverTheme(self)       # couleurs de la pochette (option)
        self._games = games or GameWatcher(parent=self)     # jeu au premier plan : mode léger
        self._drawn_at: dict[str, float] = {}      # mode léger : dernier dessin des niveaux
        self._updater = updater
        self._update: UpdateInfo | None = None
        self._app_mixer: AppMixerPopup | None = None
        self._params: MixerParams | None = None
        self._vm_ok = True
        self._reaper_ok = reaper.is_connected
        self._device_warned = False
        self._tray_hint_shown = False
        self._tracks: list = reaper.strip_tracks   # piste REAPER de chaque strip (ou None)

        ui_cfg = cfg.setdefault("ui", {})
        self.setWindowTitle(config.APP_NAME)

        self.background = Background()
        # Écran principal : la console, ou l'écran Pulse posé par-dessus (set_view)
        self.views = QStackedWidget()
        self.views.addWidget(self.background)
        self.setCentralWidget(self.views)
        self.pulse = None                 # ui.pulse_view.PulseView, construit à la demande
        self._view = interfaces.CONSOLE
        layout = QHBoxLayout(self.background)
        layout.setContentsMargins(12, 12, 14, 12)
        layout.setSpacing(STRIP_GAP)
        # Strips : en colonnes côte à côte (console) ou en lignes empilées (rack)
        self.strip_box = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.strip_box.setSpacing(STRIP_GAP)
        layout.addLayout(self.strip_box, 1)

        routing = cfg.get("voicemeeter", {}).get("routing", DEFAULT_ROUTING)
        labels = [route.get("label", route.get("bus", "?")) for route in routing]
        names = list(ui_cfg.get("strip_names", []))
        sends = bool(getattr(vm, "supports_sends", True))
        pad_modes = list(ui_cfg.get("pad_modes", []))
        self.strips: list[StripWidget] = []
        for index in range(vm.strip_count):
            name = names[index] if index < len(names) else f"Strip {index + 1}"
            virtual = vm.virtual_input(index)
            strip = StripWidget(index, name, labels, sends_adjustable=sends,
                                pad_modes=vm.pad_modes(index), physical=vm.is_physical(index),
                                pad_mode=pad_modes[index] if index < len(pad_modes) else None,
                                apps_button=self._apps.available and virtual is not None)
            self._wire_strip(strip)
            self.strip_box.addWidget(strip)
            self.strips.append(strip)
        self.strip_box.addStretch(1)

        self.master = MasterWidget()
        self.master.headphoneChanged.connect(vm.set_headphone_gain)
        self.master.settingsRequested.connect(self.open_settings)
        self.master.pulseRequested.connect(lambda: self.set_view(interfaces.PULSE))
        self.master.projectRequested.connect(self._on_project_button)
        self.master.minimizeRequested.connect(self.minimize)
        self.master.updateRequested.connect(self.open_update)
        self.master.engineRequested.connect(self.toggle_engine_window)
        self.master.listenToggled.connect(self.toggle_listen)
        self.show_listen()
        # Musique en cours (contrôles média de Windows)
        self.master.media.previousRequested.connect(self._media.previous)
        self.master.media.nextRequested.connect(self._media.next)
        self.master.media.playPauseRequested.connect(self._on_media_play)
        self._media.changed.connect(self._on_media)
        self._cover_theme.changed.connect(self.apply_appearance)
        self._games.changed.connect(self._on_game)
        # REAPER seulement s'il applique les effets (FL Studio / APO : bouton Projet)
        self.master.set_engines([(key, ENGINE_NAMES[key]) for key in ("voicemeeter", "reaper")
                                 if key == "voicemeeter" or reaper.kind == HOST_REAPER])
        layout.addWidget(self.master)

        self.toast = Toast(self.views)
        self._tray = self._make_tray()
        self._orientation = self._density = None   # disposition appliquée par apply_appearance
        self.apply_appearance()
        self._restore_geometry()

        # Moteurs → interface
        vm.params_changed.connect(self._on_params)
        vm.levels_changed.connect(self._on_levels)
        vm.connection_changed.connect(self._on_vm_connection)
        reaper.tracks_changed.connect(self._on_tracks)
        reaper.connection_changed.connect(self._on_reaper_connection)
        reaper.device_changed.connect(self._on_device)
        reaper.project_changed.connect(self._on_project)
        reaper.command_failed.connect(self.toast.show_message)
        reaper.spectrum_changed.connect(self._on_spectrum)
        self._chains = ChainSharing(self, reaper)      # effets d'une entrée dans un fichier .rekafx
        for strip in self.strips:
            self._configure_fx(strip.index, strip)
        if load is not None:
            load.changed.connect(self._on_load)

        self._refresh_status()
        self._on_tracks(self._tracks)
        self._on_project(reaper.project_path)
        if reaper.device is not None:
            self._on_device(reaper.device)
        if interfaces.view(ui_cfg) == interfaces.PULSE:
            # Taille mémorisée pour Pulse : gardée ; sinon celle conseillée pour Pulse
            self._show_view(interfaces.PULSE,
                            resize=ui_cfg.get("geometry_view") != interfaces.PULSE)

        # Démarrage : état sauvegardé, noms des strips dans Voicemeeter, scrutation
        state = cfg.get("state") or {}
        if state.get("strips"):
            vm.apply_state(state)
        for strip in self.strips:
            vm.set_label(strip.index, strip.strip_name())
        vm.start_polling()

        # Discord : Rich Presence et micro synchronisé
        self._discord.muteChanged.connect(self._on_discord_mute)
        self._discord.statusChanged.connect(self._on_discord_status)
        self._discord.tokensChanged.connect(self._on_discord_tokens)
        self._show_presence()
        self._discord.start()

        # Volume par application : nombre d'applications sur chaque bouton « Apps »
        self._app_timer = QTimer(self)
        self._app_timer.setInterval(APP_COUNT_MS)
        self._app_timer.timeout.connect(self.refresh_app_counts)
        if any(strip.apps is not None for strip in self.strips):
            self._app_timer.start()
            QTimer.singleShot(0, self.refresh_app_counts)

        # Fenêtres de Voicemeeter / REAPER affichées (bouton du Master, réglages)
        self._engine_timer = QTimer(self)
        self._engine_timer.setInterval(ENGINE_STATE_MS)
        self._engine_timer.timeout.connect(self.refresh_engine_buttons)
        self._engine_timer.start()
        self.refresh_engine_buttons()

        # Mises à jour : au démarrage (option), puis régulièrement
        self._update_timer = QTimer(self)
        if updater is not None:
            updater.available.connect(self._on_update_available)
            hours = float(cfg.get("update", {}).get("interval_hours", DEFAULT_UPDATE_HOURS) or 0)
            if cfg.get("update", {}).get("check_on_start", True) and updater.enabled:
                QTimer.singleShot(UPDATE_FIRST_CHECK_MS, updater.check)
                if hours > 0:
                    self._update_timer.setInterval(int(hours * 3600 * 1000))
                    self._update_timer.timeout.connect(updater.check)
                    self._update_timer.start()
            if updater.latest is not None:
                self._on_update_available(updater.latest)

    # ---------------------------------------------------------- câblage
    def _wire_strip(self, strip: StripWidget) -> None:
        vm, reaper = self._vm, self._reaper
        strip.gainChanged.connect(vm.set_gain)
        strip.muteToggled.connect(vm.set_mute)
        strip.routeToggled.connect(vm.set_route)
        strip.sendChanged.connect(vm.set_send)
        strip.padMoved.connect(vm.set_pad)
        strip.padModeChanged.connect(self._on_pad_mode)
        strip.appsRequested.connect(self.open_app_mixer)
        strip.renamed.connect(self._on_renamed)
        strip.routeRenamed.connect(self._on_route_renamed)
        strip.chainToggled.connect(reaper.set_chain_enabled)
        strip.fxAddRequested.connect(self.add_effect)
        strip.fxOpenRequested.connect(self._open_effect)
        strip.fxBypassRequested.connect(reaper.set_fx_enabled)
        strip.fxRemoveRequested.connect(self._remove_effect)
        strip.fxMoveRequested.connect(self.move_effect)
        strip.fxMeasureRequested.connect(self.measure_effect)
        strip.fxLabelRequested.connect(self.label_effect)
        strip.chainSaveRequested.connect(self.save_chain)
        strip.chainLoadRequested.connect(self.load_chain)

    # ------------------------------------------------------- moteurs → UI
    def _on_params(self, params: MixerParams) -> None:
        self._params = params
        for strip, strip_params in zip(self.strips, params.strips):
            strip.set_params(strip_params)
        self.master.set_headphone(params.headphone_gain)
        self._sync_mute(params)
        self._pulse_call("on_params", params)

    def _due(self, what: str) -> bool:
        """Faut-il redessiner ces mesures ? Toujours, sauf en mode léger (5 fois/s)."""
        if not styles.LIGHT_MODE:
            return True
        now = time.monotonic()
        if now - self._drawn_at.get(what, 0.0) < LIGHT_DISPLAY_S:
            return False
        self._drawn_at[what] = now
        return True

    def _on_game(self, playing: bool) -> None:
        """Jeu au premier plan (ou parti) : animations et affichage seulement. Ni le son, ni
        les commandes, ni le Muet synchronisé avec Discord ne passent par ici."""
        log.info("Mode léger : %s", "un jeu est au premier plan" if playing else "fin")
        styles.set_light_mode(playing, self._cfg.get("ui", {}))
        self._cover_theme.hold(playing)
        factor = LIGHT_SLOWDOWN if playing else 1
        self._app_timer.setInterval(APP_COUNT_MS * factor)
        self._engine_timer.setInterval(ENGINE_STATE_MS * factor)
        self.master.apply_interface()
        self._pulse_call("refresh_animations")
        self._pulse_call("log", "Mode léger : un jeu est au premier plan" if playing
                         else "Mode léger terminé : affichage normal")

    def _update_games(self) -> None:
        """Jeux surveillés si l'option est active (réglages → Interface)."""
        if bool(self._cfg.get("ui", {}).get("game_mode", True)):
            self._games.start()
        else:
            self._games.stop()

    def _on_levels(self, levels: MixerLevels) -> None:
        if not self._due("levels"):
            return
        if self._view == interfaces.PULSE:            # console cachée : seul Pulse se redessine
            self._pulse_call("on_levels", levels)
            return
        for strip, strip_levels in zip(self.strips, levels.strips):
            strip.set_levels(strip_levels)
        self.master.set_levels(levels.master)

    def _chain_tooltips(self) -> tuple[str, str]:
        """Info-bulles du badge FX (chaîne active / en bypass) selon le moteur."""
        if self._reaper.kind == "flstudio":
            return ("Son envoyé à FL Studio (insert Voicemeeter) — clic pour le faire passer "
                    "sans effets",
                    "Son sans effets — clic pour l'envoyer à FL Studio (piste du mixer câblée "
                    "sur l'insert de la strip)")
        return ("Effets actifs — clic pour tout bypasser", "Effets en bypass — clic pour les réactiver")

    def _fx_sections(self) -> list:
        """(index de la strip, zone d'effets) à tenir à jour : chaque strip de la console et, s'il est
        construit, les VST des lignes de l'écran Pulse (mêmes méthodes : set_track, set_latency…)."""
        sections = [(strip.index, strip) for strip in self.strips]
        if self.pulse is not None:
            sections += self.pulse.fx_sections()
        return sections

    def _configure_fx(self, index: int, section) -> None:
        """Textes et capacités de la zone d'effets selon le moteur (ajout, déplacement, mesure)."""
        reaper, load = self._reaper, self._load
        section.configure_effects(reaper.add_label, reaper.strip_hint(index), reaper.manages_fx,
                                  *self._chain_tooltips())
        measurable = load is not None and load.can_measure and reaper.manages_fx
        section.set_fx_abilities(bool(getattr(reaper, "can_move_fx", False)), measurable,
                                 bool(getattr(reaper, "can_share_chain", False)),
                                 bool(getattr(reaper, "can_label_fx", False)))

    def _sync_fx(self, index: int, section) -> None:
        """Plugins, moteur joignable et latence d'une zone d'effets, d'après la piste de la strip."""
        host, tracks = self._reaper, self._tracks
        create = (host.kind != HOST_REAPER
                  or bool(self._cfg.get("reaper", {}).get("manage_routing", True)))
        track = tracks[index] if index < len(tracks) else None
        section.set_track(track)
        section.set_fx_hint(host.strip_hint(index))
        section.set_reaper_available(self._reaper_ok and host.kind != HOST_NONE, track is not None or create)
        section.set_latency(host.strip_latency_ms(index),
                            [host.fx_latency_ms(index, i) for i in range(len(track.fx) if track is not None else 0)])

    def setup_fx_sections(self, sections: list) -> None:
        """Zones d'effets créées après coup (lignes de l'écran Pulse) : mêmes textes, plugins et charge
        que les strips de la console."""
        for index, section in sections:
            self._configure_fx(index, section)
            self._sync_fx(index, section)
        self._show_fx_costs(sections)

    def _on_tracks(self, tracks: list) -> None:
        """tracks : la piste (REAPER) ou la chaîne d'effets (autres moteurs) de
        chaque strip ; None si aucune piste du projet n'écoute ses canaux."""
        self._tracks = list(tracks)
        for index, section in self._fx_sections():
            self._sync_fx(index, section)
        self._show_fx_costs()
        self.update_inserts()
        self._show_presence()              # nombre de VST actifs sur le profil Discord
        self._pulse_call("on_tracks", self._tracks)

    def _on_vm_connection(self, ok: bool) -> None:
        self._vm_ok = ok
        self._refresh_status()

    def _on_reaper_connection(self, ok: bool) -> None:
        self._reaper_ok = ok
        self._on_tracks(self._tracks)
        self._refresh_status()

    def _on_project(self, path: str) -> None:
        host = self._reaper
        if not host.has_projects:
            # Pas de projet REKA : le bouton ouvre l'application du moteur
            names = {"flstudio": ("FL Studio", "Clic : afficher FL Studio pour régler ses effets"),
                     HOST_APO: ("Equalizer APO", "Clic : ouvrir l'éditeur d'Equalizer APO")}
            name, tip = names.get(host.kind, ("Voicemeeter seul", "Aucun moteur d'effets"))
            self.master.set_project(name, "", tip)
            self.master.project.setVisible(host.kind not in (HOST_NONE, HOST_REKA))
            return
        name = Path(path).stem if path else "…"
        if path and is_blank_project(path):
            name = "Projet vierge"
        self.master.set_project(name, path or "(en attente de REAPER)")

    def _on_project_button(self) -> None:
        if self._reaper.has_projects:
            self.choose_project()
        else:
            self._reaper.show_app()

    def update_inserts(self) -> None:
        """Insert Voicemeeter activé seulement pour les strips dont le moteur
        d'effets traite vraiment le son (REAPER : piste armée, écoutée, avec une
        sortie, et carte son sur le pilote de l'insert ; FL Studio : badge FX
        allumé) : sinon la strip serait muette. Tout le reste passe sans effets."""
        manage = bool(self._cfg.get("voicemeeter", {}).get("manage_insert", True))
        strips = self._reaper.insert_strips(self._tracks, self._reaper_ok) if manage else set()
        self._vm.set_inserts(strips)

    def _refresh_status(self) -> None:
        if not self._vm_ok:
            status = (False, "Voicemeeter déconnecté",
                      "Voicemeeter ne répond plus : faders et routing sont figés.")
        else:
            status = tuple(self._reaper.status(self._reaper_ok))
        self.master.set_status(*status)
        self._pulse_call("set_status", *status)

    def _on_device(self, device) -> None:
        manage = bool(self._cfg.get("voicemeeter", {}).get("manage_insert", True))
        is_insert = device.is_voicemeeter_insert
        self.update_inserts()
        if manage and not is_insert and not self._device_warned:
            self._device_warned = True
            self.toast.show_message(
                "Les effets REAPER ne s'appliquent pas encore : choisis « Voicemeeter Insert "
                "Virtual ASIO » comme carte son de REAPER (⚙ Réglages → préférences audio).")

    # ------------------------------------------------------- actions UI
    def _on_pad_mode(self, index: int, mode: str) -> None:
        """Mode d'Intellipan choisi pour une strip : retenu pour la prochaine fois."""
        modes = self._cfg.setdefault("ui", {}).setdefault("pad_modes", [])
        modes.extend([None] * (index + 1 - len(modes)))
        modes[index] = mode

    # ------------------------------------------------- volume par application
    def refresh_app_counts(self) -> None:
        if not self.isVisible() or self.isMinimized():
            return
        for strip in self.strips:
            if strip.apps is not None:
                index = self._vm.virtual_input(strip.index)
                strip.apps.set_count(len(self._apps.apps(index)) if index is not None else 0)

    def open_app_mixer(self, index: int) -> None:
        strip = self.strips[index]
        virtual = self._vm.virtual_input(index)
        if virtual is None or strip.apps is None:
            return
        if self._app_mixer is not None:
            self._app_mixer.close()
        self._app_mixer = AppMixerPopup(self._apps, virtual, strip.strip_name(), self)
        self._app_mixer.destroyed.connect(self._on_app_mixer_closed)
        self._app_mixer.show_under(strip.apps)

    def _on_app_mixer_closed(self) -> None:
        self._app_mixer = None
        QTimer.singleShot(0, self.refresh_app_counts)

    # ------------------------------------------------------ musique en cours
    def _on_media_play(self) -> None:
        self._media.play_pause()
        # Le bouton a basculé tout de suite ; si l'application n'a pas suivi, on le remet
        QTimer.singleShot(MEDIA_RESYNC_MS, self, lambda: self.master.media.set_info(self._media.current))

    def _on_media(self, info: MediaInfo | None) -> None:
        """Autre morceau, lecture ou pause : lecteur, couleurs et profil Discord suivent."""
        self.master.media.set_info(info)
        self._cover_theme.set_cover(info.cover if info is not None else b"")
        self._show_presence()

    def _update_media(self) -> None:
        """Lecteur du Master : affiché si les contrôles média répondent et si
        l'option est active (réglages → Apparence). La musique est lue aussi, sans
        être affichée, pour le thème qui la suit et le profil Discord."""
        ui_cfg = self._cfg.get("ui", {})
        show = self._media.available and bool(ui_cfg.get("show_media", True))
        if show or (self._media.available and (ui_cfg.get("music_theme") or shows_music(self._cfg))):
            self._media.start()
            self.master.media.set_info(self._media.current)
        else:
            self._media.stop()
        self.master.media.setVisible(show)

    # --------------------------------------------------------------- Discord
    def _presence(self, cover: str = "") -> Presence:
        """Ce que le profil Discord affiche, depuis le lancement : le nombre de VST actifs,
        la musique en cours (et sa pochette, `cover`) ou les deux lignes des réglages (une
        ligne 2 vide montre les moteurs de la session)."""
        label = getattr(getattr(self._vm, "edition", None), "label", "Voicemeeter").split(" (")[0]
        if self._reaper.kind != HOST_NONE:
            label += f" · {self._reaper.label}"
        return presence_from_config(self._cfg, label, self._started_at,
                                    music=self._media.current if shows_music(self._cfg) else None,
                                    effects=self.active_effects(), cover=cover)

    def active_effects(self) -> int:
        """Plugins qui traitent le son : ni en bypass, ni sur une chaîne coupée. Les petits
        effets JS de REAPER ne sont pas des VST : ils ne comptent pas."""
        return sum(fx.enabled and not fx.name.startswith("JS:")
                   for track in self._tracks if track is not None and track.fx_enabled for fx in track.fx)

    def _show_presence(self) -> None:
        # Pochette cherchée en ligne seulement si elle va être vue : morceau montré, Discord
        # ouvert. Le morceau et sa pochette partent ensemble.
        cover, song = "", shown_song(self._cfg, self._media.current)
        if song is not None and self._covers is not None and self._discord.status.connected:
            cover = self._covers.lookup(song)
            if cover is None:
                return                     # recherche en cours : rappelé par covers.found
        self._discord.set_presence(self._presence(cover))

    def _mute_strip(self) -> int | None:
        """Strip dont le Muet suit le micro de Discord, ou None (option coupée)."""
        section = self._cfg.get("discord") or {}
        if not section.get("mute_sync"):
            return None
        try:
            index = int(section.get("mute_strip", 0) or 0)
        except (TypeError, ValueError):
            index = 0
        return index if 0 <= index < len(self.strips) else None

    def _sync_mute(self, params: MixerParams) -> None:
        index = self._mute_strip()
        if index is not None and index < len(params.strips):
            self._apply_mute(self._mute_link.reka_changed(params.strips[index].mute))

    def _on_discord_mute(self, mute: bool) -> None:
        self._discord_mute = mute
        if self._mute_strip() is not None:
            self._apply_mute(self._mute_link.discord_changed(mute))

    def _apply_mute(self, action: tuple[str, bool] | None) -> None:
        if action is None:
            return
        target, mute = action
        index = self._mute_strip()
        if target == "discord":
            self._discord_mute = mute
            self._discord.set_mute(mute)
        elif index is not None:
            self._vm.set_mute(index, mute)

    def _on_discord_status(self, status: DiscordStatus) -> None:
        if status.connected:
            self._show_presence()          # Discord vient de s'ouvrir : la pochette peut être cherchée
        if not status.voice:
            self._discord_mute = None
            self._mute_link.discord_lost()

    def _on_discord_tokens(self, tokens: dict) -> None:
        """Jeton d'autorisation de Discord : gardé pour ne pas redemander à chaque lancement."""
        section = self._cfg.setdefault("discord", {})
        for key in TOKEN_KEYS:
            section[key] = tokens.get(key, 0 if key == "token_expires" else "")
        self._save_config()

    def apply_discord(self) -> None:
        """Réglages Discord modifiés : appliqués tout de suite."""
        self._discord.configure(DiscordSettings.from_config(self._cfg))
        self._update_media()               # la musique n'est lue que si quelqu'un s'en sert
        self._show_presence()
        # Canal ou sens changé : les deux états sont comparés de nouveau
        self._mute_link.reset(mute_direction(self._cfg))
        if self._params is not None:
            self._sync_mute(self._params)
        if self._discord_mute is not None and self._mute_strip() is not None:
            self._apply_mute(self._mute_link.discord_changed(self._discord_mute))

    # ------------------------------------------------- export / import de la config
    def export_config(self, path: str | Path, done=None) -> None:
        """Écrit toute la config dans un fichier .reka. `done(ok, message)` est
        appelé à la fin : REAPER enregistre d'abord son projet (chaînes d'effets)."""
        target = Path(path)
        if target.suffix.lower() != backup.EXTENSION:
            target = target.with_name(target.name + backup.EXTENSION)
        self._store_state()
        host, project, chains, wait = self._reaper, None, None, 0
        if host.kind == HOST_REAPER and host.project_path:
            project = Path(host.project_path)
            if self._reaper_ok:
                host.save_project()
                wait = EXPORT_SAVE_MS
        elif host.kind == HOST_REKA:
            chains = host.chains_file
            if self._reaper_ok:
                host.save_project()        # réglages des plugins relus avant l'export
                wait = EXPORT_SAVE_MS

        def write() -> None:
            try:
                if chains is not None and not chains.is_file():
                    host.write_chains()
                saved = backup.export_backup(running_config(self._cfg, self._vm), target, project,
                                             chains=chains)
            except backup.BackupError as exc:
                ok, message = False, str(exc)
            else:
                ok, message = True, f"Config exportée dans « {target.name} » : {saved.describe()}."
            if done is not None:
                done(ok, message)
            else:
                self.toast.show_message(message)

        QTimer.singleShot(wait, self, write)

    def import_config(self, data: backup.Backup) -> tuple[bool, str]:
        """Remplace la config par celle d'une sauvegarde (déjà lue et confirmée).
        Renvoie (réussi, message) ; l'appelant redémarre REKA ensuite."""
        if not self._persist:
            return False, "Mode démo : l'import est désactivé."
        try:
            report = backup.import_backup(
                self._cfg, data,
                installed_voicemeeter_kinds(self._cfg.get("voicemeeter", {}).get("path")))
        except backup.BackupError as exc:
            return False, str(exc)
        self._keep_state = True
        if report.chains:
            keep = getattr(self._reaper, "keep_imported_chains", None)
            if keep is not None:
                keep()                     # le moteur en cours n'écrase pas les chaînes importées
        self._save_config()
        return True, "\n".join(["Config importée.", *report.notes])

    # ------------------------------------------- fenêtres de Voicemeeter / REAPER
    def _engine_visible(self, key: str) -> bool:
        query = getattr(self._processes, "is_window_visible", None)
        return bool(query(key)) if query is not None else False

    def refresh_engine_buttons(self) -> None:
        for key in self.master.engines:
            self.master.set_engine_shown(key, self._engine_visible(key))

    def toggle_engine_window(self, key: str) -> None:
        """Bouton du Master : affiche la fenêtre du moteur (au premier plan), ou
        la recache si elle est déjà affichée."""
        name = ENGINE_NAMES.get(key, key)
        if self._processes is None:
            return
        if self._engine_visible(key):
            self._processes.set_window_visible(key, False)
        elif not self._processes.bring_to_front(key):
            self.toast.show_message(f"{name} ne tourne pas : relance REKA pour le démarrer.")
        self.refresh_engine_buttons()

    # ------------------------------------------------------- mises à jour
    def _on_update_available(self, update: UpdateInfo) -> None:
        skipped = int(self._cfg.get("update", {}).get("skipped_build", 0) or 0)
        if update.build == skipped and self._update is None:
            return
        first = self._update is None or self._update.build != update.build
        self._update = update
        self.master.set_update(update.version)
        if first:
            self.toast.show_message(f"REKA {update.version} est disponible : "
                                    "clique sur « Mise à jour » dans le panneau Master.")
            if self._tray is not None and not self.isVisible():
                self._tray.showMessage(config.APP_NAME, f"REKA {update.version} est disponible.",
                                       self.windowIcon(), 5000)

    def open_update(self) -> None:
        # Mise à jour signalée, ou trouvée par une recherche manuelle (même ignorée)
        update = self._update or (self._updater.latest if self._updater is not None else None)
        if update is None:
            return
        dialog = UpdateDialog(update, self._updater.build if self._updater else None, self)
        dialog.exec()
        skipped, installed = dialog.skipped, dialog.installed
        delete_now(dialog)        # tout de suite : pas de suppression différée en suspens
        if skipped:
            self._cfg.setdefault("update", {})["skipped_build"] = update.build
            self._save_config()
            self._update = None
            self.master.set_update(None)
        elif installed:
            self.restart_app()

    def rename_strip(self, index: int, name: str) -> None:
        """Renomme un canal (depuis les réglages) : strip, REAPER, Voicemeeter, config."""
        name = name.strip()[:30]
        if not name or not 0 <= index < len(self.strips) or self.strips[index].name.text() == name:
            return
        self.strips[index].name.setText(name)
        self._on_renamed(index, name)

    def _on_renamed(self, index: int, name: str) -> None:
        names = self._cfg.setdefault("ui", {}).setdefault("strip_names", [])
        while len(names) <= index:
            names.append(f"Strip {len(names) + 1}")
        names[index] = name
        self._reaper.rename_track(index, name)
        self._vm.set_label(index, name)
        self._save_config()
        self._pulse_call("on_renamed", index, name)

    def _on_route_renamed(self, route: int, name: str) -> None:
        """Nom d'un envoi (Monitor, Mic Out…) : il désigne un bus, le même pour tous
        les canaux ; la config, chaque strip et les sorties de Pulse le reprennent."""
        routing = self._cfg.setdefault("voicemeeter", {}).setdefault(
            "routing", [dict(default) for default in DEFAULT_ROUTING])
        routing[route]["label"] = name
        for strip in self.strips:
            strip.set_route_name(route, name)
        self._save_config()
        self._pulse_call("rebuild")

    def add_effect(self, index: int) -> None:
        strip, host = self.strips[index], self._reaper
        if not host.manages_fx:
            host.add_fx(index, "")              # FL Studio : sa fenêtre s'ouvre
            return
        extra_dirs = self._cfg.get("vst", {}).get("extra_dirs", [])
        if host.kind == HOST_APO:
            if not host.strip_device(index) and not self.choose_apo_device(index):
                return
            from core.apo_ctrl import default_vst2_dirs, scan_vst2
            dialog = VstDialog(strip.strip_name(), None, None, extra_dirs, self,
                               plugins=scan_vst2(default_vst2_dirs(extra_dirs)),
                               browse_filter="Plugin VST2 64 bits (*.dll)",
                               note="Equalizer APO charge les plugins VST2 64 bits (.dll).")
        elif host.kind == HOST_REKA:
            dialog = VstDialog(strip.strip_name(), None, None, extra_dirs, self,
                               plugins=host.installed_plugins(refresh=True),
                               browse_filter="Plugin VST (*.vst3 *.dll)",
                               note="REKA charge les plugins VST3 et VST2 64 bits.")
        else:
            exe = self._processes.executable("reaper") if self._processes is not None else None
            dialog = VstDialog(strip.strip_name(), host, host.resource_path(exe), extra_dirs, self)
        selected = dialog.selected if dialog.exec() else None
        delete_now(dialog)        # sinon chaque ouverture garderait un dialogue (et sa liste) en mémoire
        if selected is not None:
            log.info("Ajout de %s sur %s", selected.add_name, strip.strip_name())
            host.add_fx(index, selected.add_name)

    def choose_apo_device(self, index: int) -> bool:
        """Périphérique Windows d'une strip pour Equalizer APO (micro…)."""
        from PySide6.QtWidgets import QInputDialog

        host = self._reaper
        names = [e.name for e in host.endpoints() if e.capture] + \
                [e.name for e in host.endpoints() if not e.capture]
        current = host.strip_device(index)
        if current and current not in names:
            names.insert(0, current)
        name, ok = QInputDialog.getItem(
            self, "Périphérique Windows",
            f"Périphérique Windows de « {self.strips[index].strip_name()} »\n"
            "(celui où Equalizer APO est installé, par exemple ton micro) :",
            names, names.index(current) if current in names else 0, True)
        if not ok or not name.strip():
            return False
        host.set_device(index, name.strip())
        return True

    # ------------------------------------------------- chaîne d'effets à partager
    @property
    def persistent(self) -> bool:
        """Faux en mode démo : rien n'est écrit dans %APPDATA%/REKA."""
        return self._persist

    def save_chain(self, index: int) -> None:
        """Effets d'une entrée → fichier .rekafx à envoyer à un ami."""
        self._chains.save(index)

    def load_chain(self, index: int) -> None:
        self._chains.load(index)

    def _open_effect(self, index: int, fx_index: int) -> None:
        self._reaper.toggle_fx_ui(index, fx_index)
        name = self.strips[index].fx_name(fx_index)
        if self._reaper.kind == HOST_REAPER and name and self._processes is not None:
            # L'interface du plugin s'ouvre dans REAPER (caché) : on la ramène devant
            QTimer.singleShot(FOCUS_PLUGIN_DELAY_MS, self,
                              lambda: self._processes.focus_window("reaper", name))

    def move_effect(self, src_strip: int, src_fx: int, dst_strip: int, gap: int,
                    copy: bool = False) -> None:
        """Plugin glissé à la souris : `gap` est la place d'insertion dans la
        liste de la strip d'arrivée (0 = avant le premier plugin)."""
        host = self._reaper
        if not getattr(host, "can_move_fx", False):
            return
        if not (0 <= src_strip < len(self.strips) and 0 <= dst_strip < len(self.strips)):
            return
        name = self.strips[src_strip].fx_label(src_fx)
        if not name:
            return                  # la chaîne a changé pendant le glisser
        target = gap
        if src_strip == dst_strip and not copy:
            target = gap if gap <= src_fx else gap - 1    # place une fois le plugin retiré
            if target == src_fx:
                return
        log.info("%s de « %s » : %s → %s (place %d)", "Copie" if copy else "Déplacement", name,
                 self.strips[src_strip].strip_name(), self.strips[dst_strip].strip_name(), target)
        host.move_fx(src_strip, src_fx, dst_strip, target, copy)
        if src_strip != dst_strip:
            self.toast.show_message(
                f"« {name} » {'copié' if copy else 'déplacé'} sur "
                f"« {self.strips[dst_strip].strip_name()} », avec ses réglages.")

    def label_effect(self, index: int, fx_index: int) -> None:
        """Surnom et couleur d'un plugin : ils ne changent que ce qu'on voit dans REKA."""
        host = self._reaper
        track = self._tracks[index] if 0 <= index < len(self._tracks) else None
        if not getattr(host, "can_label_fx", False) or track is None or not 0 <= fx_index < len(track.fx):
            return
        fx = track.fx[fx_index]
        dialog = FxLabelDialog(fx.display_name, fx.alias, fx.color, self, fx.enabled, index)
        accepted = bool(dialog.exec())
        alias, color = dialog.alias, dialog.color
        delete_now(dialog)
        if not accepted or (alias, color) == (fx.alias, fx.color):
            return
        current = self._tracks[index] if index < len(self._tracks) else None
        now = current.fx[fx_index] if current is not None and fx_index < len(current.fx) else None
        if now is None or (now.name, now.alias, now.color) != (fx.name, fx.alias, fx.color):
            self.toast.show_message("La chaîne d'effets a changé entre-temps : surnom et couleur non enregistrés.")
            return
        host.set_fx_label(index, fx_index, alias, color)

    # --------------------------------------------- charge CPU / GPU des effets
    def _on_load(self, load) -> None:
        show = bool(self._cfg.get("ui", {}).get("show_load", True))
        self.master.set_load(load, self._engine_label(), show)

    def _engine_label(self) -> str:
        return "Windows (Equalizer APO)" if self._reaper.kind == HOST_APO else self._reaper.label

    def _update_load(self) -> None:
        """Jauges du Master : mesure lancée si l'option est active (réglages → Apparence)."""
        if self._load is None:
            self.master.set_load(None)
            return
        if bool(self._cfg.get("ui", {}).get("show_load", True)):
            self._load.start()
            self._on_load(self._load.latest)
        else:
            self._load.stop()
            self.master.set_load(None)

    def _show_fx_costs(self, sections: list | None = None) -> None:
        cores = os.cpu_count() or 1
        for _index, section in self._fx_sections() if sections is None else sections:
            section.set_fx_costs([format_cost(self._fx_costs[name], cores) if name in self._fx_costs
                                  else "" for name in section.fx_names()])

    def measure_effect(self, index: int, fx_index: int) -> None:
        """Charge CPU d'un plugin, par différence : le moteur est mesuré avec le
        plugin, puis sans (il est désactivé quelques secondes), et il est réactivé.
        REAPER ne donne pas cette charge directement."""
        load, host = self._load, self._reaper
        track = self._tracks[index] if 0 <= index < len(self._tracks) else None
        if load is None or not load.can_measure or track is None or not 0 <= fx_index < len(track.fx):
            return
        if self._measuring:
            self.toast.show_message("Une mesure est déjà en cours.")
            return
        fx = track.fx[fx_index]
        name = fx.display_name
        if not fx.enabled or not track.fx_enabled:
            self.toast.show_message(f"Active « {name} » (et la chaîne d'effets) pour le mesurer.")
            return
        first = load.cpu_seconds()
        if first is None:
            self.toast.show_message(f"{self._engine_label()} ne tourne pas : mesure impossible.")
            return
        self._measuring = True
        started = time.monotonic()
        self.toast.show_message(f"Mesure de « {name} »… Il est désactivé quelques secondes ; "
                                "fais passer du son pendant la mesure.")

        def still_there() -> bool:
            current = self._tracks[index] if index < len(self._tracks) else None
            return (current is not None and fx_index < len(current.fx)
                    and current.fx[fx_index].display_name == name)

        def bypass() -> None:
            with_plugin = self._rate(first, started)
            if not still_there() or with_plugin is None:
                finish(None, None)
                return
            host.set_fx_enabled(index, fx_index, False)
            # REKA fermée pendant la mesure : le plugin ne doit pas rester désactivé
            self._restore_measured = lambda: host.set_fx_enabled(index, fx_index, True)
            QTimer.singleShot(MEASURE_SETTLE_MS, self, lambda: without(with_plugin))

        def without(with_plugin: float) -> None:
            second, restarted = load.cpu_seconds(), time.monotonic()
            QTimer.singleShot(MEASURE_WINDOW_MS, self,
                              lambda: finish(with_plugin, self._rate(second, restarted)))

        def finish(with_plugin: float | None, bypassed: float | None) -> None:
            self._measuring = False
            self._restore_measured = None
            if still_there():
                host.set_fx_enabled(index, fx_index, True)
            if with_plugin is None or bypassed is None:
                self.toast.show_message(f"Mesure de « {name} » interrompue.")
                return
            cost = max(0.0, with_plugin - bypassed)
            self._fx_costs[name] = cost
            self._show_fx_costs()
            log.info("Charge mesurée de %s : %.1f %% d'un cœur", name, cost)
            self.toast.show_message(f"« {name} » : {format_cost(cost, os.cpu_count() or 1)}.")

        QTimer.singleShot(MEASURE_WINDOW_MS, self, bypass)

    def _rate(self, start: float | None, since: float) -> float | None:
        """Charge moyenne du moteur depuis `since`, en % d'un cœur."""
        end = self._load.cpu_seconds() if self._load is not None else None
        elapsed = time.monotonic() - since
        if start is None or end is None or elapsed <= 0:
            return None
        return 100.0 * (end - start) / elapsed

    def _remove_effect(self, index: int, fx_index: int) -> None:
        name = self.strips[index].fx_name(fx_index)
        label = self.strips[index].fx_label(fx_index)
        shown = f"« {label} »" + (f" ({name})" if label != name else "") if name else "cet effet"
        answer = QMessageBox.question(
            self, "Supprimer l'effet",
            f"Supprimer {shown} de « {self.strips[index].strip_name()} » ?\n"
            "Ses réglages seront perdus.")
        if answer == QMessageBox.StandardButton.Yes:
            self._reaper.remove_fx(index, fx_index)

    # ------------------------------------------------------------ écoute au casque
    def show_listen(self) -> None:
        """Pastilles EQ / 3D du Master, d'après la config."""
        current = listening.settings(self._cfg)
        eq = current["eq"]
        self.master.set_listen(eq["enabled"], current["surround"]["enabled"], bool(eq["filters"]),
                               eq["name"] or "personnalisée")

    def toggle_listen(self, key: str, on: bool) -> None:
        """Pastille EQ / 3D cliquée."""
        if key == "eq" and not listening.settings(self._cfg)["eq"]["filters"]:
            self.show_listen()           # pas encore de casque choisi : on le choisit d'abord
            self.open_settings("Écoute")
            return
        listening.set_option(self._cfg, "eq" if key == "eq" else "surround", "enabled", bool(on))
        if self._listen is not None:
            self._listen.apply()
        self.show_listen()
        self._save_config()
        what = "Égalisation du casque" if key == "eq" else "Son surround virtuel"
        self.toast.show_message(f"{what} {'allumé' if on else 'éteint'}"
                                f"{'e' if key == 'eq' else ''}.")

    def open_settings(self, tab: str | None = None) -> None:
        dialog = SettingsDialog(self._cfg, self._processes, self._reaper, self._vm, self,
                                persist=self._persist, updater=self._updater,
                                discord=self._discord, listen=self._listen)
        if tab:
            dialog.show_tab(tab)
        dialog.listenChanged.connect(self.show_listen)
        dialog.optionsChanged.connect(lambda: self._on_tracks(self._tracks))
        dialog.projectRequested.connect(self.choose_project)
        dialog.appearanceChanged.connect(self.apply_appearance)
        dialog.windowResetRequested.connect(self.reset_window_size)
        dialog.stripRenamed.connect(self.rename_strip)
        dialog.latencyChanged.connect(lambda: self._on_tracks(self._tracks))
        # Redémarrage après la fermeture des réglages (pas depuis leur boucle modale)
        restart = []
        dialog.restartRequested.connect(lambda: restart.append(True))
        dialog.restartRequested.connect(dialog.accept)
        dialog.discordChanged.connect(self.apply_discord)
        dialog.viewChanged.connect(self.set_view)

        def export_done(ok: bool, message: str) -> None:
            if isValid(dialog):       # réglages fermés entre-temps : message dans la console
                dialog.show_backup_status(ok, message)
            else:
                self.toast.show_message(message)

        dialog.exportRequested.connect(lambda path: self.export_config(path, export_done))

        def import_now(data) -> None:
            ok, message = self.import_config(data)
            if not ok:
                dialog.show_backup_status(False, message)
                return
            dialog.config_replaced()
            QMessageBox.information(dialog, "Config importée",
                                    f"{message}\n\nREKA redémarre pour l'appliquer.")
            restart.append(True)
            dialog.accept()

        dialog.importRequested.connect(import_now)
        # « Installer la mise à jour » (onglet À propos) : après la fermeture des réglages
        update = []
        dialog.updateRequested.connect(lambda: update.append(True))
        dialog.updateRequested.connect(dialog.accept)
        dialog.exec()
        delete_now(dialog)        # tout de suite : pas de suppression différée en suspens
        self.refresh_engine_buttons()   # « Afficher la fenêtre… » des réglages
        self._pulse_call("rebuild")     # noms, routing (sorties du patchbay)
        if restart:
            self.restart_app()
        elif update:
            self.open_update()

    # ------------------------------------------------------------ apparence
    def apply_appearance(self) -> None:
        """Style d'interface, thème de couleur, disposition, arrière-plan et
        transparence des panneaux, d'après la config."""
        ui_cfg = self._cfg.get("ui", {})
        theme = ui_cfg.get("theme", styles.DEFAULT_THEME)
        changed = styles.configure(ui_cfg)   # style d'interface, police, faders / VU, disposition
        current = self._media.current
        self._cover_theme.configure(bool(ui_cfg.get("music_theme", False)) and self._media.available,
                                    current.cover if current is not None else b"")
        if changed or styles.theme_is_stale(theme):
            styles.set_theme(theme)          # la palette dépend du style d'interface
            changed = True
        self.background.set_image(background_image_path(self._cfg),
                                  float(ui_cfg.get("background_darkness", DEFAULT_DARKNESS)))
        app = QApplication.instance()
        if app is not None:
            styles.refresh(app, float(ui_cfg.get("panel_opacity", DEFAULT_PANEL_OPACITY)))
        self.apply_layout()
        self._update_spectrum()
        for strip in self.strips:             # couleurs par élément (feuilles de style)
            strip.apply_colors()
        self.master.apply_colors()
        self.master.apply_interface()
        self._pulse_call("apply_appearance")      # l'écran Pulse prend le même thème, les mêmes couleurs
        self._update_media()
        self._update_load()
        self._update_games()
        if changed:
            # Widgets dessinés à la main : ils relisent la palette en se redessinant
            self.toast.refresh_style()
            for widget in self.findChildren(QWidget):
                widget.update()
            self.update()

    def spectrum_wanted(self) -> bool:
        """Analyseur de spectre demandé (réglages → Interface) et possible avec ce moteur."""
        return bool(self._cfg.get("ui", {}).get("spectrum", False)) and self._reaper.has_spectrum

    def _update_spectrum(self) -> None:
        """Le moteur n'analyse le son que si les spectres sont visibles (fenêtre affichée)."""
        self._reaper.set_spectrum(self.spectrum_wanted() and self.isVisible()
                                  and not self.isMinimized())

    def _on_spectrum(self, bands: list) -> None:
        """Bandes de chaque strip : vers l'écran affiché (console ou lignes de Pulse)."""
        if not self._due("spectrum"):
            return
        if self._view == interfaces.PULSE:
            self._pulse_call("on_spectrum", bands)
            return
        for strip, strip_bands in zip(self.strips, bands):
            if strip.spectrum_shown():
                strip.spectrum.set_bands(strip_bands)

    def apply_layout(self) -> None:
        """Orientation des strips, densité et analyseur de spectre (réglages → Interface)."""
        orientation, density = styles.ORIENTATION, styles.DENSITY
        spectrum = self.spectrum_wanted()
        changed = (orientation, density) != (self._orientation, self._density)
        spectrum_changed = any(strip.spectrum_shown() != spectrum for strip in self.strips)
        for strip in self.strips:
            strip.show_spectrum(spectrum)
        self._pulse_call("show_spectrum", spectrum)
        horizontal = orientation == interfaces.HORIZONTAL
        self.strip_box.setDirection(QBoxLayout.Direction.TopToBottom if horizontal
                                    else QBoxLayout.Direction.LeftToRight)
        gap = styles.spacing(STRIP_GAP)
        self.strip_box.setSpacing(gap)
        layout = self.background.layout()
        layout.setSpacing(gap)
        margin = styles.spacing(12)
        layout.setContentsMargins(margin, margin, margin + 2, margin)
        for strip in self.strips:
            strip.set_layout(orientation, density)
        self.master.set_density(density)
        first = self._orientation is None
        self._orientation, self._density = orientation, density
        if changed and not first:
            # Nouvelle disposition : la fenêtre prend la taille qui lui convient
            layout.activate()
            self._apply_minimum_size()
            self.reset_window_size()
        elif spectrum_changed and not first:
            layout.activate()            # analyseur ajouté : la fenêtre s'élargit si besoin
            self._apply_minimum_size()

    # ------------------------------------------------------ écran principal
    def view(self) -> str:
        """Écran affiché : interfaces.CONSOLE ou interfaces.PULSE."""
        return self._view

    def set_view(self, view: str) -> None:
        """Change d'écran (⚙ → Interface, bouton « Écran Pulse » du Master, Réglages ou
        bouton « Console REKA » de Pulse) et le retient."""
        view = interfaces.choice(view, interfaces.VIEWS, interfaces.DEFAULT_VIEW)
        self._cfg.setdefault("ui", {})["view"] = view
        if view != self._view:
            self._show_view(view)
        self._save_config()

    def _show_view(self, view: str, resize: bool = True) -> None:
        if view == interfaces.PULSE and self.pulse is None:
            try:
                self.pulse = PulseView(self)
                self.views.addWidget(self.pulse)
                self.pulse.rebuild()
                self.pulse.on_project(self._reaper.project_path)
                self._refresh_status()
            except Exception:         # un défaut de Pulse ne doit pas empêcher d'utiliser la console
                log.exception("Écran Pulse indisponible : la console est affichée")
                if self.pulse is not None:
                    self.pulse.deleteLater()
                self.pulse = None
                view = interfaces.CONSOLE
                self._cfg.setdefault("ui", {})["view"] = view
        self._view = view
        self.views.setCurrentWidget(self.pulse if view == interfaces.PULSE else self.background)
        self.toast.mirror = self.pulse.log if view == interfaces.PULSE and self.pulse else None
        self.toast.raise_()
        if view == interfaces.CONSOLE and self._params is not None:
            self._on_params(self._params)          # strips à jour (niveaux : au prochain relevé)
        self._apply_minimum_size()
        if resize:
            self.reset_window_size()

    def _pulse_call(self, method: str, *args) -> None:
        """Relaie un événement des moteurs à l'écran Pulse (s'il existe), sans jamais casser la console."""
        if self.pulse is None:
            return
        try:
            getattr(self.pulse, method)(*args)
        except Exception:
            log.exception("Écran Pulse : %s a échoué", method)

    # -------------------------------------------------------------- fenêtre
    def compact_size(self) -> tuple[int, int]:
        """Taille « comme Voicemeeter » : juste les strips et le master ; celle
        conseillée pour l'écran Pulse."""
        if self._view == interfaces.PULSE:
            return PULSE_SIZE
        width = self.background.layout().sizeHint().width()
        return width, COMPACT_HEIGHT

    def _apply_minimum_size(self) -> None:
        if self._view == interfaces.PULSE:
            area = self._screen_area()
            width, height = PULSE_MIN_SIZE
            if self.pulse is not None:
                width += self.pulse.extra_width()     # spectre dans chaque ligne
            if area is not None:
                width = min(width, area.width())
                height = min(height, area.height() - TITLE_BAR_ALLOWANCE)
            self.setMinimumSize(width, height)
            return
        width, _ = self.compact_size()
        # Hauteur minimale : celle prévue, sauf sur un petit écran (1280×720 logiques
        # à 150 %) où elle doit tenir au-dessus de la barre des tâches
        layout_min = self.background.layout().minimumSize().height()
        area = self._screen_area()
        fit = area.height() - TITLE_BAR_ALLOWANCE if area is not None else MIN_HEIGHT
        self.setMinimumSize(width, max(layout_min, min(MIN_HEIGHT, fit)))

    def _restore_geometry(self) -> None:
        self._apply_minimum_size()
        ui_cfg = self._cfg.setdefault("ui", {})
        saved = ui_cfg.get("geometry")
        if ui_cfg.get("layout_version") != LAYOUT_VERSION:
            saved = None          # taille prévue pour l'ancienne disposition des strips
        if ui_cfg.get("geometry_view", interfaces.CONSOLE) != interfaces.view(ui_cfg):
            saved = None          # taille prévue pour l'autre écran (console / Pulse)
        if saved and self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii"))):
            return
        self.reset_window_size()

    def _screen_area(self):
        screen = self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else None

    def reset_window_size(self) -> None:
        """Fenêtre compacte, centrée dans l'espace libre de l'écran (barre des
        tâches exclue), barre de titre comprise."""
        if self.isVisible():
            self.showNormal()
        width, height = self.compact_size()
        area = self._screen_area()
        if area is None:
            self.resize(width, height)
            return
        width = max(self.minimumWidth(), min(width, area.width()))
        height = max(self.minimumHeight(), min(height, area.height() - TITLE_BAR_ALLOWANCE))
        self.resize(width, height)
        left = area.x() + max(0, (area.width() - self.frameGeometry().width()) // 2)
        top = area.y() + max(0, (area.height() - height - TITLE_BAR_ALLOWANCE) // 2)
        self.move(left, top)

    def minimize(self) -> None:
        """Réduit REKA : dans la zone de notification si l'option est active
        (le son continue de tourner), sinon dans la barre des tâches."""
        if self._to_tray():
            # Fenêtre cachée : fermer une popup ne doit pas quitter REKA
            QApplication.setQuitOnLastWindowClosed(False)
            self.hide()           # l'état « agrandie » est conservé par Qt
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self._tray.showMessage(config.APP_NAME, "REKA continue de tourner ici. "
                                       "Clique sur l'icône pour la rouvrir.",
                                       self.windowIcon(), 3000)
        else:
            self.showMinimized()

    def show_from_tray(self) -> None:
        """Ré-affiche la fenêtre (zone de notification, barre des tâches, second
        lancement) dans son état d'avant : agrandie si elle l'était."""
        if not self.isVisible() or self.isMinimized():
            # Qt garde WindowMaximized pendant la réduction : on n'enlève que « réduite »
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.show()
        self.raise_()
        self.activateWindow()
        QApplication.setQuitOnLastWindowClosed(True)

    def quit_app(self) -> None:
        """« Quitter REKA » du menu de la zone de notification : la fenêtre peut
        être cachée, on quitte donc explicitement après l'avoir fermée."""
        if self.close():
            QApplication.quit()

    def _to_tray(self) -> bool:
        return (self._tray is not None
                and bool(self._cfg.get("ui", {}).get("minimize_to_tray", False)))

    def _make_tray(self) -> QSystemTrayIcon | None:
        """Icône dans la zone de notification (à côté de l'horloge)."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        app = QApplication.instance()
        tray = QSystemTrayIcon(app.windowIcon() if app else self.windowIcon(), self)
        tray.setToolTip(config.APP_NAME)
        menu = QMenu(self)
        show_action = QAction("Afficher REKA", menu)
        show_action.triggered.connect(self.show_from_tray)
        menu.addAction(show_action)
        menu.addSeparator()
        quit_action = QAction("Quitter REKA", menu)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _on_tray_activated(self, reason) -> None:
        # Sous Windows, un double-clic envoie Trigger puis DoubleClick : le
        # double-clic ne fait donc qu'afficher (sinon il annulerait le clic).
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_from_tray()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.minimize()
            else:
                self.show_from_tray()

    def changeEvent(self, event) -> None:  # noqa: N802
        # Réduction par la barre de titre : direction la zone de notification si demandé
        if (event.type() == QEvent.Type.WindowStateChange and self.isMinimized()
                and self._to_tray()):
            QTimer.singleShot(0, self.minimize)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_spectrum()
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._update_spectrum()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._update_spectrum()

    def restart_app(self) -> None:
        """Relance REKA (changement d'édition de Voicemeeter) : la nouvelle
        instance attend que celle-ci ait arrêté proprement les moteurs."""
        if not self._persist:
            self.toast.show_message("Mode démo : pas de redémarrage.")
            return
        self._save_config()
        if not launch_restart():
            QMessageBox.warning(self, config.APP_NAME,
                                "Impossible de relancer REKA automatiquement : relance-la à la main.")
            return
        self.close()

    def choose_project(self) -> None:
        """Choix du projet REAPER ; il est ouvert tout de suite, sans redémarrer."""
        session_cfg = running_config(self._cfg, self._vm)
        dialog = ProjectDialog(session_cfg, current=self._reaper.project_path, parent=self)
        accepted, selected = bool(dialog.exec()), dialog.selected
        delete_now(dialog)
        if not accepted:
            return
        self._save_config()
        path = reaper_project(session_cfg, selected)
        if path is None:
            self.toast.show_message("Projet introuvable.")
            return
        current = self._reaper.project_path
        if current and Path(current).resolve() == path.resolve():
            return
        self._reaper.open_project(path)
        self.toast.show_message(f"Ouverture de « {path.stem} » dans REAPER…")

    # ------------------------------------------------------------ fermeture
    def closeEvent(self, event) -> None:  # noqa: N802
        if self._restore_measured is not None:    # mesure en cours : plugin réactivé
            self._restore_measured()
            self._restore_measured = None
        self._store_state()
        ui_cfg = self._cfg.setdefault("ui", {})
        ui_cfg["geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        ui_cfg["layout_version"] = LAYOUT_VERSION    # la taille enregistrée va avec cette disposition
        ui_cfg["geometry_view"] = self._view          # … et avec cet écran
        for legacy in ("width", "height"):   # remplacés par « geometry »
            ui_cfg.pop(legacy, None)
        self._save_config()
        self._games.stop()
        self._cover_theme.configure(False, b"")
        self._discord.stop()
        self._media.stop()
        if self._load is not None:
            self._load.stop()
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)

    def _store_state(self) -> None:
        """État de la console (faders, Muets, envois…) rangé dans la config."""
        if self._params is None or self._keep_state:
            return
        state = self._params.to_state()
        if not getattr(self._vm, "supports_sends", True):
            # Banana n'a pas de niveaux d'envoi : on garde ceux réglés sur Potato
            previous = (self._cfg.get("state") or {}).get("strips", [])
            for strip, old in zip(state["strips"], previous):
                if isinstance(old, dict) and "sends" in old:
                    strip["sends"] = old["sends"]
        self._cfg["state"] = state

    def _save_config(self) -> None:
        if not self._persist:
            return
        try:
            config.save_config(self._cfg)
        except OSError as exc:
            log.error("Config non sauvegardée : %s", exc)
