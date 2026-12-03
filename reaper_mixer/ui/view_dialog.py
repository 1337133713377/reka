"""
Choix de la vue de la console : « Console » (une strip par entrée, la vue
historique) ou « Mixes » (façon Elgato Wave Link : chaque source a un curseur
par mix, et un panneau règle le volume de chaque mix).

Proposé au premier lancement (et une fois aux utilisateurs qui n'ont encore
jamais choisi), puis à chaque démarrage si « Me demander à chaque démarrage »
est coché. Les deux aperçus sont de vraies mini-consoles dessinées dans le
style d'interface, le thème et les couleurs en cours : la vue Mixes garde le
look de REKA. On change ensuite de vue à tout moment avec l'interrupteur
« Console | Mixes » du Master ou dans Réglages → Interface.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from core import config
from core.voicemeeter_ctrl import edition
from ui import interface_preview, interfaces, styles

log = logging.getLogger(__name__)

DIALOG_WIDTH = 860
CARD_SPACING = 14
DESCRIPTIONS = {
    interfaces.CONSOLE: "Une strip par entrée : fader, effets, mute et knobs de routing vers "
                        "chaque bus. La console REKA habituelle.",
    interfaces.MIXES: "Chaque source a un curseur par mix (casque, stream, Discord…) et le "
                      "panneau Mixes règle le volume de chaque sortie, comme dans Wave Link.",
}
BANANA_NOTE = " Avec Banana (sans niveaux d'envoi) : un curseur par source et un bouton par mix."
TITLES = {interfaces.CONSOLE: "Console", interfaces.MIXES: "Mixes (façon Elgato Wave Link)"}


class ViewCard(QAbstractButton):
    """Une vue : son aperçu réel, son nom et sa description. Cochée = vue choisie ;
    un double-clic la choisit et valide."""

    doubleClicked = Signal()
    PREVIEW_HEIGHT = 230
    HEIGHT = PREVIEW_HEIGHT + 104

    def __init__(self, view: str, description: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view = view
        self.description = description
        self._preview: QPixmap | None = None
        self._scaled: QPixmap | None = None
        self.setCheckable(True)
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(260)
        self.setToolTip(f"{TITLES[view]} — {description}")
        self.setAccessibleName(TITLES[view])
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_preview(self, pixmap: QPixmap | None) -> None:
        self._preview, self._scaled = pixmap, None
        self.update()

    def has_preview(self) -> bool:
        return self._preview is not None and not self._preview.isNull()

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._scaled = None
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        if self.isChecked():
            p.setPen(QPen(QColor(styles.GREEN_NEON), 2))
        else:
            p.setPen(QPen(QColor(styles.TEXT_SECONDARY if self.underMouse()
                                 else styles.BORDER_COLUMN), 1))
        p.setBrush(QColor(styles.BG_SECTION))
        p.drawRoundedRect(rect, styles.rad(10), styles.rad(10))
        area = QRectF(10, 10, self.width() - 20, self.PREVIEW_HEIGHT)
        if self.has_preview():
            if self._scaled is None:
                # En pixels de l'écran (150 %, 200 %…) : aperçu net à la bonne taille
                ratio = self.devicePixelRatioF()
                self._scaled = self._preview.scaled(
                    (area.size() * ratio).toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                self._scaled.setDevicePixelRatio(ratio)
            size = self._scaled.deviceIndependentSize()
            p.drawPixmap(QPointF(area.center().x() - size.width() / 2,
                                 area.center().y() - size.height() / 2), self._scaled)
        p.setPen(QColor(styles.GREEN_NEON if self.isChecked() else styles.TEXT_PRIMARY))
        p.setFont(styles.font(13, QFont.Weight.DemiBold))
        name = TITLES[self.view] + ("  ✓" if self.isChecked() else "")
        p.drawText(QRectF(14, area.bottom() + 10, self.width() - 28, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        p.setPen(QColor(styles.TEXT_SECONDARY))
        p.setFont(styles.font(10))
        p.drawText(QRectF(14, area.bottom() + 34, self.width() - 28, 60),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                   self.description)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(True)
            self.doubleClicked.emit()
        else:
            super().mouseDoubleClickEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class ViewDialog(QDialog):
    """« Choisis ton interface » : Console ou Mixes, avec un aperçu de chacune."""

    def __init__(self, cfg: dict, parent: QWidget | None = None, first_run: bool = False,
                 previews: bool = True) -> None:
        super().__init__(parent)
        self._cfg = cfg
        ui_cfg = cfg.setdefault("ui", {})
        self.setWindowTitle(f"{config.APP_NAME} — interface")
        self.setFixedWidth(DIALOG_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        logo = QLabel()
        pixmap = QPixmap(str(config.resource_path("assets/reka_mark.png")))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaledToHeight(34, Qt.TransformationMode.SmoothTransformation))
        header.addWidget(logo)
        title = QLabel("Choisis ton interface")
        title.setObjectName("dialogTitle")
        header.addWidget(title)
        header.addStretch(1)
        layout.addLayout(header)
        news = not first_run and ui_cfg.get("view") not in interfaces.VIEWS   # mise à jour
        hint = QLabel(("Nouveau dans REKA : la vue Mixes. " if news else "")
                      + "Les deux vues gardent ton style d'interface, ton thème et tes couleurs. "
                      "Tu peux en changer à tout moment avec l'interrupteur « Console | Mixes » "
                      "du Master, ou dans Réglages → Interface.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        sends = edition(cfg).gain_layers
        cards = QHBoxLayout()
        cards.setSpacing(CARD_SPACING)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.cards: dict[str, ViewCard] = {}
        current = interfaces.view(ui_cfg)
        for key in interfaces.VIEWS:
            description = DESCRIPTIONS[key] + (BANANA_NOTE if key == interfaces.MIXES and not sends else "")
            card = ViewCard(key, description)
            card.setChecked(key == current)
            if previews:
                try:
                    card.set_preview(interface_preview.render_view(ui_cfg, key, sends))
                except Exception:        # un aperçu raté ne doit pas bloquer le démarrage
                    log.exception("Aperçu de la vue « %s » impossible", key)
            card.clicked.connect(self._on_card)
            card.doubleClicked.connect(self.accept)
            self.group.addButton(card)
            self.cards[key] = card
            cards.addWidget(card, 1)
        layout.addLayout(cards)

        self.ask_again = QCheckBox("Me demander à chaque démarrage")
        self.ask_again.setChecked(bool(ui_cfg.get("ask_view_on_start", False)))
        footer = QHBoxLayout()
        footer.addWidget(self.ask_again)
        footer.addStretch(1)
        self.continue_button = QPushButton("Continuer")
        self.continue_button.setObjectName("primary")
        self.continue_button.setDefault(True)
        self.continue_button.clicked.connect(self.accept)
        footer.addWidget(self.continue_button)
        layout.addLayout(footer)

    @property
    def chosen_view(self) -> str:
        button = self.group.checkedButton()
        return button.view if isinstance(button, ViewCard) else interfaces.view(self._cfg.get("ui", {}))

    def _on_card(self) -> None:
        for card in self.cards.values():
            card.update()

    def accept(self) -> None:
        ui_cfg = self._cfg.setdefault("ui", {})
        ui_cfg["view"] = self.chosen_view
        ui_cfg["ask_view_on_start"] = self.ask_again.isChecked()
        log.info("Vue choisie : %s%s", self.chosen_view,
                 " (redemandée à chaque démarrage)" if self.ask_again.isChecked() else "")
        super().accept()

    def reject(self) -> None:
        # Fermée sans choisir : la vue en cours (console au premier lancement), sans redemander
        ui_cfg = self._cfg.setdefault("ui", {})
        if ui_cfg.get("view") not in interfaces.VIEWS:
            ui_cfg["view"] = interfaces.DEFAULT_VIEW
        super().reject()
