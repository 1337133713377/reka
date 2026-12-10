"""
Éléments graphiques de l'écran Pulse : égaliseur animé, curseur à réinitialisation, voyant, boutons à
bascule, menu contextuel et Patchbay (câbles qu'on tire d'une entrée vers une sortie). Les faders, VU-mètres
et pills d'effets des lignes sont ceux de la console (ui.fader, ui.vu_meter, ui.strip_widget.FxSection).

Tout est peint aux couleurs de la console REKA (`pulse_style`, relu dans le thème en cours) : un câble prend
la couleur du knob d'envoi de sa sortie (Monitor, Mic Out…), celle de son canal s'il en a une.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QLabel, QMenu, QMessageBox, QPushButton, QSizePolicy, QSlider,
                               QVBoxLayout, QWidget)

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


class ArrowButton(QPushButton):
    """Bouton Annuler (↶, `direction` −1) ou Rétablir (↷, +1) de l'en-tête : la flèche est dessinée (elle ne
    dépend pas des glyphes de la police), le bouton garde l'habillage de REKA."""

    SIZE = 34

    def __init__(self, direction: int, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self.direction = -1 if direction < 0 else 1
        self.setFixedWidth(self.SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Annuler" if self.direction < 0 else "Rétablir")

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)                  # fond, bordure, survol : la feuille de style de REKA
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(style.TEXT if self.isEnabled() else style.DISABLED)
        pen = QPen(color, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy, r = self.width() / 2.0, self.height() / 2.0 + 1.0, 6.0
        rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        path = QPainterPath()
        if self.direction < 0:                     # ↶ : l'arc part de la droite et revient en haut à gauche
            path.arcMoveTo(rect, -40)
            path.arcTo(rect, -40, 220)
            tip = path.currentPosition()
            head = (QPointF(tip.x() + 0.5, tip.y() - 4.2), QPointF(tip.x() + 4.2, tip.y() + 0.8))
        else:                                      # ↷ : symétrique
            path.arcMoveTo(rect, 220)
            path.arcTo(rect, 220, -220)
            tip = path.currentPosition()
            head = (QPointF(tip.x() - 0.5, tip.y() - 4.2), QPointF(tip.x() - 4.2, tip.y() + 0.8))
        p.drawPath(path)
        p.drawLine(tip, head[0])
        p.drawLine(tip, head[1])
        p.end()


class ShortcutsCard(QFrame):
    """L'aide des raccourcis clavier, posée au milieu de l'écran Pulse (touche « ? » ou F1 ; Échap, un clic ou
    « ? » la referment). Ce n'est pas une fenêtre : rien ne bloque, le son continue d'être piloté derrière."""

    def __init__(self, parent: QWidget, shortcuts: tuple[tuple[str, str], ...]) -> None:
        super().__init__(parent)
        self.setProperty("kind", "col")
        self.setObjectName("shortcutsCard")
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 18)
        box.setSpacing(10)
        title = QLabel("Raccourcis clavier")
        title.setProperty("kind", "heading")
        box.addWidget(title)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        for row, (keys, what) in enumerate(shortcuts):
            key_label = QLabel(keys)
            key_label.setProperty("kind", "kbd")
            grid.addWidget(key_label, row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            text = QLabel(what)
            text.setProperty("dim", True)
            grid.addWidget(text, row, 1)
        box.addLayout(grid)
        hint = QLabel("Échap ou clic pour fermer")
        hint.setProperty("kind", "caption")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(hint)
        self.hide()

    def show_over(self, host: QWidget) -> None:
        """Affiche l'aide centrée sur `host` (et au premier plan)."""
        self.setStyleSheet(style.stylesheet(1.0))  # opaque : lisible au-dessus des câbles
        self.adjustSize()
        self.move(max(0, (host.width() - self.width()) // 2), max(0, (host.height() - self.height()) // 2))
        self.show()
        self.raise_()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.hide()
        event.accept()


def confirm(parent: QWidget, title: str, text: str) -> bool:
    """Oui / Non. Les tests remplacent cette fonction (une boîte modale bloquerait la boucle)."""
    answer = QMessageBox.question(parent, title, text)
    return answer == QMessageBox.StandardButton.Yes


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
        if entry.kind == pm.SEPARATOR:
            menu.addSeparator()
        elif entry.kind == pm.HEADER:
            menu.addAction(entry.text).setEnabled(False)
        else:
            text = ("✓  " if entry.checked else "    ") + entry.text
            action = menu.addAction(f"{text}\t{entry.hint}" if entry.hint else text)   # raccourci : colonne de droite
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
    un point par sortie à droite avec son nom. On tire d'un point d'entrée vers une sortie (ou d'une sortie
    vers une entrée) pour créer un câble ; un clic sur un câble le coupe, la molette règle son niveau d'envoi.
    Chaque sortie a la couleur de son knob d'envoi dans la console ; trait plein : sortie physique (bus A) ;
    tirets : sortie virtuelle (bus B) ; pointillés ambre : entrée virtuelle vers un bus B (risque de boucle).
    Un câble d'une entrée muette est atténué ; son épaisseur suit son niveau d'envoi.

    Les câbles sont vivants : quand une entrée a du son, un flux lumineux avance sur ses câbles, de l'entrée
    vers la sortie, d'autant plus vite que le son est fort ; ports d'entrée et de sortie s'entourent d'un halo.
    Le flux suit ⚙ → Interface → Animations (réduites : plus lent ; aucune : halos seulement) et s'arrête
    quand l'écran n'est pas affiché ou que tout est silencieux.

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
        self._sends: dict[tuple[int, int], float] | None = None      # None : moteur sans niveaux d'envoi
        self._drag: tuple[str, int] | None = None                  # ("in", entrée) ou ("out", sortie) tenu
        self._cursor: tuple[float, float] | None = None
        self._press_cable: tuple[int, int] | None = None
        self._hover_port: tuple[str, int] | None = None
        self._hover_cable: tuple[int, int] | None = None
        self._tip = ""
        # Câbles vivants : activité affichée (halo) et phase du flux de chaque entrée, activité des sorties
        self._levels: list[tuple[float, ...]] = []
        self._activity: list[float] = []
        self._out_activity: list[float] = []
        self._phase: list[float] = []
        self._last_tick = time.monotonic()
        self._flow_timer = QTimer(self)
        self._flow_timer.timeout.connect(self._tick)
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
        self._levels = []
        self._activity = [0.0] * len(self._names)
        self._phase = [0.0] * len(self._names)
        self._out_activity = [0.0] * len(self._outputs)
        self._set_tip("")
        self._fit()
        self._refresh_flow()

    def set_names(self, names: list[str]) -> None:
        if list(names) != self._names:
            self._names = list(names)
            self.update()

    def set_state(self, routes: set[tuple[int, int]], muted: frozenset[int],
                  sends: dict[tuple[int, int], float] | None = None) -> None:
        """Câbles posés, entrées muettes et niveau d'envoi de chaque câble (None : pas de niveaux d'envoi)."""
        routes, muted = set(routes), frozenset(muted)
        sends = dict(sends) if sends is not None else None
        if routes != self._routes or muted != self._muted or sends != self._sends:
            self._routes, self._muted, self._sends = routes, muted, sends
            self._set_tip("" if self._drag is not None else self._hover_tip())
            self.update()

    def routes(self) -> set[tuple[int, int]]:
        return set(self._routes)

    def send_level(self, strip: int, output: int) -> float | None:
        """Niveau d'envoi (dB) d'un câble posé, None si le moteur n'en gère pas."""
        if self._sends is None:
            return None
        return self._sends.get((strip, output), 0.0)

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
                return f"{self._outputs[index].title}\nGlisse vers une entrée pour la brancher · clic droit : options"
            return ""
        if self._hover_cable is not None:
            strip, output = self._hover_cable
            if 0 <= output < len(self._outputs):
                level = self.send_level(strip, output)
                head = f"{self._name(strip)} → {self._outputs[output].title}"
                if level is None:
                    return f"{head}\nClic : couper ce câble"
                return f"{head}  ·  {pm.format_send(level)}\nClic : couper ce câble · molette : niveau d'envoi"
        return ""

    # ------------------------------------------------------ câbles vivants
    def set_levels(self, levels) -> None:
        """Niveaux post-fader de chaque entrée (gauche, droite) en dB : le flux et les halos les suivent."""
        self._levels = [tuple(pair) if pair else () for pair in (levels or ())]
        count = len(self._names)
        if len(self._activity) != count:
            self._activity = [0.0] * count
            self._phase = [0.0] * count
        targets = [pm.pair_activity(self._levels[i]) if i < len(self._levels) and i not in self._muted else 0.0
                   for i in range(count)]
        changed = False
        for i, target in enumerate(targets):
            shown = pm.smooth_activity(self._activity[i], target)
            if abs(shown - self._activity[i]) > 1e-3:
                changed = True
            self._activity[i] = shown
        outs = pm.cables_activity(self._routes, self._muted, self._levels, len(self._outputs), self._sends)
        previous = self._out_activity if len(self._out_activity) == len(outs) else [0.0] * len(outs)
        self._out_activity = [pm.smooth_activity(old, new) for old, new in zip(previous, outs)]
        if changed or any(abs(a - b) > 1e-3 for a, b in zip(previous, self._out_activity)):
            self.update()
        self._refresh_flow()

    def activity(self, strip: int) -> float:
        return self._activity[strip] if 0 <= strip < len(self._activity) else 0.0

    def output_activity(self, output: int) -> float:
        return self._out_activity[output] if 0 <= output < len(self._out_activity) else 0.0

    def phase(self, strip: int) -> float:
        return self._phase[strip] if 0 <= strip < len(self._phase) else 0.0

    @staticmethod
    def flow_interval() -> int:
        """Cadence du flux (ms) selon ⚙ → Interface → Animations ; 0 : pas de flux (halos seulement)."""
        return int(pm.FLOW_FRAME_MS.get(styles.ANIMATIONS, 0))

    def flowing(self) -> bool:
        return self._flow_timer.isActive()

    def _wants_flow(self) -> bool:
        if not self.flow_interval() or not self.isVisible() or not self._routes:
            return False
        return any(self.activity(i) > pm.ACTIVITY_EPSILON for i, _j in self._routes)

    def _refresh_flow(self) -> None:
        """Lance le flux s'il y a du son sur un câble (et des animations), l'arrête sinon."""
        interval = self.flow_interval()
        if self._wants_flow():
            if not self._flow_timer.isActive() or self._flow_timer.interval() != interval:
                self._last_tick = time.monotonic()
                self._flow_timer.start(interval)
        elif self._flow_timer.isActive():
            self._flow_timer.stop()
            self.update()

    def refresh_animation(self) -> None:
        """Le réglage des animations a changé."""
        self._refresh_flow()
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.25, now - self._last_tick)          # après une pause (fenêtre cachée), pas de saut
        self._last_tick = now
        factor = pm.FLOW_REDUCED_FACTOR if styles.ANIMATIONS == "reduced" else 1.0
        for i, level in enumerate(self._activity):
            self._phase[i] = pm.advance_flow(self._phase[i], level, dt, factor)
        if not self._wants_flow():
            self._flow_timer.stop()
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_flow()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._flow_timer.stop()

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
        port_in, port_out = self.geo.hit_in(x, y), self.geo.hit_out(x, y)
        if port_in is not None:
            self._drag, self._cursor, self._press_cable = ("in", port_in), (x, y), None
        elif port_out is not None:
            self._drag, self._cursor, self._press_cable = ("out", port_out), (x, y), None
        else:
            self._press_cable = self.geo.hit_cable(x, y, self._routes)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        x, y = self._xy(event)
        if self._drag is not None:
            self._cursor = (x, y)
            if self._drag[0] == "in":                 # la sortie visée s'allume pendant qu'on tire
                target = self.geo.hit_out(x, y)
                self._hover_port = ("out", target) if target is not None else None
            else:                                     # depuis une sortie : l'entrée visée
                target = self.geo.hit_in(x, y)
                self._hover_port = ("in", target) if target is not None else None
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
            (side, index), self._drag, self._cursor = self._drag, None, None
            if side == "in":
                output = self.geo.hit_out(x, y)
                if output is not None:
                    self._ctl.set_route(index, output, True)
            else:
                strip = self.geo.hit_in(x, y)
                if strip is not None:
                    self._ctl.set_route(strip, index, True)
        elif self._press_cable is not None:
            pressed, self._press_cable = self._press_cable, None
            if self.geo.hit_cable(x, y, self._routes) == pressed:
                self._ctl.set_route(pressed[0], pressed[1], False)
        self.update()
        event.accept()

    def wheelEvent(self, event) -> None:  # noqa: N802
        """Molette sur un câble : son niveau d'envoi, 0,5 dB par cran (comme les knobs de la console)."""
        x, y = self._xy(event)
        cable = None if self._drag is not None else self.geo.hit_cable(x, y, self._routes)
        notches = event.angleDelta().y() / 120.0
        if cable is None or self._sends is None or not notches:
            event.ignore()                            # la zone défile normalement
            return
        self._ctl.nudge_send(cable[0], cable[1], notches)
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

    def _risky(self, strip: int, output: pm.Output) -> bool:
        return pm.is_loop_risk(self._virtual[strip] if strip < len(self._virtual) else False, output)

    def cable_width(self, strip: int, output: int) -> float:
        """Épaisseur d'un câble : son niveau d'envoi (épaisseur normale sans niveaux d'envoi)."""
        return pm.cable_width(self.send_level(strip, output))

    def _cable_pen(self, strip: int, output: pm.Output, hovered: bool) -> QPen:
        risky = self._risky(strip, output)
        color = QColor(style.TEXT) if hovered else self._cable_color(strip, output, risky)
        if strip in self._muted:
            color.setAlpha(70)
        width = self.cable_width(strip, output.index)
        pen = QPen(color, width + 1.0 if hovered else width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if risky:
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.5, 1.8])
        elif output.kind == "B":
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([3.0, 1.7])
        return pen

    def _flow_pen(self, strip: int, output: pm.Output) -> QPen | None:
        """Le flux lumineux d'un câble (None : entrée silencieuse, muette, ou animations coupées)."""
        level = self.activity(strip)
        if not self.flow_interval() or level <= pm.ACTIVITY_EPSILON or strip in self._muted:
            return None
        base = self._cable_color(strip, output, self._risky(strip, output))
        # Éclats plus clairs que le câble sur un thème sombre, plus foncés sur un thème clair
        light_theme = QColor(style.BG).lightnessF() > 0.5
        color = QColor(styles.mix(base.name(), "#000000" if light_theme else "#ffffff", 0.4 if light_theme else 0.55))
        color.setAlpha(int(70 + 185 * min(1.0, level)))
        width = self.cable_width(strip, output.index) + 0.6
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([pm.FLOW_DASH, pm.FLOW_GAP])
        # Le motif avance vers la sortie : décalage négatif, en largeurs de trait
        pen.setDashOffset(-(self.phase(strip) % pm.flow_period(width)) / width)
        return pen

    @staticmethod
    def _halo(painter: QPainter, x: float, y: float, radius: float, color: str, level: float) -> None:
        """Halo d'un port, à la mesure de son activité."""
        if level <= pm.ACTIVITY_EPSILON:
            return
        glow = QColor(color)
        glow.setAlpha(int(40 + 110 * min(1.0, level)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        size = radius + 2.0 + 6.0 * min(1.0, level)
        painter.drawEllipse(QPointF(x, y), size, size)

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
        flows: list[tuple[QPainterPath, QPen]] = []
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
            flow = self._flow_pen(strip, self._outputs[output])
            if flow is not None:
                flows.append((path, flow))
        for path, pen in flows:                           # le flux par-dessus tous les câbles
            painter.setPen(pen)
            painter.drawPath(path)

        for strip in range(count):
            x, y = geo.in_port(strip)
            self._halo(painter, x, y, radius, style.ACCENT, self.activity(strip))
            hot = self._hover_port == ("in", strip) or self._drag == ("in", strip)
            painter.setPen(QPen(QColor(style.ACCENT if hot else style.LINE), 2))
            painter.setBrush(QColor(style.ACCENT if hot else style.BUTTON))
            painter.drawEllipse(QPointF(x, y), radius, radius)

        for index, output in enumerate(self._outputs):
            x, y = geo.out_port(index)
            accent = QColor(style.send_color(output.index))
            self._halo(painter, x, y, radius, accent.name(), self.output_activity(index))
            hot = self._hover_port == ("out", index) or self._drag == ("out", index)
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
            side, index = self._drag
            start = geo.in_port(index) if side == "in" else geo.out_port(index)
            painter.drawLine(QPointF(*start), QPointF(*self._cursor))
        painter.end()
