"""
Onglet Réglages de l'écran Pulse : les réglages de l'application, tous sur une seule page.

À gauche, une barre de catégories (clic : la page défile jusqu'à la catégorie) ; en haut, une recherche qui
filtre les réglages en direct (sans tenir compte des accents ni de la casse) ; à droite, les cartes :
- GÉNÉRAL : écran principal (Pulse ou console REKA), fenêtre (zone de notification, taille, musique en
  cours), mises à jour, version ;
- APPARENCE : thème et couleurs (ceux de la console REKA), colonne latérale, fond d'écran, lisibilité ;
- AUDIO : moteur, tampon (latence), options des moteurs, projet d'effets, périphériques ;
- ENTRÉES : le nom de chaque entrée (repris partout : patchbay, REAPER, Voicemeeter) ;
- AVANCÉ : réglages détaillés, dossier de données.

La page ne garde aucune logique : chaque réglage part vers la vue (`ctl`), qui l'envoie à la fenêtre
principale, laquelle enregistre la config.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QRectF, QTimer, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QVBoxLayout, QWidget)

from core import config, wallpaper
from core import pulse_model as pm
from core.discord_rpc import LIVE_MODES
from ui import pulse_pages as pages
from ui import interfaces, styles
from ui.settings_dialog import SettingsDialog

# Onglets de la fenêtre des réglages de REKA (par leur titre)
SETTINGS_TAB_GENERAL, SETTINGS_TAB_AUDIO, SETTINGS_TAB_CHANNELS = "Général", "Audio", "Canaux"
SETTINGS_TAB_INTERFACE, SETTINGS_TAB_APPEARANCE, SETTINGS_TAB_COLORS = "Interface", "Apparence", "Couleurs"

SECTION_APP, SECTION_LOOK, SECTION_AUDIO, SECTION_INPUTS, SECTION_ADVANCED = (
    "app", "look", "audio", "inputs", "advanced")
SECTIONS: tuple[tuple[str, str], ...] = (
    (SECTION_APP, "Général"), (SECTION_LOOK, "Apparence"), (SECTION_AUDIO, "Audio"),
    (SECTION_INPUTS, "Entrées"), (SECTION_ADVANCED, "Avancé"))
SIDEBAR_WIDTH = 210
PREVIEW_SIZE = (208, 117)      # aperçu du fond d'écran (16/9)
NAME_MAX = 30                  # comme `MainWindow.rename_strip`


def _hint(text: str) -> QLabel:
    label = pages.make_label(text, dim=True)
    label.setWordWrap(True)
    return label


def _row(title: str, hint: str, control: QWidget) -> QWidget:
    """Une ligne de réglage : titre et explication à gauche, commande à droite."""
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(16)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(pages.make_label(title, kind="title"))
    if hint:
        text.addWidget(_hint(hint))
    row.addLayout(text, 1)
    row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return holder


def _button(text: str, handler, tip: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda _checked=False: handler())
    if tip:
        button.setToolTip(tip)
    return button


def theme_text(ui_cfg: dict) -> str:
    """Le thème de la console en cours, tel que ⚙ → Apparence le nomme."""
    preset = styles.current_preset(ui_cfg)
    if preset is not None:
        return styles.PRESETS[preset].name
    name = styles.theme_name(ui_cfg.get("theme", styles.DEFAULT_THEME))
    return f"{name} (couleurs retouchées)" if ui_cfg.get("colors") else name


class SettingsPage(pages.Page):
    """Les paramètres de l'application : une page, des catégories, une recherche."""

    def __init__(self, ctl) -> None:
        super().__init__()
        self._ctl = ctl
        self._ctx = pages.PulseContext()
        self._name_edits: list[QLineEdit] = []
        self._current = SECTION_APP
        self._pending: str | None = None            # catégorie à montrer dès que la page a une taille
        self._jumping = False
        self._searching = False
        # (catégorie, carte, widget filtré, texte cherché) ; les titres de catégorie suivent leurs cartes
        self._entries: list[tuple[str, QFrame, QWidget, str]] = []
        self._cards: dict[QFrame, tuple[str, str]] = {}          # carte → (catégorie, titre)
        self._headings: dict[str, QLabel] = {}
        self._columns: dict[str, QVBoxLayout] = {}
        self._buttons: dict[str, QPushButton] = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(pages.PAGE_MARGIN, pages.PAGE_MARGIN, pages.PAGE_MARGIN, pages.PAGE_MARGIN)
        root.setSpacing(pages.GAP)

        side, side_box = pages.make_card("Réglages")
        side.setFixedWidth(SIDEBAR_WIDTH)
        side_box.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher un réglage…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        side_box.addWidget(self.search)
        side_box.addSpacing(6)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, title in SECTIONS:
            button = QPushButton(title)
            button.setCheckable(True)
            button.setProperty("kind", "nav")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _checked=False, key=key: self.show_section(key))
            self._group.addButton(button)
            self._buttons[key] = button
            side_box.addWidget(button)
        side_box.addStretch(1)
        root.addWidget(side)

        self.content = QWidget()
        self.column = QVBoxLayout(self.content)
        self.column.setContentsMargins(0, 0, 6, 0)
        self.column.setSpacing(pages.GAP)
        builders = {SECTION_APP: self._build_app, SECTION_LOOK: self._build_look,
                    SECTION_AUDIO: self._build_audio, SECTION_INPUTS: self._build_inputs,
                    SECTION_ADVANCED: self._build_advanced}
        for key, title in SECTIONS:
            heading = pages.make_label(title, kind="h1")
            self._headings[key] = heading
            self.column.addWidget(heading)
            builders[key](key)
        self.empty_label = _hint("")
        self.empty_label.setVisible(False)
        self.column.addWidget(self.empty_label)
        self.column.addStretch(1)
        self.scroll = pages.make_scroll()
        self.scroll.setWidget(self.content)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scrolled)
        root.addWidget(self.scroll, 1)
        self.show_section(SECTION_APP)

    # ------------------------------------------------------------ squelette
    def _card(self, section: str, title: str):
        card, box = pages.make_card(title)
        box.setSpacing(14)
        self.column.addWidget(card)
        self._cards[card] = (section, title)
        return card, box

    def _add(self, section: str, card: QFrame, box, widget: QWidget, *keywords: str) -> None:
        """Pose `widget` dans la carte et le range parmi les réglages que la recherche sait filtrer."""
        box.addWidget(widget)
        self._entries.append((section, card, widget, " ".join(keywords)))

    def _row(self, section: str, card: QFrame, box, title: str, hint: str, control: QWidget,
             *keywords: str) -> None:
        self._add(section, card, box, _row(title, hint, control), title, hint, *keywords)

    # -------------------------------------------------------- navigation
    def show_section(self, key: str) -> None:
        if key not in self._headings:
            key = SECTION_APP
        self.search.clear()                              # la recherche est abandonnée : tout est de nouveau là
        self._current = key
        self._buttons[key].setChecked(True)
        self._pending = key
        self._jump()
        QTimer.singleShot(0, self._jump)                 # la mise en page n'est pas encore faite avant l'affichage

    def _jump(self) -> None:
        key = self._pending
        if key is None:
            return
        self._jumping = True
        try:
            self.scroll.verticalScrollBar().setValue(self._headings[key].y())
        finally:
            self._jumping = False

    def current_section(self) -> str:
        return self._current

    def _on_scrolled(self, value: int) -> None:
        """Quand on fait défiler à la main, la catégorie en cours suit (la dernière dont le titre est passé)."""
        if self._jumping or self.search.text().strip():
            return
        self._pending = None
        current = SECTIONS[0][0]
        for key, _title in SECTIONS:
            heading = self._headings[key]
            if heading.isVisible() and heading.y() <= value + 24:
                current = key
        if current != self._current:
            self._current = current
            self._buttons[current].setChecked(True)

    # ---------------------------------------------------------- recherche
    def _available(self, card: QFrame, widget: QWidget) -> bool:
        """Les réglages sans objet ici (pas d'effets en mode autonome, pas de redémarrage) restent cachés."""
        if card is self.fx_card:
            return self._ctx.fx
        if widget is self.restart_row:
            return self._ctl.can_restart()
        return True

    def filter(self, query: str = "") -> None:
        """Ne garde que les réglages qui correspondent (titre de la carte, intitulé, explication)."""
        query = (query or "").strip()
        visible_cards: set[QFrame] = set()
        for _section, card, widget, text in self._entries:
            match = self._available(card, widget) and pm.setting_matches(query, self._cards[card][1], text)
            widget.setVisible(match)
            if match:
                visible_cards.add(card)
        for card in self._cards:
            card.setVisible(card in visible_cards)
        shown_sections = {self._cards[card][0] for card in visible_cards}
        for key, heading in self._headings.items():
            heading.setVisible(key in shown_sections)
        empty = bool(query) and not visible_cards
        self.empty_label.setText(f"Aucun réglage ne correspond à « {query} »." if empty else "")
        self.empty_label.setVisible(empty)
        for key, button in self._buttons.items():
            pages.set_property(button, "dim", bool(query) and key not in shown_sections)
        if self._searching and not query:               # fin de la recherche : retour à la catégorie en cours
            self._pending = self._current
            QTimer.singleShot(0, self._jump)
        self._searching = bool(query)

    # ------------------------------------------------------------- GÉNÉRAL
    def _on_view_choice(self) -> None:
        view = self.view_choice.currentData()
        # Cette page n'existe que sur l'écran Pulse : au retour, elle doit le montrer
        self.view_choice.setCurrentIndex(self.view_choice.findData(interfaces.PULSE))
        if view != interfaces.PULSE:
            self._ctl.switch_view(view)

    def _build_app(self, section: str) -> None:
        card, box = self._card(section, "Écran principal")
        self.view_choice = QComboBox()
        for key in (interfaces.PULSE, interfaces.CONSOLE):
            self.view_choice.addItem(interfaces.VIEWS[key], key)
        self.view_choice.setMinimumWidth(260)
        self.view_choice.activated.connect(lambda _row: self._on_view_choice())
        self._row(section, card, box, "Écran principal",
                  f"Écran Pulse, ou la console d'origine de {config.APP_NAME} (strips, styles d'interface, "
                  "thèmes). Le bouton « Écran Pulse » de son Master ramène ici.",
                  self.view_choice, "console reka pulse vue écran interface strips")
        self.ask_view_check = QCheckBox("Activé")
        self.ask_view_check.setChecked(bool(self._ctl.get_option("ui", "ask_view_on_start", False)))
        self.ask_view_check.toggled.connect(
            lambda on: self._ctl.set_option("ui", "ask_view_on_start", bool(on)))
        self._row(section, card, box, "Me demander l'écran au démarrage",
                  f"Choisir entre Pulse et la console {config.APP_NAME} à chaque lancement.",
                  self.ask_view_check, "démarrage lancement choix vue")

        card, box = self._card(section, "Fenêtre")
        self.tray_check = QCheckBox("Activé")
        self.tray_check.setChecked(bool(self._ctl.get_option("ui", "minimize_to_tray", False)))
        self.tray_check.toggled.connect(lambda on: self._ctl.set_option("ui", "minimize_to_tray", bool(on)))
        self._row(section, card, box, "Réduire dans la zone de notification",
                  f"{config.APP_NAME} reste actif en arrière-plan : le son continue de tourner.", self.tray_check,
                  "tray systray barre des tâches")
        self.media_check = QCheckBox("Activé")
        self.media_check.setChecked(bool(self._ctl.get_option("ui", "show_media", True)))
        self.media_check.toggled.connect(lambda on: self._ctl.set_ui_option("show_media", bool(on)))
        self._row(section, card, box, "Afficher la musique en cours",
                  "Titre et pochette du morceau joué, sur la sortie casque.", self.media_check,
                  "media lecture spotify")
        self.game_check = QCheckBox("Activé")
        self.game_check.setChecked(bool(self._ctl.get_option("ui", "game_mode", True)))
        self.game_check.toggled.connect(lambda on: self._ctl.set_ui_option("game_mode", bool(on)))
        self._row(section, card, box, "Mode léger en jeu",
                  "Un jeu en plein écran (ou en fenêtre sans bordure) est au premier plan : animations coupées "
                  "et niveaux redessinés moins souvent. Le son n'est pas touché.", self.game_check,
                  "jeu gaming performances fps processeur animations ralenti")
        self._row(section, card, box, "Taille de la fenêtre", "Revient à la taille et à la position d'origine.",
                  _button("Taille compacte", self._ctl.reset_window), "reset position compacte")

        card, box = self._card(section, "Discord")
        self.presence_check = QCheckBox("Activé")
        self.presence_check.setChecked(bool(self._ctl.get_option("discord", "rich_presence", True)))
        self.presence_check.toggled.connect(lambda on: self._on_presence("rich_presence", bool(on)))
        self._row(section, card, box, f"Afficher « Joue à {config.APP_NAME} »",
                  "Sur ton profil Discord, visible par tes amis.", self.presence_check,
                  "discord profil rich presence activité")
        self.live_choice = QComboBox()
        for key, label in LIVE_MODES.items():
            self.live_choice.addItem(label, key)
        self.live_choice.setMinimumWidth(260)
        self.live_choice.activated.connect(lambda _row: self._on_presence("live", self.live_choice.currentData()))
        self._row(section, card, box, "Ce que montre le profil",
                  "La musique : titre, artiste et pochette du morceau qui joue sur ce PC (pochette cherchée "
                  "sur Deezer). Le texte fixe s'écrit dans les réglages complets, onglet Discord.", self.live_choice,
                  "discord profil musique vst texte vivant")

        card, box = self._card(section, "Mises à jour")
        self.update_check = QCheckBox("Activé")
        self.update_check.setChecked(bool(self._ctl.get_option("update", "check_on_start", True)))
        self.update_check.toggled.connect(lambda on: self._ctl.set_option("update", "check_on_start", bool(on)))
        self._row(section, card, box, "Vérifier au démarrage", "Cherche une nouvelle version à chaque lancement.",
                  self.update_check, "version")
        self.update_button = _button("Rechercher", self._ctl.check_updates)
        self.update_button.setEnabled(self._ctl.updates_available())
        self._row(section, card, box, "Rechercher maintenant",
                  "" if self.update_button.isEnabled()
                  else "Indisponible dans cette version (développement ou démonstration).",
                  self.update_button, "version")

        card, box = self._card(section, "À propos")
        self._add(section, card, box, pages.make_label(f"{config.APP_NAME} {config.APP_VERSION}", kind="heading"),
                  "version")
        self._add(section, card, box,
                  _hint(f"Développé par {config.APP_AUTHORS}. Console de mixage pour Voicemeeter, "
                        "REAPER et les logiciels de musique."), "auteurs crédits")

    def _on_presence(self, key: str, value) -> None:
        self._ctl.set_discord_option(key, value)
        self.refresh_options()

    def refresh_options(self) -> None:
        """Options aussi modifiables dans la fenêtre des réglages complets : relues dans la config."""
        for check, section, key, default in (
                (self.media_check, "ui", "show_media", True), (self.game_check, "ui", "game_mode", True),
                (self.music_theme_check, "ui", "music_theme", False),
                (self.presence_check, "discord", "rich_presence", True)):
            check.blockSignals(True)
            check.setChecked(bool(self._ctl.get_option(section, key, default)))
            check.blockSignals(False)
        self.live_choice.setCurrentIndex(self.live_choice.findData(self._ctl.discord_live()))
        self.live_choice.setEnabled(self.presence_check.isChecked())

    # ------------------------------------------------------------- APPARENCE
    def _build_look(self, section: str) -> None:
        card, box = self._card(section, "Thème et couleurs")
        self.theme_button = _button("Changer…", lambda: self._ctl.open_advanced(SETTINGS_TAB_APPEARANCE),
                                    "Les thèmes de la console (43 thèmes prédéfinis, ou ta couleur)")
        self._row(section, card, box, "Thème",
                  f"Le même que la console {config.APP_NAME} : changer de thème recolore les deux écrans.",
                  self.theme_button, "thème couleur accent apparence sombre clair dracula nord")
        self.theme_label = pages.make_label("", kind="value")
        self._add(section, card, box, self.theme_label, "thème en cours")
        self._row(section, card, box, "Couleurs par élément",
                  "Knobs d'envoi (la couleur des câbles et des boutons Monitor, Mic Out…), fader, VU-mètres, "
                  "Muet, nom et fond de chaque canal : les mêmes que dans la console.",
                  _button("Personnaliser…", lambda: self._ctl.open_advanced(SETTINGS_TAB_COLORS),
                          "Couleur de chaque élément, pour toute la console ou un seul canal"),
                  "couleurs élément câbles knob fader vu muet canal personnaliser")
        self.music_theme_check = QCheckBox("Activé")
        self.music_theme_check.setChecked(bool(self._ctl.get_option("ui", "music_theme", False)))
        self.music_theme_check.toggled.connect(lambda on: self._ctl.set_ui_option("music_theme", bool(on)))
        self._row(section, card, box, "Suivre la musique",
                  "Les couleurs de la pochette du morceau en cours. Ton thème revient quand la musique s'arrête.",
                  self.music_theme_check, "musique pochette couleurs spotify thème")
        self.refresh_theme()

        card, box = self._card(section, "Affichage")
        self.effects_check = QCheckBox("Affiché")
        self.effects_check.setChecked(self._ctl.layout_flag("show_effects"))
        self.effects_check.toggled.connect(lambda on: self._ctl.set_layout_flag("show_effects", bool(on)))
        self._row(section, card, box, "VST dans chaque entrée",
                  "Les plugins de chaque entrée, à côté de son volume (comme le style Cantabile de la console).",
                  self.effects_check, "effets plugins vst ligne colonne")
        self.spectrum_check = QCheckBox("Affiché")
        self.spectrum_check.setChecked(self._ctl.spectrum_enabled())
        self.spectrum_check.setEnabled(self._ctl.has_spectrum())
        self.spectrum_check.toggled.connect(lambda on: self._ctl.set_ui_option("spectrum", bool(on)))
        self._row(section, card, box, "Spectre de chaque entrée",
                  "Le son de l'entrée après ses VST, des graves aux aigus, à côté de son volume. Le même "
                  "réglage que dans la console (avec REAPER, via l'effet « REKA Spectrum » que REKA installe)."
                  if self._ctl.has_spectrum() else
                  "Il lit le son dans REAPER ou dans le moteur d'effets REKA : choisis l'un d'eux "
                  "(Réglages avancés → Général → Effets) pour l'activer.",
                  self.spectrum_check, "spectre analyseur fréquences graves aigus visualiseur fft")
        self.log_check = QCheckBox("Affiché")
        self.log_check.setChecked(self._ctl.layout_flag("show_log"))
        self.log_check.toggled.connect(lambda on: self._ctl.set_layout_flag("show_log", bool(on)))
        self._row(section, card, box, "Journal à droite", "Les dernières actions, utile pour comprendre "
                  "ce qui a changé.", self.log_check, "historique colonne latérale")

        card, box = self._card(section, "Fond d'écran")
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        self.wallpaper_preview = QLabel()
        self.wallpaper_preview.setFixedSize(*PREVIEW_SIZE)
        self.wallpaper_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wallpaper_preview.setProperty("kind", "preview")
        row.addWidget(self.wallpaper_preview, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(6)
        text.addWidget(pages.make_label("Image d'arrière-plan", kind="title"))
        self.wallpaper_status = _hint("")
        text.addWidget(self.wallpaper_status)
        text.addStretch(1)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.wallpaper_choose = _button("Choisir une image…", self._choose_wallpaper,
                                        f"PNG, JPG, BMP ou WebP : elle est copiée dans le dossier de {config.APP_NAME}")
        self.wallpaper_clear = _button("Retirer", self._ctl.clear_wallpaper, "Revient au fond du thème")
        buttons.addWidget(self.wallpaper_choose)
        buttons.addWidget(self.wallpaper_clear)
        buttons.addStretch(1)
        text.addLayout(buttons)
        row.addLayout(text, 1)
        self._add(section, card, box, holder, "fond d'écran image arrière-plan wallpaper photo")

        card, box = self._card(section, "Lisibilité")
        self.darkness_slider, self.darkness_value, line = self._slider_row(
            "Assombrir l'image", "Plus c'est sombre, plus le texte se lit facilement.",
            "background_darkness", 0, round(wallpaper.MAX_DARKNESS * 100))
        self._add(section, card, box, line, "assombrissement luminosité fond")
        self.opacity_slider, self.opacity_value, line = self._slider_row(
            "Opacité des panneaux", "Baisse-la pour voir l'image à travers les cartes.",
            "panel_opacity", round(wallpaper.MIN_PANEL_OPACITY * 100), 100)
        self._add(section, card, box, line, "transparence verre cartes")
        self._add(section, card, box,
                  _hint(f"Image et opacité sont partagées avec la console {config.APP_NAME}. "
                        "Police et style des widgets : Avancé › Apparence."), "police")
        self.refresh_appearance()

    def refresh_theme(self) -> None:
        self.theme_label.setText(f"Thème en cours : {theme_text(self._ctl.ui_config())}")

    def _slider_row(self, title: str, hint: str, key: str, low: int, high: int):
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setFixedWidth(200)
        value = pages.make_label("", kind="value")
        value.setFixedWidth(48)
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(10)
        line.addWidget(slider)
        line.addWidget(value)
        slider.valueChanged.connect(
            lambda number, key=key, value=value, slider=slider: self._on_look(key, number, value, slider))
        slider.sliderReleased.connect(lambda key=key, slider=slider: self._ctl.set_look(key, slider.value() / 100))
        return slider, value, _row(title, hint, holder)

    def _on_look(self, key: str, number: int, value: QLabel, slider: QSlider) -> None:
        value.setText(f"{number} %")
        self._ctl.set_look(key, number / 100, save=not slider.isSliderDown())     # enregistré au relâchement

    def _choose_wallpaper(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une image d'arrière-plan", str(Path.home()),
                                              wallpaper.IMAGE_FILTER)
        if path:
            self._ctl.set_wallpaper(path)

    def refresh_appearance(self) -> None:
        """Remet les curseurs, l'aperçu et les boutons d'accord avec la config."""
        image = self._ctl.wallpaper_path()
        pixmap = QPixmap(str(image)) if image is not None else None
        has_image = pixmap is not None and not pixmap.isNull()
        for slider, value, key, default in (
                (self.darkness_slider, self.darkness_value, "background_darkness", wallpaper.DEFAULT_DARKNESS),
                (self.opacity_slider, self.opacity_value, "panel_opacity", wallpaper.DEFAULT_PANEL_OPACITY)):
            number = round((wallpaper.clamp_opacity if key == "panel_opacity" else wallpaper.clamp_darkness)(
                self._ctl.ui_value(key, default)) * 100)
            slider.blockSignals(True)
            slider.setValue(number)
            slider.blockSignals(False)
            value.setText(f"{number} %")
        self.darkness_slider.setEnabled(has_image)
        self.wallpaper_clear.setEnabled(has_image)
        if has_image and pixmap is not None:
            self.wallpaper_preview.setPixmap(self._thumbnail(pixmap))
            self.wallpaper_status.setText("Image personnalisée. Elle est cadrée pour remplir la fenêtre.")
        else:
            self.wallpaper_preview.setPixmap(QPixmap())
            self.wallpaper_preview.setText("Fond du thème")
            self.wallpaper_status.setText(f"Aucune image : le fond du thème de {config.APP_NAME}. "
                                          "Choisis une photo ou une illustration pour personnaliser les deux écrans.")

    @staticmethod
    def _thumbnail(pixmap: QPixmap) -> QPixmap:
        """L'image cadrée en 16/9 aux coins arrondis, à la taille de l'aperçu (moins la bordure)."""
        width, height = PREVIEW_SIZE[0] - 2, PREVIEW_SIZE[1] - 2
        cover = pixmap.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                              Qt.TransformationMode.SmoothTransformation)
        cover = cover.copy(QRect((cover.width() - width) // 2, (cover.height() - height) // 2, width, height))
        thumb = QPixmap(width, height)
        thumb.fill(Qt.GlobalColor.transparent)
        painter = QPainter(thumb)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, width, height), 9, 9)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, cover)
        painter.end()
        return thumb

    # ---------------------------------------------------------------- AUDIO
    def _build_audio(self, section: str) -> None:
        card, box = self._card(section, "Moteur audio")
        self.engine_label = pages.make_label("…", kind="heading")
        self._add(section, card, box, self.engine_label, "moteur voicemeeter état")
        self.engine_status = _hint("")
        self._add(section, card, box, self.engine_status, "moteur voicemeeter état connexion")
        self.restart_button = _button("Redémarrer", self._ctl.restart_engine)
        self.restart_row = _row("Redémarrer le moteur", "À essayer en cas de craquements ou de coupures.",
                                self.restart_button)
        self._add(section, card, box, self.restart_row, "redémarrer relancer craquements coupures")
        self._row(section, card, box, "Moteurs",
                  "Édition de Voicemeeter (Potato, Banana) et moteur d'effets (REAPER, intégré, FL Studio…).",
                  _button("Ouvrir…", lambda: self._ctl.open_advanced(SETTINGS_TAB_GENERAL)),
                  "voicemeeter potato banana reaper fl studio apo effets")
        self._row(section, card, box, "Périphériques", "Entrées et sorties physiques utilisées par la console.",
                  _button("Ouvrir…", lambda: self._ctl.open_advanced(SETTINGS_TAB_AUDIO)),
                  "micro casque carte son wdm asio")

        card, box = self._card(section, "Latence")
        self.buffer_choice = QComboBox()
        for samples, label in SettingsDialog.BUFFER_CHOICES:
            self.buffer_choice.addItem(label, samples)
        self.buffer_choice.setMinimumWidth(260)
        self.buffer_apply = _button("Appliquer", self._apply_buffer, "Voicemeeter redémarre son moteur audio")
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        line.addWidget(self.buffer_choice, 1)
        line.addWidget(self.buffer_apply)
        self._row(section, card, box, "Tampon audio",
                  "Plus il est petit, plus la voix arrive vite, mais plus il faut de CPU : si le son craque, "
                  "remonte d'un cran. Le moteur redémarre (coupure d'une seconde).", holder,
                  "buffer latence échantillons retard")
        self.refresh_buffer()

        card, box = self._card(section, "Options des moteurs")
        self.insert_check = self._option_check("voicemeeter", "manage_insert", True)
        self._row(section, card, box, "Insert automatique",
                  "Fait passer les entrées par leurs effets (insert Voicemeeter).", self.insert_check, "reaper fx")
        self.routing_check = self._option_check("reaper", "manage_routing", True)
        self._row(section, card, box, "Pistes REAPER automatiques",
                  "Crée une piste quand on ajoute un effet à une entrée qui n'en a pas.", self.routing_check,
                  "reaper plugin")
        self.close_check = QCheckBox("Activé")
        self.close_check.setChecked(bool(self._ctl.get_option("voicemeeter", "terminate_on_exit", True)))
        self.close_check.toggled.connect(
            lambda on: self._ctl.set_option("voicemeeter", "terminate_on_exit", bool(on)))
        self._row(section, card, box, "Fermer Voicemeeter en quittant", "", self.close_check, "quitter arrêt")

        self.fx_card, fx_box = self._card(section, "Effets")
        self.project_label = _hint("")
        self.project_button = _button("Changer de projet…", self._ctl.project_clicked)
        self._row(section, self.fx_card, fx_box, "Projet d'effets", "", self.project_button, "reaper rpp fichier")
        self._add(section, self.fx_card, fx_box, self.project_label, "projet")

    def _option_check(self, section: str, key: str, default: bool) -> QCheckBox:
        check = QCheckBox("Activé")
        check.setChecked(bool(self._ctl.get_option(section, key, default)))
        check.toggled.connect(lambda on: self._ctl.set_engine_option(section, key, bool(on)))
        return check

    def refresh_buffer(self) -> None:
        self.buffer_choice.setCurrentIndex(max(0, self.buffer_choice.findData(self._ctl.buffer_samples())))

    def _apply_buffer(self) -> None:
        self._ctl.apply_buffer(int(self.buffer_choice.currentData() or 0))

    def set_engine_status(self, ok: bool, text: str, detail: str = "") -> None:
        self.engine_label.setText(self._ctx.engine_title)
        self.engine_status.setText(("● " if ok else "○ ") + (detail or text))

    def set_project(self, text: str, tip: str = "") -> None:
        self.project_label.setText(tip or text)
        self.project_button.setText(text if len(text) <= 26 else text[:25] + "…")
        self.project_button.setToolTip(tip or text)

    # --------------------------------------------------------------- ENTRÉES
    def _build_inputs(self, section: str) -> None:
        card, box = self._card(section, "Noms des entrées")
        self._add(section, card, box,
                  _hint("Le nom est repris partout : patchbay, REAPER et Voicemeeter. "
                        "Entrée ou clic ailleurs pour valider."), "nom renommer entrée")
        self._inputs_holder = QWidget()
        self._inputs_grid = QGridLayout(self._inputs_holder)
        self._inputs_grid.setContentsMargins(0, 0, 0, 0)
        self._inputs_grid.setHorizontalSpacing(12)
        self._inputs_grid.setVerticalSpacing(8)
        self._inputs_grid.setColumnStretch(1, 1)
        self._add(section, card, box, self._inputs_holder, "nom renommer entrée")

    def _rebuild_inputs(self, names: list[str]) -> None:
        while self._inputs_grid.count():
            item = self._inputs_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._name_edits = []
        for index, name in enumerate(names):
            number = pages.make_label(str(index + 1), kind="num", center=True)
            number.setFixedWidth(22)
            edit = QLineEdit(name)
            edit.setMaxLength(NAME_MAX)
            edit.editingFinished.connect(lambda index=index, edit=edit: self._ctl.rename_to(index, edit.text()))
            self._name_edits.append(edit)
            self._inputs_grid.addWidget(number, index, 0)
            self._inputs_grid.addWidget(edit, index, 1)

    def showEvent(self, event) -> None:  # noqa: N802
        self.refresh_appearance()        # le fond a pu changer dans la fenêtre des réglages complets
        self.refresh_theme()
        self.refresh_buffer()
        self.refresh_options()
        super().showEvent(event)
        if self._pending is not None:
            QTimer.singleShot(0, self._jump)

    # ----------------------------------------------------------------- AVANCÉ
    def _build_advanced(self, section: str) -> None:
        card, box = self._card(section, "Réglages détaillés")
        self._add(section, card, box,
                  _hint(f"Tout le reste se règle dans la fenêtre des réglages complets de {config.APP_NAME} : "
                        "écoute au casque, micro synchronisé avec Discord, couleurs détaillées, polices, canaux."), "avancé détaillés")
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for title, tab in (("Interface", SETTINGS_TAB_INTERFACE), ("Apparence", SETTINGS_TAB_APPEARANCE),
                           ("Couleurs", SETTINGS_TAB_COLORS), ("Canaux", SETTINGS_TAB_CHANNELS)):
            row.addWidget(_button(title, lambda tab=tab: self._ctl.open_advanced(tab)))
        row.addStretch(1)
        row.addWidget(_button("Tous les réglages…", lambda: self._ctl.open_advanced()))
        self._add(section, card, box, holder, "apparence couleurs canaux polices tous réglages")

        card, box = self._card(section, "Données")
        self._row(section, card, box, f"Dossier de {config.APP_NAME}",
                  "Configuration, fond d'écran et journaux : utile pour une sauvegarde ou un dépannage.",
                  _button("Ouvrir le dossier", self._ctl.open_data_folder), "journal log config sauvegarde")

    # --------------------------------------------- interface commune des pages
    def rebuild(self, ctx: pages.PulseContext) -> None:
        self._ctx = ctx
        self.engine_label.setText(ctx.engine_title)
        self._rebuild_inputs(list(ctx.names))
        self.refresh_options()
        self.filter(self.search.text())          # effets et redémarrage : présents ou non selon le moteur

    def apply_names(self, names: list[str]) -> None:
        for edit, name in zip(self._name_edits, names):
            if not edit.hasFocus() and edit.text() != name:
                edit.setText(name)
