"""
Surnom et couleur d'un plugin (clic droit sur sa pill → « Surnom et couleur… »).

La fenêtre montre la pill telle qu'elle sera, rappelle le vrai nom du plugin, et
ne change rien avant « Enregistrer ». Un surnom vide rend au plugin son nom.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QDialog, QDialogButtonBox, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from core.fx_label import MAX_ALIAS, clean_alias, clean_color
from ui import styles
from ui.fx_pill import FxPill
from ui.settings_dialog import Swatch

COLORS = (("#ef4444", "Rouge"), ("#f97316", "Orange"), ("#eab308", "Jaune"), ("#22c55e", "Vert"),
          ("#14b8a6", "Turquoise"), ("#3b82f6", "Bleu"), ("#8b5cf6", "Violet"), ("#ec4899", "Rose"))
PREVIEW_WIDTH = 121                # largeur d'une pill dans une strip de la console


class FxLabelDialog(QDialog):
    def __init__(self, name: str, alias: str = "", color: str = "", parent: QWidget | None = None,
                 enabled: bool = True, scope: int | None = None) -> None:
        """`name` : vrai nom du plugin ; `scope` : canal dont l'aperçu prend les couleurs."""
        super().__init__(parent)
        self._color = clean_color(color)
        self.setWindowTitle("Surnom et couleur")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        title = QLabel(name)
        title.setObjectName("dialogTitle")
        title.setTextFormat(Qt.TextFormat.PlainText)      # le nom vient du plugin
        title.setWordWrap(True)
        layout.addWidget(title)
        hint = QLabel("Ce surnom et cette couleur ne changent que ce plugin-là, sur cette entrée. "
                      "Ils le suivent quand tu le déplaces, le copies ou partages sa chaîne.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.edit = QLineEdit(clean_alias(alias))
        self.edit.setMaxLength(MAX_ALIAS)
        self.edit.setPlaceholderText("Surnom, par exemple « Ma voix claire »")
        self.edit.setClearButtonEnabled(True)
        self.edit.selectAll()
        layout.addWidget(self.edit)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.group = QButtonGroup(self)
        self.swatches: dict[str, Swatch] = {}
        for value, tip in COLORS:
            swatch = Swatch(value, value, tip)
            swatch.setAccessibleName(tip)
            swatch.clicked.connect(lambda _checked=False, v=value: self.set_color(v))
            self.group.addButton(swatch)
            self.swatches[value] = swatch
            row.addWidget(swatch)
        self.custom = Swatch("custom", None, "Autre couleur…")
        self.custom.setAccessibleName("Autre couleur")
        self.custom.setCheckable(False)
        self.custom.clicked.connect(self._choose_custom)
        row.addWidget(self.custom)
        self.no_color = QPushButton("Sans couleur")
        self.no_color.setAutoDefault(False)
        self.no_color.clicked.connect(lambda _checked=False: self.set_color(""))
        row.addSpacing(6)
        row.addWidget(self.no_color)
        row.addStretch(1)
        layout.addLayout(row)

        preview = QHBoxLayout()
        preview.setSpacing(8)
        label = QLabel("Aperçu")
        label.setObjectName("hint")
        self.preview = FxPill(name, enabled)
        self.preview.color_scope = scope
        self.preview.setFixedWidth(PREVIEW_WIDTH)
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        preview.addWidget(label)
        preview.addWidget(self.preview)
        preview.addStretch(1)
        layout.addLayout(preview)
        self._name, self._enabled = name, enabled

        buttons = QDialogButtonBox()
        self.save_button = QPushButton("Enregistrer")
        self.save_button.setObjectName("primary")
        self.save_button.setDefault(True)
        buttons.addButton(self.save_button, QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = buttons.addButton("Annuler", QDialogButtonBox.ButtonRole.RejectRole)
        self.reset_button = buttons.addButton("Tout effacer", QDialogButtonBox.ButtonRole.ResetRole)
        self.reset_button.setToolTip("Rendre au plugin son vrai nom et sa couleur habituelle")
        for button in (cancel, self.reset_button):
            button.setAutoDefault(False)
        self.reset_button.clicked.connect(lambda _checked=False: self.reset())
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.edit.textChanged.connect(lambda _text: self._refresh())
        self._refresh()
        self.edit.setFocus()

    @property
    def alias(self) -> str:
        """Surnom choisi ; le vrai nom retapé tel quel n'en est pas un."""
        alias = clean_alias(self.edit.text())
        return "" if alias == self._name else alias

    @property
    def color(self) -> str:
        return self._color

    def set_color(self, value: str) -> None:
        self._color = clean_color(value)
        self._refresh()

    def reset(self) -> None:
        self.edit.clear()
        self.set_color("")
        self.edit.setFocus()

    def _choose_custom(self) -> None:
        current = QColor(self._color or styles.accent("fx_pill"))
        color = QColorDialog.getColor(current, self, "Couleur du plugin")
        if color.isValid():
            self.set_color(color.name())

    def _refresh(self) -> None:
        self.group.setExclusive(False)         # aucune pastille cochée : autre couleur, ou pas de couleur
        for value, swatch in self.swatches.items():
            swatch.setChecked(value == self._color)
        self.group.setExclusive(True)
        self.custom.color = self._color if self._color and self._color not in self.swatches else None
        self.custom.update()
        self.no_color.setEnabled(bool(self._color))
        self.reset_button.setEnabled(bool(self._color or self.edit.text()))
        self.preview.set_info(self._name, self._enabled, False, self.alias, self._color)
