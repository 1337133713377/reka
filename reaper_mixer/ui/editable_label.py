"""
Texte qu'on renomme sur place : double-clic (ou clic droit), Entrée ou clic
ailleurs valide, Échap annule. Un nom vide est refusé : l'ancien reste.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMenu, QStackedLayout, QWidget


class EditableLabel(QWidget):
    """Label centré, renommable. Nom d'un canal par défaut ; une sous-classe change
    les noms d'objets (feuille de style), la longueur et le texte du menu."""

    edited = Signal(str)

    LABEL_NAME, EDIT_NAME = "stripName", "stripNameEdit"
    MAX_LENGTH = 30
    MENU_TEXT = "Renommer le canal…"

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = text
        self._editing = False
        self._label = self._make_label()
        self._label.setText(text)
        self._label.setObjectName(self.LABEL_NAME)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setToolTip("Double-clic ou clic droit pour renommer")
        self._edit = QLineEdit(text)
        self._edit.setObjectName(self.EDIT_NAME)
        self._edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._edit.setMaxLength(self.MAX_LENGTH)
        self._edit.editingFinished.connect(self._commit)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._label)
        self._stack.addWidget(self._edit)

    def _make_label(self) -> QLabel:
        return QLabel()

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:  # noqa: N802
        self._text = text
        self._label.setText(text)

    def set_color(self, value: str | None) -> None:
        """Couleur du nom (None : celle du thème)."""
        sheet = f"QLabel#{self.LABEL_NAME} {{ color: {value}; }}" if value else ""
        if self._label.styleSheet() != sheet:
            self._label.setStyleSheet(sheet)

    # ------------------------------------------------------------ édition
    def mouseDoubleClickEvent(self, _event) -> None:  # noqa: N802
        self.start_editing()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.addAction(self.MENU_TEXT, self.start_editing)
        menu.exec(event.globalPos())

    def is_editing(self) -> bool:
        return self._editing

    def start_editing(self) -> None:
        if self._editing:
            return
        self._editing = True
        self._edit.setText(self._text)
        self._stack.setCurrentWidget(self._edit)
        self._edit.setFocus()
        self._edit.selectAll()
        # Knobs, faders et fond de la console ne prennent pas le focus : cliquer dessus
        # ne le retirerait pas au champ. On guette donc le clic ailleurs dans la fenêtre.
        QApplication.instance().installEventFilter(self)

    def _stop_editing(self) -> None:
        # D'abord : masquer le champ lui retire le focus, ce qui appelle _commit()
        # (Échap validerait le nom au lieu de l'annuler)
        self._editing = False
        QApplication.instance().removeEventFilter(self)
        self._stack.setCurrentWidget(self._label)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if (event.type() == QEvent.Type.MouseButtonPress and isinstance(watched, QWidget)
                and watched is not self._edit and watched.window() is self.window()):
            self._commit()
        return False                      # le clic fait aussi son effet habituel

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Échap remonte du QLineEdit jusqu'ici : on annule sans valider
        if event.key() == Qt.Key.Key_Escape and self._editing:
            self._stop_editing()
        super().keyPressEvent(event)

    def _commit(self) -> None:
        if not self._editing:
            return
        text = self._edit.text().strip()
        self._stop_editing()
        if text and text != self._text:
            self.setText(text)
            self.edited.emit(text)
