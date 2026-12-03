"""
Choix de l'écran principal au lancement : la console REKA habituelle, ou
l'écran Pulse (patchbay, effets par entrée, journal), repris de VoiceConnector.

Affiché au premier lancement après le choix des moteurs, puis à chaque
démarrage si « Me demander à chaque démarrage » est coché. On change aussi
d'écran à chaud : bouton « Écran Pulse » du Master, ou Paramètres → Console REKA
sur l'écran Pulse. `REKA.exe --view pulse` (ou console) saute la question.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton, QRadioButton, QVBoxLayout, QWidget)

from core import config
from ui import interfaces
from ui.setup_dialog import DIALOG_WIDTH, TEXT_WIDTH, _wrapped

log = logging.getLogger(__name__)

DESCRIPTIONS = {
    interfaces.CONSOLE: "Les strips de Voicemeeter côte à côte, faders, VU-mètres, effets et "
                        "Master — l'interface REKA de toujours, avec ses styles et ses thèmes.",
    interfaces.PULSE: "Un seul écran : patchbay (entrées reliées aux sorties par des câbles), "
                      "effets par entrée, journal des actions, presets, « Mute tout » et "
                      "redémarrage du moteur audio. Accent violet, fond d'écran au choix.",
}


class ViewDialog(QDialog):
    """Console REKA ou écran Pulse. Fermer la fenêtre garde le choix proposé."""

    def __init__(self, cfg: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cfg = cfg
        ui_cfg = cfg.setdefault("ui", {})
        self.setWindowTitle(f"{config.APP_NAME} — écran principal")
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
        title = QLabel("Quel écran ouvrir ?")
        title.setObjectName("dialogTitle")
        header.addWidget(title)
        header.addStretch(1)
        layout.addLayout(header)
        layout.addWidget(_wrapped(
            "Tu pourras passer de l'un à l'autre à tout moment : bouton « Écran Pulse » du Master, "
            "ou Paramètres → Console REKA sur l'écran Pulse.", DIALOG_WIDTH - 36))

        group = QGroupBox("Écran principal")
        box = QVBoxLayout(group)
        box.setSpacing(8)
        self.view_group = QButtonGroup(self)
        self.view_radios: dict[str, QRadioButton] = {}
        current = interfaces.view(ui_cfg)
        for key, label in interfaces.VIEWS.items():
            radio = QRadioButton(label)
            radio.setProperty("view", key)
            radio.setChecked(key == current)
            self.view_group.addButton(radio)
            self.view_radios[key] = radio
            box.addWidget(radio)
            box.addWidget(_wrapped(DESCRIPTIONS[key], TEXT_WIDTH, 24))
        layout.addWidget(group)

        self.ask_check = QCheckBox("Me demander à chaque démarrage")
        self.ask_check.setChecked(bool(ui_cfg.get("ask_view_on_start", False)))
        layout.addWidget(self.ask_check)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.continue_button = QPushButton("Continuer")
        self.continue_button.setObjectName("primary")
        self.continue_button.setDefault(True)
        self.continue_button.clicked.connect(self.accept)
        footer.addWidget(self.continue_button)
        layout.addLayout(footer)

    @property
    def chosen(self) -> str:
        button = self.view_group.checkedButton()
        return button.property("view") if button is not None else interfaces.DEFAULT_VIEW

    def accept(self) -> None:
        self._store(self.chosen)
        super().accept()

    def reject(self) -> None:
        """Fenêtre fermée : l'écran déjà enregistré (console au premier lancement)."""
        self._store(interfaces.view(self._cfg.get("ui", {})))
        super().reject()

    def _store(self, view: str) -> None:
        ui_cfg = self._cfg.setdefault("ui", {})
        ui_cfg["view"] = view
        ui_cfg["ask_view_on_start"] = self.ask_check.isChecked()
        log.info("Écran principal : %s%s.", interfaces.VIEWS[view],
                 " (question à chaque démarrage)" if self.ask_check.isChecked() else "")
