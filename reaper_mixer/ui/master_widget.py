"""
Panneau master : titre + engrenage (réglages), badge de connexion, boutons
pour afficher Voicemeeter / REAPER, knob du casque (bus A1) avec son
interpolation douce et les pastilles de l'écoute au casque (EQ, 3D),
musique en cours (pochette, précédent / pause / suivant), VU-mètre master.
Style « Lecteur 2000 » : égaliseur visuel animé, au rythme du son.
Sous le titre, l'interrupteur Console | Mixes change la disposition de la console.
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy,
                               QVBoxLayout, QWidget)

from core.engine_load import CPU_HIGH, CPU_WARN, GPU_HIGH, GPU_WARN, EngineLoad, level
from ui import decor, interfaces, styles
from ui.fader import FADER_MIN_DB, format_db
from ui.knob import Knob
from ui.media_widget import MediaWidget
from ui.strip_widget import make_section
from ui.vu_meter import VuMeter

MASTER_WIDTH = 138
MASTER_WIDTHS = {"compacte": 136, "normale": MASTER_WIDTH, "aeree": 152}   # selon la densité
HEADPHONE_KNOB = 72
PULSE_MS = 1500
VISUALIZER_BANDS = 12
VISUALIZER_HEIGHT = 52
VISUALIZER_MS = {"on": 33, "reduced": 90}   # cadence de l'égaliseur selon les animations
VISUALIZER_FALL = 0.045                     # retombée des barres par image
BIG_HEADPHONE_KNOB = 86                     # style tactile
NEEDLE_HEIGHT = 74
VU_REFERENCE_DBFS = -18.0                   # 0 VU = -18 dBFS
NEEDLE_SMOOTH = 0.3                         # inertie de l'aiguille à chaque relevé


class GearButton(QAbstractButton):
    """Bouton carré avec une icône d'engrenage dessinée."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Réglages")

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        hover = self.underMouse()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BUTTON_BG))
        styles.draw_box(p, QRectF(0, 0, self.width(), self.height()), 7)

        c = QPointF(self.width() / 2, self.height() / 2)
        outer, inner, teeth = 7.0, 5.2, 8
        path = QPainterPath()
        for i in range(teeth * 2):
            # Alternance dent / creux, chaque segment couvrant 1/16 de tour
            radius = outer if i % 2 == 0 else inner
            for k in (0.0, 1.0):
                a = 2 * math.pi * (i + k * 0.999) / (teeth * 2)
                point = QPointF(c.x() + radius * math.cos(a), c.y() + radius * math.sin(a))
                if i == 0 and k == 0.0:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
        path.closeSubpath()
        hole = QPainterPath()
        hole.addEllipse(c, 2.3, 2.3)
        ink = QColor(styles.TEXT_PRIMARY if hover else styles.TEXT_SECONDARY)
        p.setPen(QPen(ink, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.drawPath(hole)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class MinimizeButton(QAbstractButton):
    """Bouton carré « – » : réduit REKA (dans la barre des tâches ou la zone
    de notification, selon les réglages)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Réduire REKA")

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        hover = self.underMouse()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BUTTON_BG))
        styles.draw_box(p, QRectF(0, 0, self.width(), self.height()), 7)
        p.setPen(QPen(QColor(styles.TEXT_PRIMARY if hover else styles.TEXT_SECONDARY), 1.8,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        y = self.height() / 2 + 3
        p.drawLine(QPointF(8, y), QPointF(self.width() - 8, y))

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class ConnectionBadge(QWidget):
    """Pill « REAPER connecté » avec un point qui pulse (opacité 0,5 → 1 en 1,5 s)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ok = False
        self._text = "Connexion…"
        self._opacity = 1.0
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._pulse = QVariantAnimation(self)
        self._pulse.setDuration(PULSE_MS)
        self._pulse.setStartValue(0.5)
        self._pulse.setKeyValueAt(0.5, 1.0)
        self._pulse.setEndValue(0.5)
        self._pulse.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._pulse.setLoopCount(-1)
        self._pulse.valueChanged.connect(self._on_pulse)

    def set_status(self, ok: bool, text: str, detail: str = "") -> None:
        self._ok, self._text = ok, text
        self.setToolTip(detail or text)
        self.refresh_animation()

    def refresh_animation(self) -> None:
        """Le point pulse quand tout est connecté, si les animations le permettent."""
        if self._ok and styles.animations():
            if self._pulse.state() != QVariantAnimation.State.Running:
                self._pulse.start()
        else:
            self._pulse.stop()
            self._opacity = 1.0
        self.update()

    def _on_pulse(self, value: float) -> None:
        self._opacity = float(value)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(styles.BORDER_COLUMN), 1))
        p.setBrush(QColor(styles.BG_DEEP))
        styles.draw_box(p, rect, rect.height() / 2, sunken=True)

        dot = QColor(styles.GREEN_NEON if self._ok else styles.RED_MUTE)
        center = QPointF(12, rect.center().y())
        p.setPen(Qt.PenStyle.NoPen)
        if self._ok and styles.INTERFACE.glow:
            p.setBrush(styles.color(styles.GREEN_NEON, 0.25 * self._opacity))
            p.drawEllipse(center, 6, 6)
        dot.setAlphaF(self._opacity)
        p.setBrush(dot)
        p.drawEllipse(center, 3.5, 3.5)

        p.setFont(styles.font(10, QFont.Weight.DemiBold))
        p.setPen(QColor(styles.TEXT_SECONDARY if self._ok else styles.TEXT_PRIMARY))
        text_rect = rect.adjusted(22, 0, -6, 0)
        text = p.fontMetrics().elidedText(self._text, Qt.TextElideMode.ElideRight,
                                          int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class ProjectButton(QAbstractButton):
    """Pill « Projet : <nom> » : ouvre le choix du projet REAPER."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = "…"
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_project(self, name: str, path: str, tooltip: str | None = None) -> None:
        self._name = name
        self.setToolTip(tooltip or f"Projet REAPER ouvert :\n{path}\n\nClic : changer de projet")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        hover = self.underMouse()
        p.setPen(QPen(QColor(styles.GREEN_DIM if hover else styles.BORDER_COLUMN), 1))
        p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BG_DEEP))
        styles.draw_box(p, rect, rect.height() / 2)
        # Petite icône de dossier
        p.setPen(QPen(QColor(styles.TEXT_SECONDARY), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        folder = QRectF(8, rect.center().y() - 3.5, 9, 7)
        p.drawRoundedRect(folder, 1.2, 1.2)
        p.drawLine(QPointF(folder.left() + 1, folder.top()), QPointF(folder.left() + 3.5, folder.top() - 1.5))
        p.setFont(styles.font(10, QFont.Weight.DemiBold))
        p.setPen(QColor(styles.TEXT_PRIMARY if hover else styles.TEXT_SECONDARY))
        text_rect = rect.adjusted(22, 0, -8, 0)
        text = p.fontMetrics().elidedText(self._name, Qt.TextElideMode.ElideRight,
                                          int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class UpdateButton(QAbstractButton):
    """Pill accent « ⬆ Mise à jour x.y » : visible quand une nouvelle version existe."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide()

    def text(self) -> str:  # noqa: D401 - API Qt
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        accent = QColor(styles.GREEN_BRIGHT if self.underMouse() else styles.GREEN_NEON)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        styles.draw_box(p, rect, rect.height() / 2)
        ink = QColor(styles.ON_ACCENT_DARK)
        # Flèche vers le haut
        p.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        cx, cy = 13.0, rect.center().y()
        p.drawLine(QPointF(cx, cy + 4), QPointF(cx, cy - 4))
        p.drawLine(QPointF(cx - 3.5, cy - 0.5), QPointF(cx, cy - 4))
        p.drawLine(QPointF(cx + 3.5, cy - 0.5), QPointF(cx, cy - 4))
        p.setFont(styles.font(10, QFont.Weight.DemiBold))
        p.setPen(ink)
        text_rect = rect.adjusted(22, 0, -8, 0)
        text = p.fontMetrics().elidedText(self._text, Qt.TextElideMode.ElideRight,
                                          int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class EngineButton(QAbstractButton):
    """Petite pill « Voicemeeter » / « REAPER » : affiche la fenêtre du moteur
    (cachée d'habitude) ; allumée tant qu'elle est affichée, re-clic = la cacher."""

    def __init__(self, key: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self._label = label
        self._shown = False
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_shown(False)

    def text(self) -> str:  # noqa: D401 - API Qt
        return self._label

    def is_shown(self) -> bool:
        return self._shown

    def set_shown(self, shown: bool) -> None:
        self._shown = shown
        stops = "le son s'arrêterait" if self.key == "voicemeeter" else "les effets s'arrêteraient"
        self.setToolTip(f"Fenêtre de {self._label} affichée — clic pour la cacher.\n"
                        f"Ne la ferme pas avec la croix : {stops}." if shown
                        else f"Afficher la fenêtre de {self._label} (re-clic pour la cacher)")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        hover = self.underMouse()
        accent = styles.accent("engines", styles.MASTER_SCOPE)
        if self._shown:
            p.setPen(QPen(QColor(accent), 1))
            p.setBrush(styles.color(accent, 0.22))
        else:
            p.setPen(QPen(QColor(styles.accent_dim("engines", styles.MASTER_SCOPE) if hover
                                 else styles.BORDER_COLUMN), 1))
            p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BG_DEEP))
        styles.draw_box(p, rect, rect.height() / 2, sunken=self._shown)
        p.setFont(styles.font(9, QFont.Weight.DemiBold))
        p.setPen(QColor(styles.TEXT_PRIMARY if self._shown or hover else styles.TEXT_SECONDARY))
        text_rect = rect.adjusted(5, 0, -5, 0)
        text = p.fontMetrics().elidedText(self._label, Qt.TextElideMode.ElideRight,
                                          int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, text)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class ListenToggle(QAbstractButton):
    """Pastille « EQ » / « 3D » sous le knob du casque : égalisation du casque et
    surround virtuel, allumés ou éteints d'un clic."""

    def __init__(self, key: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self._label = label
        self.setCheckable(True)
        self.setFixedHeight(20)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(lambda _on: self.update())

    def text(self) -> str:  # noqa: D401 - API Qt
        return self._label

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        hover = self.underMouse()
        accent = styles.accent("headphone", styles.MASTER_SCOPE)
        on = self.isChecked()
        if on:
            p.setPen(QPen(QColor(accent), 1))
            p.setBrush(styles.color(accent, 0.22))
        else:
            p.setPen(QPen(QColor(styles.accent_dim("headphone", styles.MASTER_SCOPE) if hover
                                 else styles.BORDER_COLUMN), 1))
            p.setBrush(QColor(styles.BUTTON_HOVER if hover else styles.BG_DEEP))
        styles.draw_box(p, rect, rect.height() / 2, sunken=on)
        p.setFont(styles.font(8, QFont.Weight.DemiBold))
        p.setPen(QColor(accent if on else styles.TEXT_PRIMARY if hover else styles.TEXT_MUTED))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._label)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class LoadMeter(QWidget):
    """Charge du moteur d'effets (REAPER et ses plugins…) : une barre CPU et,
    si Windows la donne, une barre GPU. Ambre puis rouge quand elle monte."""

    ROW = 14
    PADDING = 4

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._load: EngineLoad | None = None
        self._engine = "moteur d'effets"
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.ROW + 2 * self.PADDING)
        self.hide()

    def load(self) -> EngineLoad | None:
        return self._load

    def rows(self) -> list[tuple[str, float, int]]:
        """(nom, pourcentage, niveau 0-2) de chaque barre affichée."""
        load = self._load
        if load is None:
            return []
        rows = [("CPU", load.cpu, level(load.cpu, CPU_WARN, CPU_HIGH))]
        if load.gpu is not None:
            rows.append(("GPU", load.gpu, level(load.gpu, GPU_WARN, GPU_HIGH)))
        return rows

    def set_load(self, load: EngineLoad | None, engine: str = "") -> None:
        self._load = load
        if engine:
            self._engine = engine
        if load is not None:
            self.setFixedHeight(len(self.rows()) * self.ROW + 2 * self.PADDING)
            self.setToolTip(load.describe(self._engine) + "\n\nPour un plugin précis : clic droit "
                            "sur l'effet → « Mesurer sa charge CPU ».")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(styles.BORDER_COLUMN), 1))
        p.setBrush(QColor(styles.BG_DEEP))
        styles.draw_box(p, rect, 8, sunken=True)
        colors = (styles.accent("engines", styles.MASTER_SCOPE), styles.SOLO_ON, styles.VU_RED)
        for n, (name, value, state) in enumerate(self.rows()):
            top = self.PADDING + n * self.ROW
            p.setFont(styles.font(9, QFont.Weight.DemiBold))
            p.setPen(QColor(styles.TEXT_SECONDARY))
            p.drawText(QRectF(8, top, 26, self.ROW),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(QColor(styles.TEXT_PRIMARY if state == 0 else colors[state]))
            p.drawText(QRectF(self.width() - 40, top, 33, self.ROW),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{value:.0f} %")
            bar = QRectF(36, top + self.ROW / 2 - 2, max(8.0, self.width() - 36 - 44), 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(styles.BUTTON_BG))
            p.drawRoundedRect(bar, styles.rad(2), styles.rad(2))
            filled = bar.width() * max(0.0, min(100.0, value)) / 100.0
            if filled > 0:
                p.setBrush(QColor(colors[state]))
                p.drawRoundedRect(QRectF(bar.x(), bar.y(), max(2.0, filled), bar.height()),
                                  styles.rad(2), styles.rad(2))


class Visualizer(QWidget):
    """Égaliseur visuel animé (style « Lecteur 2000 ») : des barres qui dansent au
    niveau du Master, chapeaux qui retombent doucement. Décoratif : le niveau
    réel est celui du VU-mètre."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level = 0.0                          # 0 → 1, niveau du Master
        self._bars = [0.0] * VISUALIZER_BANDS
        self._caps = [0.0] * VISUALIZER_BANDS
        self._wobble = [random.random() for _ in range(VISUALIZER_BANDS)]
        self._rng = random.Random(7)
        self.setFixedHeight(VISUALIZER_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.step)

    def bars(self) -> list[float]:
        return list(self._bars)

    def running(self) -> bool:
        return self._timer.isActive()

    def set_levels(self, levels: tuple[float, ...]) -> None:
        db = max(levels) if levels else FADER_MIN_DB
        self._level = max(0.0, min(1.0, (db - FADER_MIN_DB) / -FADER_MIN_DB))

    def refresh_animation(self) -> None:
        """Démarre ou arrête l'animation (style, animations permises, visibilité)."""
        interval = VISUALIZER_MS.get(styles.ANIMATIONS)
        if interval and self.isVisible() and styles.INTERFACE.visualizer:
            self._timer.start(interval)
        else:
            self._timer.stop()

    def step(self) -> None:
        """Une image : chaque bande vise le niveau, façonné (basses plus fortes) et agité."""
        if self.window().isMinimized():         # fenêtre réduite : rien à dessiner
            return
        for n in range(VISUALIZER_BANDS):
            self._wobble[n] += (self._rng.random() - self._wobble[n]) * 0.35
            shape = 1.0 - 0.45 * n / (VISUALIZER_BANDS - 1)
            target = self._level ** 1.6 * shape * (0.45 + 0.75 * self._wobble[n])
            target = max(0.0, min(1.0, target))
            if target > self._bars[n]:
                self._bars[n] = target
            else:
                self._bars[n] = max(target, self._bars[n] - VISUALIZER_FALL)
            self._caps[n] = max(self._bars[n], self._caps[n] - VISUALIZER_FALL / 3)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        rect = QRectF(0, 0, self.width(), self.height())
        p.fillRect(rect, QColor(styles.LCD_BG))
        styles.draw_bevel(p, rect, sunken=True)
        inner = rect.adjusted(5, 5, -5, -5)
        gap = 2.0
        width = (inner.width() - gap * (VISUALIZER_BANDS - 1)) / VISUALIZER_BANDS
        gradient = QLinearGradient(0, inner.bottom(), 0, inner.top())
        gradient.setColorAt(0.0, QColor(styles.LCD_TEXT))
        gradient.setColorAt(0.7, QColor(styles.VU_YELLOW))
        gradient.setColorAt(1.0, QColor(styles.VU_RED))
        for n in range(VISUALIZER_BANDS):
            x = inner.left() + n * (width + gap)
            column = QRectF(x, inner.top(), width, inner.height())
            p.fillRect(column, styles.color(styles.LCD_TEXT, 0.08))
            height = inner.height() * self._bars[n]
            if height > 0.5:
                p.fillRect(QRectF(x, inner.bottom() - height, width, height), gradient)
            cap_y = inner.bottom() - inner.height() * self._caps[n]
            p.fillRect(QRectF(x, max(inner.top(), cap_y - 2), width, 1.5), QColor(styles.TEXT_PRIMARY))
            y = inner.bottom() - 3                 # segments LCD
            while y > inner.top():
                p.fillRect(QRectF(x, y, width, 1), styles.color(styles.LCD_BG, 0.8))
                y -= 3


class NeedleMeter(QWidget):
    """VU-mètre à aiguille (consoles analogiques, hi-fi) : cadran rétro-éclairé,
    zone rouge, aiguilles gauche et droite qui suivent le niveau avec inertie.
    0 VU = -18 dBFS ; échelle de -20 à +3 VU."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vu = [-20.0, -20.0]
        self.setFixedHeight(NEEDLE_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def values(self) -> list[float]:
        return list(self._vu)

    def set_levels(self, levels: tuple[float, ...]) -> None:
        for n in range(2):
            db = levels[n] if n < len(levels) else FADER_MIN_DB
            target = max(-20.0, min(3.0, db - VU_REFERENCE_DBFS))
            smooth = NEEDLE_SMOOTH if styles.animations("reduced") else 1.0
            self._vu[n] += (target - self._vu[n]) * smooth
        if self.isVisible():
            self.update()

    @staticmethod
    def _ratio(vu: float) -> float:
        """Position sur le cadran (0 → 1), en amplitude comme un vrai VU-mètre."""
        low, high = 10 ** (-20 / 20), 10 ** (3 / 20)
        return (10 ** (vu / 20) - low) / (high - low)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        face = QLinearGradient(0, 0, 0, rect.height())
        face.setColorAt(0, QColor("#fff3cf"))
        face.setColorAt(1, QColor("#e9c97a"))
        p.setPen(QPen(styles.color(styles.BG_BLACK, 0.6), 1))
        p.setBrush(face)
        p.drawRoundedRect(rect, styles.rad(6), styles.rad(6))
        styles.draw_bevel(p, rect, sunken=True)
        pivot = QPointF(rect.center().x(), rect.bottom() + 6)
        radius = min(rect.height() - 10, rect.width() / 2 / math.sin(math.radians(52)) - 4)
        start, span = 142.0, -104.0          # degrés, de -20 à +3 VU
        p.setFont(styles.font(7, QFont.Weight.DemiBold))
        for vu in (-20, -10, -5, -3, 0, 3):
            a = math.radians(start + span * self._ratio(vu))
            d = QPointF(math.cos(a), -math.sin(a))
            red = vu >= 0
            p.setPen(QPen(QColor("#c0281e" if red else "#3a2a14"), 1.2))
            p.drawLine(pivot + d * (radius - 7), pivot + d * (radius - 1))
            label = pivot + d * (radius - 14)
            p.drawText(QRectF(label.x() - 10, label.y() - 5, 20, 10), Qt.AlignmentFlag.AlignCenter,
                       f"+{vu}" if vu > 0 else str(vu))
        p.setPen(QPen(QColor("#c0281e"), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        arc = QRectF(pivot.x() - radius + 1, pivot.y() - radius + 1, 2 * radius - 2, 2 * radius - 2)
        p.drawArc(arc, int((start + span * self._ratio(0)) * 16),
                  int(span * (1 - self._ratio(0)) * 16))
        p.setPen(QColor("#3a2a14"))
        p.drawText(QRectF(rect.left(), rect.bottom() - 16, rect.width(), 12), Qt.AlignmentFlag.AlignCenter, "VU")
        p.setClipRect(rect.adjusted(1, 1, -1, -1))
        for value, ink in zip(self._vu, ("#1d1a16", "#c0281e")):
            a = math.radians(start + span * self._ratio(value))
            d = QPointF(math.cos(a), -math.sin(a))
            p.setPen(QPen(QColor(ink), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(pivot + d * 12, pivot + d * (radius - 3))


class ViewSwitch(QWidget):
    """Interrupteur à deux positions « Console | Mixes » (Master)."""

    viewRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._view = interfaces.DEFAULT_VIEW
        self._hover: str | None = None
        self.setFixedHeight(22)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Disposition de la console : strips (Console) ou un curseur par mix "
                        "(Mixes, façon Wave Link)")

    def view(self) -> str:
        return self._view

    def set_view(self, view: str) -> None:
        if view != self._view:
            self._view = view
            self.update()

    def _segments(self) -> list[tuple[str, QRectF]]:
        half = self.width() / 2
        return [(interfaces.CONSOLE, QRectF(0, 0, half, self.height())),
                (interfaces.MIXES, QRectF(half, 0, self.width() - half, self.height()))]

    def _at(self, x: float) -> str:
        return interfaces.CONSOLE if x < self.width() / 2 else interfaces.MIXES

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        styles.smooth(p)
        outer = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(styles.BORDER_COLUMN), 1))
        p.setBrush(QColor(styles.BG_DEEP))
        styles.draw_box(p, outer, 7, sunken=True)
        p.setFont(styles.font(10, QFont.Weight.DemiBold))
        for key, rect in self._segments():
            active = key == self._view
            inner = rect.adjusted(2, 2, -2, -2)
            if active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(styles.GREEN_NEON))
                styles.draw_box(p, inner, 5)
                p.setPen(QColor(styles.ON_ACCENT_DARK))
            else:
                p.setPen(QColor(styles.TEXT_PRIMARY if self._hover == key else styles.TEXT_SECONDARY))
            p.drawText(inner, Qt.AlignmentFlag.AlignCenter, interfaces.VIEW_SHORT[key])

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        key = self._at(event.position().x())
        if key != self._hover:
            self._hover = key
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        key = self._at(event.position().x())
        if key != self._view:
            self.set_view(key)
            self.viewRequested.emit(key)


class MasterWidget(QFrame):
    settingsRequested = Signal()
    projectRequested = Signal()
    minimizeRequested = Signal()
    updateRequested = Signal()
    headphoneChanged = Signal(float)
    engineRequested = Signal(str)        # « voicemeeter » / « reaper » : afficher / cacher
    listenToggled = Signal(str, bool)    # « eq » / « surround » : écoute au casque
    viewRequested = Signal(str)          # « console » / « mixes » : disposition de la console

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("column")
        self.setFixedWidth(MASTER_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 0, 0)
        header.setSpacing(4)
        title = QLabel("Master")
        title.setObjectName("masterTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.minimize = MinimizeButton()
        self.minimize.clicked.connect(self.minimizeRequested)
        header.addWidget(self.minimize)
        self.gear = GearButton()
        self.gear.clicked.connect(self.settingsRequested)
        header.addWidget(self.gear)
        layout.addLayout(header)

        self.view_switch = ViewSwitch()
        self.view_switch.viewRequested.connect(self.viewRequested)
        layout.addWidget(self.view_switch)

        self.badge = ConnectionBadge()
        layout.addWidget(self.badge)
        self.project = ProjectButton()
        self.project.clicked.connect(self.projectRequested)
        layout.addWidget(self.project)
        self.update_button = UpdateButton()
        self.update_button.clicked.connect(self.updateRequested)
        layout.addWidget(self.update_button)
        self._engine_row = QHBoxLayout()
        self._engine_row.setSpacing(4)
        self.engines: dict[str, EngineButton] = {}
        layout.addLayout(self._engine_row)
        self.load = LoadMeter()               # affiché quand le moteur d'effets est mesuré
        layout.addWidget(self.load)

        knob_section = make_section()
        knob_box = QVBoxLayout(knob_section)
        knob_box.setContentsMargins(6, 10, 6, 10)
        knob_box.setSpacing(2)
        self.knob = Knob(diameter=HEADPHONE_KNOB, checkable=False, smooth=True)
        self.knob.color_element, self.knob.color_scope = "headphone", styles.MASTER_SCOPE
        self.knob.setToolTip("Volume du casque — double-clic : 0 dB")
        self.knob.valueChanged.connect(self._on_knob)
        knob_box.addWidget(self.knob, 0, Qt.AlignmentFlag.AlignHCenter)
        self.value_label = QLabel()
        self.value_label.setObjectName("masterValue")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        knob_box.addWidget(self.value_label)
        caption = QLabel("Casque")
        caption.setObjectName("masterLabel")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        knob_box.addWidget(caption)
        listen_row = QHBoxLayout()
        listen_row.setContentsMargins(4, 6, 4, 0)
        listen_row.setSpacing(4)
        self.listen_buttons: dict[str, ListenToggle] = {}
        for key, label in (("eq", "EQ"), ("surround", "3D")):
            button = ListenToggle(key, label)
            button.clicked.connect(lambda on, k=key: self.listenToggled.emit(k, bool(on)))
            listen_row.addWidget(button)
            self.listen_buttons[key] = button
        knob_box.addLayout(listen_row)
        self.set_listen(False, False, False, "")
        layout.addWidget(knob_section)

        self.media = MediaWidget()
        self.media.hide()                 # affiché si les contrôles média de Windows répondent
        layout.addWidget(self.media)

        self.visualizer = Visualizer()    # style « Lecteur 2000 »
        self.visualizer.hide()
        layout.addWidget(self.visualizer)
        self.needle = NeedleMeter()       # consoles analogiques, hi-fi
        self.needle.hide()
        layout.addWidget(self.needle)

        vu_section = make_section()
        vu_box = QHBoxLayout(vu_section)
        vu_box.setContentsMargins(0, 12, 0, 12)
        vu_box.addStretch(1)
        self.vu = VuMeter(channels=2, bar_width=10, gap=24, margin_top=4, margin_bottom=4,
                          clip_leds=True)
        self.vu.color_scope = styles.MASTER_SCOPE
        vu_box.addWidget(self.vu)
        vu_box.addStretch(1)
        layout.addWidget(vu_section, 1)

        self._show_value(0.0)
        self.apply_colors()

    def apply_interface(self) -> None:
        """Éléments propres au style d'interface et aux animations."""
        self.visualizer.setVisible(styles.INTERFACE.visualizer and styles.animations("reduced"))
        self.visualizer.refresh_animation()
        self.needle.setVisible(styles.INTERFACE.needle)
        self.knob.setDiameter(BIG_HEADPHONE_KNOB if styles.INTERFACE.big else HEADPHONE_KNOB)
        self.badge.refresh_animation()
        self.update()

    def set_density(self, density: str) -> None:
        factor = interfaces.density_factor(density)
        self.setFixedWidth(MASTER_WIDTHS.get(density, MASTER_WIDTH))
        layout = self.layout()
        extra = decor.decor_margins(horizontal=False)
        layout.setContentsMargins(*(round(m * factor) + e for m, e in zip((8, 10, 8, 8), extra)))
        layout.setSpacing(round(10 * factor))

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)            # fond et bordure (feuille de style)
        if styles.INTERFACE.decor:
            p = QPainter(self)
            decor.draw_decor(p, QRectF(self.rect()))

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.visualizer.refresh_animation()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self.visualizer.refresh_animation()

    def apply_colors(self) -> None:
        """Fond du Master dans sa couleur choisie (le reste est dessiné à la main)."""
        panel = styles.element_color("panel", styles.MASTER_SCOPE)
        sheet = styles.panel_style(panel) if panel else ""
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)

    def set_view(self, view: str) -> None:
        self.view_switch.set_view(view)

    def set_headphone(self, db: float) -> None:
        self.knob.setValue(db)
        if not self.knob.isInteracting():
            self._show_value(db)

    def set_levels(self, levels: tuple[float, float]) -> None:
        self.vu.set_levels(levels)
        self.visualizer.set_levels(levels)
        self.needle.set_levels(levels)

    def set_status(self, ok: bool, text: str, detail: str = "") -> None:
        self.badge.set_status(ok, text, detail)

    def set_project(self, name: str, path: str, tooltip: str | None = None) -> None:
        self.project.set_project(name, path, tooltip)

    def set_engines(self, engines: list[tuple[str, str]]) -> None:
        """Boutons des moteurs à afficher : [(clé, nom affiché), …]."""
        for button in self.engines.values():
            self._engine_row.removeWidget(button)
            button.deleteLater()
        self.engines = {}
        for key, label in engines:
            button = EngineButton(key, label)
            button.clicked.connect(lambda _checked=False, k=key: self.engineRequested.emit(k))
            # « Voicemeeter » est plus long que « REAPER » : 3/5 de la largeur
            self._engine_row.addWidget(button, 3 if key == "voicemeeter" else 2)
            self.engines[key] = button

    def set_engine_shown(self, key: str, shown: bool) -> None:
        button = self.engines.get(key)
        if button is not None and button.is_shown() != shown:
            button.set_shown(shown)

    def set_listen(self, eq: bool, surround: bool, has_profile: bool, eq_name: str) -> None:
        """État des pastilles EQ / 3D."""
        buttons = self.listen_buttons
        for key, on in (("eq", eq), ("surround", surround)):
            if buttons[key].isChecked() != on:
                buttons[key].setChecked(on)
        if has_profile:
            buttons["eq"].setToolTip(f"Égalisation du casque « {eq_name} » "
                                     f"{'allumée' if eq else 'éteinte'} — clic pour "
                                     f"{'l’éteindre' if eq else 'l’allumer'}")
        else:
            buttons["eq"].setToolTip("Égalisation du casque : clic pour choisir ton casque")
        buttons["surround"].setToolTip(f"Son surround virtuel {'allumé' if surround else 'éteint'}"
                                       f" — clic pour {'l’éteindre' if surround else 'l’allumer'}")

    def set_load(self, load: EngineLoad | None, engine: str = "", visible: bool = True) -> None:
        """Charge CPU / GPU du moteur d'effets ; cachée sans mesure ou si l'option est éteinte."""
        self.load.set_load(load, engine)
        self.load.setVisible(visible and load is not None)

    def set_update(self, version: str | None) -> None:
        """Affiche (ou cache) la pill de mise à jour."""
        if version:
            self.update_button.set_text(f"Mise à jour {version}")
            self.update_button.setToolTip(f"REKA {version} est disponible — clic pour l'installer")
        self.update_button.setVisible(bool(version))

    def _on_knob(self, db: float) -> None:
        self._show_value(db)
        self.headphoneChanged.emit(db)

    def _show_value(self, db: float) -> None:
        self.value_label.setText(f"{format_db(db)} dB")
