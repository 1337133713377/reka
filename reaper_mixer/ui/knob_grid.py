"""
Grille de knobs nommés, deux par ligne : les envois d'un canal (Monitor,
Mic Out, Discord, Obs dans la config par défaut).

La grille ne parle à aucun moteur : elle émet (numéro du knob, valeur) et on
lui renvoie l'état réel par ses knobs (setActive / setValue). Pendant un
réglage, le nom laisse un instant la place à la valeur en pourcentage de la
course ; un double-clic sur le nom le change.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.editable_label import EditableLabel
from ui.knob import Knob

COLUMNS = 2
VALUE_SHOWN_MS = 900         # après le dernier réglage, le nom revient


class _ElidedLabel(QLabel):
    """Label qui se coupe par « … » au lieu d'élargir ce qui le contient."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        rect = self.contentsRect()
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(rect, self.alignment(), self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, rect.width()))


class KnobLabel(EditableLabel):
    """Nom d'un knob, à la largeur de sa colonne ; affiche la valeur pendant un réglage."""

    LABEL_NAME, EDIT_NAME = "knobLabel", "knobLabelEdit"
    MAX_LENGTH = 16
    MENU_TEXT = "Renommer cet envoi…"

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(VALUE_SHOWN_MS)
        self._timer.timeout.connect(lambda: self._label.setText(self._text))
        self._update_tooltip()

    def _make_label(self) -> QLabel:
        return _ElidedLabel()

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self._update_tooltip()

    def _update_tooltip(self) -> None:
        self._label.setToolTip(f"{self._text}\nDouble-clic ou clic droit pour renommer")

    def show_value(self, text: str) -> None:
        """Remplace un instant le nom par la valeur en cours de réglage."""
        self._label.setText(text)
        self._timer.start()

    # Hauteur du label seul : le champ de saisie, plus haut, ne décale pas la grille
    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, self._label.sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()


class KnobGrid(QFrame):
    toggled = Signal(int, bool)          # (knob, allumé)
    valueChanged = Signal(int, float)    # (knob, dB)
    renamed = Signal(int, str)           # (knob, nouveau nom)

    def __init__(self, names: list[str], diameter: int, adjustable: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("section")
        self.knobs: list[Knob] = []
        self.labels: list[KnobLabel] = []
        grid = QGridLayout(self)
        grid.setContentsMargins(4, 6, 4, 4)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(0)
        for index, name in enumerate(names):
            knob = Knob(diameter=diameter, checkable=True, adjustable=adjustable)
            knob.toggled.connect(lambda on, i=index: self.toggled.emit(i, on))
            knob.valueChanged.connect(lambda db, i=index: self._on_value(i, db))
            label = KnobLabel(name)
            label.edited.connect(lambda text, i=index: self.renamed.emit(i, text))
            cell = QVBoxLayout()
            cell.setSpacing(0)
            cell.addWidget(knob, 0, Qt.AlignmentFlag.AlignHCenter)
            cell.addWidget(label)
            grid.addLayout(cell, index // COLUMNS, index % COLUMNS)
            self.knobs.append(knob)
            self.labels.append(label)
        for column in range(COLUMNS):    # colonnes égales, quels que soient les noms
            grid.setColumnStretch(column, 1)

    def set_name(self, index: int, name: str) -> None:
        if 0 <= index < len(self.labels):
            self.labels[index].setText(name)

    def _on_value(self, index: int, db: float) -> None:
        self.labels[index].show_value(f"{self.knobs[index].percent()} %")
        self.valueChanged.emit(index, db)
