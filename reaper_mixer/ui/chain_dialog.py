"""
Chargement d'une chaîne d'effets partagée (.rekafx) sur une entrée.

La fenêtre montre chaque effet du fichier avant de toucher à quoi que ce soit :
ceux qui sont installés ici (cochés, on peut en laisser de côté) et ceux qui
manquent sur ce PC, nommés clairement. On choisit ensuite d'ajouter la chaîne à
la suite des effets de l'entrée, ou de les remplacer.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from core.chain_file import MISSING, UNKNOWN, ChainCheck, ChainFile, ChainFx, missing_names
from ui import styles

ABSENT = "absent sur ce PC"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' if count > 1 else ''}"


def missing_text(names: list[str], restart: bool = False) -> str:
    """« Absent sur ce PC : Pro-Q 4 (FabFilter). Installe-le, puis… »"""
    if not names:
        return ""
    again = f"{'relance REKA ' if restart else ''}puis charge ce fichier de nouveau pour"
    if len(names) > 1:
        return (f"Absents sur ce PC : {', '.join(names)}. Installe-les, {again} les avoir "
                "avec leurs réglages.")
    return f"Absent sur ce PC : {names[0]}. Installe-le, {again} l'avoir avec ses réglages."


class ChainDialog(QDialog):
    def __init__(self, chain: ChainFile, checks: list[ChainCheck], strip_name: str,
                 current_effects: int = 0, parent: QWidget | None = None,
                 restart: bool = False) -> None:
        """`restart` : REAPER ne voit un plugin tout juste installé qu'à son prochain lancement."""
        super().__init__(parent)
        self._chain, self._checks = chain, checks
        self.setWindowTitle("Charger une chaîne d'effets")
        self.setMinimumWidth(480)
        self.resize(520, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        title = QLabel(f"Charger « {chain.name} » sur « {strip_name} »")
        title.setObjectName("dialogTitle")
        title.setTextFormat(Qt.TextFormat.PlainText)      # le nom vient du fichier
        title.setWordWrap(True)
        layout.addWidget(title)
        about = QLabel(chain.describe() + ".")
        about.setObjectName("hint")
        layout.addWidget(about)

        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for fx, check in zip(chain.effects, checks):
            self.list.addItem(self._row(fx, check))
        self.list.itemChanged.connect(lambda _item: self._refresh())
        layout.addWidget(self.list, 1)

        missing = missing_names(chain.effects, checks)
        self.warning = QLabel(missing_text(missing, restart))
        self.warning.setObjectName("warning")
        self.warning.setTextFormat(Qt.TextFormat.PlainText)
        self.warning.setWordWrap(True)
        self.warning.setVisible(bool(missing))
        layout.addWidget(self.warning)
        notes = list(chain.notes)
        if any(check.status == UNKNOWN for check in checks):
            notes.append("REAPER n'a pas donné sa liste de plugins : un effet absent sera signalé "
                         "par REAPER au chargement.")
        self.notes = QLabel(" ".join(notes))
        self.notes.setObjectName("hint")
        self.notes.setWordWrap(True)
        self.notes.setVisible(bool(notes))
        layout.addWidget(self.notes)

        self.add_choice = QRadioButton("Ajouter à la suite des effets de cette entrée")
        replaced = f"les {current_effects} effets" if current_effects > 1 else "l'effet"
        self.replace_choice = QRadioButton(f"Remplacer {replaced} de cette entrée (une copie est gardée)")
        group = QButtonGroup(self)
        for choice in (self.add_choice, self.replace_choice):
            group.addButton(choice)
            choice.setVisible(current_effects > 0)
            layout.addWidget(choice)
        self.add_choice.setChecked(True)

        buttons = QDialogButtonBox()
        self.load_button = QPushButton("Charger")
        self.load_button.setObjectName("primary")
        self.load_button.setDefault(True)
        buttons.addButton(self.load_button, QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = buttons.addButton("Annuler", QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    @staticmethod
    def _row(fx: ChainFx, check: ChainCheck) -> QListWidgetItem:
        text = f"{fx.label}  ·  {fx.kind}"
        if fx.alias:
            text = f"{fx.alias}  ·  {text}"
        if not fx.enabled:
            text += "  ·  en bypass"
        if check.status == MISSING:
            text += f"  ·  {ABSENT}"
        elif check.detail:
            text += f"  ·  {check.detail}"
        item = QListWidgetItem(text)
        item.setToolTip(fx.file or fx.name)
        if check.loadable:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
        else:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setText("✕  " + text)
            item.setForeground(QColor(styles.SOLO_ON))
        return item

    def _refresh(self) -> None:
        count = len(self.selected())
        self.load_button.setEnabled(count > 0)
        self.load_button.setText(f"Charger {_plural(count, 'effet')}" if count else "Rien à charger")

    def selected(self) -> list[ChainFx]:
        """Effets à charger : installés sur ce PC et cochés, dans l'ordre de la chaîne."""
        return [fx for row, (fx, check) in enumerate(zip(self._chain.effects, self._checks))
                if check.loadable and self.list.item(row).checkState() == Qt.CheckState.Checked]

    @property
    def replace(self) -> bool:
        return self.replace_choice.isChecked()
