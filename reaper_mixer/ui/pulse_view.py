"""
Écran « Pulse » de REKA : l'écran principal de VoiceConnector, branché sur les moteurs de REKA.

Proposé au démarrage à la place de la console (ui.view = « pulse »). La console de REKA reste construite
derrière : elle pilote les moteurs, et on y revient d'un clic (Paramètres → Console REKA, ou menu du clic
droit). REKA n'a ni solo, ni compresseur / gate, ni mode autonome : le solo est géré ici (il coupe les
autres entrées et rétablit leur état d'avant), les cartes compresseur / gate restent masquées.

Il remplace la console comme écran d'accueil : en-tête (logo, état, presets, redémarrage du moteur, « Tout
couper », retour à la console) et trois onglets (Routing, Effets, Réglages) avec les chiffres du moment. Le
Routing est le corps de l'écran : il fusionne l'ancien tableau de bord, le mixeur et la matrice (une ligne
par entrée à gauche, comme le style Cantabile de la console : nom, Muet, Solo, ses VST, son fader et son
VU-mètre ; câbles au milieu, sorties à droite, journal en colonne latérale). La console d'origine
n'est plus affichée : elle tourne en arrière-plan et pilote les moteurs ; ses réglages détaillés restent dans
la fenêtre « Réglages ».

L'écran a exactement l'apparence de la console : thème, couleurs choisies par élément, police, arrondis
(`pulse_style`), et le même fond (image d'arrière-plan assombrie, ou fond du thème). Changer de thème ou de
couleurs dans ⚙ recolore aussi l'écran Pulse ; les cartes suivent « l'opacité des panneaux ».

La vue ne garde aucune logique de mixage : chaque action part vers le moteur (`vm`) ou vers la fenêtre
principale (solo, muet global, effets), et l'état affiché vient des paramètres et niveaux que les moteurs
renvoient. Elle est installée par `MainWindow` quand `ui.view` vaut « pulse ».

Chaque geste fait ici (gain, muet, câble, envoi, Intellipan, casque, solo, « Tout couper », preset) entre dans
l'historique : Ctrl+Z l'annule, Ctrl+Y le rétablit (boutons ↶ ↷ de l'en-tête). Les raccourcis clavier (liste :
touche « ? ») ne sont actifs que quand l'écran Pulse est affiché.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from core import config, wallpaper
from core import pulse_model as pm
from core.voicemeeter_ctrl import MixerLevels, MixerParams
from core.effects import HOST_NONE
from core.process_manager import is_blank_project
from core.voicemeeter_ctrl import DEFAULT_ROUTING
from ui import decor, interfaces, styles
from ui import pulse_pages as pages
from ui import pulse_settings
from ui import pulse_style as style
from ui import pulse_widgets as pw
from ui.master_widget import LoadMeter, UpdateButton

log = logging.getLogger(__name__)

LOG_REFRESH_MS = 60            # le journal se redessine au plus tous les 60 ms
LOGO_HEIGHT = 38
STATUS_TEXT_WIDTH = 220        # au-delà, le texte d'état est raccourci (la bulle d'aide garde tout)
IMAGE_MAX_SIDE = 2560          # une image plus grande est réduite une fois pour toutes (redessin plus rapide)
TAGLINE = "Console de mixage tout-en-un"
LOAD_WIDTH = 176               # jauges CPU / GPU dans la ligne des onglets
PRESET_TEXT_WIDTH = 150        # nom du preset en cours sur le bouton Presets


def _logo_file() -> str:
    """Chemin du logo REKA (dans l'exécutable comme en développement) ; chaîne vide s'il manque."""
    for path in (config.resource_path("assets/reka_mark.png"),
                 Path(__file__).resolve().parent.parent / "assets" / "reka_mark.png"):
        if Path(path).is_file():
            return str(path)
    return ""


class PulseView(QWidget):
    """Écran principal (widget central de la fenêtre)."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.setObjectName("pulseView")
        self._image: QPixmap | None = None           # fond d'écran choisi (déjà réduit si énorme)
        self._image_stamp: tuple | None = None       # (fichier, date, taille) de l'image chargée : relue si elle change
        self._scaled: tuple[tuple[int, int, float], QPixmap] | None = None     # image cadrée (taille → pixmap)
        self._darkness = wallpaper.DEFAULT_DARKNESS
        self._opacity = wallpaper.DEFAULT_PANEL_OPACITY
        self._skinned: list[QWidget] = []
        self._w = window
        self._vm = window._vm
        self.host = window._reaper
        self._cfg = window._cfg
        self.ctx = pages.PulseContext()
        self.log_model = pm.PulseLog()
        self.history = pm.UndoStack()           # Annuler / Rétablir
        self._batch_changes: list[pm.Change] | None = None     # gestes groupés (« Tout couper »…)
        self._replaying = False                 # pendant Annuler / Rétablir : rien n'est enregistré
        self.presets = pm.PresetStore(self._cfg)
        self._params: MixerParams | None = None
        self._solos: set[int] = set()           # entrées en solo
        self._pre_solo: dict[int, bool] = {}    # muet de chaque entrée avant le premier solo
        self._tracks: list = []
        self._tab = pm.DEFAULT_TAB
        self._project = ("…", "")
        self._log_timer = QTimer(self)
        self._log_timer.setSingleShot(True)
        self._log_timer.setInterval(LOG_REFRESH_MS)
        self._log_timer.timeout.connect(self._show_log)
        self.log_model.subscribe(self._log_timer.start)
        self._logo_frames: list[pm.LogoFrame] = []
        self._logo_index = 0
        self._logo_timer = QTimer(self)
        self._logo_timer.setInterval(pm.LOGO_FRAME_MS)
        self._logo_timer.timeout.connect(self._logo_step)
        self._load_appearance()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)     # ↑ ↓ ← → arrivent ici (après les champs de saisie)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        self.patch = pages.PatchbayPage(self)
        self.effects = pages.EffectsPage(self)
        self.settings = pulse_settings.SettingsPage(self)
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {
            pm.TAB_PATCH: self.patch, pm.TAB_FX: self.effects, pm.TAB_SETTINGS: self.settings}
        for page in self.pages.values():
            self._skin(page)
            self.stack.addWidget(page)
        root.addWidget(self.stack, 1)
        self._panels: list[pages.Page] = [self.patch, self.effects, self.settings]
        self.shortcuts_card = pw.ShortcutsCard(self, pm.SHORTCUTS)
        self.apply_theme()
        self.apply_layout()
        self.history.subscribe(self._refresh_history)
        self._refresh_history()
        self._shortcuts: list[QShortcut] = []
        self._install_shortcuts()

        saved = self._section().get("tab")
        self.show_tab(saved if isinstance(saved, str) else pm.DEFAULT_TAB, remember=False)
        self._refresh_presets()
        self.play_logo()
        self.log(f"{config.APP_NAME} Pulse prêt.")

    # ------------------------------------------------------------ construction
    def _skin(self, widget: QWidget) -> QWidget:
        widget.setStyleSheet(style.stylesheet(self._opacity))
        self._skinned.append(widget)
        return widget

    # ------------------------------------------------------------------- fond
    def _load_appearance(self) -> bool:
        """Relit le fond d'écran, l'assombrissement et l'opacité des panneaux dans la config.
        Renvoie True si l'opacité a changé (les feuilles de style sont alors à refaire)."""
        ui = self._cfg.get("ui", {})
        path = wallpaper.current(self._cfg)
        try:
            info = path.stat() if path is not None else None
        except OSError:
            path, info = None, None
        stamp = (str(path), info.st_mtime_ns, info.st_size) if path is not None and info is not None else None
        if stamp != self._image_stamp:             # l'assombrissement se règle au curseur : pas de relecture à chaque cran
            self._image_stamp = stamp
            pixmap = QPixmap(str(path)) if path is not None else None
            if pixmap is not None and not pixmap.isNull():
                if max(pixmap.width(), pixmap.height()) > IMAGE_MAX_SIDE:
                    pixmap = pixmap.scaled(IMAGE_MAX_SIDE, IMAGE_MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
                self._image = pixmap
            else:
                self._image = None
            self._scaled = None
        self._darkness = wallpaper.clamp_darkness(ui.get("background_darkness", wallpaper.DEFAULT_DARKNESS))
        opacity = wallpaper.clamp_opacity(ui.get("panel_opacity", wallpaper.DEFAULT_PANEL_OPACITY))
        changed = abs(opacity - self._opacity) > 1e-3
        self._opacity = opacity
        return changed

    def apply_appearance(self) -> None:
        """Appelée par la fenêtre quand l'apparence de REKA change : thème, couleurs par élément, police,
        style d'interface, image d'arrière-plan ou opacité des panneaux."""
        self._load_appearance()
        self.apply_theme()
        self.refresh_animations()

    def refresh_animations(self) -> None:
        """L'égaliseur animé de la ligne du casque et le flux des câbles suivent le réglage des animations
        (aucune : l'égaliseur se cache, les câbles gardent leurs halos sans flux)."""
        visualizer = self.patch.master.visualizer if self.patch.master is not None else None
        if visualizer is not None:
            visualizer.setVisible(visualizer.animated())
            visualizer.refresh_animation()
        self.patch.patch.refresh_animation()

    def panel_opacity(self) -> float:
        return self._opacity

    # ------------------------------------------------------- thème et affichage
    def apply_theme(self) -> None:
        """Les couleurs de la console REKA en cours sur tout l'écran : feuilles de style, couleurs choisies
        par canal (fader, VU, Muet, envois…), widgets peints à la main."""
        sheet = style.stylesheet(self._opacity)
        for widget in self._skinned:
            widget.setStyleSheet(sheet)
        for panel in self._panels:
            panel.refresh_colors(self._opacity)
        for widget in self.findChildren(QWidget):      # les widgets peints à la main relisent les couleurs
            widget.update()
        self.update()

    def layout_flag(self, key: str) -> bool:
        """« show_effects » ou « show_log » : colonne latérale du patchbay (affichée par défaut)."""
        return bool(self._section().get(key, True))

    def apply_layout(self) -> None:
        self.patch.set_side(self.layout_flag("show_effects"), self.layout_flag("show_log"))

    def set_layout_flag(self, key: str, on: bool) -> None:
        self._section()[key] = bool(on)
        self._w._save_config()
        self.apply_layout()

    def has_wallpaper(self) -> bool:
        return self._image is not None

    def wallpaper_path(self) -> Path | None:
        return wallpaper.current(self._cfg)

    def _cover(self) -> tuple[QPixmap, float, float] | None:
        """L'image cadrée pour remplir la fenêtre (centrée), avec le décalage où la poser."""
        if self._image is None:
            return None
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio)
        if self._scaled is None or self._scaled[0] != key:
            target = self.size() * ratio
            pixmap = self._image.scaled(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
            pixmap.setDevicePixelRatio(ratio)
            self._scaled = (key, pixmap)
        pixmap = self._scaled[1]
        return pixmap, (self.width() - pixmap.width() / ratio) / 2, (self.height() - pixmap.height() / ratio) / 2

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._scaled = None
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Le fond de la console REKA : l'image d'arrière-plan assombrie, ou celui du thème."""
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(styles.BG_WINDOW))
        cover = self._cover()
        if cover is not None:
            pixmap, x, y = cover
            painter.drawPixmap(QPointF(x, y), pixmap)
            painter.fillRect(self.rect(), styles.color(styles.BG_BLACK, self._darkness))
            return
        decor.paint_background(painter, self.width(), self.height())

    def _build_header(self) -> QWidget:
        header = self._skin(QWidget())
        column = QVBoxLayout(header)
        column.setContentsMargins(pages.PAGE_MARGIN, 14, pages.PAGE_MARGIN, 0)
        column.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(12)
        logo = _logo_file()
        pixmap = pages.logo_pixmap(logo, LOGO_HEIGHT) if logo else None
        if pixmap is not None:
            picture = QLabel()
            picture.setPixmap(pixmap)
            picture.setFixedSize(pixmap.size())
            top.addWidget(picture)
        brand = QVBoxLayout()
        brand.setSpacing(0)
        self.brand_label = pages.make_label(config.APP_NAME, kind="brand")
        brand.addWidget(self.brand_label)
        brand.addWidget(pages.make_label(TAGLINE, kind="tagline"))
        top.addLayout(brand)
        top.addStretch(1)

        pill = pages.make_frame("pill")
        pill_row = QHBoxLayout(pill)
        pill_row.setContentsMargins(12, 5, 16, 5)
        pill_row.setSpacing(8)
        self.led = pw.Led()
        self.status_label = QLabel("…")
        pill_row.addWidget(self.led)
        pill_row.addWidget(self.status_label)
        top.addWidget(pill)
        top.addSpacing(6)
        self.undo_button = pw.ArrowButton(-1)
        self.undo_button.clicked.connect(lambda _checked=False: self.undo())
        self.redo_button = pw.ArrowButton(1)
        self.redo_button.clicked.connect(lambda _checked=False: self.redo())
        top.addWidget(self.undo_button)
        top.addWidget(self.redo_button)
        top.addSpacing(4)
        self.presets_button = QPushButton("Presets  ▾")
        self.presets_button.setToolTip("Enregistrer l'état de la console, ou en rappeler un")
        self.presets_button.clicked.connect(lambda _checked=False: self.presets_menu())
        self.restart_button = QPushButton("Redémarrer")
        self.restart_button.setToolTip("Relance le moteur audio de Voicemeeter (en cas de craquements)")
        self.restart_button.clicked.connect(lambda _checked=False: self.restart_engine())
        self.mute_all_button = QPushButton("Tout couper")
        self.mute_all_button.setProperty("kind", "danger")
        self.mute_all_button.setToolTip("Coupe toutes les entrées (un second clic les rétablit)")
        self.mute_all_button.clicked.connect(lambda _checked=False: self.mute_all())
        self.console_button = QPushButton(f"Console {config.APP_NAME}")
        self.console_button.setToolTip(f"Revenir à la console {config.APP_NAME} (strips, faders, Master)")
        self.console_button.clicked.connect(lambda _checked=False: self.switch_view(interfaces.CONSOLE))
        for button in (self.presets_button, self.restart_button, self.mute_all_button, self.console_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # les flèches restent aux raccourcis
            top.addWidget(button)
        column.addLayout(top)

        tabs_row = QHBoxLayout()
        segmented = pages.make_frame("seg")
        tabs = QHBoxLayout(segmented)
        tabs.setContentsMargins(4, 4, 4, 4)
        tabs.setSpacing(2)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._tab_buttons: dict[str, QPushButton] = {}
        for tab, label in pm.TABS:
            button = QPushButton(label)
            button.setCheckable(True)
            button.setProperty("kind", "tab")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, tab=tab: self.show_tab(tab))
            self._tab_group.addButton(button)
            self._tab_buttons[tab] = button
            tabs.addWidget(button)
        tabs_row.addWidget(segmented)
        self.stats_label = pages.make_label("", kind="stats")
        self.stats_label.setTextFormat(Qt.TextFormat.RichText)
        self.stats_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # Ignored : le texte ne force jamais la fenêtre à s'élargir, il prend la place qui reste à droite des onglets
        self.stats_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tabs_row.addWidget(self.stats_label, 1)
        self.update_button = UpdateButton()            # comme la pill du Master : cachée sans nouvelle version
        self.update_button.setFixedWidth(150)
        self.update_button.clicked.connect(lambda _checked=False: self._w.open_update())
        tabs_row.addSpacing(10)
        tabs_row.addWidget(self.update_button)
        self.load_meter = LoadMeter()                  # charge CPU / GPU du moteur d'effets, comme le Master
        self.load_meter.setFixedWidth(LOAD_WIDTH)
        tabs_row.addSpacing(10)
        tabs_row.addWidget(self.load_meter)
        column.addLayout(tabs_row)
        return header

    # ---------------------------------------------------------------- données
    def _section(self) -> dict:
        section = self._cfg.get("pulse")
        if not isinstance(section, dict):
            section = self._cfg["pulse"] = {}
        return section

    def _routing_config(self) -> list:
        routing = self._cfg.get("voicemeeter", {}).get("routing", DEFAULT_ROUTING)
        return routing if isinstance(routing, list) else list(DEFAULT_ROUTING)

    def rebuild(self) -> None:
        """Recrée les pages d'après les tranches de la console (démarrage, nouveau profil, « Actualiser »)."""
        strips = self._w.strips
        routing = True                   # REKA pilote toujours Voicemeeter : bus et envois
        names = [strip.strip_name() for strip in strips]
        if len(names) != len(self.ctx.names):
            self.history.clear()             # d'autres entrées : l'historique ne s'y applique plus
        self._solos = {index for index in self._solos if index < len(names)}
        self.ctx = pages.PulseContext(
            names=names,
            virtual=[not self._vm.is_physical(i) for i in range(len(names))],
            outputs=pm.outputs_from_routing(self._routing_config()),
            routing=routing,
            pan=True,
            dynamics=False,              # pas de compresseur / gate dans REKA
            fx=self.host.kind != HOST_NONE,
            sends=bool(getattr(self._vm, "supports_sends", False)),     # Potato : knobs d'envoi réglables
            engine_title="Voicemeeter",
            master_title="Casque")
        for panel in self._panels:
            panel.rebuild(self.ctx)
        self.patch.set_spectrum(self._w.spectrum_wanted())     # le spectre de chaque ligne, comme la console
        self._w.setup_fx_sections(self.patch.fx_sections())     # les VST des lignes, comme ceux de la console
        self.refresh_animations()
        self._tab_buttons[pm.TAB_PATCH].setText(pm.main_tab_label(routing))
        self.restart_button.setVisible(self.can_restart())
        if pm.usable_tab(self._tab) != self._tab:
            self.show_tab(pm.DEFAULT_TAB, remember=False)
        if self._w._params is not None:
            self.on_params(self._w._params)
        self.on_tracks(self._w._tracks)
        self._update_bar()

    # ---------------------------------------------------- événements des moteurs
    def on_params(self, params: MixerParams) -> None:
        self._params = params
        solos = [i in self._solos for i in range(len(params.strips))]
        for panel in self._panels:
            panel.apply_params(params, solos)
        self._update_bar()
        self._refresh_presets()

    def on_levels(self, levels: MixerLevels) -> None:
        for panel in self._panels:
            panel.apply_levels(levels)

    def on_tracks(self, tracks: list) -> None:
        """Effets de chaque entrée : l'onglet Effets. Les VST des lignes du Routing sont tenus à jour par
        la fenêtre, avec ceux de la console (`fx_sections`)."""
        self._tracks = list(tracks)
        self.effects.panel.set_tracks(self._tracks, self.ctx.names, self._w._reaper_ok)

    def fx_sections(self) -> list:
        return self.patch.fx_sections()

    def show_spectrum(self, on: bool) -> None:
        """Analyseur de spectre de chaque ligne (⚙ → Interface → Spectre, ou les réglages de Pulse)."""
        self.patch.set_spectrum(on)

    def on_spectrum(self, bands: list) -> None:
        self.patch.apply_spectrum(bands)

    def extra_width(self) -> int:
        """Largeur que les spectres ajoutent à la taille minimale de la fenêtre."""
        return pages.SPECTRUM_EXTRA_WIDTH if self.patch.spectrum_shown() else 0

    def has_spectrum(self) -> bool:
        """Le moteur d'effets sait analyser le son (REAPER ou moteur REKA)."""
        return bool(getattr(self.host, "has_spectrum", False))

    def spectrum_enabled(self) -> bool:
        return bool(self._cfg.get("ui", {}).get("spectrum", False))

    def on_project(self, path: str) -> None:
        host = self.host
        if not host.has_projects:
            names = {"flstudio": ("FL Studio", "Clic : afficher FL Studio pour régler ses effets"),
                     "apo": ("Equalizer APO", "Clic : ouvrir l'éditeur d'Equalizer APO")}
            text, tip = names.get(host.kind, ("Voicemeeter seul", "Aucun moteur d'effets"))
        else:
            text = "Projet vierge" if path and is_blank_project(path) else (Path(path).stem if path else "…")
            tip = path or "(en attente de REAPER)"
        self._project = (text, tip)
        self.effects.panel.set_project(text, tip)
        self.settings.set_project(text, tip)

    def on_renamed(self, index: int, name: str) -> None:
        if 0 <= index < len(self.ctx.names):
            self.ctx.names[index] = name
            for panel in self._panels:
                panel.apply_names(self.ctx.names)
            self.on_tracks(self._tracks)

    # ---------------------------------------- comme le Master : écoute, charge, mise à jour
    def set_listen(self, eq: bool, surround: bool, has_profile: bool, eq_name: str) -> None:
        """Pastilles EQ / 3D de la ligne du casque (même état que celles du Master)."""
        if self.patch.master is not None:
            self.patch.master.set_listen(eq, surround, has_profile, eq_name)

    def toggle_listen(self, key: str, on: bool) -> None:
        """Pastille EQ / 3D cliquée sur la ligne du casque : la fenêtre l'applique (et choisit le casque d'abord
        s'il n'y en a pas)."""
        self._w.toggle_listen(key, on)
        self.log(f"Casque  {'égalisation' if key == 'eq' else 'surround 3D'} {'allumé' if on else 'éteint'}"
                 f"{'e' if key == 'eq' and on else ''}")

    def on_load(self, load, engine: str = "", visible: bool = True) -> None:
        """Charge CPU / GPU du moteur d'effets (jauges du Master), cachée sans mesure ou si l'option est éteinte."""
        self.load_meter.set_load(load, engine)
        self.load_meter.setVisible(bool(visible and load is not None))

    def set_update(self, version: str | None) -> None:
        """Pill « Mise à jour » (comme celle du Master) : visible quand une nouvelle version existe."""
        if version:
            self.update_button.set_text(f"Mise à jour {version}")
            self.update_button.setToolTip(f"{config.APP_NAME} {version} est disponible : clic pour l'installer")
        self.update_button.setVisible(bool(version))

    def set_status(self, ok: bool, text: str, detail: str = "") -> None:
        self.led.set_on(ok)
        self.status_label.setText(pw.elide(text, STATUS_TEXT_WIDTH))
        self.status_label.setToolTip(detail or text)
        self.settings.set_engine_status(ok, text, detail)

    def refresh_solos(self) -> None:
        if self._params is not None:
            self.on_params(self._params)

    def _update_bar(self) -> None:
        ctx = self.ctx
        html = pm.stats_compact_html(pm.stats(self._params, len(ctx.names), len(ctx.outputs)),
                                     routing=ctx.routing)
        self.stats_label.setText(html.replace("<b>", f'<span style="color:{style.TEXT}; font-weight:600">')
                                     .replace("</b>", "</span>"))
        params = self._params
        all_muted = bool(params and params.strips and all(strip.mute for strip in params.strips))
        self.mute_all_button.setText("Tout rétablir" if all_muted else "Tout couper")
        pages.set_property(self.mute_all_button, "active", all_muted)

    # ------------------------------------------------------------------ onglets
    def current_tab(self) -> str:
        return self._tab

    def show_tab(self, tab: str, remember: bool = True) -> None:
        tab = pm.usable_tab(tab)
        self._tab = tab
        self.stack.setCurrentWidget(self.pages[tab])
        self._tab_buttons[tab].setChecked(True)
        if remember:
            self._section()["tab"] = tab

    # ------------------------------------------------------------------ journal
    def log(self, message: str, key: str | None = None) -> None:
        self.log_model.add(message, key)

    def clear_log(self) -> None:
        self._logo_timer.stop()
        self._logo_frames = []
        self.patch.set_banner(None)
        self.log_model.clear()

    # ------------------------------------------------------- logo du journal
    def play_logo(self) -> None:
        """Au lancement : le logo REKA en ASCII s'anime en tête du journal (il se dessine, un reflet le
        traverse, l'onde défile, la devise s'écrit), puis y reste. Sans animations décoratives (⚙ →
        Interface → Animations) : directement l'image finale."""
        frames = pm.logo_frames(f"mixage tout-en-un · {config.APP_VERSION}")
        self._logo_frames = frames if styles.animations("on") else frames[-1:]
        self._logo_index = 0
        self._logo_step()
        if self._logo_index < len(self._logo_frames):
            self._logo_timer.start()

    def logo_playing(self) -> bool:
        return self._logo_timer.isActive()

    def _logo_step(self) -> None:
        if self._logo_index < len(self._logo_frames):
            self.patch.set_banner(self._logo_frames[self._logo_index])
            self._logo_index += 1
        if self._logo_index >= len(self._logo_frames):
            self._logo_timer.stop()

    def _show_log(self) -> None:
        self.patch.show_log(self.log_model.text())

    # --------------------------------------------------- commandes vers les moteurs
    def _name(self, index: int) -> str:
        return self.ctx.names[index] if 0 <= index < len(self.ctx.names) else f"#{index + 1}"

    def _valid(self, index: int) -> bool:
        return 0 <= index < len(self.ctx.names)

    def _strip(self, index: int):
        params = self._params
        return params.strips[index] if params is not None and 0 <= index < len(params.strips) else None

    def _record(self, label: str, changes: list, key: str | None = None) -> None:
        """Entre un geste dans l'historique (sauf pendant Annuler / Rétablir), ou dans le groupe en cours."""
        if self._replaying:
            return
        if self._batch_changes is not None:
            self._batch_changes.extend(changes)
            return
        self.history.record(label, changes, key)

    @contextmanager
    def _batch(self, label: str):
        """Plusieurs gestes qui n'en font qu'un dans l'historique (« Tout couper », couper tous les câbles…)."""
        if self._batch_changes is not None or self._replaying:
            yield
            return
        self._batch_changes = []
        try:
            yield
        finally:
            changes, self._batch_changes = self._batch_changes, None
            self.history.record(label, changes)

    def set_gain(self, index: int, db: float) -> None:
        if not self._valid(index):
            return
        db = pm.clamp_gain(db)
        strip = self._strip(index)
        if strip is not None:
            self._record(f"gain de {self._name(index)}", [pm.Change("gain", index, None, strip.gain, db)],
                         key=f"gain{index}")
        self._vm.set_gain(index, db)
        self.log(f"{self._name(index)}  gain = {db:.1f} dB", key=f"gain{index}")

    def nudge_gain(self, index: int, step: float) -> None:
        """Gain de l'entrée ± `step` dB (flèches ← →), au demi-dB près."""
        strip = self._strip(index)
        if strip is not None:
            self.set_gain(index, round((strip.gain + step) * 2) / 2)

    def set_headphone(self, db: float) -> None:
        db = pm.clamp_gain(db)
        if self._params is not None:
            self._record("volume du casque", [pm.Change("headphone", -1, None, self._params.headphone_gain, db)],
                         key="headphone")
        self._vm.set_headphone_gain(db)
        self.log(f"Casque  gain = {db:.1f} dB", key="headphone")

    def set_mute(self, index: int, on: bool) -> None:
        if not self._valid(index):
            return
        strip = self._strip(index)
        if strip is not None:
            self._record(f"muet de {self._name(index)}", [pm.Change("mute", index, None, bool(strip.mute), bool(on))])
        self._vm.set_mute(index, bool(on))
        self.log(f"{self._name(index)}  muet = {'oui' if on else 'non'}")

    def is_solo(self, index: int) -> bool:
        return index in self._solos

    def set_solo(self, index: int, on: bool) -> None:
        """Solo : seules les entrées en solo restent audibles ; sans solo, chacune retrouve son muet
        d'avant le premier solo."""
        if not self._valid(index) or self._params is None:
            return
        self._record(f"solo de {self._name(index)}", [pm.Change("solo", index, None, self.is_solo(index), bool(on))])
        self._solo(index, on)
        self.log(f"{self._name(index)}  solo = {'oui' if on else 'non'}")

    def _solo(self, index: int, on: bool) -> None:
        if not self._valid(index) or self._params is None:
            return
        strips = self._params.strips
        if on and not self._solos:
            self._pre_solo = {i: strip.mute for i, strip in enumerate(strips)}
        if on:
            self._solos.add(index)
        else:
            self._solos.discard(index)
        for i in range(min(len(strips), len(self.ctx.names))):
            mute = (i not in self._solos) if self._solos else self._pre_solo.get(i, strips[i].mute)
            if strips[i].mute != mute:
                self._vm.set_mute(i, mute)
        if not self._solos:
            self._pre_solo = {}
        self.refresh_solos()

    def set_route(self, index: int, output: int, on: bool) -> None:
        if not self._valid(index) or not 0 <= output < len(self.ctx.outputs):
            return
        strip = self._strip(index)
        target = self.ctx.outputs[output].title
        if strip is not None:
            before = output < len(strip.routes) and bool(strip.routes[output])
            self._record(f"{self._name(index)} {'→' if on else '✕'} {target}",
                         [pm.Change("route", index, output, before, bool(on))])
        self._vm.set_route(index, output, bool(on))
        self.log(f"{self._name(index)} {'→' if on else '✕'} {target}")

    def set_send(self, index: int, output: int, db: float) -> None:
        """Niveau d'envoi d'une entrée vers une sortie (le knob de la console), si le moteur le gère."""
        if not self._valid(index) or not 0 <= output < len(self.ctx.outputs) or not self.ctx.sends:
            return
        db = pm.clamp_gain(db)
        strip = self._strip(index)
        target = self.ctx.outputs[output].title
        if strip is not None:
            self._record(f"envoi {self._name(index)} → {target}",
                         [pm.Change("send", index, output, pm.send_db(strip, output), db)], key=f"send{index}:{output}")
        self._vm.set_send(index, output, db)
        self.log(f"{self._name(index)} → {target}  envoi = {pm.format_send(db)}", key=f"send{index}:{output}")

    def nudge_send(self, index: int, output: int, notches: float) -> None:
        """Molette sur un câble : son niveau d'envoi, 0,5 dB par cran."""
        strip = self._strip(index)
        if strip is not None and self.ctx.sends:
            self.set_send(index, output, pm.step_send(pm.send_db(strip, output), notches))

    def set_pad(self, index: int, mode: str, x: float, y: float) -> None:
        """Intellipan (voix, position, effets) de l'entrée sélectionnée, comme dans la console."""
        if not self._valid(index):
            return
        strip = self._strip(index)
        before = strip.pad(mode) if strip is not None else None
        if before is not None:
            self._record(f"Intellipan de {self._name(index)}", [pm.Change("pad", index, mode, tuple(before), (x, y))],
                         key=f"pad{index}:{mode}")
        self._vm.set_pad(index, mode, x, y)
        self.log(f"{self._name(index)}  {mode} = {x:+.2f} / {y:+.2f}", key=f"pad{index}:{mode}")

    def set_pan(self, index: int, x: float) -> None:
        """Position gauche / droite (menu « Pan → centre ») : le mode « pan » de l'Intellipan."""
        strip = self._strip(index)
        pad = strip.pad("pan") if strip is not None else None
        self.set_pad(index, "pan", x, pad[1] if pad is not None else 0.0)

    def pad_modes(self, index: int) -> tuple[str, ...]:
        modes = getattr(self._vm, "pad_modes", None)
        try:
            return tuple(modes(index)) if callable(modes) and self._valid(index) else ()
        except (IndexError, KeyError):
            return ()

    def is_physical(self, index: int) -> bool:
        return bool(self._vm.is_physical(index)) if self._valid(index) else False

    def pad_mode(self, index: int) -> str | None:
        """Mode d'Intellipan retenu pour l'entrée (le même que dans la console)."""
        modes = self._cfg.get("ui", {}).get("pad_modes", [])
        return modes[index] if isinstance(modes, list) and 0 <= index < len(modes) else None

    def pad_mode_changed(self, index: int, mode: str) -> None:
        """Mode choisi dans l'inspecteur : retenu, et la console prend le même."""
        self._w._on_pad_mode(index, mode)
        strips = self._w.strips
        if 0 <= index < len(strips) and getattr(strips[index], "pad", None) is not None:
            strips[index].pad.set_mode(mode)

    def set_comp(self, index: int, value: float) -> None:
        """Compresseur : pas dans REKA (la carte est masquée, `ctx.dynamics` vaut False)."""

    def set_gate(self, index: int, value: float) -> None:
        """Gate : pas dans REKA (la carte est masquée, `ctx.dynamics` vaut False)."""

    def mute_all(self) -> None:
        """Coupe toutes les entrées ; si tout est déjà coupé, les rétablit (et quitte le solo)."""
        params = self._params
        count = min(len(params.strips), len(self.ctx.names)) if params is not None else 0
        mute = not (count and all(strip.mute for strip in params.strips[:count]))
        self._solos.clear()
        self._pre_solo = {}
        self._record("Tout couper" if mute else "Tout rétablir",
                     [pm.Change("mute", index, None, bool(params.strips[index].mute), mute) for index in range(count)])
        for index in range(count):
            self._vm.set_mute(index, mute)
        self.log("Tout coupé" if mute else "Tout rétabli")
        self.refresh_solos()

    def restart_engine(self) -> None:
        restart = getattr(self._vm, "restart_engine", None)
        if callable(restart):
            restart()
            self.log("Moteur audio redémarré")
        else:
            self.log("Redémarrage du moteur indisponible dans ce mode")

    def open_settings(self, section: str | None = None) -> None:
        """Ouvre l'onglet Réglages (sur une catégorie si on la donne)."""
        self.show_tab(pm.TAB_SETTINGS)
        if section:
            self.settings.show_section(section)

    def open_advanced(self, tab: str | None = None) -> None:
        """Ouvre la fenêtre des réglages détaillés (sur l'un de ses onglets si on le donne)."""
        self._w.open_settings(tab)

    def get_option(self, section: str, key: str, default=None):
        value = self._cfg.get(section)
        return value.get(key, default) if isinstance(value, dict) else default

    def set_option(self, section: str, key: str, value) -> None:
        """Un réglage simple de la config, enregistré tout de suite."""
        target = self._cfg.get(section)
        if not isinstance(target, dict):
            target = self._cfg[section] = {}
        target[key] = value
        self._w._save_config()
        self.log(f"Réglage : {section}.{key} = {value}")

    def set_ui_option(self, key: str, value) -> None:
        """Un réglage d'affichage de la fenêtre (musique en cours…) : enregistré et appliqué tout de suite."""
        self._cfg.setdefault("ui", {})[key] = value
        self._w._save_config()
        self._w.apply_appearance()

    def set_engine_option(self, section: str, key: str, value) -> None:
        """Une option des moteurs (insert automatique, piste REAPER…) : enregistrée, puis les effets sont
        recalculés comme le fait la fenêtre des réglages complets."""
        self.set_option(section, key, value)
        self._w._on_tracks(self._w._tracks)

    def buffer_samples(self) -> int:
        try:
            return int(self.get_option("voicemeeter", "buffer", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def apply_buffer(self, samples: int) -> None:
        """Taille du tampon audio de Voicemeeter (0 : ne pas la modifier)."""
        samples = max(0, int(samples))
        self._cfg.setdefault("voicemeeter", {})["buffer"] = samples
        self._w._save_config()
        setter = getattr(self._vm, "set_buffering", None)
        if samples and callable(setter):
            setter(samples)
            self.log(f"Tampon audio = {samples} échantillons (le moteur redémarre)")
        else:
            self.log("Tampon audio : inchangé" if not samples else "Tampon audio : indisponible dans ce mode")
        self._w._on_tracks(self._w._tracks)

    def open_data_folder(self) -> None:
        """Le dossier de REKA (config, fond d'écran, journaux), dans l'explorateur."""
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.app_data_dir())))

    def reset_window(self) -> None:
        self._w.reset_window_size()

    # ------------------------------------------------------- fond d'écran
    def ui_value(self, key: str, default=None):
        return self._cfg.get("ui", {}).get(key, default)

    def ui_config(self) -> dict:
        return self._cfg.setdefault("ui", {})

    def set_wallpaper(self, source: str) -> bool:
        """Choisit une image de fond : copiée dans %APPDATA%/REKA, appliquée tout de suite.
        Au premier fond, les panneaux deviennent un peu translucides pour qu'on voie l'image."""
        if QPixmap(source).isNull():
            self.log(f"Image illisible : {Path(source).name}")
            return False
        try:
            name = wallpaper.install(source)
        except OSError as exc:
            log.error("Fond d'écran non copié : %s", exc)
            self.log("Fond d'écran : copie impossible")
            return False
        ui = self._cfg.setdefault("ui", {})
        first = not ui.get("background_image")
        ui["background_image"] = name
        if first and wallpaper.clamp_opacity(ui.get("panel_opacity", 1.0)) >= 0.95:
            ui["panel_opacity"] = wallpaper.GLASS_OPACITY
        self._w._save_config()
        self._w.apply_appearance()           # la console aussi : même image, même opacité
        self.settings.refresh_appearance()
        self.log("Fond d'écran changé")
        return True

    def clear_wallpaper(self) -> None:
        wallpaper.remove_files()
        self._cfg.setdefault("ui", {})["background_image"] = ""
        self._w._save_config()
        self._w.apply_appearance()
        self.settings.refresh_appearance()
        self.log("Fond d'écran retiré")

    def set_look(self, key: str, value: float, save: bool = True) -> None:
        """« background_darkness » ou « panel_opacity » : s'applique en direct, s'enregistre au relâchement
        du curseur (`save`) pour ne pas écrire la config à chaque pixel."""
        self._cfg.setdefault("ui", {})[key] = float(value)
        self._w.apply_appearance()           # la console aussi : même image, même opacité
        if save:
            self._w._save_config()

    def updates_available(self) -> bool:
        updater = getattr(self._w, "_updater", None)
        return bool(updater is not None and updater.enabled)

    def check_updates(self) -> None:
        updater = getattr(self._w, "_updater", None)
        if updater is not None and updater.check(manual=True):
            self.log("Recherche d'une mise à jour…")
        else:
            self.log("Recherche de mise à jour impossible pour le moment")

    def can_restart(self) -> bool:
        return callable(getattr(self._vm, "restart_engine", None))

    def rename_to(self, index: int, name: str) -> None:
        if self._valid(index):
            self._w.rename_strip(index, name)

    def switch_view(self, view: str) -> None:
        """Passe à la console REKA (ou revient ici) : choix retenu dans la config."""
        self._w.set_view(view)

    def project_clicked(self) -> None:
        self._w._on_project_button()

    # ------------------------------------------------------------------- effets
    def chain_toggle(self, index: int) -> None:
        track = self._tracks[index] if 0 <= index < len(self._tracks) else None
        if track is None:
            return
        enabled = not bool(getattr(track, "fx_enabled", True))
        self.host.set_chain_enabled(index, enabled)
        self.log(f"{self._name(index)}  chaîne d'effets {'active' if enabled else 'en bypass'}")

    def fx_chain(self, index: int, enabled: bool) -> None:
        """Badge FX d'une ligne : toute la chaîne d'effets active ou en bypass."""
        self.host.set_chain_enabled(index, enabled)
        self.log(f"{self._name(index)}  chaîne d'effets {'active' if enabled else 'en bypass'}")

    def fx_open(self, index: int, fx_index: int) -> None:
        self._w._open_effect(index, fx_index)
        self.log(f"{self._name(index)}  plugin {fx_index + 1} : fenêtre")

    def fx_bypass(self, index: int, fx_index: int, enabled: bool) -> None:
        self.host.set_fx_enabled(index, fx_index, enabled)
        self.log(f"{self._name(index)}  plugin {fx_index + 1} {'actif' if enabled else 'en bypass'}")

    def fx_remove(self, index: int, fx_index: int) -> None:
        self._w._remove_effect(index, fx_index)

    def fx_measure(self, index: int, fx_index: int) -> None:
        self._w.measure_effect(index, fx_index)

    def fx_move(self, src_strip: int, src_fx: int, dst_strip: int, gap: int, copy: bool) -> None:
        """Pill glissée vers une autre place (ou une autre entrée ; Ctrl : copie)."""
        self._w.move_effect(src_strip, src_fx, dst_strip, gap, copy)

    def fx_add(self, index: int) -> None:
        if 0 <= index < len(self._w.strips):
            self._w.add_effect(index)

    def fx_menu(self, index: int, fx_index: int, pos) -> None:
        track = self._tracks[index] if 0 <= index < len(self._tracks) else None
        rows = pm.fx_rows(track)
        if not 0 <= fx_index < len(rows):
            return
        row = rows[fx_index]
        key = pw.run_menu(self, [
            pm.header(row.name),
            pm.item("Ouvrir / fermer la fenêtre", "open"),
            pm.item("Bypass", "bypass", checked=not row.enabled),
            pm.SEP,
            pm.item("Supprimer…", "remove")], pos)
        if key == "open":
            self.fx_open(index, fx_index)
        elif key == "bypass":
            self.host.set_fx_enabled(index, fx_index, not row.enabled)
            self.log(f"{self._name(index)}  plugin {fx_index + 1} {'actif' if not row.enabled else 'en bypass'}")
        elif key == "remove":
            self.fx_remove(index, fx_index)

    # ------------------------------------------------------------------ presets
    def current_preset(self) -> str | None:
        """Le preset dans lequel la console est exactement (None : aucun, ou réglages modifiés depuis)."""
        if self._params is None:
            return None
        outputs = len(self.ctx.outputs)
        for name in self.presets.names():
            if pm.preset_matches(self._params, self.presets.get(name), outputs, self.ctx.sends):
                return name
        return None

    def _refresh_presets(self) -> None:
        names = self.presets.names()
        count = len(names)
        current = self.current_preset() if count else None
        self.presets_button.setText(f"{pw.elide(current, PRESET_TEXT_WIDTH, 12, True)}  ▾" if current else "Presets  ▾")
        pages.set_property(self.presets_button, "current", bool(current))
        if current:
            tip = f"Preset en cours : « {current} » (la console est exactement dans cet état) · clic : menu"
        elif count:
            tip = (f"{count} preset{'s' if count > 1 else ''} enregistré{'s' if count > 1 else ''} : "
                   "clic pour en rappeler un ou enregistrer l'état actuel · Alt+1…9 : rappel direct")
        else:
            tip = "Enregistrer l'état de la console (gains, muets, câbles, envois…) pour le rappeler plus tard"
        self.presets_button.setToolTip(tip)

    def presets_menu(self) -> None:
        """Menu du bouton Presets : rappeler (Alt+1…9), enregistrer l'état actuel, supprimer."""
        names = self.presets.names()
        current = self.current_preset()
        items = [pm.header("Rappeler")]
        items += [pm.item(name, f"load:{name}", checked=name == current, hint=f"Alt+{n}" if n <= 9 else "")
                  for n, name in enumerate(names, start=1)]
        items += [pm.SEP, pm.item("Enregistrer l'état actuel…", "save", hint="Ctrl+S")]
        if names:
            items += [pm.SEP, pm.header("Supprimer")]
            items += [pm.item(f"✕   {name}", f"delete:{name}") for name in names]
        key = pw.run_menu(self, items, self.presets_button.mapToGlobal(QPoint(0, self.presets_button.height() + 4)))
        if not key:
            return
        if key == "save":
            self.ask_preset_name()
        elif key.startswith("load:"):
            self.load_preset(key[5:])
        elif key.startswith("delete:"):
            self.delete_preset(key[7:])

    def ask_preset_name(self) -> None:
        text, accepted = QInputDialog.getText(self, "Enregistrer un preset", "Nom du preset :",
                                              QLineEdit.EchoMode.Normal, self.current_preset() or "")
        if not accepted:
            return
        name = pm.clean_preset_name(text)
        if name and self.presets.get(name) is not None and not pw.confirm(
                self, "Remplacer le preset", f"Le preset « {name} » existe déjà. Le remplacer par l'état actuel ?"):
            return
        self.save_preset(text)

    def save_preset(self, name: str) -> None:
        if self._params is None:
            self.log("Preset : la console n'a pas encore d'état à sauver")
            return
        try:
            name = self.presets.save(name, self._params)
        except ValueError:
            self.log("Preset : donne-lui un nom")
            return
        self._w._save_config()
        self._refresh_presets()
        self.log(f"Preset sauvé : {name}")

    def load_preset(self, name: str) -> None:
        state = self.presets.get(name) if name else None
        if state is None:
            self.log("Aucun preset à charger")
            return
        self._solos.clear()                  # le preset dit qui est muet : le solo d'avant n'a plus de sens
        self._pre_solo = {}
        self._record(f"preset « {name} »", pm.state_changes(self._params, state, len(self.ctx.outputs), self.ctx.sends))
        self._vm.apply_state(state)
        self.log(f"Preset chargé : {name}")
        self.refresh_solos()

    def load_preset_number(self, number: int) -> None:
        """Alt+1…9 : le preset n° `number` dans l'ordre du menu."""
        name = pm.preset_for_key(self.presets.names(), number)
        if name is None:
            self.log(f"Aucun preset n° {number} (Presets ▾ pour en enregistrer)")
            return
        self.load_preset(name)

    def delete_preset(self, name: str) -> None:
        if name and self.presets.delete(name):
            self._w._save_config()
            self._refresh_presets()
            self.log(f"Preset supprimé : {name}")

    # ------------------------------------------------------- Annuler / Rétablir
    def _refresh_history(self) -> None:
        for button, can, label, verb, keys in (
                (self.undo_button, self.history.can_undo(), self.history.undo_label(), "Annuler", "Ctrl+Z"),
                (self.redo_button, self.history.can_redo(), self.history.redo_label(), "Rétablir", "Ctrl+Y")):
            button.setEnabled(can)
            button.setToolTip(f"{verb} : {label} ({keys})" if can else f"{verb} ({keys}) : rien pour le moment")

    def undo(self) -> None:
        step = self.history.pop_undo()
        if step is None:
            self.log("Rien à annuler")
            return
        self._replay(pm.undo_changes(step))
        self.log(f"Annulé : {step.label}")

    def redo(self) -> None:
        step = self.history.pop_redo()
        if step is None:
            self.log("Rien à rétablir")
            return
        self._replay(pm.redo_changes(step))
        self.log(f"Rétabli : {step.label}")

    def _replay(self, changes) -> None:
        self._replaying = True
        try:
            for change, value in changes:
                self._apply_change(change, value)
        finally:
            self._replaying = False

    def _apply_change(self, change: pm.Change, value) -> None:
        """Rejoue un changement de l'historique vers le moteur (sans l'enregistrer de nouveau)."""
        kind, index, sub = change.kind, change.index, change.sub
        if kind == "headphone":
            self._vm.set_headphone_gain(pm.clamp_gain(value))
            return
        if not self._valid(index):
            return
        if kind == "gain":
            self._vm.set_gain(index, pm.clamp_gain(value))
        elif kind == "mute":
            self._vm.set_mute(index, bool(value))
        elif kind == "route" and isinstance(sub, int) and 0 <= sub < len(self.ctx.outputs):
            self._vm.set_route(index, sub, bool(value))
        elif kind == "send" and isinstance(sub, int) and 0 <= sub < len(self.ctx.outputs) and self.ctx.sends:
            self._vm.set_send(index, sub, pm.clamp_gain(value))
        elif kind == "pad" and isinstance(sub, str) and isinstance(value, (tuple, list)) and len(value) == 2:
            self._vm.set_pad(index, sub, float(value[0]), float(value[1]))
        elif kind == "solo":
            self._solo(index, bool(value))

    # ---------------------------------------------------------------- clavier
    def _install_shortcuts(self) -> None:
        """Raccourcis de l'écran Pulse (actifs seulement quand il est affiché)."""
        bindings = [
            (QKeySequence.StandardKey.Undo, self.undo),
            (QKeySequence.StandardKey.Redo, self.redo),
            ("Ctrl+Y", self.redo),
            ("Ctrl+Shift+Z", self.redo),
            ("Ctrl+1", lambda: self.show_tab(pm.TAB_PATCH)),
            ("Ctrl+2", lambda: self.show_tab(pm.TAB_FX)),
            ("Ctrl+3", lambda: self.show_tab(pm.TAB_SETTINGS)),
            ("Ctrl+S", self.ask_preset_name),
            ("Ctrl+Shift+M", self.mute_all),
            ("M", lambda: self._selected_action("mute")),
            ("S", lambda: self._selected_action("solo")),
            ("F1", self.toggle_shortcuts),
        ]
        bindings += [(f"Alt+{n}", lambda n=n: self.load_preset_number(n)) for n in range(1, 10)]
        seen: set[str] = set()
        for keys, slot in bindings:
            sequence = QKeySequence(keys)
            text = sequence.toString()
            if not text or text in seen:          # Ctrl+Y est aussi la touche standard « Rétablir » sous Windows
                continue
            seen.add(text)
            shortcut = QShortcut(sequence, self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

    def shortcut_keys(self) -> list[str]:
        return [shortcut.key().toString() for shortcut in self._shortcuts]

    def focus_keys(self) -> None:
        """Les touches ↑ ↓ ← → reviennent à l'écran (après un clic sur une ligne)."""
        focus = QApplication.focusWidget()
        if focus is None or not isinstance(focus, (QLineEdit,)):
            self.setFocus(Qt.FocusReason.MouseFocusReason)

    def _selected_action(self, action: str) -> None:
        """M / S : muet ou solo de l'entrée sélectionnée (sur la page Routing)."""
        if self._tab != pm.TAB_PATCH:
            return
        index = self.patch.selected()
        strip = self._strip(index)
        if strip is None:
            return
        if action == "mute":
            self.set_mute(index, not strip.mute)
        elif action == "solo":
            self.set_solo(index, not self.is_solo(index))

    def toggle_shortcuts(self) -> None:
        """Aide des raccourcis clavier (touche « ? » ou F1)."""
        card = self.shortcuts_card
        if card.isVisible():
            card.hide()
        else:
            card.show_over(self)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """Touches qu'aucun champ n'a prises : ↑ ↓ (entrée), ← → (gain), « ? » (aide), Échap (fermer l'aide)."""
        key, mods = event.key(), event.modifiers()
        if event.text() == "?":
            self.toggle_shortcuts()
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self.shortcuts_card.isVisible():
            self.shortcuts_card.hide()
            event.accept()
            return
        if self._tab == pm.TAB_PATCH and not mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            index = self.patch.selected()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.patch.rows:
                self.patch.select(max(0, min(len(self.patch.rows) - 1, index + (-1 if key == Qt.Key.Key_Up else 1))))
                event.accept()
                return
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                step = pm.GAIN_KEY_BIG_STEP_DB if mods & Qt.KeyboardModifier.ShiftModifier else pm.GAIN_KEY_STEP_DB
                self.nudge_gain(index, step if key == Qt.Key.Key_Right else -step)
                event.accept()
                return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self.focus_keys)

    # -------------------------------------------------------------------- menus
    def _strip_state(self, index: int):
        if self._params is not None and 0 <= index < len(self._params.strips):
            return self._params.strips[index]
        return None

    def strip_menu(self, index: int, pos) -> None:
        if not self._valid(index):
            return
        strip = self._strip_state(index)
        routes = [(output.title, bool(strip and j < len(strip.routes) and strip.routes[j]))
                  for j, output in enumerate(self.ctx.outputs)]
        solo = self.is_solo(index)
        key = pw.run_menu(self, pm.strip_menu(
            self._name(index), bool(strip and strip.mute), solo, routes,
            pan=bool(strip is not None and self.ctx.pan and strip.pad("pan") is not None),
            routing=self.ctx.routing), pos)
        if key:
            self._strip_action(index, key)

    def _strip_action(self, index: int, key: str) -> None:
        action, arg = pm.parse_key(key)
        strip = self._strip_state(index)
        if action == "mute":
            self.set_mute(index, not (strip is not None and strip.mute))
        elif action == "solo":
            self.set_solo(index, not self.is_solo(index))
        elif action == "gain" and arg is not None:
            self.set_gain(index, float(arg))
        elif action == "pan":
            self.set_pan(index, 0.0)
        elif action == "route" and isinstance(arg, int) and strip is not None:
            self.set_route(index, arg, not (arg < len(strip.routes) and strip.routes[arg]))
        elif action == "cut_all":
            self.cut_strip(index)
        elif action == "rename":
            self.rename(index)

    def cut_strip(self, index: int) -> None:
        strip = self._strip_state(index)
        if strip is None:
            return
        with self._batch(f"câbles de {self._name(index)} coupés"):
            for output, on in enumerate(strip.routes[:len(self.ctx.outputs)]):
                if on:
                    self.set_route(index, output, False)

    def cut_output(self, output: int) -> None:
        if self._params is None or not 0 <= output < len(self.ctx.outputs):
            return
        with self._batch(f"câbles vers {self.ctx.outputs[output].title} coupés"):
            for index, strip in enumerate(self._params.strips[:len(self.ctx.names)]):
                if output < len(strip.routes) and strip.routes[output]:
                    self.set_route(index, output, False)

    def output_menu(self, output: int, pos) -> None:
        if not 0 <= output < len(self.ctx.outputs):
            return
        cables = sum(1 for _i, j in pm.routes_on(self._params, len(self.ctx.outputs)) if j == output)
        key = pw.run_menu(self, pm.output_menu(self.ctx.outputs[output], cables), pos)
        if key == "cut_output":
            self.cut_output(output)

    def cable_menu(self, index: int, output: int, pos) -> None:
        if not self._valid(index) or not 0 <= output < len(self.ctx.outputs):
            return
        key = pw.run_menu(self, pm.cable_menu(self._name(index), self.ctx.outputs[output]), pos)
        if key == "cut":
            self.set_route(index, output, False)
        elif key == "cut_all":
            self.cut_strip(index)

    def rename(self, index: int) -> None:
        if not self._valid(index):
            return
        text, accepted = QInputDialog.getText(self, "Renommer l'entrée", "Nom :", QLineEdit.EchoMode.Normal,
                                              self._name(index))
        if accepted and text.strip():
            self._w.rename_strip(index, text)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        can_restart = callable(getattr(self._vm, "restart_engine", None))
        items = [pm.header(f"{config.APP_NAME} Pulse"),
                 pm.item("Actualiser", "refresh"),
                 pm.item("Réglages", "settings"),
                 pm.item(f"Console {config.APP_NAME}", "console"),
                 pm.item("Redémarrer le moteur audio", "restart", enabled=can_restart),
                 pm.item("Tout couper", "mute_all", hint="Ctrl+Maj+M"),
                 pm.SEP,
                 pm.item(f"Annuler {self.history.undo_label()}".strip(), "undo",
                         enabled=self.history.can_undo(), hint="Ctrl+Z"),
                 pm.item(f"Rétablir {self.history.redo_label()}".strip(), "redo",
                         enabled=self.history.can_redo(), hint="Ctrl+Y"),
                 pm.item("Raccourcis clavier…", "shortcuts", hint="?"),
                 pm.SEP,
                 pm.item("Copier le journal", "copy_log"),
                 pm.item("Vider le journal", "clear_log"),
                 pm.SEP,
                 pm.header("Aller à")]
        for number, (tab, _label) in enumerate(pm.TABS, start=1):
            items.append(pm.item(pm.tab_label(tab, self.ctx.routing), f"tab:{tab}",
                                 checked=tab == self._tab, hint=f"Ctrl+{number}"))
        key = pw.run_menu(self, items, event.globalPos())
        event.accept()
        if not key:
            return
        if key.startswith("tab:"):
            self.show_tab(key[4:])
        elif key == "refresh":
            self.rebuild()
            self.log("Actualisation")
        elif key == "settings":
            self.open_settings()
        elif key == "console":
            self.switch_view(interfaces.CONSOLE)
        elif key == "restart":
            self.restart_engine()
        elif key == "mute_all":
            self.mute_all()
        elif key == "undo":
            self.undo()
        elif key == "redo":
            self.redo()
        elif key == "shortcuts":
            self.toggle_shortcuts()
        elif key == "copy_log":
            QApplication.clipboard().setText(self.log_model.text())
        elif key == "clear_log":
            self.clear_log()
