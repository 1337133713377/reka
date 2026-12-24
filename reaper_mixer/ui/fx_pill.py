"""
Pill d'un plugin VST dans la section Effets d'un strip.

Clic = ouvrir / fermer l'interface du plugin. Clic droit = menu (ouvrir,
bypass, surnom et couleur, mesurer sa charge, supprimer). Glisser = déplacer le plugin dans la
chaîne ou vers une autre strip (Ctrl maintenu : le copier). Un plugin en
bypass est grisé et barré ; un plugin dont l'interface est ouverte a une
bordure verte. Un plugin qui a un surnom ou une couleur (core/fx_label.py) les
porte à la place des siens ; son vrai nom reste dans l'info-bulle.
"""

from __future__ import annotations

from PySide6.QtCore import QMimeData, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QSizePolicy, QWidget

from ui import styles

PILL_HEIGHT = 16
PADDING_X = 7
SLOW_PLUGIN_MS = 3.0     # au-delà, point ambre : plugin qui retarde nettement le son
FX_MIME = "application/x-reka-fx"    # « strip:index » du plugin glissé


def encode_fx(strip: int, index: int) -> bytes:
    return f"{strip}:{index}".encode("ascii")


def decode_fx(mime: QMimeData) -> tuple[int, int] | None:
    """(strip, index) du plugin glissé, None si ce n'est pas un plugin de REKA."""
    if not mime.hasFormat(FX_MIME):
        return None
    try:
        strip, index = bytes(mime.data(FX_MIME)).decode("ascii").split(":")
        return int(strip), int(index)
    except ValueError:
        return None


def format_cost(core_percent: float, cores: int) -> str:
    """« ≈ 0,4 % du CPU (3 % d'un cœur) » pour une charge mesurée."""
    machine = core_percent / max(1, cores)
    return (f"≈ {machine:.1f} % du CPU ({core_percent:.0f} % d'un cœur)" if core_percent >= 0.5
            else "négligeable (moins de 0,5 % d'un cœur)")


def tint(enabled: bool) -> float:
    """Part de la couleur choisie dans le fond : plus légère en bypass, où le texte est grisé."""
    return 0.3 if enabled else 0.12


class FxPill(QWidget):
    clicked = Signal()                 # ouvrir / fermer l'interface
    bypassRequested = Signal(bool)     # True = réactiver, False = bypass
    removeRequested = Signal()
    measureRequested = Signal()        # mesurer la charge CPU du plugin
    labelRequested = Signal()          # choisir son surnom et sa couleur

    def __init__(self, name: str, enabled: bool = True, is_open: bool = False,
                 parent: QWidget | None = None, alias: str = "", color: str = "") -> None:
        super().__init__(parent)
        self._name = name
        self._enabled = enabled
        self._open = is_open
        self._alias, self._color = alias, color
        self._hover = False
        self._pressed = False
        self._press_pos = None
        self._latency_ms: float | None = None
        self._cost: str = ""                    # charge mesurée, en clair
        self.color_scope: int | None = None     # canal (couleur personnalisée)
        self.strip = -1                         # strip et place dans la chaîne (glisser-déposer)
        self.index = -1
        self.draggable = False
        self.measurable = False
        self.labelable = False
        self.setFixedHeight(PILL_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_tooltip()

    def set_info(self, name: str, enabled: bool, is_open: bool, alias: str = "", color: str = "") -> None:
        info = (name, enabled, is_open, alias, color)
        if info != (self._name, self._enabled, self._open, self._alias, self._color):
            self._name, self._enabled, self._open, self._alias, self._color = info
            self._refresh_tooltip()
            self.update()

    def set_latency(self, ms: float | None) -> None:
        """Latence propre du plugin (compensation), None si inconnue."""
        if ms != self._latency_ms:
            self._latency_ms = ms
            self._refresh_tooltip()
            self.update()

    def set_cost(self, text: str) -> None:
        """Charge CPU mesurée du plugin (texte), vide si elle n'a pas été mesurée."""
        if text != self._cost:
            self._cost = text
            self._refresh_tooltip()

    def set_abilities(self, draggable: bool, measurable: bool, labelable: bool = False) -> None:
        self.labelable = labelable
        if (draggable, measurable) != (self.draggable, self.measurable):
            self.draggable, self.measurable = draggable, measurable
            self._refresh_tooltip()

    @property
    def name(self) -> str:
        """Vrai nom du plugin."""
        return self._name

    @property
    def label(self) -> str:
        """Texte affiché : le surnom s'il y en a un."""
        return self._alias or self._name

    @property
    def color(self) -> str | None:
        """Couleur de la pill : celle du plugin, sinon celle des plugins du canal ou de la
        console (réglages → Couleurs) ; None si elle suit le thème."""
        return self._color or styles.element_color("fx_pill", self.color_scope)

    @property
    def slow(self) -> bool:
        return self._latency_ms is not None and self._latency_ms >= SLOW_PLUGIN_MS

    # -------------------------------------------------------------- dessin
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)

        custom = self.color
        if self._open:
            border = styles.color(custom or styles.GREEN_NEON, 0.9)
        elif self._hover:
            bright = (styles.mix(self._color, styles.WHITE, styles.HOVER_TOWARD_WHITE) if self._color
                      else styles.accent_bright("fx_pill", self.color_scope))
            border = styles.color(bright, 0.55)
        else:
            border = QColor(styles.mix(styles.PILL_BORDER, custom, 0.55) if custom else styles.PILL_BORDER)
        lcd = styles.INTERFACE.lcd           # « Lecteur 2000 » : afficheur LCD
        base = styles.mix(styles.PILL_BG, custom, tint(self._enabled)) if custom else styles.PILL_BG
        fill = QColor(base).lighter(125 if self._hover else 100)
        p.setPen(QPen(border, 1))
        p.setBrush(fill)
        styles.draw_box(p, rect, 5, sunken=lcd)

        f = styles.font(10, QFont.Weight.Medium)
        if lcd:
            f.setFamilies(["Consolas", "Lucida Console", "Courier New", styles.FONT_FAMILY])
        f.setStrikeOut(not self._enabled)
        p.setFont(f)
        text_color = styles.LCD_TEXT if lcd else styles.TEXT_PRIMARY
        p.setPen(QColor(text_color if self._enabled else styles.TEXT_MUTED))
        text_rect = rect.adjusted(PADDING_X, 0, -PADDING_X - (8 if self.slow else 0), 0)
        text = p.fontMetrics().elidedText(self.label, Qt.TextElideMode.ElideRight,
                                          int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        if self.slow:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(styles.SOLO_ON if self._enabled else styles.TEXT_MUTED))
            p.drawEllipse(rect.right() - 8.5, rect.center().y() - 2.5, 5, 5)

    # ------------------------------------------------------------ interaction
    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = event.button() == Qt.MouseButton.LeftButton
        self._press_pos = event.position().toPoint() if self._pressed else None

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (self._pressed and self.draggable and self._press_pos is not None
                and (event.position().toPoint() - self._press_pos).manhattanLength()
                >= QApplication.startDragDistance()):
            self.start_drag()

    def start_drag(self) -> None:
        """Glisser le plugin : déposé sur une liste d'effets, il y est déplacé."""
        hot_spot = self._press_pos or self.rect().center()
        self._pressed, self._press_pos, self._hover = False, None, False
        drag = QDrag(self)
        drag.setMimeData(self.mime_data())
        drag.setPixmap(self.grab())
        drag.setHotSpot(hot_spot)
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)
        self.update()

    def mime_data(self) -> QMimeData:
        mime = QMimeData()
        mime.setData(FX_MIME, encode_fx(self.strip, self.index))
        return mime

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if (self._pressed and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
        self._pressed = False
        self._press_pos = None

    def context_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Fermer l'interface" if self._open else "Ouvrir l'interface").setData("open")
        menu.addAction("Désactiver (bypass)" if self._enabled else "Réactiver").setData("bypass")
        if self.labelable:
            menu.addAction("Surnom et couleur…").setData("label")
        if self.measurable:
            measure = menu.addAction("Mesurer sa charge CPU")
            measure.setData("measure")
            measure.setEnabled(self._enabled)
        menu.addSeparator()
        menu.addAction("Supprimer").setData("remove")
        return menu

    def run_menu_action(self, key: str) -> None:
        if key == "bypass":
            self.bypassRequested.emit(not self._enabled)
        else:
            {"open": self.clicked, "label": self.labelRequested, "measure": self.measureRequested,
             "remove": self.removeRequested}[key].emit()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = self.context_menu()
        chosen = menu.exec(event.globalPos())
        key = chosen.data() if chosen is not None else None
        menu.deleteLater()
        if key:                        # le menu est refermé : une fenêtre peut s'ouvrir
            self.run_menu_action(key)

    def _refresh_tooltip(self) -> None:
        state = "actif" if self._enabled else "désactivé (bypass)"
        latency = ""
        if self._latency_ms is not None:
            latency = f"\nLatence : {self._latency_ms:.1f} ms"
            if self.slow:
                latency += " (retarde nettement la voix : préfère un mode « zéro latence »)"
        cost = f"\nCharge mesurée : {self._cost}" if self._cost else ""
        drag = " · Glisser : déplacer (Ctrl : copier)" if self.draggable else ""
        title = f"{self._alias}\n{self._name}" if self._alias else self._name
        self.setToolTip(f"{title} — {state}{latency}{cost}\n"
                        f"Clic : interface · Clic droit : options{drag}")
