"""
Vue Mixes : la console disposée comme Elgato Wave Link, dans le style de REKA.

Au lieu d'une strip par entrée avec quatre knobs de routing, chaque source
(Microphone, Musique, Appels…) est une colonne avec **un curseur par mix** :
les mix sont les knobs de routing de REKA (Monitor, Mic Out, Discord, Obs, ou
ceux de config voicemeeter.routing), chacun relié à son bus Voicemeeter.

- curseur d'un mix = niveau d'envoi de la source vers ce bus (GainLayer, Potato) ;
- bouton sous le curseur = la source est envoyée dans ce mix ou coupée de ce mix ;
- maillon = curseurs liés (en bouger un déplace les autres d'autant) ;
- knob Gain, Muet, Apps et effets : les mêmes que sur la strip de la console.

À droite, le panneau « Mixes » règle chaque mix en entier : volume et Muet de son
bus, avec le niveau de sa sortie. Voicemeeter Banana n'a pas de niveaux d'envoi :
chaque colonne a alors un seul curseur (le volume de la source) et les boutons des
mix en dessous.

Comme les strips, la vue ne parle à aucun moteur : elle émet des signaux que la
fenêtre principale relaie (MainWindow._wire_strip pour les colonnes) et reçoit
l'état réel. Tout est dessiné avec les widgets de REKA (faders, VU-mètres, badge
FX, pills d'effets, knob), donc au thème, aux couleurs et au style d'interface en
cours.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from core.reaper_ctrl import TrackInfo
from core.voicemeeter_ctrl import SILENCE_DB, BusParams, StripParams
from ui import decor, glyphs, interfaces, styles
from ui.fader import FADER_MAX_DB, FADER_MIN_DB, Fader, format_db
from ui.knob import Knob
from ui.strip_widget import (APPS_BUTTON_WIDTH, BIG_APPS_WIDTH, BIG_MUTE_HEIGHT, MUTE_HEIGHT,
                             NAME_HEIGHT, AppsButton, EditableLabel, EffectsSection, make_section)
from ui.vu_meter import VuMeter

CARD_GAP = 12                  # écart entre deux colonnes
CARD_MIN_WIDTH = 150
MIX_COLUMN = 37                # un curseur de mix : fader compact + VU fin
MIX_SPACING = 3
CARD_PADDING = 6               # marges intérieures d'une colonne
SECTION_PADDING = 5
FX_HEIGHT = 116                # zone d'effets : environ quatre plugins visibles
ICON_SIZE = 30
GAIN_KNOB = 22
TOGGLE_SIZE = QSize(30, 24)
BIG_TOGGLE_SIZE = QSize(36, 32)
VU_BAR, VU_GAP = 2, 1          # VU-mètres des curseurs de mix
PANEL_COLUMN = 54              # panneau Mixes : une colonne par mix
PANEL_VU_BAR, PANEL_VU_GAP = 3, 2


@dataclass(frozen=True)
class MixInfo:
    """Un mix : un knob de routing de REKA et son bus Voicemeeter."""

    route: int
    label: str
    bus: str

    @property
    def glyph(self) -> str:
        return glyphs.mix_glyph(self.label, self.bus)


def mix_infos(labels: list[str], buses: tuple[str, ...] | list[str]) -> list[MixInfo]:
    return [MixInfo(route, label, buses[route] if route < len(buses) else "")
            for route, label in enumerate(labels)]


def card_width(mixes: int, sends: bool) -> int:
    """Largeur d'une colonne de source pour `mixes` curseurs (un seul sans niveaux d'envoi)."""
    columns = mixes if sends else 1
    inner = columns * MIX_COLUMN + (columns - 1) * MIX_SPACING
    return max(CARD_MIN_WIDTH, inner + 2 * (CARD_PADDING + SECTION_PADDING) + 4)


def mix_levels(levels: tuple[float, float], params: StripParams | None, route: int,
               sends: bool) -> tuple[float, float]:
    """Niveau d'une source dans un mix : son niveau post-fader, décalé de son niveau
    d'envoi vers ce bus ; silence si elle est coupée ou pas envoyée dans ce mix."""
    if params is None or params.mute or route >= len(params.routes) or not params.routes[route]:
        return SILENCE_DB, SILENCE_DB
    offset = params.sends[route] if sends and route < len(params.sends) else 0.0
    return tuple(level + offset if level > SILENCE_DB else SILENCE_DB for level in levels)


# --------------------------------------------------------------------------- #
# Petits widgets dessinés
# --------------------------------------------------------------------------- #
class GlyphButton(QAbstractButton):
    """Bouton à icône : allumé = rempli de la couleur de son élément ; éteint =
    icône grisée, barrée si `slashed` (source coupée de ce mix)."""

    def __init__(self, glyph: str, slashed: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.glyph = glyph
        self._slashed = slashed
        self.color_element = "fader"
        self.color_scope: int | str | None = None
        self.setCheckable(True)
        self.setFixedSize(TOGGLE_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_big(self, big: bool) -> None:
        self.setFixedSize(BIG_TOGGLE_SIZE if big else TOGGLE_SIZE)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        accent = styles.accent(self.color_element, self.color_scope)
        on = self.isChecked() and self.isEnabled()
        hover = self.underMouse() and self.isEnabled()
        if on:
            p.setPen(QPen(styles.color(accent, 0.3), 2) if styles.INTERFACE.glow
                     else QPen(QColor(accent), 1))
            fill = QColor(accent)
            p.setBrush(fill.lighter(112) if hover else fill)
            ink = QColor(styles.ink_on(accent))
        else:
            p.setPen(QPen(QColor(styles.accent_dim(self.color_element, self.color_scope)
                                 if hover else styles.BORDER_COLUMN), 1))
            p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BUTTON_BG))
            ink = QColor(styles.TEXT_SECONDARY if hover else styles.TEXT_MUTED)
        styles.draw_box(p, rect, 7, sunken=on)
        icon = rect.adjusted(rect.width() / 2 - 8, rect.height() / 2 - 8,
                             -(rect.width() / 2 - 8), -(rect.height() / 2 - 8))
        glyphs.draw(p, self.glyph, icon, ink, 1.4)
        if self._slashed and not on:
            p.setPen(QPen(QColor(styles.MUTE_ON_HOVER), 1.8, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap))
            p.drawLine(icon.bottomLeft(), icon.topRight())

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class ChannelIcon(QWidget):
    """Icône de la source, dans un carré arrondi aux couleurs du thème."""

    def __init__(self, glyph: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.glyph = glyph
        self.color_scope: int | None = None
        self.setFixedSize(ICON_SIZE, ICON_SIZE)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        accent = styles.accent("fader", self.color_scope)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(styles.accent_dim("fader", self.color_scope)), 1))
        p.setBrush(styles.color(accent, 0.14))
        styles.draw_box(p, rect, 8)
        glyphs.draw(p, self.glyph, rect.adjusted(6, 6, -6, -6), accent, 1.6)


def _label(text: str, name: str, align=Qt.AlignmentFlag.AlignCenter) -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setAlignment(align)
    return label


def _mute_button(text: str = "Muet") -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("muteButton")
    button.setCheckable(True)
    button.setFixedHeight(MUTE_HEIGHT)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _set_muted_look(label: QLabel, muted: bool) -> None:
    if label.property("muted") != muted:
        label.setProperty("muted", muted)
        label.style().unpolish(label)
        label.style().polish(label)


# --------------------------------------------------------------------------- #
# Colonne d'une source
# --------------------------------------------------------------------------- #
class ChannelCard(QFrame, EffectsSection):
    """Une source : icône et nom, effets, un curseur par mix (ou un seul sans
    niveaux d'envoi), maillon, Muet et Apps. Mêmes signaux que StripWidget pour
    ce qu'elle partage avec la strip (la fenêtre les relie de la même façon)."""

    gainChanged = Signal(int, float)
    muteToggled = Signal(int, bool)
    routeToggled = Signal(int, int, bool)
    sendChanged = Signal(int, int, float)
    renamed = Signal(int, str)
    chainToggled = Signal(int, bool)
    fxAddRequested = Signal(int)
    fxOpenRequested = Signal(int, int)
    fxBypassRequested = Signal(int, int, bool)
    fxRemoveRequested = Signal(int, int)
    fxMeasureRequested = Signal(int, int)
    fxMoveRequested = Signal(int, int, int, int, bool)
    appsRequested = Signal(int)
    linkToggled = Signal(int, bool)

    def __init__(self, index: int, name: str, mixes: list[MixInfo], sends: bool = True,
                 physical: bool = True, apps_button: bool = False, linked: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.mixes = list(mixes)
        self._sends = sends              # False : Banana, un seul curseur (volume de la source)
        self._track: TrackInfo | None = None
        self._params: StripParams | None = None
        self._density: str | None = None
        self.setObjectName("column")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setFixedWidth(card_width(len(self.mixes), sends))

        # --- en-tête : icône, nom, gain d'entrée
        self.icon = ChannelIcon(glyphs.channel_glyph(name, physical), self)
        self.name = EditableLabel(name, self)
        self.name.setFixedHeight(NAME_HEIGHT)
        self.name.edited.connect(lambda text: self.renamed.emit(self.index, text))
        self.gain_knob: Knob | None = None
        if sends:
            # Avec un curseur par mix, le volume de la source devient un petit knob
            self.gain_knob = Knob(diameter=GAIN_KNOB, checkable=False)
            self.gain_knob.valueChanged.connect(lambda db: self.gainChanged.emit(self.index, db))
            self.gain_knob.setToolTip("Gain de la source (avant les mix) — double-clic : 0 dB")

        # --- effets (comme la strip)
        self.fx_section = self._build_fx_section()

        # --- curseurs des mix
        self.mix_section = make_section()
        self.mix_section.setParent(self)
        self.faders: dict[int, Fader] = {}
        self.vus: dict[int, VuMeter] = {}
        self.values: dict[int, QLabel] = {}
        self.route_buttons: dict[int, GlyphButton] = {}
        self._build_mix_section()

        # --- pied : maillon, Muet, Apps
        self.link: GlyphButton | None = None
        if sends and len(self.mixes) > 1:
            self.link = GlyphButton("link", slashed=False, parent=self)
            self.link.setChecked(linked)
            self.link.toggled.connect(self._on_link)
            self._on_link(linked, emit=False)
        self.mute = _mute_button()
        self.mute.setParent(self)
        self.mute.toggled.connect(self._on_mute)
        self.apps: AppsButton | None = None
        if apps_button:
            self.apps = AppsButton(self)
            self.apps.clicked.connect(lambda: self.appsRequested.emit(self.index))

        for widget in (self.icon, self.fx_badge, self.fx_list, self.apps, self.link):
            if widget is not None:
                widget.color_scope = index
        if self.gain_knob is not None:
            self.gain_knob.color_element, self.gain_knob.color_scope = "fader", index
        self.set_density(styles.DENSITY)
        self.apply_colors()

    # ------------------------------------------------------------ construction
    def _build_mix_section(self) -> None:
        grid = QGridLayout(self.mix_section)
        grid.setContentsMargins(SECTION_PADDING, SECTION_PADDING + 2, SECTION_PADDING, SECTION_PADDING)
        grid.setHorizontalSpacing(MIX_SPACING)
        grid.setVerticalSpacing(4)
        sliders = self.mixes if self._sends else [None]     # None : volume de la source
        for column, mix in enumerate(sliders):
            key = mix.route if mix is not None else -1
            value = _label("0.0", "mixValue")
            fader = Fader(self.mix_section, compact=True)
            vu = VuMeter(channels=2, bar_width=VU_BAR, gap=VU_GAP, parent=self.mix_section)
            vu.color_scope = self.index
            fader.color_scope = self.index
            if mix is not None:
                fader.color_element = f"send{mix.route}"
                fader.setToolTip(f"{mix.label} ({mix.bus}) : niveau de « {self.strip_name()} » dans "
                                 "ce mix — Maj = fin · double-clic = 0 dB")
                fader.valueChanged.connect(lambda db, r=mix.route: self._on_send(r, db))
            else:
                fader.setToolTip("Volume de la source — Maj = fin · double-clic = 0 dB")
                fader.valueChanged.connect(self._on_gain)
            pair = QHBoxLayout()
            pair.setSpacing(1)
            pair.addWidget(fader)
            pair.addWidget(vu)
            grid.addWidget(value, 0, column)
            grid.addLayout(pair, 1, column, Qt.AlignmentFlag.AlignHCenter)
            self.faders[key], self.vus[key], self.values[key] = fader, vu, value
            if mix is not None:
                grid.addWidget(self._route_button(mix), 2, column, Qt.AlignmentFlag.AlignHCenter)
        if not self._sends:
            # Banana : les mix en boutons, sous le curseur unique
            row = QHBoxLayout()
            row.setSpacing(MIX_SPACING)
            row.addStretch(1)
            for mix in self.mixes:
                row.addWidget(self._route_button(mix))
            row.addStretch(1)
            grid.addLayout(row, 2, 0)
        grid.setRowStretch(1, 1)

    def _route_button(self, mix: MixInfo) -> GlyphButton:
        button = GlyphButton(mix.glyph, parent=self.mix_section)
        button.color_element, button.color_scope = f"send{mix.route}", self.index
        button.setChecked(True)
        button.toggled.connect(lambda on, m=mix: self._on_route(m, on))
        self.route_buttons[mix.route] = button
        self._route_tooltip(mix, True)
        return button

    def _route_tooltip(self, mix: MixInfo, on: bool) -> None:
        state = ("envoyée — clic pour la couper de ce mix" if on
                 else "coupée de ce mix — clic pour l'y envoyer")
        self.route_buttons[mix.route].setToolTip(f"{mix.label} ({mix.bus}) : {state}")

    # ------------------------------------------------------------ disposition
    def set_density(self, density: str) -> None:
        """Marges et écarts à la densité choisie, cibles tactiles du style."""
        big = styles.INTERFACE.big
        key = (density, styles.INTERFACE.decor, big, styles.INTERFACE.titles)
        if key == self._density:
            return
        self._density = key
        self.fx_title.setVisible(styles.INTERFACE.titles)
        factor = interfaces.density_factor(density)
        mute_height = BIG_MUTE_HEIGHT if big else MUTE_HEIGHT
        self.mute.setFixedHeight(mute_height)
        if self.apps is not None:
            self.apps.setFixedSize(BIG_APPS_WIDTH if big else APPS_BUTTON_WIDTH, mute_height)
        for button in (*self.route_buttons.values(), *([self.link] if self.link else [])):
            button.set_big(big)
        self.fx_section.setFixedHeight(round(FX_HEIGHT + (factor - 1) * 30))
        old = self.layout()
        if old is not None:
            from shiboken6 import delete as delete_now
            delete_now(old)
        layout = QVBoxLayout(self)
        extra = decor.decor_margins(horizontal=False)
        layout.setContentsMargins(*(round(m * factor) + e for m, e in
                                    zip((CARD_PADDING, CARD_PADDING + 2, CARD_PADDING, CARD_PADDING), extra)))
        layout.setSpacing(round(8 * factor))
        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(self.icon)
        header.addWidget(self.name, 1)
        if self.gain_knob is not None:
            header.addWidget(self.gain_knob)
        layout.addLayout(header)
        layout.addWidget(self.fx_section)
        layout.addWidget(self.mix_section, 1)
        footer = QHBoxLayout()
        footer.setSpacing(4)
        if self.link is not None:
            footer.addWidget(self.link)
        footer.addWidget(self.mute, 1)
        if self.apps is not None:
            footer.addWidget(self.apps)
        layout.addLayout(footer)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)            # fond et bordure (feuille de style)
        if styles.INTERFACE.decor:
            p = QPainter(self)
            decor.draw_decor(p, QRectF(self.rect()))

    def apply_colors(self) -> None:
        """Couleurs choisies (réglages → Couleurs) pour ce canal : Muet, nom, fond."""
        mute = styles.element_color("mute", self.index)
        sheet = styles.mute_style(mute) if mute else ""
        if self.mute.styleSheet() != sheet:
            self.mute.setStyleSheet(sheet)
        self.name.set_color(styles.element_color("name", self.index))
        panel = styles.element_color("panel", self.index)
        sheet = styles.panel_style(panel) if panel else ""
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)

    # ---------------------------------------------------- état venant des moteurs
    def set_params(self, params: StripParams) -> None:
        self._params = params
        if self.gain_knob is not None and not self.gain_knob.isInteracting():
            self.gain_knob.setValue(params.gain)
        if self.mute.isChecked() != params.mute:
            self.mute.blockSignals(True)
            self.mute.setChecked(params.mute)
            self.mute.blockSignals(False)
        for mix in self.mixes:
            routed = mix.route < len(params.routes) and params.routes[mix.route]
            button = self.route_buttons[mix.route]
            if button.isChecked() != routed:
                button.blockSignals(True)
                button.setChecked(routed)
                button.blockSignals(False)
                self._route_tooltip(mix, routed)
        if self._sends:
            for mix in self.mixes:
                if mix.route < len(params.sends):
                    self._show(mix.route, params.sends[mix.route])
        else:
            self._show(-1, params.gain)
        self._apply_mute_look()

    def set_levels(self, levels: tuple[float, float]) -> None:
        for key, vu in self.vus.items():
            if key < 0:
                vu.set_levels(levels if self._params is None or not self._params.mute
                              else (SILENCE_DB, SILENCE_DB))
            else:
                vu.set_levels(mix_levels(levels, self._params, key, self._sends))

    def strip_name(self) -> str:
        return self.name.text()

    def is_linked(self) -> bool:
        return self.link is not None and self.link.isChecked()

    # ------------------------------------------------------------ interne
    def _show(self, key: int, db: float) -> None:
        fader = self.faders[key]
        fader.setValue(db)
        if not fader.isInteracting():
            self.values[key].setText(format_db(fader.value()))

    def _apply_mute_look(self) -> None:
        params = self._params
        muted = self.mute.isChecked()
        for key, fader in self.faders.items():
            off = muted or (key >= 0 and params is not None
                            and not (key < len(params.routes) and params.routes[key]))
            fader.setMuted(off)
            _set_muted_look(self.values[key], off)

    def _on_send(self, route: int, db: float) -> None:
        old = self._params.sends[route] if self._params is not None and route < len(self._params.sends) else db
        self.values[route].setText(format_db(db))
        self.sendChanged.emit(self.index, route, db)
        if self.is_linked() and self._params is not None:
            # Curseurs liés : les autres mix suivent du même écart
            delta = db - old
            for mix in self.mixes:
                if mix.route == route or mix.route >= len(self._params.sends):
                    continue
                other = max(FADER_MIN_DB, min(FADER_MAX_DB, self._params.sends[mix.route] + delta))
                self.faders[mix.route].setValue(round(other, 1))
                self.values[mix.route].setText(format_db(other))
                self.sendChanged.emit(self.index, mix.route, round(other, 1))
        if self._params is not None:
            sends = list(self._params.sends)
            for mix in self.mixes:
                if mix.route < len(sends):
                    sends[mix.route] = self.faders[mix.route].value()
            self._params = StripParams(self._params.gain, self._params.mute, self._params.routes,
                                       tuple(sends), self._params.pads)

    def _on_gain(self, db: float) -> None:
        self.values[-1].setText(format_db(db))
        self.gainChanged.emit(self.index, db)

    def _on_route(self, mix: MixInfo, on: bool) -> None:
        self._route_tooltip(mix, on)
        if self._params is not None:
            routes = list(self._params.routes)
            if mix.route < len(routes):
                routes[mix.route] = on
            self._params = StripParams(self._params.gain, self._params.mute, tuple(routes),
                                       self._params.sends, self._params.pads)
        self._apply_mute_look()
        self.routeToggled.emit(self.index, mix.route, on)

    def _on_mute(self, muted: bool) -> None:
        self._apply_mute_look()
        self.muteToggled.emit(self.index, muted)

    def _on_link(self, on: bool, emit: bool = True) -> None:
        if self.link is not None:
            self.link.setToolTip("Curseurs liés : ils bougent ensemble — clic pour les délier" if on
                                 else "Lier les curseurs de cette source : en bouger un déplace "
                                      "les autres d'autant")
        if emit:
            self.linkToggled.emit(self.index, on)


# --------------------------------------------------------------------------- #
# Panneau des mix (bus)
# --------------------------------------------------------------------------- #
class MixesPanel(QFrame):
    """Volume, Muet et niveau de sortie de chaque mix (le bus de chaque knob)."""

    busGainChanged = Signal(int, float)     # (mix, dB)
    busMuteToggled = Signal(int, bool)

    def __init__(self, mixes: list[MixInfo], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.mixes = list(mixes)
        self.setObjectName("column")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.faders: dict[int, Fader] = {}
        self.vus: dict[int, VuMeter] = {}
        self.values: dict[int, QLabel] = {}
        self.mutes: dict[int, QPushButton] = {}
        self._buses: tuple[BusParams, ...] = ()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(8)
        title = _label("Mixes", "masterTitle", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(title)
        section = make_section()
        grid = QGridLayout(section)
        grid.setContentsMargins(6, 8, 6, 6)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(3)
        for column, mix in enumerate(self.mixes):
            icon = GlyphButton(mix.glyph, slashed=False, parent=section)
            icon.color_element = f"send{mix.route}"
            icon.setChecked(True)             # simple repère coloré, pas un bouton
            icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            name = _label(mix.label, "knobLabel")
            name.setToolTip(f"Mix « {mix.label} » : bus {mix.bus} de Voicemeeter")
            bus = _label(mix.bus, "mixBus")
            value = _label("0.0", "mixValue")
            fader = Fader(section, compact=True)
            fader.color_element = f"send{mix.route}"
            fader.setToolTip(f"Volume du mix « {mix.label} » (bus {mix.bus}) — Maj = fin · "
                             "double-clic = 0 dB")
            fader.valueChanged.connect(lambda db, r=mix.route: self._on_gain(r, db))
            vu = VuMeter(channels=2, bar_width=PANEL_VU_BAR, gap=PANEL_VU_GAP, parent=section)
            mute = _mute_button()
            mute.setToolTip(f"Couper tout le mix « {mix.label} » (bus {mix.bus})")
            mute.toggled.connect(lambda on, r=mix.route: self._on_mute(r, on))
            pair = QHBoxLayout()
            pair.setSpacing(2)
            pair.addWidget(fader)
            pair.addWidget(vu)
            grid.addWidget(icon, 0, column, Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(name, 1, column)
            grid.addWidget(bus, 2, column)
            grid.addWidget(value, 3, column)
            grid.addLayout(pair, 4, column, Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(mute, 5, column)
            grid.setColumnMinimumWidth(column, PANEL_COLUMN)
            self.faders[mix.route], self.vus[mix.route] = fader, vu
            self.values[mix.route], self.mutes[mix.route] = value, mute
        grid.setRowStretch(4, 1)
        layout.addWidget(section, 1)
        self.set_density(styles.DENSITY)

    def set_density(self, density: str) -> None:
        factor = interfaces.density_factor(density)
        extra = decor.decor_margins(horizontal=False)
        self.layout().setContentsMargins(*(round(m * factor) + e
                                           for m, e in zip((8, 10, 8, 8), extra)))
        self.layout().setSpacing(round(8 * factor))
        big = styles.INTERFACE.big
        for mute in self.mutes.values():
            mute.setFixedHeight(BIG_MUTE_HEIGHT if big else MUTE_HEIGHT)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if styles.INTERFACE.decor:
            p = QPainter(self)
            decor.draw_decor(p, QRectF(self.rect()))

    def set_buses(self, buses: tuple[BusParams, ...]) -> None:
        self._buses = tuple(buses)
        for mix in self.mixes:
            if mix.route >= len(buses):
                continue
            bus = buses[mix.route]
            fader = self.faders[mix.route]
            fader.setValue(bus.gain)
            if not fader.isInteracting():
                self.values[mix.route].setText(format_db(fader.value()))
            mute = self.mutes[mix.route]
            if mute.isChecked() != bus.mute:
                mute.blockSignals(True)
                mute.setChecked(bus.mute)
                mute.blockSignals(False)
            fader.setMuted(bus.mute)
            _set_muted_look(self.values[mix.route], bus.mute)

    def set_levels(self, buses: tuple[tuple[float, float], ...]) -> None:
        for mix in self.mixes:
            if mix.route < len(buses):
                self.vus[mix.route].set_levels(buses[mix.route])

    def _on_gain(self, route: int, db: float) -> None:
        self.values[route].setText(format_db(db))
        self.busGainChanged.emit(route, db)

    def _on_mute(self, route: int, muted: bool) -> None:
        self.faders[route].setMuted(muted)
        _set_muted_look(self.values[route], muted)
        self.busMuteToggled.emit(route, muted)


# --------------------------------------------------------------------------- #
# Vue complète
# --------------------------------------------------------------------------- #
class _ChannelScroll(QScrollArea):
    """Défilement horizontal des sources ; demande la place de toutes les colonnes
    (taille compacte de la fenêtre) mais accepte d'être plus étroit."""

    def sizeHint(self) -> QSize:  # noqa: N802
        widget = self.widget()
        if widget is None:
            return super().sizeHint()
        hint = widget.sizeHint()
        return QSize(hint.width() + 2 * self.frameWidth(), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        widget = self.widget()
        height = widget.minimumSizeHint().height() if widget is not None else 0
        return QSize(CARD_MIN_WIDTH + 2 * CARD_GAP, height)


class MixesView(QWidget):
    """Les colonnes des sources (défilantes) et le panneau des mix."""

    def __init__(self, names: list[str], mixes: list[MixInfo], sends: bool = True,
                 physical: list[bool] | None = None, apps: list[bool] | None = None,
                 links: list[bool] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.mixes = list(mixes)
        physical = physical or [True] * len(names)
        apps = apps or [False] * len(names)
        links = links or []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CARD_GAP)
        self.scroll = _ChannelScroll()
        self.scroll.setObjectName("tabScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.viewport().setAutoFillBackground(False)
        holder = QWidget()
        holder.setAutoFillBackground(False)
        self.card_box = QHBoxLayout(holder)
        self.card_box.setContentsMargins(0, 0, 0, 0)
        self.card_box.setSpacing(CARD_GAP)
        self.cards: list[ChannelCard] = []
        for index, name in enumerate(names):
            card = ChannelCard(index, name, self.mixes, sends=sends, physical=physical[index],
                               apps_button=apps[index],
                               linked=bool(links[index]) if index < len(links) else False)
            self.card_box.addWidget(card)
            self.cards.append(card)
        self.card_box.addStretch(1)
        self.scroll.setWidget(holder)
        layout.addWidget(self.scroll, 1)
        self.panel = MixesPanel(self.mixes)
        layout.addWidget(self.panel)

    def set_params(self, params) -> None:
        for card, strip in zip(self.cards, params.strips):
            card.set_params(strip)
        self.panel.set_buses(getattr(params, "buses", ()))

    def set_levels(self, levels) -> None:
        for card, strip in zip(self.cards, levels.strips):
            card.set_levels(strip)
        self.panel.set_levels(getattr(levels, "buses", ()))

    def set_density(self, density: str) -> None:
        gap = styles.spacing(CARD_GAP)
        self.card_box.setSpacing(gap)
        self.layout().setSpacing(gap)
        for card in self.cards:
            card.set_density(density)
        self.panel.set_density(density)

    def apply_colors(self) -> None:
        for card in self.cards:
            card.apply_colors()
