"""
Pages de l'écran Pulse : Routing (la page principale), Effets.

La page principale réunit ce qui était réparti sur le tableau de bord, le mixeur et la matrice : une ligne
par entrée, comme dans le style Cantabile de la console (nom, Muet et Solo ; ses VST ; son volume avec le
fader et le VU-mètre stéréo couchés), posée à côté du patchbay qui la relie à ses sorties, les réglages fins
de l'entrée sélectionnée (envois vers Monitor, Mic Out… avec leur niveau, Intellipan) et le journal des
actions. La ligne du casque montre l'égaliseur animé à la place des VST, et ses pastilles EQ et 3D.

Tout reprend la console REKA : ses widgets (fader, VU-mètre, pills d'effets, boutons Muet et Solo), ses
couleurs (thème en cours) et les couleurs choisies par canal dans ⚙ → Couleurs (fader, VU-mètres, Muet,
nom, fond, badge FX, knobs d'envoi).

Chaque page reçoit le contexte de la console (noms, sorties, capacités du moteur) quand les tranches
sont (re)créées, puis les paramètres et les niveaux des moteurs. Les actions de l'utilisateur
repartent vers `ctl` (la vue principale), qui les envoie au moteur et les écrit dans le journal.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from core import pulse_model as pm
from core.voicemeeter_ctrl import MixerLevels, MixerParams, StripParams
from ui import pulse_style as style
from ui import pulse_widgets as pw
from ui import styles
from ui.fader import Fader, format_db
from ui.intellipan import IntelliPad
from ui.master_widget import ListenToggle
from ui.spectrum import SpectrumView
from ui.strip_widget import VU_BAR_WIDTH, VU_GAP, FxSection
from ui.vu_meter import ClipLed, VuMeter

PAGE_MARGIN = 16               # marge autour de chaque page
GAP = 12                       # espace entre deux cartes
CARD_PAD = 14                  # marge intérieure d'une carte
ROW_H = pm.PATCH_ROW_H - pm.PATCH_ROW_GAP     # hauteur d'une ligne de mixage : le port du patchbay est à son milieu
ROW_HEAD_WIDTH = 104           # nom, Muet et Solo
ROW_FX_WIDTH = 182             # VST de l'entrée (ou égaliseur animé du casque)
ROW_VALUE_WIDTH = 58           # « -12.0 dB »
ROW_SPECTRUM_WIDTH = 132       # analyseur de spectre de l'entrée (⚙ → Interface → Spectre)
SPECTRUM_EXTRA_WIDTH = ROW_SPECTRUM_WIDTH + 8   # ce qu'il ajoute à la largeur des lignes
STRIPS_MIN_WIDTH = 536         # largeur des lignes de mixage (elles s'élargissent avec la fenêtre, jusqu'à…)
STRIPS_MAX_WIDTH = 680         # … cette largeur à côté du patchbay,
STRIPS_SOLO_WIDTH = 960        # … et celle-ci quand il n'y a pas de patchbay (mode autonome)
SIDE_WIDTH = 256               # colonne de droite : entrée sélectionnée, journal
SEND_BUTTON_WIDTH = 78         # bouton d'envoi de l'inspecteur (avec son curseur de niveau)
SEND_VALUE_WIDTH = 50          # « −12.5 dB »
LOG_MIN_HEIGHT = 130
LOGO_FONT_PX = 13              # logo ASCII du journal (le texte du journal est en 11 px)


@dataclass
class PulseContext:
    """Ce que les pages savent de la console en cours."""

    names: list[str] = field(default_factory=list)
    virtual: list[bool] = field(default_factory=list)
    outputs: tuple[pm.Output, ...] = ()
    routing: bool = True          # le moteur a des bus (Voicemeeter) : Patchbay, envois
    pan: bool = True
    dynamics: bool = True
    fx: bool = True               # le moteur a une chaîne d'effets
    sends: bool = False           # niveaux d'envoi réglables (Voicemeeter Potato : knobs de la console)
    engine_title: str = "Voicemeeter"
    master_title: str = "Casque"


def make_label(text: str = "", kind: str = "", dim: bool = False, center: bool = False) -> QLabel:
    label = QLabel(text)
    if kind:
        label.setProperty("kind", kind)
    if dim:
        label.setProperty("dim", True)
    if center:
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def make_frame(kind: str) -> QFrame:
    frame = QFrame()
    frame.setProperty("kind", kind)
    return frame


def make_card(title: str = "", kind: str = "col") -> tuple[QFrame, QVBoxLayout]:
    """Une carte arrondie (titre facultatif) et sa disposition verticale, avec des marges régulières."""
    frame = make_frame(kind)
    box = QVBoxLayout(frame)
    box.setContentsMargins(CARD_PAD, CARD_PAD - 2, CARD_PAD, CARD_PAD)
    box.setSpacing(10)
    if title:
        box.addWidget(make_label(title, kind="caption"))
    return frame, box


def page_layout(page: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(page)
    layout.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
    layout.setSpacing(GAP)
    return layout


def make_scroll(horizontal: bool = False) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    if not horizontal:
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return scroll


def replace_content(scroll: QScrollArea, widget: QWidget) -> None:
    """Remplace le contenu d'une zone défilante. L'ancien est détruit plus tard (`deleteLater`) :
    l'action qui a provoqué le remplacement est peut-être encore en cours dans l'un de ses boutons."""
    old = scroll.takeWidget()
    scroll.setWidget(widget)
    if old is not None:
        old.hide()
        old.deleteLater()


def set_property(widget: QWidget, name: str, value) -> None:
    """Change une propriété lue par la feuille de style (`[selected="true"]`) et fait redessiner le widget."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


# --------------------------------------------------------------------------- #
# Commandes d'une entrée
# --------------------------------------------------------------------------- #
class StripControls:
    """Les commandes d'une entrée, celles de la console : fader et VU-mètre stéréo couchés, voyant de
    saturation, valeur en dB, Muet et Solo (et un bouton par envoi si on le demande). Le conteneur les
    range ; cette classe les crée, les relie à `ctl` et les tient à jour. Seul un geste de l'utilisateur
    renvoie une commande : les valeurs venues du moteur ne repartent pas (pas de boucle)."""

    def __init__(self, ctl, index: int, outputs: tuple[pm.Output, ...], routing: bool = True,
                 master: bool = False) -> None:
        self.index = index
        scope = styles.MASTER_SCOPE if master else index
        self.fader = Fader(orientation=Qt.Orientation.Horizontal)
        self.fader.color_scope = scope
        self.vu = VuMeter(channels=2, bar_width=VU_BAR_WIDTH, gap=VU_GAP, orientation=Qt.Orientation.Horizontal)
        self.vu.color_scope = scope
        self.clip = ClipLed()
        self.value_label = QLabel()
        self.value_label.setObjectName("faderValue")
        self.value_label.setTextFormat(Qt.TextFormat.RichText)
        self.mute = pw.toggle_button("Muet", tip="Couper cette entrée", role="mute")
        self.solo = pw.toggle_button("Solo", tip="N'écouter que cette entrée (coupe les autres)", role="solo")
        self.routes: list[QPushButton] = []
        if routing:
            for output in outputs:
                button = pw.toggle_button(output.label, tip=f"Envoyer vers {output.title}", bus=output.kind)
                button.clicked.connect(lambda checked=False, j=output.index: ctl.set_route(index, j, checked))
                self.routes.append(button)
        self.fader.valueChanged.connect(lambda db: self._on_gain(ctl, db))
        self.mute.clicked.connect(lambda checked=False: ctl.set_mute(index, checked))
        self.solo.clicked.connect(lambda checked=False: ctl.set_solo(index, checked))
        self.show_value(0.0)

    def _on_gain(self, ctl, db: float) -> None:
        self.show_value(db)
        ctl.set_gain(self.index, db)

    def show_value(self, db: float) -> None:
        self.value_label.setText(f"{format_db(db)}<span style='color:{styles.TEXT_MUTED}; font-size:9px;'>"
                                 " dB</span>")

    def set_gain(self, db: float) -> None:
        """Gain venu du moteur (ignoré pendant que l'utilisateur tient le fader)."""
        self.fader.setValue(db)
        if not self.fader.isInteracting():
            self.show_value(db)

    def apply(self, strip: StripParams, solo: bool) -> None:
        self.set_gain(strip.gain)
        pw.set_checked(self.mute, strip.mute)
        pw.set_checked(self.solo, solo)
        self.fader.setMuted(strip.mute)
        set_property(self.value_label, "muted", bool(strip.mute))
        for j, button in enumerate(self.routes):
            pw.set_checked(button, j < len(strip.routes) and bool(strip.routes[j]))

    def apply_levels(self, pair) -> None:
        self.vu.set_levels(tuple(pair) if pair else ())
        self.clip.set_lit(self.vu.is_clipping())


class Page(QWidget):
    """Interface commune des pages (rien à faire par défaut)."""

    def rebuild(self, ctx: PulseContext) -> None:
        pass

    def apply_params(self, params: MixerParams, solos: list[bool]) -> None:
        pass

    def apply_levels(self, levels: MixerLevels) -> None:
        pass

    def apply_names(self, names: list[str]) -> None:
        pass

    def refresh_colors(self, opacity: float) -> None:
        """Le thème ou les couleurs de REKA ont changé : recolorer ce qui est posé à la main."""


class _MasterCtl:
    """Le curseur du casque règle le gain du bus casque, pas celui d'une entrée."""

    def __init__(self, ctl) -> None:
        self._ctl = ctl

    def set_gain(self, _index: int, db: float) -> None:
        self._ctl.set_headphone(db)

    def set_mute(self, *_args) -> None:
        pass

    def set_solo(self, *_args) -> None:
        pass

    def set_route(self, *_args) -> None:
        pass


# --------------------------------------------------------------------------- #
# Page principale : lignes de mixage et patchbay
# --------------------------------------------------------------------------- #
class StripRow(QFrame):
    """Une entrée sur une ligne, comme dans le style Cantabile de la console : à gauche son nom, Muet et
    Solo ; au milieu ses VST (clic : ouvrir, clic droit : bypass / supprimer, glisser : déplacer, « + » :
    ajouter) ; puis, si on l'a demandé, son analyseur de spectre (le son après ses VST, des graves aux
    aigus) ; à droite son volume, fader et VU-mètre stéréo couchés. Sa hauteur est fixe (`ROW_H`) : le
    port du patchbay est pile à son milieu. Un clic sur la ligne la sélectionne (ses envois et sa position
    s'affichent sous le patchbay) ; le clic droit ouvre son menu.

    La ligne du casque n'a ni Muet ni Solo ni VST, ne se sélectionne pas, et montre à leur place
    l'égaliseur animé de la console, au rythme du casque."""

    def __init__(self, ctl, index: int, name: str, *, virtual: bool = False, master: bool = False,
                 on_select: Callable[[int], None] | None = None) -> None:
        super().__init__()
        self.setProperty("kind", "row")
        self.setProperty("selected", False)
        self.setFixedHeight(ROW_H)
        self._ctl, self._index, self._master, self._on_select = ctl, index, master, on_select
        self.controls = StripControls(_MasterCtl(ctl) if master else ctl, index, (), routing=False, master=master)
        self.fx: FxSection | None = None
        self.visualizer: pw.SoundVisualizer | None = None
        self.spectrum: SpectrumView | None = None
        self.spectrum_section: QFrame | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 5, 10, 5)
        row.setSpacing(8)

        head = QWidget()
        head.setFixedWidth(ROW_HEAD_WIDTH)
        head_box = QVBoxLayout(head)
        head_box.setContentsMargins(0, 2, 0, 2)
        head_box.setSpacing(6)
        self.name_label = make_label("", kind="title")
        self.name_label.setProperty("virtual", bool(virtual))      # entrée virtuelle : nom grisé, en italique
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head_box.addWidget(self.name_label)
        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        buttons.addWidget(self.controls.mute)
        buttons.addWidget(self.controls.solo)
        head_box.addLayout(buttons)
        head_box.addStretch(1)
        self.listen: dict[str, ListenToggle] = {}
        if master:
            self.controls.mute.hide()
            self.controls.solo.hide()
            for key, label in (("eq", "EQ"), ("surround", "3D")):      # comme sous le knob Casque du Master
                toggle = ListenToggle(key, label)
                toggle.clicked.connect(lambda checked=False, key=key: ctl.toggle_listen(key, checked))
                buttons.addWidget(toggle)
                self.listen[key] = toggle
            self.listen["eq"].setToolTip("Égalisation du casque (profil AutoEQ) : clic pour l'allumer")
            self.listen["surround"].setToolTip("Son surround virtuel : clic pour l'allumer")
            head_box.addWidget(make_label("Sortie casque", dim=True))
        row.addWidget(head)

        if master:
            self.visualizer = pw.SoundVisualizer()
            self.visualizer.setFixedWidth(ROW_FX_WIDTH)
            row.addWidget(self.visualizer)
        else:
            self.fx = FxSection(index, compact=True)
            self.fx.setFixedWidth(ROW_FX_WIDTH)
            self.fx.chainToggled.connect(lambda on: ctl.fx_chain(index, on))
            self.fx.addRequested.connect(lambda: ctl.fx_add(index))
            self.fx.openRequested.connect(lambda k: ctl.fx_open(index, k))
            self.fx.bypassRequested.connect(lambda k, on: ctl.fx_bypass(index, k, on))
            self.fx.removeRequested.connect(lambda k: ctl.fx_remove(index, k))
            self.fx.measureRequested.connect(lambda k: ctl.fx_measure(index, k))
            self.fx.moveRequested.connect(lambda strip, k, gap, copy: ctl.fx_move(strip, k, index, gap, copy))
            row.addWidget(self.fx)
            # Analyseur de spectre (REAPER ou moteur REKA) : comme dans la console, sur demande
            self.spectrum_section = QFrame()
            self.spectrum_section.setObjectName("section")
            self.spectrum_section.setFixedWidth(ROW_SPECTRUM_WIDTH)
            spectrum_box = QVBoxLayout(self.spectrum_section)
            spectrum_box.setContentsMargins(4, 4, 4, 4)
            self.spectrum = SpectrumView()
            self.spectrum.color_scope = index
            spectrum_box.addWidget(self.spectrum)
            self.spectrum_section.hide()
            row.addWidget(self.spectrum_section)

        volume = QFrame()
        volume.setObjectName("section")
        volume_box = QHBoxLayout(volume)
        volume_box.setContentsMargins(8, 2, 8, 2)
        volume_box.setSpacing(6)
        volume_box.addWidget(self.controls.clip, 0, Qt.AlignmentFlag.AlignVCenter)
        body = QVBoxLayout()
        body.setSpacing(2)
        body.addStretch(1)
        body.addWidget(self.controls.fader)
        body.addWidget(self.controls.vu)
        body.addStretch(1)
        volume_box.addLayout(body, 1)
        self.controls.value_label.setFixedWidth(ROW_VALUE_WIDTH)
        self.controls.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        volume_box.addWidget(self.controls.value_label, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(volume, 1)
        self.controls.fader.setToolTip(
            ("Volume du casque" if master else "Volume de l'entrée")
            + " : glisser pour régler · Maj = réglage fin · double-clic = 0 dB")
        if not master:
            self.setToolTip("Clic : ses envois et sa position à droite · clic droit : options")
        self.set_name(name)
        self.apply_colors()

    def apply_colors(self, opacity: float = 1.0) -> None:
        """Couleurs de la console pour ce canal (⚙ → Couleurs) : Muet, nom et fond en feuille de style ; le
        fader, le VU-mètre, le badge FX et les pills lisent les leurs en se redessinant."""
        self.setStyleSheet(style.strip_sheet(self._index, self._master, opacity))
        for widget in self.findChildren(QWidget):
            widget.update()

    def set_listen(self, eq: bool, surround: bool, has_profile: bool, eq_name: str) -> None:
        """Pastilles EQ / 3D de la ligne du casque (les mêmes que sous le knob Casque du Master)."""
        if not self.listen:
            return
        for key, on in (("eq", eq), ("surround", surround)):
            if self.listen[key].isChecked() != on:
                self.listen[key].setChecked(on)
        self.listen["eq"].setToolTip(
            f"Égalisation du casque « {eq_name} » {'allumée' if eq else 'éteinte'} : clic pour "
            f"{'l’éteindre' if eq else 'l’allumer'}" if has_profile
            else "Égalisation du casque : clic pour choisir ton casque (profil AutoEQ)")
        self.listen["surround"].setToolTip(f"Son surround virtuel {'allumé' if surround else 'éteint'} : clic pour "
                                           f"{'l’éteindre' if surround else 'l’allumer'}")

    def set_effects_visible(self, on: bool) -> None:
        """VST de l'entrée affichés (réglage « Affichage », et moteur qui gère des effets)."""
        if self.fx is not None:
            self.fx.setVisible(on)

    def set_spectrum_visible(self, on: bool) -> None:
        """Analyseur de spectre de l'entrée affiché ou caché (il retombe à plat quand il se cache)."""
        if self.spectrum_section is None or self.spectrum is None:
            return
        if not on:
            self.spectrum.reset()
        self.spectrum_section.setVisible(on)

    def spectrum_shown(self) -> bool:
        return self.spectrum_section is not None and not self.spectrum_section.isHidden()

    def set_name(self, name: str) -> None:
        self.name_label.setText(pw.elide(name, ROW_HEAD_WIDTH, 12, True))
        self.name_label.setToolTip(name)

    def set_selected(self, on: bool) -> None:
        set_property(self, "selected", bool(on))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._on_select is not None and not self._master and event.button() == Qt.MouseButton.LeftButton:
            self._on_select(self._index)
            focus = getattr(self._ctl, "focus_keys", None)          # les raccourcis (M, S, ↑ ↓…) visent cette ligne
            if callable(focus):
                focus()
        super().mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if self._master:
            event.ignore()
            return
        self._ctl.strip_menu(self._index, event.globalPos())
        event.accept()


class _Knob:
    """Un curseur nommé, avec sa valeur écrite à droite (panoramique, compresseur, gate). Le double-clic
    le remet à zéro (neutre) ; `show_value` range une valeur venue du moteur sans rien lui renvoyer."""

    def __init__(self, title: str, value_range: tuple[int, int], tip: str, to_slider: Callable[[float], int],
                 from_slider: Callable[[int], float], fmt: Callable[[float], str],
                 send: Callable[[float], None]) -> None:
        self._to_slider, self._from_slider, self._fmt, self._send = to_slider, from_slider, fmt, send
        self.group = QWidget()
        row = QHBoxLayout(self.group)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        caption = make_label(title, kind="caption")
        self.slider = pw.ResetSlider(Qt.Orientation.Horizontal, 0)
        self.slider.setRange(*value_range)
        self.slider.setToolTip(f"{tip} (double-clic : neutre)")
        self.value = make_label(fmt(from_slider(0)), kind="num")
        self.value.setFixedWidth(46)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.slider.valueChanged.connect(self._changed)
        row.addWidget(caption)
        row.addWidget(self.slider, 1)
        row.addWidget(self.value)

    def _changed(self, number: int) -> None:
        value = self._from_slider(number)
        self.value.setText(self._fmt(value))
        self._send(value)

    def show_value(self, value: float) -> None:
        self.slider.set_quiet(self._to_slider(value))
        if not self.slider.isSliderDown():
            self.value.setText(self._fmt(value))


class StripInspector(QFrame):
    """Les réglages fins de l'entrée sélectionnée : envois vers les sorties (Monitor, Mic Out…, chacun dans
    la couleur de son knob) avec leur niveau quand le moteur le permet (Voicemeeter Potato : les knobs de la
    console), l'Intellipan de la console (voix, position, effets), compresseur et gate (absents dans REKA)."""

    def __init__(self, ctl) -> None:
        super().__init__()
        self.setProperty("kind", "col")
        self._ctl = ctl
        self._ctx = PulseContext()
        self._index = 0
        self._routes: list[QPushButton] = []
        self._sends: list[tuple[pw.ResetSlider, QLabel]] = []
        self.pad: IntelliPad | None = None
        self._pad_key: tuple | None = None            # (entrée, modes, physique) du pad affiché
        box = QVBoxLayout(self)
        box.setContentsMargins(CARD_PAD, CARD_PAD - 2, CARD_PAD, CARD_PAD)
        box.setSpacing(8)

        box.addWidget(make_label("Entrée sélectionnée", kind="caption"))
        self.title = make_label("", kind="heading")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title.setToolTip("Clic sur une ligne à gauche pour choisir l'entrée (ou ↑ ↓)")
        box.addWidget(self.title)
        self.routes_caption = make_label("Envoyer vers", kind="caption")
        box.addWidget(self.routes_caption)
        self._routes_box = QGridLayout()
        self._routes_box.setHorizontalSpacing(6)
        self._routes_box.setVerticalSpacing(4)
        box.addLayout(self._routes_box)

        self.pad_caption = make_label("Intellipan", kind="caption")
        box.addWidget(self.pad_caption)
        self._pad_box = QVBoxLayout()
        self._pad_box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(self._pad_box)

        self.sliders = QWidget()
        row = QVBoxLayout(self.sliders)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(8)
        self.comp = _Knob("Compresseur", pm.KNOB_SLIDER_RANGE, "Compresseur", pm.knob_to_slider, pm.slider_to_knob,
                          lambda x: f"{x:.1f}", lambda value: ctl.set_comp(self._index, value))
        self.gate = _Knob("Gate", pm.KNOB_SLIDER_RANGE, "Gate", pm.knob_to_slider, pm.slider_to_knob,
                          lambda x: f"{x:.1f}", lambda value: ctl.set_gate(self._index, value))
        for knob in (self.comp, self.gate):
            row.addWidget(knob.group, 1)
        box.addWidget(self.sliders)

    def rebuild(self, ctx: PulseContext) -> None:
        """Un bouton d'envoi par sortie (Monitor, Mic Out…) et, si le moteur le permet, son curseur de niveau ;
        refaits quand les sorties changent."""
        self._ctx = ctx
        while self._routes_box.count():
            item = self._routes_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._routes, self._sends = [], []
        if ctx.routing:
            for n, output in enumerate(ctx.outputs):
                button = pw.toggle_button(output.label, tip=f"Envoyer vers {output.title}", bus=output.kind)
                button.clicked.connect(
                    lambda checked=False, j=output.index: self._ctl.set_route(self._index, j, checked))
                self._routes.append(button)
                if not ctx.sends:                     # Banana : de simples interrupteurs, sur deux colonnes
                    self._routes_box.addWidget(button, n // 2, n % 2)
                    continue
                button.setFixedWidth(SEND_BUTTON_WIDTH)
                slider = pw.ResetSlider(Qt.Orientation.Horizontal, 0)
                slider.setRange(*pm.GAIN_SLIDER_RANGE)
                slider.setSingleStep(pm.GAIN_SLIDER_STEP)
                slider.setPageStep(pm.GAIN_SLIDER_STEP * 6)
                slider.setToolTip(f"Niveau d'envoi vers {output.title} (le knob de la console) · "
                                  "double-clic : 0 dB · molette sur le câble : aussi")
                value = make_label(pm.format_send(0.0), kind="num")
                value.setFixedWidth(SEND_VALUE_WIDTH)
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                slider.valueChanged.connect(
                    lambda number, j=output.index, value=value: self._on_send(j, number, value))
                self._sends.append((slider, value))
                self._routes_box.addWidget(button, n, 0)
                self._routes_box.addWidget(slider, n, 1)
                self._routes_box.addWidget(value, n, 2)
            self._routes_box.setColumnStretch(1, 1 if ctx.sends else 0)
        self.routes_caption.setVisible(bool(self._routes))
        self._pad_key = None                          # le pad sera refait pour l'entrée affichée

    def _on_send(self, output: int, number: int, value: QLabel) -> None:
        db = pm.slider_to_gain(round(number / pm.GAIN_SLIDER_STEP) * pm.GAIN_SLIDER_STEP)    # par 0,5 dB
        value.setText(pm.format_send(db))
        self._ctl.set_send(self._index, output, db)

    def send_slider(self, output: int) -> pw.ResetSlider | None:
        return self._sends[output][0] if 0 <= output < len(self._sends) else None

    def _ensure_pad(self, index: int) -> None:
        """L'Intellipan de l'entrée affichée (ses modes : voix, position, effets ; position seule en virtuel)."""
        modes = tuple(self._ctl.pad_modes(index)) if self._ctx.pan else ()
        key = (index, modes, bool(self._ctl.is_physical(index)) if modes else False)
        if key == self._pad_key:
            return
        self._pad_key = key
        if self.pad is not None:
            self._pad_box.removeWidget(self.pad)
            self.pad.hide()
            self.pad.deleteLater()
            self.pad = None
        if modes:
            self.pad = IntelliPad(modes, key[2], self._ctl.pad_mode(index))
            self.pad.color_scope = index
            self.pad.moved.connect(lambda mode, x, y, i=index: self._ctl.set_pad(i, mode, x, y))
            self.pad.modeChanged.connect(lambda mode, i=index: self._ctl.pad_mode_changed(i, mode))
            self._pad_box.addWidget(self.pad)
        self.pad_caption.setVisible(self.pad is not None)

    def show_strip(self, index: int, name: str, strip: StripParams | None) -> None:
        self._index = index
        self.title.setText(name)
        self.refresh_colors()
        self._ensure_pad(index)
        if strip is None:                         # le moteur n'a encore rien envoyé
            self.sliders.setVisible(False)
            return
        for j, button in enumerate(self._routes):
            on = j < len(strip.routes) and bool(strip.routes[j])
            pw.set_checked(button, on)
            if j < len(self._sends):
                slider, value = self._sends[j]
                db = pm.send_db(strip, j)
                slider.set_quiet(pm.gain_to_slider(db))
                if not slider.isSliderDown():
                    value.setText(pm.format_send(db))
                set_property(value, "dim", not on)    # envoi coupé : son niveau en gris
        if self.pad is not None and strip.pads:
            self.pad.set_values(strip.pads)
        dynamics = getattr(strip, "dynamics", None) if self._ctx.dynamics else None   # REKA : aucun
        self.comp.group.setVisible(dynamics is not None)
        self.gate.group.setVisible(dynamics is not None)
        self.sliders.setVisible(dynamics is not None)
        if dynamics is not None:
            self.comp.show_value(dynamics[0])
            self.gate.show_value(dynamics[1])

    def refresh_colors(self) -> None:
        """Chaque envoi dans la couleur de son knob pour l'entrée affichée (⚙ → Couleurs)."""
        for j, button in enumerate(self._routes):
            button.setStyleSheet(style.checked_sheet(style.send_color(j, self._index)))
        if self.pad is not None:
            self.pad.update()


class PatchbayPage(Page):
    """La page principale. À gauche, dans une carte : les lignes des entrées (nom, VST, volume), le patchbay
    qui les relie aux sorties (chaque point d'entrée est à la hauteur de sa ligne). À droite : les envois et
    la position de l'entrée sélectionnée, et le journal des actions.

    Sans routage (mode autonome) il n'y a ni patchbay ni envois : il reste les lignes de mixage."""

    def __init__(self, ctl) -> None:
        super().__init__()
        self._ctl = ctl
        self._ctx = PulseContext()
        self._params: MixerParams | None = None
        self._selected = 0
        self._side_shown = (True, True)           # (VST des lignes, journal) : réglage « Affichage »
        self._spectrum = False                    # analyseur de spectre dans chaque ligne
        self.rows: list[StripRow] = []
        self.master: StripRow | None = None
        self._left: QWidget | None = None
        self._left_routing = True

        root = QHBoxLayout(self)
        root.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
        root.setSpacing(GAP)

        card, box = make_card()
        head = QHBoxLayout()
        self.engine_title = make_label("Voicemeeter", kind="caption")
        self.tip_label = make_label("Glisse d'une entrée vers une sortie pour l'y envoyer · clic sur un câble : "
                                    "le couper · molette : son niveau · ? : raccourcis", dim=True)
        head.addWidget(self.engine_title)
        head.addStretch(1)
        head.addWidget(self.tip_label)
        box.addLayout(head)

        self.board = QWidget()                    # les lignes de mixage (à gauche) et le patchbay (à droite)
        self._board = QHBoxLayout(self.board)
        self._board.setContentsMargins(0, 0, 4, 6)
        self._board.setSpacing(0)
        self.patch = pw.PatchbayWidget(ctl)
        self._board.addWidget(self.patch, 2, Qt.AlignmentFlag.AlignTop)
        self._board.addStretch(0)
        self.scroll = make_scroll(horizontal=True)
        self.scroll.setWidget(self.board)
        box.addWidget(self.scroll, 1)

        self.legend = make_label("Câbles aux couleurs des knobs d'envoi, épais selon leur niveau · le son y circule · "
                                 "trait plein : sortie physique (A) · tirets : virtuelle (B) · "
                                 "pointillés ambre : risque d'écho", dim=True)
        self.legend.setToolTip("Chaque câble a la couleur du knob de sa sortie dans la console (⚙ → Couleurs) et "
                               "s'épaissit avec son niveau d'envoi. Quand une entrée a du son, un flux lumineux "
                               "avance sur ses câbles et les sorties qu'elle atteint s'allument (⚙ → Interface → "
                               "Animations pour le ralentir ou l'arrêter). Pointillés ambre : entrée virtuelle "
                               "envoyée vers une sortie virtuelle, le son peut revenir en boucle (écho).")
        self.legend.setWordWrap(True)
        box.addWidget(self.legend)
        root.addWidget(card, 1)

        self.side = QWidget()
        self.side.setFixedWidth(SIDE_WIDTH)
        side_box = QVBoxLayout(self.side)
        side_box.setContentsMargins(0, 0, 0, 0)
        side_box.setSpacing(GAP)
        self.inspector = StripInspector(ctl)
        side_box.addWidget(self.inspector)
        self.log_card, log_box = make_card()
        log_head = QHBoxLayout()
        log_head.addWidget(make_label("Journal", kind="caption"))
        log_head.addStretch(1)
        clear = QPushButton("Vider")
        clear.setProperty("kind", "ghost")
        clear.clicked.connect(lambda _checked=False: ctl.clear_log())
        log_head.addWidget(clear)
        log_box.addLayout(log_head)
        self._log_text = ""
        self._banner: pm.LogoFrame | None = None
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        log_box.addWidget(self.log_view, 1)
        self.log_card.setMinimumHeight(LOG_MIN_HEIGHT)
        side_box.addWidget(self.log_card, 1)
        root.addWidget(self.side)

    # ------------------------------------------------------------ construction
    def _build_strips(self, ctx: PulseContext, routing: bool) -> QWidget:
        """La colonne des lignes de mixage. L'espacement et le titre sont calculés pour que la ligne `i`
        commence à `PATCH_HEAD_H + i × PATCH_ROW_H` : c'est là que le patchbay place son port."""
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(pm.PATCH_ROW_GAP)
        header = make_label("Entrées", kind="caption")
        header.setFixedHeight(pm.PATCH_HEAD_H - pm.PATCH_ROW_GAP)
        header.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        column.addWidget(header)
        self.rows = []
        for index, name in enumerate(ctx.names):
            virtual = index < len(ctx.virtual) and bool(ctx.virtual[index])
            row = StripRow(self._ctl, index, name, virtual=virtual, on_select=self.select)
            row.set_selected(index == self._selected)
            self.rows.append(row)
            column.addWidget(row)
        rule = make_frame("rule")
        rule.setFixedHeight(1)
        column.addWidget(rule)
        self.master = StripRow(self._ctl, len(ctx.names), ctx.master_title, master=True)
        column.addWidget(self.master)
        column.addStretch(1)
        self._left_routing = routing
        self.refresh_colors(self._ctl.panel_opacity())
        return left

    def rebuild(self, ctx: PulseContext) -> None:
        self._ctx = ctx
        routing = bool(ctx.routing and ctx.outputs)
        self.engine_title.setText(ctx.engine_title)
        for widget in (self.tip_label, self.legend, self.patch):
            widget.setVisible(routing)
        self.patch.configure(ctx.names, ctx.virtual, ctx.outputs if routing else ())
        self.inspector.rebuild(ctx)
        self._selected = min(self._selected, max(len(ctx.names) - 1, 0))
        if self._left is not None:                # l'ancienne colonne part d'abord : les indices du layout restent fixes
            self._board.removeWidget(self._left)
            self._left.hide()
            self._left.deleteLater()
        self._left = self._build_strips(ctx, routing)
        self._board.insertWidget(0, self._left, 3, Qt.AlignmentFlag.AlignTop)       # [lignes, patchbay, ressort]
        self._board.setStretch(2, 0 if routing else 1)
        self._update_side()
        self._show_selected()

    # ------------------------------------------------------- colonne de droite
    def set_side(self, effects: bool, log: bool) -> None:
        """Affiche ou cache les VST des lignes et le journal (réglage « Affichage » des paramètres)."""
        self._side_shown = (bool(effects), bool(log))
        self._update_side()

    def _effects_shown(self) -> bool:
        return self._side_shown[0] and self._ctx.fx

    def set_spectrum(self, on: bool) -> None:
        """Affiche (ou cache) l'analyseur de spectre de chaque ligne (⚙ → Interface → Spectre)."""
        self._spectrum = bool(on)
        self._update_side()

    def spectrum_shown(self) -> bool:
        return self._spectrum

    def apply_spectrum(self, bands: list) -> None:
        """Bandes de chaque entrée (None : entrée muette), venues du moteur d'effets."""
        if not self._spectrum:
            return
        for row, strip_bands in zip(self.rows, bands):
            if row.spectrum is not None:
                row.spectrum.set_bands(strip_bands)

    def _update_side(self) -> None:
        shown = self._effects_shown()
        for row in self.rows:
            row.set_effects_visible(shown)
            row.set_spectrum_visible(self._spectrum)
        if self._left is not None:
            extra = SPECTRUM_EXTRA_WIDTH if self._spectrum else 0
            self._left.setMinimumWidth((STRIPS_MIN_WIDTH if shown else STRIPS_MIN_WIDTH - ROW_FX_WIDTH) + extra)
            self._left.setMaximumWidth((STRIPS_MAX_WIDTH if self._left_routing else STRIPS_SOLO_WIDTH) + extra)
        self.log_card.setVisible(self._side_shown[1])

    def fx_sections(self) -> list[tuple[int, FxSection]]:
        """(index de l'entrée, zone des VST) de chaque ligne : la fenêtre les tient à jour comme ceux de la
        console (plugins, moteur joignable, latence, charge)."""
        return [(row.controls.index, row.fx) for row in self.rows if row.fx is not None]

    def show_log(self, text: str) -> None:
        """Les lignes du journal (la plus récente d'abord), sous le logo s'il est affiché."""
        self._log_text = text
        self._render_log()

    def set_banner(self, frame: pm.LogoFrame | None) -> None:
        """Une image du logo REKA animé, en tête du journal (None : pas de logo)."""
        self._banner = frame
        self._render_log()

    def banner(self) -> pm.LogoFrame | None:
        return self._banner

    def _render_log(self) -> None:
        colors = {pm.ROLE_LOGO: style.ACCENT, pm.ROLE_SHINE: style.TEXT, pm.ROLE_TAGLINE: style.DIM,
                  pm.ROLE_WAVE: styles.mix(style.DANGER, style.ACCENT, 0.25)}     # le trait de pouls du logo
        parts: list[str] = []
        if self._banner:
            parts += ["".join(f'<span style="color:{colors.get(role, style.DIM)};'
                              f' font-size:{11 if role == pm.ROLE_TAGLINE else LOGO_FONT_PX}px">'
                              f'{_html_text(text)}</span>' for text, role in line) for line in self._banner]
            parts.append("")
        parts += [f'<span style="color:{style.DIM}">{_html_text(line)}</span>'
                  for line in self._log_text.splitlines()]
        self.log_view.clear()
        if parts:
            self.log_view.appendHtml("<br>".join(parts))
            self.log_view.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------- sélection
    def selected(self) -> int:
        return self._selected

    def select(self, index: int) -> None:
        """Choisit l'entrée dont les réglages fins s'affichent sous le patchbay."""
        if not 0 <= index < len(self.rows):
            return
        self._selected = index
        for position, row in enumerate(self.rows):
            row.set_selected(position == index)
        self._show_selected()

    def _show_selected(self) -> None:
        names, index = self._ctx.names, self._selected
        if not 0 <= index < len(names):
            self.inspector.setVisible(False)
            return
        strips = self._params.strips if self._params is not None else []
        self.inspector.setVisible(True)
        self.inspector.show_strip(index, names[index], strips[index] if index < len(strips) else None)

    # --------------------------------------------- interface commune des pages
    def apply_params(self, params: MixerParams, solos: list[bool]) -> None:
        self._params = params
        for index, (row, strip) in enumerate(zip(self.rows, params.strips)):
            row.controls.apply(strip, solos[index] if index < len(solos) else False)
        if self.master is not None:
            self.master.controls.set_gain(params.headphone_gain)
        outputs = len(self._ctx.outputs)
        self.patch.set_state(pm.routes_on(params, outputs),
                             frozenset(i for i, strip in enumerate(params.strips) if strip.mute),
                             pm.sends_on(params, outputs) if self._ctx.sends else None)
        self._show_selected()

    def apply_levels(self, levels: MixerLevels) -> None:
        for row, pair in zip(self.rows, levels.strips):
            row.controls.apply_levels(pair)
        self.patch.set_levels(levels.strips)              # les câbles vivent au rythme des entrées
        if self.master is not None:
            self.master.controls.apply_levels(levels.master)
            if self.master.visualizer is not None:
                self.master.visualizer.set_levels(tuple(levels.master))

    def apply_names(self, names: list[str]) -> None:
        for row, name in zip(self.rows, names):
            row.set_name(name)
        self.patch.set_names(names)
        self._show_selected()

    def refresh_colors(self, opacity: float) -> None:
        for row in [*self.rows, *([self.master] if self.master is not None else [])]:
            row.apply_colors(opacity)
        self._render_log()                        # le logo du journal prend les couleurs du thème
        self.inspector.refresh_colors()
        self.patch.update()


# --------------------------------------------------------------------------- #
# Effets
# --------------------------------------------------------------------------- #
class EffectsPanel(QWidget):
    """Les plugins de chaque entrée (REAPER, Equalizer APO…) : un clic ouvre la fenêtre du plugin, un
    clic droit propose bypass et suppression ; le titre de l'entrée active ou bypasse toute la chaîne."""

    def __init__(self, ctl, columns: int = 1) -> None:
        super().__init__()
        self._ctl = ctl
        self._columns = max(1, columns)
        self._tracks: list = []
        self._names: list[str] = []
        self._reaper_ok = True
        self._signature: tuple | None = None
        self._project_text, self._project_tip = "…", ""
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.project_button = QPushButton(self._project_text)
        self.project_button.clicked.connect(lambda _checked=False: ctl.project_clicked())
        refresh = QPushButton("↻")
        refresh.setFixedWidth(36)
        refresh.setToolTip("Relire les effets")
        refresh.clicked.connect(lambda _checked=False: self.refresh(force=True))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filtrer les plugins…")
        self.filter.textChanged.connect(lambda _text: self.refresh())
        top.addWidget(self.project_button)
        top.addWidget(refresh)
        top.addWidget(self.filter, 1)
        box.addLayout(top)
        self.summary = make_label("", dim=True)
        box.addWidget(self.summary)
        self.scroll = make_scroll()
        box.addWidget(self.scroll, 1)

    def set_project(self, text: str, tip: str = "") -> None:
        self._project_text, self._project_tip = text, tip
        self.project_button.setText(pw.elide(text, 220))
        self.project_button.setToolTip(tip or text)

    def set_tracks(self, tracks: list, names: list[str], reaper_ok: bool) -> None:
        self._tracks, self._names, self._reaper_ok = list(tracks), list(names), bool(reaper_ok)
        self.refresh()

    def refresh(self, force: bool = False) -> None:
        host, ctx = self._ctl.host, self._ctl.ctx
        query = self.filter.text()
        signature = (pm.fx_signature(self._tracks), tuple(self._names), self._reaper_ok, query,
                     ctx.fx, getattr(host, "manages_fx", False), getattr(host, "kind", ""))
        if not force and signature == self._signature:
            return
        self._signature = signature
        plugins, tracks = pm.fx_totals(self._tracks)
        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(GAP)
        if not ctx.fx:
            self.summary.setText("")
            grid.addWidget(make_label("Pas d'effets dans ce mode (les volumes de Windows seulement).", dim=True),
                           0, 0)
        elif not getattr(host, "manages_fx", False):
            self.summary.setText("")
            what = ("Pas de moteur d'effets : Voicemeeter seul." if getattr(host, "kind", "") == "none"
                    else f"Les effets se règlent dans {getattr(host, 'label', 'le moteur')} : "
                         "le bouton ci-dessus l'ouvre.")
            grid.addWidget(make_label(what, dim=True), 0, 0)
        else:
            self.summary.setText(f"{plugins} plugin{'s' if plugins > 1 else ''} · "
                                 f"{tracks} entrée{'s' if tracks > 1 else ''} avec effets")
            shown = 0
            for index, name in enumerate(self._names):
                track = self._tracks[index] if index < len(self._tracks) else None
                box = self._track_box(index, name, track, query)
                if box is None:
                    continue
                grid.addWidget(box, shown // self._columns, shown % self._columns)
                shown += 1
            if not shown:
                grid.addWidget(make_label("Aucun plugin ne correspond.", dim=True), 0, 0)
        for column in range(self._columns):
            grid.setColumnStretch(column, 1)
        grid.setRowStretch(grid.rowCount(), 1)
        replace_content(self.scroll, container)

    def _track_box(self, index: int, name: str, track, query: str) -> QFrame | None:
        host = self._ctl.host
        latency = getattr(host, "fx_latency_ms", None)
        rows = pm.fx_rows(track, (lambda k, i=index: latency(i, k)) if callable(latency) else None)
        visible = [row for row in rows if pm.fx_matches(query, name, row)]
        if query.strip() and not visible:
            return None
        box = make_frame("box")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(5)
        suffix = f"  ({len(rows)})" if rows else ""
        if track is not None and not getattr(track, "fx_enabled", True):
            suffix += "  · effets coupés"
        title = QPushButton(f"{index + 1}. {name}{suffix}")
        title.setProperty("kind", "link")
        title.setEnabled(track is not None and self._reaper_ok)
        title.setToolTip("Clic : couper ou rétablir tous les effets de cette entrée")
        title.clicked.connect(lambda _checked=False, i=index: self._ctl.chain_toggle(i))
        layout.addWidget(title)
        if not rows:
            layout.addWidget(make_label("— aucun plugin —", dim=True))
        for row in visible:
            button = QPushButton(row.text)
            button.setProperty("kind", "fxrow")
            button.setProperty("off", not row.enabled)
            button.setEnabled(self._reaper_ok)
            button.setToolTip("Clic : ouvrir ou fermer la fenêtre du plugin · clic droit : options")
            button.clicked.connect(lambda _checked=False, i=index, k=row.index: self._ctl.fx_open(i, k))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, i=index, k=row.index, b=button: self._ctl.fx_menu(i, k, b.mapToGlobal(pos)))
            layout.addWidget(button)
        add = QPushButton(getattr(host, "add_label", "+ Ajouter un effet"))
        add.setProperty("kind", "add")
        add.setEnabled(self._reaper_ok)
        add.clicked.connect(lambda _checked=False, i=index: self._ctl.fx_add(i))
        layout.addWidget(add)
        return box


class EffectsPage(Page):
    def __init__(self, ctl) -> None:
        super().__init__()
        layout = page_layout(self)
        layout.addWidget(make_label("Effets par entrée", kind="caption"))
        self.panel = EffectsPanel(ctl, columns=3)
        layout.addWidget(self.panel, 1)


def _html_text(text: str) -> str:
    """Texte brut → HTML du journal : caractères spéciaux échappés, espaces gardées (logo en ASCII)."""
    return html.escape(text, quote=False).replace(" ", "&nbsp;")


def logo_pixmap(path: str, height: int) -> QPixmap | None:
    pixmap = QPixmap(path)
    if pixmap.isNull():
        return None
    return pixmap.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)

