"""
Assistant de configuration automatique : premier lancement, `REKA.exe --autoconfig`
et Réglages → Général → « Configuration automatique… ».

Trois étapes :
  1. Logiciels   : Voicemeeter et VB-CABLE, installés d'un clic s'ils manquent ;
  2. Micro et casque : choix des périphériques, appliqués à Voicemeeter au démarrage ;
  3. Noms des boutons : les quatre boutons d'envoi (Monitor, Mic Out, Discord, Obs),
     renommables avec un aperçu.

Rien n'est écrit dans la config avant « Terminer » (ou « Passer »). Les installations
se font dans un thread : l'assistant reste réactif et peut être annulé.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from core import autosetup, config
from core.autosetup import InstallOutcome, Package
from core.voicemeeter_ctrl import edition
from ui import styles

log = logging.getLogger(__name__)

DIALOG_WIDTH = 680
PAGE_HEIGHT = 400
STEP_TITLES = ("Logiciels", "Micro et casque", "Noms des boutons")
KEEP_CHOICE = "Ne pas modifier"        # dernière ligne des listes de périphériques


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("hint")
    label.setWordWrap(True)
    return label


def _set_status(label: QLabel, ok: bool, text: str) -> None:
    """Étiquette verte (ok) ou jaune (à faire) ; le style suit le nom d'objet."""
    label.setText(text)
    label.setObjectName("ok" if ok else "warning")
    label.style().unpolish(label)
    label.style().polish(label)


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


# --------------------------------------------------------------------------- #
# Installation dans un thread
# --------------------------------------------------------------------------- #
class InstallWorker(QThread):
    """Installe les paquets l'un après l'autre. Les signaux arrivent dans le thread de
    l'interface ; seules des détections sans COM (registre, fichiers) tournent ici."""

    message = Signal(str, object)       # texte, pourcentage ou None (indéterminé)
    outcome = Signal(object)            # InstallOutcome
    cancelled = Signal()

    def __init__(self, jobs: list[tuple[Package, Callable[[], bool]]], work_dir: Path,
                 allow_unverified: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._work_dir = work_dir
        self._allow_unverified = allow_unverified
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def _say(self, text: str, percent: int | None = None) -> None:
        self.message.emit(text, percent)

    def run(self) -> None:
        for pkg, detect in self._jobs:
            if self._cancel.is_set():
                break
            try:
                result = autosetup.install_package(
                    pkg, self._work_dir, progress=self._say, cancel=self._cancel, detect=detect,
                    allow_unverified=self._allow_unverified)
            except autosetup.Cancelled:
                self.cancelled.emit()
                return
            except Exception as exc:      # imprévu : trace dans le journal, message clair
                log.exception("Installation de %s", pkg.name)
                result = InstallOutcome(pkg.key, pkg.name, False, f"Erreur inattendue : {exc}",
                                        page_url=pkg.page_url)
            self.outcome.emit(result)
        if self._cancel.is_set():
            self.cancelled.emit()


# --------------------------------------------------------------------------- #
# Aperçu des quatre boutons
# --------------------------------------------------------------------------- #
class ButtonPreview(QWidget):
    """Les quatre knobs d'envoi tels que la console les montre (2 × 2), avec leurs noms."""

    COLUMNS = 2
    KNOB_RADIUS = 17

    def __init__(self, names: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._names = list(names)
        self.setMinimumSize(210, 170)

    def set_names(self, names: list[str]) -> None:
        self._names = list(names)
        self.update()

    def names(self) -> list[str]:
        return list(self._names)

    def paintEvent(self, _event) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rows = (len(self._names) + self.COLUMNS - 1) // self.COLUMNS
        cell_w, cell_h = self.width() / self.COLUMNS, self.height() / max(1, rows)
        font = QApplication.font()
        font.setPixelSize(12)
        painter.setFont(font)
        for index, name in enumerate(self._names):
            col, row = index % self.COLUMNS, index // self.COLUMNS
            cx, cy = cell_w * (col + 0.5), cell_h * row + cell_h * 0.42
            accent = QColor(styles.accent(f"send{index}"))
            radius = self.KNOB_RADIUS
            box = QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(styles.BG_PANEL))
            painter.drawEllipse(box)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            track = QRectF(box).adjusted(2, 2, -2, -2)
            painter.setPen(QPen(QColor(styles.BORDER_COLUMN), 3))
            painter.drawArc(track, 225 * 16, -270 * 16)               # piste
            painter.setPen(QPen(accent, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(track, 225 * 16, -int(270 * 16 * (0.55 + 0.12 * index)))   # niveau
            painter.setPen(QColor(styles.TEXT_PRIMARY))
            painter.drawPoint(QPointF(cx, cy))
            label = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight,
                                                     int(cell_w - 8))
            painter.setPen(QColor(styles.TEXT_SECONDARY))
            painter.drawText(QRectF(cell_w * col, cy + radius + 4, cell_w, 18),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, label)
        painter.end()


# --------------------------------------------------------------------------- #
# Assistant
# --------------------------------------------------------------------------- #
class AutoConfigWizard(QDialog):
    FINISHED, SKIPPED, RESTART = "finished", "skipped", "restart"

    def __init__(self, cfg: dict, first_run: bool = False, parent: QWidget | None = None, *,
                 devices: autosetup.Devices | None = None,
                 installed: Callable[[], dict[str, bool]] | None = None) -> None:
        """`devices` et `installed` remplacent la détection réelle (tests, --selftest)."""
        super().__init__(parent)
        self._cfg = cfg
        self._first_run = first_run
        self._devices_override = devices
        self._installed_override = installed
        self._devices = self._load_devices()
        self._worker: InstallWorker | None = None
        self._outcomes: dict[str, InstallOutcome] = {}
        self._reboot_needed = False
        self._state: dict[str, bool] = {}
        # Un installateur encore actif peut verrouiller le dossier : on ignore l'échec du nettoyage
        self._work = tempfile.TemporaryDirectory(prefix="reka-install-", ignore_cleanup_errors=True)
        self.outcome: str | None = None       # FINISHED, SKIPPED ou RESTART une fois fermé
        self.setWindowTitle(f"{config.APP_NAME} — configuration automatique")
        self.setMinimumWidth(DIALOG_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addLayout(self._build_header())
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_install_page())
        self.stack.addWidget(self._build_devices_page())
        self.stack.addWidget(self._build_names_page())
        self.stack.setMinimumHeight(PAGE_HEIGHT)
        layout.addWidget(self.stack, 1)
        layout.addLayout(self._build_footer())

        self.refresh_install_state()
        self._go(0)

    # ------------------------------------------------------------ construction
    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        logo = QLabel()
        pixmap = QPixmap(str(config.resource_path("assets/reka_mark.png")))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaledToHeight(34, Qt.TransformationMode.SmoothTransformation))
        header.addWidget(logo)
        self.title = QLabel("Bienvenue dans REKA" if self._first_run else "Configuration automatique")
        self.title.setObjectName("dialogTitle")
        header.addWidget(self.title)
        header.addStretch(1)
        self.step_label = QLabel()
        self.step_label.setObjectName("hint")
        header.addWidget(self.step_label)
        return header

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        self.skip_button = QPushButton("Passer" if self._first_run else "Annuler")
        self.skip_button.setToolTip(
            "Ne rien changer. Tu pourras la relancer dans Réglages → Général."
            if self._first_run else "Fermer sans rien changer.")
        self.skip_button.clicked.connect(self.skip)
        footer.addWidget(self.skip_button)
        footer.addStretch(1)
        self.back_button = QPushButton("Précédent")
        self.back_button.clicked.connect(lambda: self._go(self.stack.currentIndex() - 1))
        footer.addWidget(self.back_button)
        self.next_button = QPushButton("Suivant")
        self.next_button.setObjectName("primary")
        self.next_button.setDefault(True)
        self.next_button.clicked.connect(self._next)
        footer.addWidget(self.next_button)
        return footer

    def _build_install_page(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        box.addWidget(_hint(
            "REKA pilote Voicemeeter (le mixeur) et s'appuie sur VB-CABLE (un câble virtuel, "
            "pour envoyer le son vers OBS). S'il en manque un, je le télécharge sur vb-audio.com "
            "et je l'installe."))

        rows = QGridLayout()
        rows.setHorizontalSpacing(14)
        self.vm_name = QLabel()
        self.vm_status = QLabel()
        self.cable_name = QLabel("VB-CABLE (câble virtuel pour OBS)")
        self.cable_status = QLabel()
        rows.addWidget(self.vm_name, 0, 0)
        rows.addWidget(self.vm_status, 0, 1)
        rows.addWidget(self.cable_name, 1, 0)
        rows.addWidget(self.cable_status, 1, 1)
        rows.setColumnStretch(0, 1)
        box.addLayout(rows)

        buttons = QHBoxLayout()
        self.install_button = QPushButton("Installer ce qui manque")
        self.install_button.setObjectName("primary")
        self.install_button.clicked.connect(lambda: self.start_install())
        buttons.addWidget(self.install_button)
        self.recheck_button = QPushButton("Re-détecter")
        self.recheck_button.clicked.connect(self.refresh_install_state)
        buttons.addWidget(self.recheck_button)
        self.cancel_install_button = QPushButton("Annuler l'installation")
        self.cancel_install_button.clicked.connect(self._cancel_install)
        self.cancel_install_button.hide()
        buttons.addWidget(self.cancel_install_button)
        buttons.addStretch(1)
        box.addLayout(buttons)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        box.addWidget(self.progress)
        self.progress_label = _hint("")
        self.progress_label.hide()
        box.addWidget(self.progress_label)

        self.results = QVBoxLayout()
        self.results.setSpacing(6)
        box.addLayout(self.results)

        self.reboot_box = QFrame()
        reboot = QVBoxLayout(self.reboot_box)
        reboot.setContentsMargins(0, 0, 0, 0)
        self.reboot_label = QLabel(
            "Redémarre le PC pour terminer l'installation (VB-Audio le demande). "
            "REKA se relancera à l'ouverture de ta session et reprendra ici.")
        self.reboot_label.setObjectName("warning")
        self.reboot_label.setWordWrap(True)
        reboot.addWidget(self.reboot_label)
        reboot_buttons = QHBoxLayout()
        self.reboot_now_button = QPushButton("Redémarrer maintenant")
        self.reboot_now_button.clicked.connect(self._reboot_now)
        reboot_buttons.addWidget(self.reboot_now_button)
        self.reboot_later_button = QPushButton("Plus tard")
        self.reboot_later_button.clicked.connect(self.reboot_box.hide)
        reboot_buttons.addWidget(self.reboot_later_button)
        reboot_buttons.addStretch(1)
        reboot.addLayout(reboot_buttons)
        self.reboot_box.hide()
        box.addWidget(self.reboot_box)

        self.install_warning = QLabel()
        self.install_warning.setObjectName("warning")
        self.install_warning.setWordWrap(True)
        box.addWidget(self.install_warning)
        box.addStretch(1)
        box.addWidget(_hint(
            "Windows te demandera ton autorisation (administrateur) et peut aussi demander de "
            "confirmer le pilote audio : accepte. Selon l'installateur, une fenêtre s'ouvre : "
            "clique sur « Install ». VB-Audio demande ensuite de redémarrer le PC. "
            "VB-CABLE A+B et C+D ne s'installent pas ici (boutique de VB-Audio)."))
        return page

    def _build_devices_page(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        box.addWidget(_hint(
            "Choisis ton micro et ton casque (ou tes enceintes). REKA les branche dans "
            "Voicemeeter à son prochain démarrage : le micro sur l'entrée « Microphone », "
            "le casque sur la sortie A1 (ce que tu entends)."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.addWidget(QLabel("Mon micro"), 0, 0)
        self.mic_combo = self._device_combo()
        grid.addWidget(self.mic_combo, 0, 1)
        grid.addWidget(QLabel("Mon casque / mes enceintes"), 1, 0)
        self.headphone_combo = self._device_combo()
        grid.addWidget(self.headphone_combo, 1, 1)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        self.cable_check = QCheckBox()
        self.cable_check.setEnabled(False)       # activé quand VB-CABLE est détecté
        box.addWidget(self.cable_check)
        self.cable_hint = _hint("")
        box.addWidget(self.cable_hint)
        refresh = QHBoxLayout()
        self.refresh_devices_button = QPushButton("Actualiser la liste")
        self.refresh_devices_button.clicked.connect(self.refresh_devices)
        refresh.addWidget(self.refresh_devices_button)
        refresh.addStretch(1)
        box.addLayout(refresh)
        self.devices_warning = QLabel()
        self.devices_warning.setObjectName("warning")
        self.devices_warning.setWordWrap(True)
        box.addWidget(self.devices_warning)
        box.addStretch(1)
        box.addWidget(_hint("Seuls les périphériques réels sont listés (ni Voicemeeter ni "
                            "VB-CABLE). Tu pourras tout changer plus tard dans ⚙ → Audio."))
        return page

    @staticmethod
    def _device_combo() -> QComboBox:
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(28)
        return combo

    def _build_names_page(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        box.addWidget(_hint(
            "Ce sont les quatre boutons d'envoi de chaque canal. Donne-leur des noms qui te "
            f"parlent ({autosetup.BUTTON_NAME_MAX} caractères au plus). Ça ne change rien au "
            "son : seulement ce qui est écrit."))
        body = QHBoxLayout()
        body.setSpacing(18)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        buses = self._route_buses()
        current = autosetup.current_button_names(self._cfg)
        self.name_edits: list[QLineEdit] = []
        for index in range(len(autosetup.DEFAULT_BUTTON_NAMES)):
            bus = QLabel(buses[index])
            bus.setObjectName("hint")
            grid.addWidget(bus, index * 2, 0)
            edit = QLineEdit(current[index])
            edit.setMaxLength(autosetup.BUTTON_NAME_MAX)
            edit.setPlaceholderText(autosetup.DEFAULT_BUTTON_NAMES[index])
            edit.textChanged.connect(self._names_changed)
            grid.addWidget(edit, index * 2, 1)
            self.name_edits.append(edit)
            hint = _hint(autosetup.BUTTON_HINTS[index])
            grid.addWidget(hint, index * 2 + 1, 1)
        grid.setColumnStretch(1, 1)
        body.addLayout(grid, 1)
        side = QVBoxLayout()
        self.preview = ButtonPreview(current)
        side.addWidget(self.preview)
        self.simple_names_button = QPushButton("Noms simples")
        self.simple_names_button.setToolTip(" / ".join(autosetup.SIMPLE_BUTTON_NAMES))
        self.simple_names_button.clicked.connect(lambda: self._fill_names(autosetup.SIMPLE_BUTTON_NAMES))
        side.addWidget(self.simple_names_button)
        self.default_names_button = QPushButton("Noms d'origine")
        self.default_names_button.setToolTip(" / ".join(autosetup.DEFAULT_BUTTON_NAMES))
        self.default_names_button.clicked.connect(lambda: self._fill_names(autosetup.DEFAULT_BUTTON_NAMES))
        side.addWidget(self.default_names_button)
        side.addStretch(1)
        body.addLayout(side)
        box.addLayout(body)
        self.names_error = QLabel()
        self.names_error.setObjectName("warning")
        self.names_error.setWordWrap(True)
        box.addWidget(self.names_error)
        box.addStretch(1)
        return page

    def _route_buses(self) -> list[str]:
        routing = self._cfg.get("voicemeeter", {}).get("routing", [])
        defaults = ("A1", "B1", "B2", "A2")
        return [str(routing[i].get("bus", defaults[i])).upper()
                if i < len(routing) and isinstance(routing[i], dict) else defaults[i]
                for i in range(len(defaults))]

    # -------------------------------------------------------------- navigation
    def _go(self, index: int) -> None:
        index = max(0, min(self.stack.count() - 1, index))
        self.stack.setCurrentIndex(index)
        last = index == self.stack.count() - 1
        self.step_label.setText(f"Étape {index + 1} sur {self.stack.count()} — {STEP_TITLES[index]}")
        self.back_button.setEnabled(index > 0)
        self.next_button.setText("Terminer" if last else "Suivant")
        if index == 1:
            self.refresh_devices()
        self._update_nav_enabled()

    def _update_nav_enabled(self) -> None:
        installing = self._worker is not None and self._worker.isRunning()
        self.next_button.setEnabled(not installing)
        self.back_button.setEnabled(self.stack.currentIndex() > 0 and not installing)

    def _next(self) -> None:
        if self.stack.currentIndex() < self.stack.count() - 1:
            self._go(self.stack.currentIndex() + 1)
        else:
            self.accept()

    # ------------------------------------------------------------ étape 1 : logiciels
    def _detect_installed(self) -> dict[str, bool]:
        if self._installed_override is not None:
            return dict(self._installed_override())
        vm_cfg = self._cfg.get("voicemeeter", {})
        kind = edition(self._cfg).kind
        outputs = self._devices.output_names() if self._devices.available else []
        return {"voicemeeter": autosetup.voicemeeter_installed(kind, vm_cfg.get("path") or None),
                "vbcable": autosetup.vbcable_installed(outputs)}

    def refresh_install_state(self) -> None:
        """Relit ce qui est installé et met l'étape à jour."""
        state = self._detect_installed()
        kind_label = edition(self._cfg).label.split(" (")[0]
        self.vm_name.setText(kind_label)
        _set_status(self.vm_status, state["voicemeeter"], "✔ installé" if state["voicemeeter"]
                    else "à installer")
        _set_status(self.cable_status, state["vbcable"], "✔ installé" if state["vbcable"]
                    else "à installer")
        missing = not (state["voicemeeter"] and state["vbcable"])
        running = self._worker is not None and self._worker.isRunning()
        self.install_button.setVisible(missing)
        self.install_button.setEnabled(not running)
        self.recheck_button.setEnabled(not running)
        if not state["voicemeeter"]:
            self.install_warning.setText(
                "Sans Voicemeeter, REKA ne peut pas démarrer : installe-le avant de continuer.")
        elif not state["vbcable"]:
            self.install_warning.setText(
                "Sans VB-CABLE, le bouton « OBS » n'aura pas de sortie : OBS ne pourra pas "
                "capturer ton son. Tu peux l'installer plus tard.")
        else:
            self.install_warning.setText("")
        self._state = state

    def start_install(self, allow_unverified: bool = False, only: str | None = None) -> None:
        """Lance l'installation de ce qui manque (ou du seul paquet `only`)."""
        if self._worker is not None and self._worker.isRunning():
            return
        state = self._detect_installed()
        vm_kind = edition(self._cfg).kind
        vm_path = self._cfg.get("voicemeeter", {}).get("path") or None
        jobs: list[tuple[Package, Callable[[], bool]]] = []
        if not state["voicemeeter"] and only in (None, vm_kind):
            jobs.append((autosetup.voicemeeter_package(vm_kind),
                         lambda: autosetup.voicemeeter_installed(vm_kind, vm_path)))
        if not state["vbcable"] and only in (None, "vbcable"):
            jobs.append((autosetup.PACKAGES["vbcable"], autosetup.vbcable_installed))
        if not jobs:
            self.refresh_install_state()
            return
        for pkg, _detect in jobs:
            self._outcomes.pop(pkg.key, None)
        self._render_outcomes()
        self._worker = InstallWorker(jobs, Path(self._work.name), allow_unverified, self)
        self._worker.message.connect(self._on_progress)
        self._worker.outcome.connect(self._on_outcome)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.finished.connect(self._on_install_finished)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.progress_label.setText("Préparation…")
        self.progress_label.show()
        self.cancel_install_button.show()
        self.install_button.setEnabled(False)
        self.recheck_button.setEnabled(False)
        self._update_nav_enabled()
        self._worker.start()

    def _cancel_install(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.progress_label.setText("Annulation…")

    def _on_progress(self, text: str, percent) -> None:
        self.progress_label.setText(text)
        if percent is None:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(int(percent))

    def _on_outcome(self, result: InstallOutcome) -> None:
        self._outcomes[result.key] = result
        if result.ok and result.reboot:
            self._reboot_needed = True
        self._render_outcomes()

    def _on_cancelled(self) -> None:
        self.progress_label.setText("Installation annulée.")

    def _on_install_finished(self) -> None:
        self.progress.hide()
        self.cancel_install_button.hide()
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self._devices = self._load_devices()
        self.refresh_install_state()
        self.reboot_box.setVisible(self._reboot_needed)
        self._update_nav_enabled()

    def _render_outcomes(self) -> None:
        _clear(self.results)
        for result in self._outcomes.values():
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            text = QLabel(f"{'✔' if result.ok else '✖'} {result.name} : {result.message}")
            text.setObjectName("ok" if result.ok else "warning")
            text.setWordWrap(True)
            line.addWidget(text, 1)
            if not result.ok and result.page_url:
                page = QPushButton("Ouvrir la page de téléchargement")
                page.clicked.connect(lambda _=False, url=result.page_url:
                                     QDesktopServices.openUrl(QUrl(url)))
                line.addWidget(page)
            if result.unverified:
                anyway = QPushButton("Installer quand même")
                anyway.setToolTip("Seulement si tu fais confiance au fichier téléchargé.")
                anyway.clicked.connect(lambda _=False, key=result.key:
                                       self.start_install(allow_unverified=True, only=key))
                line.addWidget(anyway)
            self.results.addWidget(row)

    def _reboot_now(self) -> None:
        autosetup.register_resume_after_reboot()
        if autosetup.reboot_now():
            self.outcome = self.RESTART
            self._shutdown_worker()
            self.done(QDialog.DialogCode.Rejected.value)
        else:
            self.reboot_label.setText("Impossible de redémarrer d'ici : redémarre le PC toi-même, "
                                      "puis relance REKA.")

    # ------------------------------------------------------ étape 2 : périphériques
    def _load_devices(self) -> autosetup.Devices:
        if self._devices_override is not None:
            return self._devices_override
        return autosetup.list_devices()

    def refresh_devices(self) -> None:
        """Relit les micros et casques de Windows ; garde les choix déjà faits."""
        self._devices = self._load_devices()
        saved = autosetup.settings(self._cfg)
        # Choix en cours (liste déjà remplie), sinon celui de la config, sinon None : le
        # défaut de Windows est proposé. « "" » veut dire « Ne pas modifier ».
        mic_keep = self.mic_combo.currentData() if self.mic_combo.count() else saved.get("mic")
        out_keep = (self.headphone_combo.currentData() if self.headphone_combo.count()
                    else saved.get("headphones"))
        self._fill_combo(self.mic_combo, autosetup.real_devices(self._devices.inputs), mic_keep)
        self._fill_combo(self.headphone_combo, autosetup.real_devices(self._devices.outputs), out_keep)
        self.devices_warning.setText(
            "" if self._devices.available else
            "Impossible de lister les périphériques audio ici. Choisis-les plus tard dans ⚙ → Audio.")

        cable = self._detect_installed()["vbcable"]
        was_enabled, was_checked = self.cable_check.isEnabled(), self.cable_check.isChecked()
        self.cable_check.setEnabled(cable)
        bus = self._route_buses()[autosetup.OBS_ROUTE]
        self.cable_check.setText(f"Envoyer la sortie {bus} vers VB-CABLE (pour capturer le son dans OBS)")
        if not cable:
            self.cable_check.setChecked(False)
        elif was_enabled:
            self.cable_check.setChecked(was_checked)
        else:                       # VB-CABLE vient d'apparaître : activé d'office
            earlier = saved.get("obs_cable")
            self.cable_check.setChecked(True if earlier is None else bool(earlier))
        self.cable_hint.setText("" if cable else
                                "VB-CABLE n'est pas détecté : installe-le à l'étape 1 "
                                "(et redémarre le PC) pour activer cette option.")

    @staticmethod
    def _fill_combo(combo: QComboBox, devices: list[autosetup.Device], keep: str | None) -> None:
        """Remplit la liste. `keep` : nom déjà choisi ; "" = « Ne pas modifier » ; None =
        rien de choisi (on propose le périphérique par défaut de Windows)."""
        combo.clear()
        for device in devices:
            suffix = "  (par défaut de Windows)" if device.default else ""
            combo.addItem(device.name + suffix, device.name)
        combo.addItem(KEEP_CHOICE, "")
        if keep == "":
            combo.setCurrentIndex(combo.count() - 1)
            return
        chosen = autosetup.pick_default(devices, keep or "")
        combo.setCurrentIndex(combo.findData(chosen.name) if chosen is not None
                              else combo.count() - 1)

    # --------------------------------------------------- étape 3 : noms des boutons
    def _fill_names(self, names) -> None:
        for edit, name in zip(self.name_edits, names):
            edit.setText(name)

    def _names_changed(self) -> None:
        names = [edit.text() for edit in self.name_edits]
        self.preview.set_names([autosetup.clean_button_name(name, autosetup.DEFAULT_BUTTON_NAMES[i])
                                for i, name in enumerate(names)])
        self.names_error.setText(autosetup.validate_button_names(names) or "")

    def button_names(self) -> list[str]:
        return [autosetup.clean_button_name(edit.text(), autosetup.DEFAULT_BUTTON_NAMES[i])
                for i, edit in enumerate(self.name_edits)]

    # ------------------------------------------------------------------ sortie
    def accept(self) -> None:
        error = autosetup.validate_button_names([edit.text() for edit in self.name_edits])
        if error:
            self.names_error.setText(error)
            self._go(2)
            return
        autosetup.apply_button_names(self._cfg, [edit.text() for edit in self.name_edits])
        autosetup.save_choices(self._cfg, mic=str(self.mic_combo.currentData() or ""),
                               headphones=str(self.headphone_combo.currentData() or ""),
                               obs_cable=self.cable_check.isChecked() and self.cable_check.isEnabled())
        autosetup.finish(self._cfg)
        self.outcome = self.FINISHED
        log.info("Configuration automatique terminée : micro « %s », casque « %s », boutons %s.",
                 autosetup.settings(self._cfg).get("mic"), autosetup.settings(self._cfg).get("headphones"),
                 self.button_names())
        self._shutdown_worker()
        super().accept()

    def skip(self) -> None:
        """Rien n'est changé ; au premier lancement, l'assistant ne se rouvre plus tout seul."""
        if self._first_run:
            autosetup.finish(self._cfg, skipped=True)
        self.outcome = self.SKIPPED
        self._shutdown_worker()
        self.done(QDialog.DialogCode.Rejected.value)

    def reject(self) -> None:       # Échap ou croix : comme « Passer »
        if self.outcome is None:
            self.skip()
        else:
            super().reject()

    def _shutdown_worker(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(5000)
        self._work.cleanup()

    def closeEvent(self, event) -> None:  # noqa: N802 (API Qt)
        self._shutdown_worker()
        super().closeEvent(event)
