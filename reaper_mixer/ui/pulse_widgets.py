"""
Éléments graphiques de l'écran Pulse : égaliseur animé, curseur à réinitialisation, voyant, boutons à
bascule, menu contextuel et Patchbay (câbles qu'on tire d'une entrée vers une sortie). Les faders, VU-mètres
et pills d'effets des lignes sont ceux de la console (ui.fader, ui.vu_meter, ui.strip_widget.FxSection).

Tout est peint aux couleurs de la console REKA (`pulse_style`, relu dans le thème en cours) : un câble prend
la couleur du knob d'envoi de sa sortie (Monitor, Mic Out…), celle de son canal s'il en a une.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu, QPushButton, QSizePolicy, QSlider, QWidget

from core import pulse_model as pm
from ui import pulse_style as style
from ui import styles
from ui.master_widget import VISUALIZER_MS, Visualizer


# --------------------------------------------------------------------------- #
# Petits éléments
# --------------------------------------------------------------------------- #
class SoundVisualizer(Visualizer):
    """L'égaliseur animé de la console (style « Lecteur 2000 »), aux couleurs du thème : des barres qui
    dansent au niveau du casque, sur la ligne du casque. Animé selon le réglage des animations (aucune
    animation : il se cache) ; il s'arrête quand l'écran Pulse n'est pas affiché."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip("Égaliseur animé au rythme du casque")

    @staticmethod
    def animated() -> bool:
        return bool(VISUALIZER_MS.get(styles.ANIMATIONS))

    def refresh_animation(self) -> None:
        interval = VISUALIZER_MS.get(styles.ANIMATIONS)
        if interval and self.isVisible():
            self._timer.start(interval)
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh_animation()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = styles.rad(6)
        p.setPen(QPen(QColor(style.LINE_SOFT), 1))
        p.setBrush(QColor(style.TRACK))
        p.drawRoundedRect(rect, radius, radius)
        inner = rect.adjusted(6, 6, -6, -6)
        bands = len(self._bars)
        gap = 3.0
        width = (inner.width() - gap * (bands - 1)) / bands
        base = styles.accent("vu", styles.MASTER_SCOPE)
        gradient = QLinearGradient(0, inner.bottom(), 0, inner.top())
        gradient.setColorAt(0.0, QColor(base))
        gradient.setColorAt(0.65, QColor(base))
        gradient.setColorAt(0.85, QColor(styles.VU_YELLOW))
        gradient.setColorAt(1.0, QColor(styles.VU_RED))
        p.setPen(Qt.PenStyle.NoPen)
        for n in range(bands):
            x = inner.left() + n * (width + gap)
            p.setBrush(styles.color(base, 0.10))
            p.drawRoundedRect(QRectF(x, inner.top(), width, inner.height()), 1.5, 1.5)
            height = inner.height() * self._bars[n]
            if height > 0.5:
                p.setBrush(QBrush(gradient))
                p.drawRoundedRect(QRectF(x, inner.bottom() - height, width, height), 1.5, 1.5)
            cap_y = inner.bottom() - inner.height() * self._caps[n]
            p.fillRect(QRectF(x, max(inner.top(), cap_y - 2), width, 1.5), QColor(style.TEXT))
        p.end()


class Led(QWidget):
    """Voyant rond, comme celui du Master : couleur d'accent avec un halo quand tout répond, rouge sinon."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self._on = False

    def is_on(self) -> bool:
        return self._on

    def set_on(self, on: bool) -> None:
        if bool(on) != self._on:
            self._on = bool(on)
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(style.ACCENT if self._on else style.DANGER)
        halo = QColor(color)
        halo.setAlpha(70)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(7.0, 7.0), 6.5, 6.5)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(7.0, 7.0), 4.0, 4.0)
        painter.end()


class ResetSlider(QSlider):
    """Curseur dont le double-clic revient à une valeur de repos (0 dB, centre…).

    `set_quiet` range la valeur venue du moteur sans signal, et sans toucher au curseur
    pendant que l'utilisateur le tient."""

    def __init__(self, orientation: Qt.Orientation, reset_value: int = 0,
                 parent: QWidget | None = None) -> None:
        super().__init__(orientation, parent)
        self._reset = int(reset_value)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.setValue(self._reset)
        event.accept()

    def set_quiet(self, value: int) -> None:
        if self.isSliderDown() or self.value() == value:
            return
        self.blockSignals(True)
        self.setValue(value)
        self.blockSignals(False)


def toggle_button(text: str, kind: str = "send", tip: str = "", bus: str = "", role: str = "") -> QPushButton:
    """Bouton à bascule. Muet et Solo (`role`) sont ceux de la console (#muteButton, #soloButton) ; un
    envoi (`kind="send"`) s'allume dans la couleur de son knob. Seul `clicked` signale un clic de
    l'utilisateur : `setChecked` venant du moteur n'émet rien, donc aucune boucle."""
    button = QPushButton(text)
    button.setCheckable(True)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if role:
        button.setProperty("role", role)
        button.setObjectName({"mute": "muteButton", "solo": "soloButton"}.get(role, ""))
    elif kind:
        button.setProperty("kind", kind)
    if bus:
        button.setProperty("bus", bus)
    if tip:
        button.setToolTip(tip)
    return button


def set_checked(button: QPushButton, on: bool) -> None:
    if button.isChecked() != bool(on):
        button.setChecked(bool(on))


def elide(text: str, width: int, pixel_size: int = 12, bold: bool = False) -> str:
    return QFontMetrics(style.ui_font(pixel_size, bold)).elidedText(
        text, Qt.TextElideMode.ElideRight, max(8, int(width)))


# --------------------------------------------------------------------------- #
# Menu contextuel
# --------------------------------------------------------------------------- #
def run_menu(parent: QWidget, items: list[pm.MenuItem], global_pos) -> str | None:
    """Affiche le menu et renvoie la clé choisie (None : rien choisi). Les tests remplacent cette
    fonction : un menu qui s'ouvre bloquerait la boucle."""
    items = pm.clean_menu(items)
    if not items:
        return None
    menu = QMenu(parent)                           # habillé par la feuille de style de REKA
    for entry in items:
        text = entry.text.replace("&", "&&")       # « Voix & basse » : pas un raccourci clavier
        if entry.kind == pm.SEPARATOR:
            menu.addSeparator()
        elif entry.kind == pm.HEADER:
            menu.addAction(text).setEnabled(False)
        else:
            action = menu.addAction(("✓  " if entry.checked else "    ") + text)
            action.setData(entry.key)
            action.setEnabled(entry.enabled)
    chosen = menu.exec(global_pos)
    key = chosen.data() if chosen is not None else None
    menu.deleteLater()
    return str(key) if key else None


# --------------------------------------------------------------------------- #
# Patchbay
# --------------------------------------------------------------------------- #
class PatchbayWidget(QWidget):
    """Les câbles : un point par entrée à gauche (à la hauteur de sa ligne de mixage, posée juste à côté),
    un point par sortie à droite avec son nom. On tire d'un point d'entrée vers une sortie pour créer un
    câble ; un clic sur un câble le coupe. Chaque sortie a la couleur de son knob d'envoi dans la console ;
    trait plein : sortie physique (bus A) ; tirets : sortie virtuelle (bus B) ; pointillés ambre : entrée
    virtuelle vers un bus B (risque de boucle). Un câble d'une entrée muette est atténué.

    La largeur suit la place disponible (les câbles s'allongent avec la fenêtre) ; la hauteur est celle des
    lignes de mixage (`pm.PatchGeometry`)."""

    def __init__(self, ctl, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctl = ctl
        self._names: list[str] = []
        self._virtual: list[bool] = []
        self._outputs: tuple[pm.Output, ...] = ()
        self.geo = pm.PatchGeometry(0, 0)
        self._routes: set[tuple[int, int]] = set()
        self._muted: frozenset[int] = frozenset()
        self._drag: int | None = None
        self._cursor: tuple[float, float] | None = None
        self._press_cable: tuple[int, int] | None = None
        self._hover_port: tuple[str, int] | None = None
        self._hover_cable: tuple[int, int] | None = None
        self._tip = ""
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(pm.PATCH_MIN_WIDTH)
        self._fit()

    # ----------------------------------------------------------------- état
    def _fit(self) -> None:
        """Recalcule la géométrie d'après le nombre d'entrées et de sorties et la largeur actuelle."""
        self.geo = pm.PatchGeometry(len(self._names), len(self._outputs),
                                    width=float(max(self.width(), pm.PATCH_MIN_WIDTH)))
        self.setFixedHeight(self.geo.height)
        self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._fit()
        super().resizeEvent(event)

    def configure(self, names: list[str], virtual: list[bool], outputs: tuple[pm.Output, ...]) -> None:
        self._names = list(names)
        self._virtual = list(virtual)
        self._outputs = tuple(outputs)
        self._routes = set()
        self._drag = self._cursor = self._press_cable = self._hover_port = self._hover_cable = None
        self._set_tip("")
        self._fit()

    def set_names(self, names: list[str]) -> None:
        if list(names) != self._names:
            self._names = list(names)
            self.update()

    def set_state(self, routes: set[tuple[int, int]], muted: frozenset[int]) -> None:
        routes, muted = set(routes), frozenset(muted)
        if routes != self._routes or muted != self._muted:
            self._routes, self._muted = routes, muted
            self.update()

    def routes(self) -> set[tuple[int, int]]:
        return set(self._routes)

    def _name(self, strip: int) -> str:
        return self._names[strip] if 0 <= strip < len(self._names) else f"#{strip + 1}"

    def _set_tip(self, text: str) -> None:
        if text != self._tip:
            self._tip = text
            self.setToolTip(text)

    def _hover_tip(self) -> str:
        """L'infobulle de ce qui est sous la souris : le nom d'une entrée ou d'une sortie, ou un câble."""
        if self._hover_port is not None:
            side, index = self._hover_port
            if side == "in":
                return f"{self._name(index)}\nGlisse vers une sortie pour l'y envoyer"
            if 0 <= index < len(self._outputs):
                return f"{self._outputs[index].title}\nClic droit : couper tous ses câbles"
            return ""
        if self._hover_cable is not None:
            strip, output = self._hover_cable
            if 0 <= output < len(self._outputs):
                return f"{self._name(strip)} → {self._outputs[output].title}\nClic : couper ce câble"
        return ""

    # --------------------------------------------------------------- souris
    @staticmethod
    def _xy(event) -> tuple[float, float]:
        point = event.position()
        return point.x(), point.y()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        x, y = self._xy(event)
        port = self.geo.hit_in(x, y)
        if port is not None:
            self._drag, self._cursor, self._press_cable = port, (x, y), None
        else:
            self._press_cable = self.geo.hit_cable(x, y, self._routes)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        x, y = self._xy(event)
        if self._drag is not None:
            self._cursor = (x, y)
            target = self.geo.hit_out(x, y)           # la sortie visée s'allume pendant qu'on tire
            self._hover_port = ("out", target) if target is not None else None
            self._hover_cable = None
        else:
            port_in, port_out = self.geo.hit_in(x, y), self.geo.hit_out(x, y)
            self._hover_port = (("in", port_in) if port_in is not None
                                else ("out", port_out) if port_out is not None else None)
            self._hover_cable = (None if self._hover_port is not None
                                 else self.geo.hit_cable(x, y, self._routes))
        clickable = self._hover_port is not None or self._hover_cable is not None
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        self._set_tip("" if self._drag is not None else self._hover_tip())
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        x, y = self._xy(event)
        if self._drag is not None:
            strip, self._drag, self._cursor = self._drag, None, None
            output = self.geo.hit_out(x, y)
            if output is not None:
                self._ctl.set_route(strip, output, True)
        elif self._press_cable is not None:
            pressed, self._press_cable = self._press_cable, None
            if self.geo.hit_cable(x, y, self._routes) == pressed:
                self._ctl.set_route(pressed[0], pressed[1], False)
        self.update()
        event.accept()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_port = self._hover_cable = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._set_tip("")
        self.update()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        point = event.pos()
        x, y = float(point.x()), float(point.y())
        strip, output = self.geo.hit_in(x, y), self.geo.hit_out(x, y)
        if strip is not None:
            self._ctl.strip_menu(strip, event.globalPos())
        elif output is not None:
            self._ctl.output_menu(output, event.globalPos())
        else:
            cable = self.geo.hit_cable(x, y, self._routes)
            if cable is None:
                event.ignore()
                return
            self._ctl.cable_menu(cable[0], cable[1], event.globalPos())
        event.accept()

    # -------------------------------------------------------------- dessin
    def _draw_text(self, painter: QPainter, x: float, y: float, text: str, *, right: bool,
                   bold: bool = False, italic: bool = False, width: int = 240,
                   color: str | None = None, size: int = 12) -> None:
        font = style.ui_font(size, bold, italic)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(8, int(width)))
        left = x - metrics.horizontalAdvance(text) if right else x
        baseline = y + (metrics.ascent() - metrics.descent()) / 2.0
        painter.setPen(QColor(color or style.TEXT))
        painter.drawText(QPointF(left, baseline), text)

    @staticmethod
    def _cable_color(strip: int, output: pm.Output, risky: bool) -> QColor:
        return QColor(style.WARN if risky else style.send_color(output.index, strip))

    def _cable_pen(self, strip: int, output: pm.Output, hovered: bool) -> QPen:
        risky = pm.is_loop_risk(self._virtual[strip] if strip < len(self._virtual) else False, output)
        color = QColor(style.TEXT) if hovered else self._cable_color(strip, output, risky)
        if strip in self._muted:
            color.setAlpha(70)
        pen = QPen(color, 4.0 if hovered else 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if risky:
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.5, 1.8])
        elif output.kind == "B":
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([3.0, 1.7])
        return pen

    @staticmethod
    def _output_caption(output: pm.Output, cables: int) -> tuple[str, str]:
        """Les deux lignes écrites à droite d'une sortie : son nom, puis son bus et le nombre de câbles."""
        count = "aucun câble" if not cables else f"{cables} câble{'s' if cables > 1 else ''}"
        bus = output.bus if output.bus and output.bus != output.label else ""
        return output.label, " · ".join(part for part in (bus, count) if part)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        geo = self.geo
        radius = float(pm.PATCH_PORT_R)
        count = len(self._names)

        self._draw_text(painter, geo.right_x + 16, (geo.head - geo.row_gap) / 2.0, "Sorties", right=False,
                        bold=True, color=style.DIM, size=11)       # à la hauteur du titre « Entrées »

        painter.setBrush(Qt.BrushStyle.NoBrush)
        per_output: dict[int, int] = {}
        for strip, output in sorted(self._routes):
            if strip >= count or output >= len(self._outputs):
                continue
            per_output[output] = per_output.get(output, 0) + 1
            start, c1, c2, end = geo.cable(strip, output)
            path = QPainterPath(QPointF(*start))
            path.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*end))
            painter.setPen(self._cable_pen(strip, self._outputs[output],
                                           self._hover_cable == (strip, output)))
            painter.drawPath(path)

        for strip in range(count):
            x, y = geo.in_port(strip)
            hot = self._hover_port == ("in", strip) or self._drag == strip
            painter.setPen(QPen(QColor(style.ACCENT if hot else style.LINE), 2))
            painter.setBrush(QColor(style.ACCENT if hot else style.BUTTON))
            painter.drawEllipse(QPointF(x, y), radius, radius)

        for index, output in enumerate(self._outputs):
            x, y = geo.out_port(index)
            hot = self._hover_port == ("out", index)
            accent = QColor(style.send_color(output.index))
            pen = QPen(accent, 2)
            if output.kind == "B":
                pen.setStyle(Qt.PenStyle.CustomDashLine)
                pen.setDashPattern([1.5, 1.0])
            painter.setPen(pen)
            painter.setBrush(accent if hot else QColor(style.BUTTON))
            painter.drawEllipse(QPointF(x, y), radius, radius)
            name, detail = self._output_caption(output, per_output.get(index, 0))
            room = int(geo.width - (x + 16) - 6)
            self._draw_text(painter, x + 16, y - 8, name, right=False, bold=True, width=room)
            self._draw_text(painter, x + 16, y + 8, detail, right=False, width=room, color=style.DIM, size=11)

        if self._drag is not None and self._cursor is not None:
            pen = QPen(QColor(style.ACCENT), 2)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            start = geo.in_port(self._drag)
            painter.drawLine(QPointF(*start), QPointF(*self._cursor))
        painter.end()
