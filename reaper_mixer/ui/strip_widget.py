"""
Un strip complet, de haut en bas : effets (badge FX, menu « ⋯ » pour partager la
chaîne), 4 knobs de routing,
Intellipan (le carré au petit cube rouge de Voicemeeter), bouton Muet (et,
sur les entrées virtuelles, bouton « Apps » : volume par application),
fader + VU, nom éditable (double-clic).

Le strip ne parle à aucun moteur : il émet des signaux, la fenêtre principale
les relaie à Voicemeeter / REAPER, et lui renvoie l'état réel.

Chaque élément peut avoir sa couleur, pour ce canal ou toute la console
(styles.element_color, réglages → Couleurs) : apply_colors() l'applique.

Disposition (réglages → Interface) : verticale (console, une colonne par
canal) ou horizontale (rack : une ligne par canal, fader et VU couchés), à
la densité choisie. set_layout() réarrange les mêmes widgets, sans les recréer.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QScrollArea, QSizePolicy,
                               QStackedLayout, QVBoxLayout, QWidget)
from shiboken6 import delete as delete_now

from core.reaper_ctrl import TrackInfo
from core.voicemeeter_ctrl import StripParams
from ui import decor, interfaces, styles
from ui.fader import Fader, format_db
from ui.fx_pill import PILL_HEIGHT, FxPill, decode_fx
from ui.intellipan import PAD_HEIGHT, IntelliPad
from ui.knob import Knob
from ui.spectrum import SPECTRUM_HEIGHT, SpectrumView
from ui.vu_meter import ClipLed, VuMeter

STRIP_WIDTH = 133
STRIP_WIDTHS = {"compacte": 124, "normale": STRIP_WIDTH, "aeree": 146}   # selon la densité
FX_SECTION_HEIGHT = 186
ROUTING_SECTION_HEIGHT = 102
PAD_SECTION_HEIGHT = PAD_HEIGHT + 8
VU_BAR_WIDTH, VU_GAP = 7, 3      # VU-mètres des strips (largeur d'une barre, écart)
MUTE_HEIGHT = 25
APPS_BUTTON_WIDTH = 50
NAME_HEIGHT = 24
SLOT_PITCH = PILL_HEIGHT + 2
MIN_SLOTS = 8
ROUTING_KNOB = 28
# Style tactile : cibles plus grandes
BIG_MUTE_HEIGHT = 38
BIG_ROUTING_KNOB = 34
BIG_ROUTING_SECTION_HEIGHT = 118
BIG_APPS_WIDTH = 60
WIDGET_MAX = 16777215                 # QWIDGETSIZE_MAX
# Disposition horizontale (une ligne par canal)
ROW_HEADER_WIDTH = 100                # nom, Muet, Apps
ROW_FX_WIDTH = 180
ROW_ROUTING_WIDTH = 96
ROW_PAD_WIDTH = 128
ROW_SPECTRUM_WIDTH = 150
SPECTRUM_SECTION_HEIGHT = SPECTRUM_HEIGHT + 8


def unfix(widget: QWidget, width: int | None = None, height: int | None = None) -> None:
    """Retire les tailles imposées d'un widget, puis fixe `width` / `height` s'ils sont donnés."""
    widget.setMinimumSize(0, 0)
    widget.setMaximumSize(WIDGET_MAX, WIDGET_MAX)
    if width is not None:
        widget.setFixedWidth(width)
    if height is not None:
        widget.setFixedHeight(height)


def clear_layout(widget: QWidget) -> None:
    """Supprime la disposition d'un widget (ses enfants restent en place)."""
    layout = widget.layout()
    if layout is not None:
        delete_now(layout)


def make_section() -> QFrame:
    frame = QFrame()
    frame.setObjectName("section")
    return frame


# --------------------------------------------------------------------------- #
# Badge FX (bypass de toute la chaîne)
# --------------------------------------------------------------------------- #
class FxBadge(QAbstractButton):
    """Carré « FX ⏻ » : vert = chaîne active, sombre = chaîne en bypass."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tips = ("Effets actifs — clic pour tout bypasser",
                      "Effets en bypass — clic pour les réactiver")
        self.color_scope: int | None = None     # canal (couleur personnalisée)
        self.setCheckable(True)
        self.setChecked(True)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._refresh_tooltip)
        self._refresh_tooltip(True)

    def set_tooltips(self, on: str, off: str) -> None:
        self._tips = (on, off)
        self._refresh_tooltip(self.isChecked())

    def _refresh_tooltip(self, checked: bool) -> None:
        self.setToolTip(self._tips[0] if checked else self._tips[1])

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        on = self.isChecked() and self.isEnabled()   # sans piste REAPER : éteint
        custom = styles.element_color("fx_badge", self.color_scope)
        if on:
            accent = custom or styles.GREEN_NEON
            p.setPen(QPen(styles.color(accent, 0.25), 3) if styles.INTERFACE.glow
                     else QPen(QColor(accent), 1))
            p.setBrush(QColor(accent))
            ink = QColor(styles.ink_on(custom) if custom else styles.ON_ACCENT)
        else:
            p.setPen(QPen(QColor(styles.accent_dim("fx_badge", self.color_scope)), 1.5))
            p.setBrush(QColor(styles.BADGE_OFF))
            ink = QColor(styles.TEXT_MUTED)
        if self.underMouse():
            p.setBrush(p.brush().color().lighter(112))
        styles.draw_box(p, rect, 7, sunken=on)

        p.setPen(ink)
        p.setFont(styles.font(7, QFont.Weight.DemiBold))
        p.drawText(QRectF(rect.x(), rect.y() + 2, rect.width(), 9), Qt.AlignmentFlag.AlignCenter, "FX")
        # Icône ⏻ : arc ouvert en haut + trait vertical
        c = QPointF(rect.center().x(), rect.y() + rect.height() * 0.66)
        r = rect.width() * 0.2
        p.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), 125 * 16, 290 * 16)
        p.drawLine(QPointF(c.x(), c.y() - r - 1.5), QPointF(c.x(), c.y() - 0.5))

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class ChainButton(QAbstractButton):
    """Trois points « ⋯ » : menu de la chaîne d'effets (l'enregistrer dans un fichier à
    partager, en charger une)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(16, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Enregistrer ces effets dans un fichier à partager, ou en charger un")
        self.setAccessibleName("Chaîne d'effets")

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        hover = self.underMouse() and self.isEnabled()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(styles.TEXT if hover else styles.TEXT_MUTED))
        center = QRectF(self.rect()).center()
        for step in (-5, 0, 5):
            p.drawEllipse(QPointF(center.x() + step, center.y()), 1.6, 1.6)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


# --------------------------------------------------------------------------- #
# Bouton « Apps » (volume par application)
# --------------------------------------------------------------------------- #
class AppsButton(QAbstractButton):
    """Icône de mélangeur + nombre d'applications qui jouent sur la strip."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._count = 0
        self.color_scope: int | None = None     # canal (couleur personnalisée)
        self.setFixedSize(APPS_BUTTON_WIDTH, MUTE_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Volume par application")

    def count(self) -> int:
        return self._count

    def set_count(self, count: int) -> None:
        if count != self._count:
            self._count = count
            self.setToolTip(f"Volume par application — {count} application(s)" if count
                            else "Volume par application — aucune application ne joue ici")
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        hover = self.underMouse() or self.isDown()
        p.setPen(QPen(QColor(styles.accent_dim("apps", self.color_scope) if hover
                             else styles.BORDER_COLUMN), 1))
        p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BUTTON_BG))
        styles.draw_box(p, rect, 7, sunken=self.isDown())
        # Icône : trois glissières horizontales
        ink = QColor(styles.TEXT_PRIMARY)
        p.setPen(QPen(ink, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        left, top = 9.0, self.height() / 2 - 5
        for n, knob in enumerate((0.7, 0.3, 0.55)):
            y = top + n * 5
            p.drawLine(QPointF(left, y), QPointF(left + 12, y))
            p.setBrush(ink)
            p.drawEllipse(QPointF(left + 12 * knob, y), 1.8, 1.8)
        p.setFont(styles.font(10, QFont.Weight.DemiBold))
        p.setPen(QColor(styles.accent("apps", self.color_scope) if self._count else styles.TEXT_MUTED))
        p.drawText(QRectF(left + 15, 0, self.width() - left - 19, self.height()),
                   Qt.AlignmentFlag.AlignCenter, str(self._count))

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


# --------------------------------------------------------------------------- #
# Liste des effets
# --------------------------------------------------------------------------- #
class FxList(QWidget):
    """Pills des plugins puis emplacements vides (« + ») : un clic sur un
    emplacement vide ouvre le dialogue d'ajout."""

    addRequested = Signal()
    openRequested = Signal(int)
    bypassRequested = Signal(int, bool)
    removeRequested = Signal(int)
    measureRequested = Signal(int)
    moveRequested = Signal(int, int, int, bool)   # strip et index d'origine, place d'insertion, copie

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pills: list[FxPill] = []
        self._hover_slot = -1
        self._drop_gap = -1                     # place d'insertion survolée pendant un glisser
        self._enabled = True
        self._movable = False
        self._measurable = False
        self._add_label = "+ Ajouter un effet"
        self._hint = ""
        self.color_scope: int | None = None     # canal (couleur des pills)
        self.strip_index = -1                   # strip de la liste (glisser-déposer)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self._drop_marker = QFrame(self)
        self._drop_marker.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._drop_marker.hide()
        self._resize_for(0)

    def set_abilities(self, movable: bool, measurable: bool) -> None:
        """Plugins déplaçables à la souris / charge CPU mesurable (selon le moteur)."""
        self._movable, self._measurable = movable, measurable
        for pill in self._pills:
            pill.set_abilities(movable, measurable)

    def set_costs(self, costs: list[str]) -> None:
        """Charge mesurée de chaque plugin (texte, vide si non mesurée)."""
        for pill, cost in zip(self._pills, costs):
            pill.set_cost(cost)

    def set_texts(self, add_label: str, hint: str) -> None:
        """Texte de l'emplacement libre au survol, et de la zone vide."""
        if (add_label, hint) != (self._add_label, self._hint):
            self._add_label, self._hint = add_label, hint
            self.update()

    def set_hint(self, hint: str) -> None:
        self.set_texts(self._add_label, hint)

    def set_latencies(self, latencies: list[float | None]) -> None:
        for pill, ms in zip(self._pills, latencies):
            pill.set_latency(ms)

    def set_effects(self, effects: list[tuple[str, bool, bool]]) -> None:
        """effects = [(nom affiché, actif, interface ouverte), …]"""
        while len(self._pills) > len(effects):
            self._pills.pop().deleteLater()
        for index, (name, enabled, is_open) in enumerate(effects):
            if index < len(self._pills):
                self._pills[index].set_info(name, enabled, is_open)
                continue
            pill = FxPill(name, enabled, is_open, self)
            pill.color_scope = self.color_scope
            pill.strip, pill.index = self.strip_index, index
            pill.set_abilities(self._movable, self._measurable)
            pill.clicked.connect(lambda i=index: self.openRequested.emit(i))
            pill.bypassRequested.connect(lambda on, i=index: self.bypassRequested.emit(i, on))
            pill.removeRequested.connect(lambda i=index: self.removeRequested.emit(i))
            pill.measureRequested.connect(lambda i=index: self.measureRequested.emit(i))
            pill.show()
            self._pills.append(pill)
        self._resize_for(len(effects))
        self._layout_pills()
        self.update()

    def set_available(self, available: bool) -> None:
        """REAPER déconnecté : on ne propose plus d'ajouter d'effet."""
        self._enabled = available
        self.update()

    def _resize_for(self, count: int) -> None:
        # Les pills + un emplacement libre ; les emplacements vides suivants
        # sont seulement dessinés (la zone ne défile que s'il y a beaucoup d'effets)
        self.setMinimumHeight((count + 1) * SLOT_PITCH)

    def _layout_pills(self) -> None:
        for index, pill in enumerate(self._pills):
            pill.setGeometry(0, index * SLOT_PITCH, self.width(), PILL_HEIGHT)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._layout_pills()
        super().resizeEvent(event)

    def _slot_at(self, y: float) -> int:
        return int(y // SLOT_PITCH)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        slot = self._slot_at(event.position().y())
        slot = slot if slot >= len(self._pills) else -1
        if slot != self._hover_slot:
            self._hover_slot = slot
            self.setCursor(Qt.CursorShape.PointingHandCursor if slot >= 0
                           else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover_slot = -1
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if (event.button() == Qt.MouseButton.LeftButton and self._enabled
                and self._slot_at(event.position().y()) >= len(self._pills)):
            self.addRequested.emit()

    # ------------------------------------------------- glisser-déposer d'un plugin
    def gap_at(self, y: float) -> int:
        """Place d'insertion (0 = avant le premier plugin) la plus proche de `y`."""
        return max(0, min(len(self._pills), int((y + SLOT_PITCH / 2) // SLOT_PITCH)))

    def _accepts(self, event) -> bool:
        return self._enabled and self._movable and decode_fx(event.mimeData()) is not None

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if not self._accepts(event):
            event.ignore()
            return
        self._show_drop_gap(self.gap_at(event.position().y()))
        self._accept_drop(event)

    @staticmethod
    def _accept_drop(event) -> bool:
        """Accepte le dépôt : déplacement, ou copie si Ctrl est maintenu. True = copie."""
        copy = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        event.setDropAction(Qt.DropAction.CopyAction if copy else Qt.DropAction.MoveAction)
        event.accept()
        return copy

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802
        self._show_drop_gap(-1)

    def _show_drop_gap(self, gap: int) -> None:
        """Trait d'insertion du plugin glissé (au-dessus des pills), -1 = aucun."""
        self._drop_gap = gap
        if gap < 0:
            self._drop_marker.hide()
            return
        y = max(0, min(self.height() - 2, gap * SLOT_PITCH - 2))
        self._drop_marker.setStyleSheet(f"background: {styles.GREEN_NEON}; border-radius: 1px;")
        self._drop_marker.setGeometry(2, y, self.width() - 4, 2)
        self._drop_marker.raise_()
        self._drop_marker.show()

    def dropEvent(self, event) -> None:  # noqa: N802
        self._show_drop_gap(-1)
        source = decode_fx(event.mimeData()) if self._accepts(event) else None
        if source is None:
            event.ignore()
            return
        copy = self._accept_drop(event)
        self.moveRequested.emit(source[0], source[1], self.gap_at(event.position().y()), copy)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        slots = max(MIN_SLOTS, (self.height() + 2) // SLOT_PITCH)
        dash = QPen(styles.color(styles.TEXT_MUTED, 0.18), 1, Qt.PenStyle.DotLine)
        for slot in range(len(self._pills), slots):
            y = slot * SLOT_PITCH
            rect = QRectF(0, y, self.width(), PILL_HEIGHT)
            if slot > len(self._pills) or self._pills:
                p.setPen(dash)
                p.drawLine(QPointF(4, y - 1), QPointF(self.width() - 4, y - 1))
            if slot == self._hover_slot and self._enabled:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(styles.color(styles.GREEN_DIM, 0.35))
                p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), styles.rad(5), styles.rad(5))
                p.setPen(QColor(styles.GREEN_NEON))
                p.setFont(styles.font(10, QFont.Weight.Medium))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._add_label)
            elif slot == 0 and not self._pills and self._hint:
                p.setPen(QColor(styles.TEXT_MUTED))
                p.setFont(styles.font(10, QFont.Weight.Medium))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._hint)
            else:
                p.setPen(QPen(styles.color(styles.TEXT_MUTED, 0.55), 1.2))
                cx, cy = rect.center().x(), rect.center().y()
                p.drawLine(QPointF(cx - 2, cy), QPointF(cx + 2, cy))
                p.drawLine(QPointF(cx, cy - 2), QPointF(cx, cy + 2))


# --------------------------------------------------------------------------- #
# Nom éditable
# --------------------------------------------------------------------------- #
class FxSection(QFrame):
    """Zone « Effets » d'une strip : titre, latence, badge FX (toute la chaîne) et
    pills des plugins (un emplacement « + » pour en ajouter). La même zone sert à
    la console et à l'écran Pulse : les signaux donnent l'index du plugin, le
    propriétaire y ajoute celui de la strip."""

    chainToggled = Signal(bool)
    addRequested = Signal()
    openRequested = Signal(int)
    bypassRequested = Signal(int, bool)
    removeRequested = Signal(int)
    measureRequested = Signal(int)
    moveRequested = Signal(int, int, int, bool)   # strip et plugin d'origine, place d'insertion, copie
    chainSaveRequested = Signal()                 # effets de la strip → fichier à partager
    chainLoadRequested = Signal()                 # … et l'inverse

    def __init__(self, index: int, parent: QWidget | None = None, compact: bool = False) -> None:
        """`compact` : sans titre, badge et latence à droite des pills (lignes basses de l'écran Pulse)."""
        super().__init__(parent)
        self.setObjectName("section")
        self.index = index
        self._track: TrackInfo | None = None
        self.title = QLabel("Effets")
        self.title.setObjectName("sectionTitle")
        self.latency_label = QLabel()
        self.latency_label.setObjectName("latencyLabel")
        self.latency_label.hide()
        self.badge = FxBadge()
        self.badge.clicked.connect(lambda: self.chainToggled.emit(self.badge.isChecked()))
        self.chain_button = ChainButton()
        self.chain_button.clicked.connect(self._open_chain_menu)
        self.chain_button.hide()                  # affiché si le moteur sait partager une chaîne
        for widget in (self.badge, self.title):   # même menu au clic droit
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            widget.customContextMenuRequested.connect(
                lambda pos, w=widget: self.show_chain_menu(w.mapToGlobal(pos)))
        self._can_share = self._available = False
        if compact:
            box = QHBoxLayout(self)
            box.setContentsMargins(4, 4, 4, 4)
            box.setSpacing(4)
            self.title.hide()
            side = QVBoxLayout()
            side.setSpacing(2)
            side.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignHCenter)
            side.addWidget(self.latency_label, 0, Qt.AlignmentFlag.AlignHCenter)
            side.addWidget(self.chain_button, 0, Qt.AlignmentFlag.AlignHCenter)
            side.addStretch(1)
        else:
            box = QVBoxLayout(self)
            box.setContentsMargins(5, 5, 5, 5)
            box.setSpacing(4)
            header = QHBoxLayout()
            header.setContentsMargins(2, 0, 0, 0)
            header.setSpacing(2)                  # les strips sont étroites
            header.addWidget(self.title)
            header.addStretch(1)
            header.addWidget(self.latency_label)
            header.addWidget(self.chain_button)
            header.addWidget(self.badge)
            box.addLayout(header)

        self.fx_list = FxList()
        self.fx_list.strip_index = index
        self.fx_list.addRequested.connect(self.addRequested)
        self.fx_list.openRequested.connect(self.openRequested)
        self.fx_list.bypassRequested.connect(self.bypassRequested)
        self.fx_list.removeRequested.connect(self.removeRequested)
        self.fx_list.measureRequested.connect(self.measureRequested)
        self.fx_list.moveRequested.connect(self.moveRequested)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("fxScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.fx_list)
        self.scroll.viewport().setAutoFillBackground(False)
        self.fx_list.setAutoFillBackground(False)
        box.addWidget(self.scroll, 1)
        if compact:
            box.addLayout(side)
        self.set_color_scope(index)

    def set_color_scope(self, scope: int | str | None) -> None:
        """Canal dont les couleurs personnalisées s'appliquent (badge, pills)."""
        self.badge.color_scope = scope
        self.fx_list.color_scope = scope

    # ---------------------------------------------------- état venant des moteurs
    def set_track(self, track: TrackInfo | None) -> None:
        """Piste REAPER de la strip (None : aucune piste du projet n'écoute ses canaux)."""
        self._track = track
        if track is None:
            self.fx_list.set_effects([])
            self.badge.setEnabled(False)
            self.badge.setToolTip("Aucune piste REAPER pour cette strip : "
                                  "ajoute un effet pour en créer une.")
            return
        self.fx_list.set_effects([(fx.display_name, fx.enabled, fx.open) for fx in track.fx])
        if self.badge.isChecked() != track.fx_enabled:
            self.badge.blockSignals(True)
            self.badge.setChecked(track.fx_enabled)
            self.badge.blockSignals(False)
            self.badge.update()
        if track.processes_live:
            self.badge._refresh_tooltip(self.badge.isChecked())
        else:
            self.badge.setToolTip(f"La piste REAPER « {track.name} » n'est pas armée en "
                                  "écoute : ses effets ne s'appliquent pas au son.")

    def set_reaper_available(self, available: bool, can_add: bool = True) -> None:
        """REAPER joignable ? `can_add` : un effet peut être ajouté (la strip a
        une piste, ou l'app a le droit d'en créer une)."""
        self.fx_list.set_available(available and can_add)
        self.badge.setEnabled(available and self._track is not None)
        self._available = available and can_add
        self.chain_button.setEnabled(self._available)

    def configure_effects(self, add_label: str, hint: str, manages_fx: bool,
                          chain_on_tip: str, chain_off_tip: str) -> None:
        """Textes de la zone d'effets selon le moteur (REAPER, FL Studio, APO…)."""
        self.fx_list.set_texts(add_label, hint)
        self.badge.set_tooltips(chain_on_tip, chain_off_tip)

    def set_fx_abilities(self, movable: bool, measurable: bool, shareable: bool = False) -> None:
        self.fx_list.set_abilities(movable, measurable)
        self._can_share = shareable
        self.chain_button.setVisible(shareable)

    # ------------------------------------------------------ chaîne à partager
    def chain_menu(self) -> QMenu:
        """« Enregistrer… » (il faut au moins un effet) et « Charger… »."""
        menu = QMenu(self)
        save = menu.addAction("Enregistrer la chaîne d'effets…", self.chainSaveRequested.emit)
        save.setEnabled(bool(self._track is not None and self._track.fx))
        menu.addAction("Charger une chaîne d'effets…", self.chainLoadRequested.emit)
        return menu

    def show_chain_menu(self, pos) -> None:
        if self._can_share and self._available:
            menu = self.chain_menu()
            menu.exec(pos)
            menu.deleteLater()

    def _open_chain_menu(self) -> None:
        self.show_chain_menu(self.chain_button.mapToGlobal(self.chain_button.rect().bottomLeft()))

    def set_fx_costs(self, costs: list[str]) -> None:
        self.fx_list.set_costs(costs)

    def fx_names(self) -> list[str]:
        return [fx.display_name for fx in self._track.fx] if self._track is not None else []

    def fx_name(self, fx_index: int) -> str:
        if self._track is not None and 0 <= fx_index < len(self._track.fx):
            return self._track.fx[fx_index].display_name
        return ""

    def set_fx_hint(self, hint: str) -> None:
        self.fx_list.set_hint(hint)

    def set_latency(self, ms: float | None, per_fx: list[float | None] | None = None) -> None:
        """Latence des plugins actifs de la strip (None : inconnue)."""
        if per_fx is not None:
            self.fx_list.set_latencies(per_fx)
        if ms is None or ms < 0.05:
            self.latency_label.hide()
            return
        self.latency_label.setText(f"+{ms:.1f} ms")
        self.latency_label.setProperty("slow", ms >= 3.0)
        self.latency_label.style().unpolish(self.latency_label)
        self.latency_label.style().polish(self.latency_label)
        self.latency_label.setToolTip("Délai ajouté à la voix par les plugins actifs de cette strip "
                                      "(en plus des tampons audio)")
        self.latency_label.show()


class EditableLabel(QWidget):
    """Label centré ; double-clic pour le renommer (Entrée valide, Échap annule)."""

    edited = Signal(str)

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = QLabel(text)
        self._label.setObjectName("stripName")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setToolTip("Double-clic ou clic droit pour renommer")
        self._edit = QLineEdit(text)
        self._edit.setObjectName("stripNameEdit")
        self._edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._edit.setMaxLength(30)
        self._edit.editingFinished.connect(self._commit)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._label)
        self._stack.addWidget(self._edit)

    def text(self) -> str:
        return self._label.text()

    def setText(self, text: str) -> None:  # noqa: N802
        self._label.setText(text)

    def set_color(self, value: str | None) -> None:
        """Couleur du nom (None : celle du thème)."""
        sheet = f"QLabel#stripName {{ color: {value}; }}" if value else ""
        if self._label.styleSheet() != sheet:
            self._label.setStyleSheet(sheet)

    def mouseDoubleClickEvent(self, _event) -> None:  # noqa: N802
        self.start_editing()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.addAction("Renommer le canal…", self.start_editing)
        menu.exec(event.globalPos())

    def start_editing(self) -> None:
        self._edit.setText(self._label.text())
        self._stack.setCurrentWidget(self._edit)
        self._edit.setFocus()
        self._edit.selectAll()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Échap remonte du QLineEdit jusqu'ici : on annule sans valider
        if event.key() == Qt.Key.Key_Escape:
            self._stack.setCurrentWidget(self._label)
        super().keyPressEvent(event)

    def _commit(self) -> None:
        if self._stack.currentWidget() is not self._edit:
            return
        self._stack.setCurrentWidget(self._label)
        text = self._edit.text().strip()
        if text and text != self._label.text():
            self._label.setText(text)
            self.edited.emit(text)


# --------------------------------------------------------------------------- #
# Strip
# --------------------------------------------------------------------------- #
class StripWidget(QFrame):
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
    fxMoveRequested = Signal(int, int, int, int, bool)   # strip et index d'origine, strip et place d'arrivée, copie
    chainSaveRequested = Signal(int)
    chainLoadRequested = Signal(int)
    padMoved = Signal(int, str, float, float)    # (strip, mode, x, y)
    padModeChanged = Signal(int, str)
    appsRequested = Signal(int)

    def __init__(self, index: int, name: str, route_labels: list[str],
                 sends_adjustable: bool = True, pad_modes: tuple[str, ...] = ("color", "pan", "fx"),
                 physical: bool = True, pad_mode: str | None = None, apps_button: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self._sends_adjustable = sends_adjustable   # False : Banana, knobs = interrupteurs
        self.setObjectName("column")
        self._track: TrackInfo | None = None
        self._layout_key: tuple | None = None   # (orientation, densité, ornements, tactile)

        self.fx_section = self._build_fx_section()
        self.routing_section = self._build_routing_section(route_labels)
        self.pad_section = self._build_pad_section(pad_modes, physical, pad_mode)

        self.mute = QPushButton("Muet", self)
        self.mute.setObjectName("muteButton")
        self.mute.setCheckable(True)
        self.mute.setFixedHeight(MUTE_HEIGHT)
        self.mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute.toggled.connect(self._on_mute)
        self.apps: AppsButton | None = None
        if apps_button:
            self.apps = AppsButton(self)
            self.apps.clicked.connect(lambda: self.appsRequested.emit(self.index))

        # Analyseur de spectre (REAPER ou moteur REKA) : affiché sur demande (show_spectrum)
        self.spectrum_section = make_section()
        self.spectrum_section.setParent(self)
        spectrum_box = QVBoxLayout(self.spectrum_section)
        spectrum_box.setContentsMargins(4, 4, 4, 4)
        self.spectrum = SpectrumView()
        spectrum_box.addWidget(self.spectrum)
        self.spectrum_section.hide()
        self._spectrum_on = False

        self.fader_section = make_section()
        self.fader_section.setParent(self)
        self.clip = ClipLed(self.fader_section)
        self.value_label = QLabel(self.fader_section)
        self.value_label.setObjectName("faderValue")
        self.value_label.setTextFormat(Qt.TextFormat.RichText)
        self.fader = Fader(self.fader_section)
        self.fader.valueChanged.connect(self._on_fader)
        self.vu = VuMeter(channels=2, bar_width=VU_BAR_WIDTH, gap=VU_GAP, parent=self.fader_section)
        self._show_value(0.0)

        self.name = EditableLabel(name, self)
        self.name.setFixedHeight(NAME_HEIGHT)
        self.name.edited.connect(lambda text: self.renamed.emit(self.index, text))
        self._row_header = QWidget(self)      # en ligne : nom, Muet et Apps à gauche
        self._row_header.setFixedWidth(ROW_HEADER_WIDTH)
        self._row_header.hide()
        self.set_layout(styles.ORIENTATION, styles.DENSITY)

        # Couleurs personnalisées : chaque élément dessiné connaît son canal
        for widget in (self.fader, self.vu, self.fx_badge, self.fx_list, self.pad, self.apps,
                       self.spectrum):
            if widget is not None:
                widget.color_scope = index
        for route, knob in enumerate(self.knobs):
            knob.color_element, knob.color_scope = f"send{route}", index
        self.apply_colors()

    def apply_colors(self) -> None:
        """Couleurs choisies pour les éléments en feuille de style (Muet, nom,
        fond) ; les éléments dessinés les relisent en se redessinant."""
        mute = styles.element_color("mute", self.index)
        sheet = styles.mute_style(mute) if mute else ""
        if self.mute.styleSheet() != sheet:
            self.mute.setStyleSheet(sheet)
        self.name.set_color(styles.element_color("name", self.index))
        panel = styles.element_color("panel", self.index)
        sheet = styles.panel_style(panel) if panel else ""
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)

    # ------------------------------------------------------------ sections
    def _build_fx_section(self) -> FxSection:
        section = FxSection(self.index, self)
        self.fx_title, self.latency_label = section.title, section.latency_label
        self.fx_badge, self.fx_list = section.badge, section.fx_list
        section.chainToggled.connect(lambda on: self.chainToggled.emit(self.index, on))
        section.addRequested.connect(lambda: self.fxAddRequested.emit(self.index))
        section.openRequested.connect(lambda i: self.fxOpenRequested.emit(self.index, i))
        section.bypassRequested.connect(lambda i, on: self.fxBypassRequested.emit(self.index, i, on))
        section.removeRequested.connect(lambda i: self.fxRemoveRequested.emit(self.index, i))
        section.measureRequested.connect(lambda i: self.fxMeasureRequested.emit(self.index, i))
        section.chainSaveRequested.connect(lambda: self.chainSaveRequested.emit(self.index))
        section.chainLoadRequested.connect(lambda: self.chainLoadRequested.emit(self.index))
        section.moveRequested.connect(
            lambda strip, i, gap, copy: self.fxMoveRequested.emit(strip, i, self.index, gap, copy))
        return section

    def _build_routing_section(self, labels: list[str]) -> QFrame:
        section = make_section()
        section.setParent(self)
        section.setFixedHeight(ROUTING_SECTION_HEIGHT)
        grid = QGridLayout(section)
        grid.setContentsMargins(4, 6, 4, 4)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(0)
        self.knobs: list[Knob] = []
        for route, label_text in enumerate(labels):
            cell = QVBoxLayout()
            cell.setSpacing(0)
            knob = Knob(diameter=ROUTING_KNOB, checkable=True, adjustable=self._sends_adjustable)
            knob.toggled.connect(lambda on, r=route: self.routeToggled.emit(self.index, r, on))
            knob.valueChanged.connect(lambda db, r=route: self.sendChanged.emit(self.index, r, db))
            label = QLabel(label_text)
            label.setObjectName("knobLabel")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cell.addWidget(knob, 0, Qt.AlignmentFlag.AlignHCenter)
            cell.addWidget(label)
            grid.addLayout(cell, route // 2, route % 2)
            self.knobs.append(knob)
        return section

    def _build_pad_section(self, modes: tuple[str, ...], physical: bool,
                           mode: str | None) -> QFrame:
        section = make_section()
        section.setParent(self)
        section.setFixedHeight(PAD_SECTION_HEIGHT)
        box = QVBoxLayout(section)
        box.setContentsMargins(4, 4, 4, 4)
        self.pad = IntelliPad(modes, physical, mode)
        self.pad.moved.connect(lambda m, x, y: self.padMoved.emit(self.index, m, x, y))
        self.pad.modeChanged.connect(lambda m: self.padModeChanged.emit(self.index, m))
        box.addWidget(self.pad)
        return section

    # ------------------------------------------------------------ disposition
    def orientation(self) -> str:
        return self._layout_key[0] if self._layout_key else interfaces.DEFAULT_ORIENTATION

    def set_layout(self, orientation: str, density: str) -> None:
        """Dispose la strip à la verticale (console) ou à l'horizontale (rack), à la
        densité voulue ; ne fait rien si c'est déjà le cas."""
        orientation = interfaces.choice(orientation, interfaces.ORIENTATIONS,
                                        interfaces.DEFAULT_ORIENTATION)
        density = interfaces.choice(density, interfaces.DENSITIES, interfaces.DEFAULT_DENSITY)
        self.fx_title.setVisible(styles.INTERFACE.titles)
        key = (orientation, density, styles.INTERFACE.decor, styles.INTERFACE.big, self._spectrum_on)
        if key == self._layout_key:
            return
        self._layout_key = key
        factor = interfaces.density_factor(density)
        self._apply_target_sizes(styles.INTERFACE.big)
        clear_layout(self)
        clear_layout(self.fader_section)
        clear_layout(self._row_header)
        if orientation == interfaces.HORIZONTAL:
            self._arrange_row(factor)
        else:
            self._arrange_column(factor, STRIP_WIDTHS[density])
        self.updateGeometry()
        self.update()

    def show_spectrum(self, on: bool) -> None:
        """Affiche (ou cache) l'analyseur de spectre de la strip."""
        if on == self._spectrum_on:
            return
        self._spectrum_on = on
        self.spectrum_section.setVisible(on)
        if not on:
            self.spectrum.reset()
        if self._layout_key is not None:
            orientation, density = self._layout_key[0], self._layout_key[1]
            self._layout_key = None
            self.set_layout(orientation, density)

    def spectrum_shown(self) -> bool:
        return self._spectrum_on

    def _apply_target_sizes(self, big: bool) -> None:
        """Taille des cibles : normale, ou agrandie pour le tactile."""
        self._mute_height = BIG_MUTE_HEIGHT if big else MUTE_HEIGHT
        self._routing_height = BIG_ROUTING_SECTION_HEIGHT if big else ROUTING_SECTION_HEIGHT
        for knob in self.knobs:
            knob.setDiameter(BIG_ROUTING_KNOB if big else ROUTING_KNOB)
        if self.apps is not None:
            self.apps.setFixedSize(BIG_APPS_WIDTH if big else APPS_BUTTON_WIDTH, self._mute_height)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)            # fond et bordure (feuille de style)
        if styles.INTERFACE.decor:
            p = QPainter(self)
            decor.draw_decor(p, QRectF(self.rect()), self.orientation() == interfaces.HORIZONTAL)

    def _arrange_column(self, factor: float, width: int) -> None:
        """Console : effets, routing, Intellipan, Muet, fader + VU, nom, de haut en bas."""
        unfix(self, width=width)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        unfix(self.fx_section, height=round(FX_SECTION_HEIGHT + (factor - 1) * 40))
        unfix(self.routing_section, height=self._routing_height)
        unfix(self.pad_section, height=PAD_SECTION_HEIGHT)
        unfix(self.mute, height=self._mute_height)
        unfix(self.fader_section)
        unfix(self.name, height=NAME_HEIGHT)

        layout = QVBoxLayout(self)
        extra = decor.decor_margins(horizontal=False)
        layout.setContentsMargins(*(round(m * factor) + e for m, e in zip((6, 6, 6, 4), extra)))
        layout.setSpacing(round(8 * factor))
        layout.addWidget(self.fx_section)
        layout.addWidget(self.routing_section)
        layout.addWidget(self.pad_section)
        if self._spectrum_on:
            unfix(self.spectrum_section, height=SPECTRUM_SECTION_HEIGHT)
            layout.addWidget(self.spectrum_section)
        if self.apps is not None:
            row = QHBoxLayout()
            row.setSpacing(4)
            row.addWidget(self.mute, 1)
            row.addWidget(self.apps)
            layout.addLayout(row)
        else:
            layout.addWidget(self.mute)
        layout.addWidget(self.fader_section, 1)
        layout.addWidget(self.name)
        self._row_header.hide()

        self.fader.setOrientation(Qt.Orientation.Vertical)
        self.vu.setOrientation(Qt.Orientation.Vertical)
        box = QVBoxLayout(self.fader_section)
        box.setContentsMargins(8, 6, 8, 8)
        box.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(self.clip, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        header.addWidget(self.value_label)
        box.addLayout(header)
        body = QHBoxLayout()
        body.setSpacing(6)
        body.addStretch(1)
        body.addWidget(self.fader)
        body.addWidget(self.vu)
        body.addStretch(1)
        box.addLayout(body, 1)

    def _arrange_row(self, factor: float) -> None:
        """Rack : une ligne — nom et Muet, effets, routing, Intellipan, puis fader et
        VU couchés sur toute la largeur restante."""
        margin = round(6 * factor)
        left, top, right, bottom = decor.decor_margins(horizontal=True)
        unfix(self, height=self._routing_height + 2 * margin + top + bottom)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        unfix(self.fx_section, width=ROW_FX_WIDTH)
        unfix(self.routing_section, width=ROW_ROUTING_WIDTH + (16 if self._mute_height > MUTE_HEIGHT else 0),
              height=self._routing_height)
        unfix(self.pad_section, width=ROW_PAD_WIDTH, height=PAD_SECTION_HEIGHT)
        unfix(self.mute, height=self._mute_height)
        unfix(self.fader_section)
        self.fader_section.setMinimumWidth(220)
        unfix(self.name, height=NAME_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(margin + left, margin + top, margin + right, margin + bottom)
        layout.setSpacing(round(8 * factor))
        header = QVBoxLayout(self._row_header)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(round(6 * factor))
        header.addWidget(self.name)
        header.addWidget(self.mute)
        if self.apps is not None:
            header.addWidget(self.apps, 0, Qt.AlignmentFlag.AlignLeft)
        header.addStretch(1)
        layout.addWidget(self._row_header)
        self._row_header.show()
        layout.addWidget(self.fx_section)
        layout.addWidget(self.routing_section)
        layout.addWidget(self.pad_section, 0, Qt.AlignmentFlag.AlignVCenter)
        if self._spectrum_on:
            unfix(self.spectrum_section, width=ROW_SPECTRUM_WIDTH, height=self._routing_height)
            layout.addWidget(self.spectrum_section)
        layout.addWidget(self.fader_section, 1)

        self.fader.setOrientation(Qt.Orientation.Horizontal)
        self.vu.setOrientation(Qt.Orientation.Horizontal)
        box = QHBoxLayout(self.fader_section)
        box.setContentsMargins(8, 4, 8, 4)
        box.setSpacing(6)
        box.addWidget(self.clip, 0, Qt.AlignmentFlag.AlignVCenter)
        body = QVBoxLayout()
        body.setSpacing(2)
        body.addStretch(1)
        body.addWidget(self.fader)
        body.addWidget(self.vu)
        body.addStretch(1)
        box.addLayout(body, 1)
        box.addWidget(self.value_label, 0, Qt.AlignmentFlag.AlignVCenter)

    # ---------------------------------------------------- état venant des moteurs
    def set_params(self, params: StripParams) -> None:
        self.fader.setValue(params.gain)
        if not self.fader.isInteracting():
            self._show_value(params.gain)
        if self.mute.isChecked() != params.mute:
            self.mute.blockSignals(True)
            self.mute.setChecked(params.mute)
            self.mute.blockSignals(False)
            self._apply_mute_look(params.mute)
        for knob, enabled, send in zip(self.knobs, params.routes, params.sends):
            if not knob.isInteracting():
                knob.setActive(enabled)
                knob.setValue(send)
        self.pad.set_values(params.pads)

    def set_levels(self, levels: tuple[float, float]) -> None:
        self.vu.set_levels(levels)
        self.clip.set_lit(self.vu.is_clipping())

    def set_track(self, track: TrackInfo | None) -> None:
        """Piste REAPER de la strip (None : aucune piste du projet n'écoute ses canaux)."""
        self._track = track
        self.fx_section.set_track(track)

    def set_reaper_available(self, available: bool, can_add: bool = True) -> None:
        self.fx_section.set_reaper_available(available, can_add)

    def configure_effects(self, add_label: str, hint: str, manages_fx: bool,
                          chain_on_tip: str, chain_off_tip: str) -> None:
        self.fx_section.configure_effects(add_label, hint, manages_fx, chain_on_tip, chain_off_tip)

    def set_fx_abilities(self, movable: bool, measurable: bool, shareable: bool = False) -> None:
        self.fx_section.set_fx_abilities(movable, measurable, shareable)

    def set_fx_costs(self, costs: list[str]) -> None:
        self.fx_section.set_fx_costs(costs)

    def fx_names(self) -> list[str]:
        return self.fx_section.fx_names()

    def set_fx_hint(self, hint: str) -> None:
        self.fx_section.set_fx_hint(hint)

    def set_latency(self, ms: float | None, per_fx: list[float | None] | None = None) -> None:
        self.fx_section.set_latency(ms, per_fx)

    def fx_name(self, fx_index: int) -> str:
        return self.fx_section.fx_name(fx_index)

    def strip_name(self) -> str:
        return self.name.text()

    # ------------------------------------------------------------ interne
    def _on_fader(self, db: float) -> None:
        self._show_value(db)
        self.gainChanged.emit(self.index, db)

    def _on_mute(self, muted: bool) -> None:
        self._apply_mute_look(muted)
        self.muteToggled.emit(self.index, muted)

    def _apply_mute_look(self, muted: bool) -> None:
        self.fader.setMuted(muted)
        self.value_label.setProperty("muted", muted)
        self.value_label.style().unpolish(self.value_label)
        self.value_label.style().polish(self.value_label)

    def _show_value(self, db: float) -> None:
        self.value_label.setText(
            f"{format_db(db)}<span style='color:{styles.TEXT_MUTED}; font-size:9px;'> dB</span>")
