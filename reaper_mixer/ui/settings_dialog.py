"""
Réglages de REKA, en onglets :
  - Général    : projet REAPER, édition de Voicemeeter (Potato / Banana),
                 chemins des moteurs, export / import de toute la config
  - Audio      : carte son de REAPER, affichage des moteurs, options
  - Interface  : écran principal (console REKA ou écran Pulse, question au
                 démarrage), style de toute la console (REKA, Cantabile,
                 Lecteur 2000, Minimal…) avec aperçu, densité, orientation
                 des strips, animations, couleurs du style ou les siennes
  - Apparence  : thèmes prédéfinis (par catégorie, au hasard), thème de
                 couleur, image d'arrière-plan, transparence des panneaux, fenêtre
  - Couleurs   : couleur de chaque élément (knobs, Muet, VU…), pour toute
                 la console, un canal ou le Master
  - Discord    : Rich Presence, micro synchronisé avec le Muet d'un canal,
                 application Discord utilisée
  - À propos   : version, développeurs, mises à jour, journaux

Les options s'appliquent tout de suite ; tout est écrit dans la config à la
fermeture. Les chemins et l'édition de Voicemeeter demandent un redémarrage.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import (QColor, QConicalGradient, QDesktopServices, QFont, QPainter, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QColorDialog, QDialog,
                               QComboBox, QFileDialog, QFontComboBox, QFormLayout, QGridLayout,
                               QGroupBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QScrollArea,
                               QLineEdit, QPushButton, QRadioButton, QSlider, QTabWidget,
                               QVBoxLayout, QWidget)

from core import backup, config, discord_rpc
from core.process_manager import is_blank_project
from core.effects import HOST_APO, HOST_FLSTUDIO, HOST_REAPER, HOST_REKA, HOSTS, host_kind
from core.voicemeeter_ctrl import EDITIONS, edition, strip_map
from ui import interface_preview, interfaces, styles
from ui.listen_panel import ListenPanel
from ui.project_dialog import default_project

log = logging.getLogger(__name__)

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif)"
BACKGROUND_STEM = "background"
PRESET_COLUMNS = 3            # cartes de thèmes prédéfinis par ligne
INTERFACE_COLUMNS = 3         # cartes de styles d'interface par ligne


def project_label(path: str) -> str:
    if not path:
        return "Projet vierge REKA (aucun effet)"
    if is_blank_project(path):
        return f"Projet vierge REKA — {path}"
    return f"{Path(path).stem} — {path}"


class Swatch(QAbstractButton):
    """Pastille de couleur d'un thème ; « custom » = dégradé arc-en-ciel."""

    SIZE = 30

    def __init__(self, theme: str, color: str | None, tooltip: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.color = color
        self.setCheckable(True)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        selected = self.isChecked() or (self.theme == "custom" and self.color is not None)
        if selected:
            p.setPen(QPen(QColor(styles.TEXT_PRIMARY), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(center, self.SIZE / 2 - 1.5, self.SIZE / 2 - 1.5)
        radius = self.SIZE / 2 - 5.5 if selected else self.SIZE / 2 - 3
        if self.underMouse() and not selected:
            radius += 1
        if self.color is not None:
            p.setBrush(QColor(self.color))
        else:
            rainbow = QConicalGradient(center, 90)
            for stop, hue in ((0.0, 0), (0.17, 60), (0.33, 120), (0.5, 180), (0.67, 240),
                              (0.83, 300), (1.0, 359)):
                rainbow.setColorAt(stop, QColor.fromHsv(hue, 200, 255))
            p.setBrush(rainbow)
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.drawEllipse(center, radius, radius)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class ColorButton(QAbstractButton):
    """Rectangle de couleur cliquable (choix d'une couleur d'élément) ; liseré
    clair quand la couleur a été choisie pour cette portée."""

    def __init__(self, color: str, custom: bool, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.color = color
        self.custom = custom
        self.setFixedSize(52, 22)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(styles.TEXT_PRIMARY if self.custom or self.underMouse()
                             else styles.BORDER_COLUMN), 1.5 if self.custom else 1))
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(rect, 6, 6)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class PresetCard(QAbstractButton):
    """Aperçu cliquable d'un thème prédéfini : son fond, son nom et ses couleurs."""

    HEIGHT = 54

    def __init__(self, preset: styles.Preset, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preset = preset
        self._palette = styles.theme_palette(preset.theme)[1]
        self._swatches = preset.swatches()
        self.setCheckable(True)
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(150)
        self.setToolTip(f"{preset.name} — {preset.description}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self._palette
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        accent = QColor(palette["GREEN_NEON"])
        if self.isChecked():
            p.setPen(QPen(accent, 2))
        else:
            p.setPen(QPen(QColor(styles.TEXT_SECONDARY if self.underMouse()
                                 else palette["BORDER_COLUMN"]), 1))
        p.setBrush(QColor(palette["BG_COLUMN"]))
        p.drawRoundedRect(rect, 9, 9)
        p.setPen(QColor(palette["TEXT_PRIMARY"]))
        p.setFont(styles.font(11, QFont.Weight.DemiBold))
        p.drawText(QRectF(11, 7, self.width() - 22, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.preset.name)
        p.setPen(Qt.PenStyle.NoPen)
        for n, value in enumerate(self._swatches):
            p.setBrush(QColor(value))
            p.drawRoundedRect(QRectF(11 + n * 19, 31, 15, 11), 3, 3)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class InterfaceCard(QAbstractButton):
    """Style d'interface : aperçu réel d'une mini-console dans ce style, son nom et
    sa description. Cochée = style en cours."""

    PREVIEW_HEIGHT = 150
    HEIGHT = PREVIEW_HEIGHT + 92

    def __init__(self, iface: interfaces.Interface, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.interface = iface
        self._preview: QPixmap | None = None
        self._scaled: QPixmap | None = None
        self.setCheckable(True)
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(200)
        self.setToolTip(f"{iface.name} — {iface.description}")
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
        area = QRectF(8, 8, self.width() - 16, self.PREVIEW_HEIGHT)
        if self.has_preview():
            if self._scaled is None:
                # En pixels de l'écran (écran à 150 %, 200 %…), pour un aperçu net à la bonne taille
                ratio = self.devicePixelRatioF()
                self._scaled = self._preview.scaled(
                    (area.size() * ratio).toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                self._scaled.setDevicePixelRatio(ratio)
            size = self._scaled.deviceIndependentSize()
            p.drawPixmap(QPointF(area.center().x() - size.width() / 2,
                                 area.center().y() - size.height() / 2), self._scaled)
        p.setPen(QColor(styles.TEXT_PRIMARY))
        p.setFont(styles.font(12, QFont.Weight.DemiBold))
        name = self.interface.name + ("  ✓" if self.isChecked() else "")
        p.drawText(QRectF(12, area.bottom() + 8, self.width() - 24, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        p.setPen(QColor(styles.TEXT_SECONDARY))
        p.setFont(styles.font(10))
        p.drawText(QRectF(12, area.bottom() + 28, self.width() - 24, 54),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                   self.interface.description)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("hint")
    label.setWordWrap(True)
    return label


class SettingsDialog(QDialog):
    optionsChanged = Signal()        # insert / création de pistes modifiés
    projectRequested = Signal()      # « Changer de projet… »
    appearanceChanged = Signal()     # arrière-plan / transparence modifiés
    windowResetRequested = Signal()  # « Taille compacte »
    restartRequested = Signal()      # changement d'édition de Voicemeeter
    updateRequested = Signal()       # « Installer la mise à jour »
    stripRenamed = Signal(int, str)  # nom d'un canal modifié
    latencyChanged = Signal()        # tampon de Voicemeeter / périphériques APO modifiés
    discordChanged = Signal()        # réglages Discord modifiés
    exportRequested = Signal(str)    # « Exporter… » : fichier .reka à écrire
    importRequested = Signal(object) # « Importer… » : sauvegarde lue et confirmée (Backup)
    listenChanged = Signal()         # écoute au casque (EQ, surround) modifiée
    viewChanged = Signal(str)        # écran principal choisi : « console » / « pulse »
    wizardRequested = Signal()       # « Assistant de premiers réglages »
    migrateRequested = Signal()      # passer au moteur REKA en gardant les effets de REAPER

    BUFFER_CHOICES = ((0, "Ne pas modifier"), (512, "Standard — 512 échantillons"),
                      (256, "Réduit — 256 échantillons"), (128, "Minimal — 128 échantillons (PC puissant)"))

    def __init__(self, cfg: dict, processes, reaper, vm, parent: QWidget | None = None,
                 persist: bool = True, updater=None, discord=None, listen=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Réglages — {config.APP_NAME}")
        self.setMinimumWidth(600)
        self.resize(800, 760)
        self._cfg = cfg
        self._persist = persist
        self._processes = processes
        self._reaper = reaper
        self._vm = vm
        self._updater = updater
        self._discord = discord
        self._replaced = False       # config importée : les réglages affichés ne sont plus écrits
        # Édition et moteur d'effets réellement en cours (un choix ne s'applique qu'au redémarrage)
        self._running_kind = getattr(getattr(vm, "edition", None), "kind", None) or edition(cfg).kind
        self._running_host = getattr(reaper, "kind", None) or host_kind(cfg)
        self.show_reaper: QCheckBox | None = None
        # Fenêtres déjà affichées (bouton du Master) : laissées affichées en partant
        self._shown_at_open = {key: self._window_visible(key) for key in ("voicemeeter", "reaper")}
        self.device_label: QLabel | None = None
        self.project_open: QLabel | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        header = QHBoxLayout()
        logo = QLabel()
        pixmap = QPixmap(str(config.resource_path("assets/reka_mark.png")))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaledToHeight(30, Qt.TransformationMode.SmoothTransformation))
        header.addWidget(logo)
        title = QLabel("Réglages")
        title.setObjectName("dialogTitle")
        header.addWidget(title)
        header.addStretch(1)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        general = [self._engines_group(), self._backup_group()]
        if self._running_host == HOST_REAPER:
            general.insert(0, self._project_group())
        general.append(self._wizard_group())
        self.tabs.addTab(self._tab(*general), "Général")
        self.tabs.addTab(self._tab(self._names_group()), "Canaux")
        audio = {HOST_REAPER: self._reaper_group, HOST_FLSTUDIO: self._flstudio_group,
                 HOST_APO: self._apo_group}.get(self._running_host)
        self._has_devices = hasattr(vm, "request_devices")
        devices = [self._devices_group()] if self._has_devices else []
        self.tabs.addTab(self._tab(*devices, *([audio()] if audio else []), self._latency_group(),
                                   self._options_group()), "Audio")
        self.listen_panel = ListenPanel(cfg, listen, parent=self)
        self.listen_panel.changed.connect(self.listenChanged)
        self.tabs.addTab(self._tab(self.listen_panel), "Écoute")
        self.tabs.addTab(self._tab(self._view_group(), self._interfaces_group(), self._layout_group(),
                                   self._mix_group()), "Interface")
        self.tabs.addTab(self._tab(self._presets_group(), self._theme_group(), self._widgets_group(),
                                   self._background_group(), self._window_group()), "Apparence")
        self.tabs.addTab(self._tab(self._colors_group()), "Couleurs")
        self.tabs.addTab(self._tab(self._presence_group(), self._mute_group(),
                                   self._discord_app_group()), "Discord")
        self.tabs.addTab(self._about_tab(), "À propos")
        layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        credits = _hint(f"{config.APP_NAME} {config.APP_VERSION} · par {config.APP_AUTHORS}")
        credits.setWordWrap(False)
        footer.addWidget(credits)
        footer.addStretch(1)
        close = QPushButton("Fermer")
        close.setObjectName("primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        layout.addLayout(footer)

        if reaper is not None:
            reaper.device_changed.connect(self._show_device)
            reaper.project_changed.connect(self._show_project)
        self._show_device(reaper.device if reaper is not None else None)
        self._show_project(reaper.project_path if reaper is not None else "")
        self._show_edition()
        self._show_latency()
        self._show_background()
        self._show_preset()
        self._show_interface()
        self.tabs.currentChanged.connect(lambda _i: self._refresh_previews())
        if self._has_devices:
            vm.devices_changed.connect(self._show_devices)
            vm.request_devices()
        if discord is not None:
            discord.statusChanged.connect(self._show_discord_status)
        self._show_discord_status(discord.status if discord is not None else None)

    @staticmethod
    def _tab(*groups: QWidget) -> QWidget:
        """Page d'onglet, avec défilement si son contenu dépasse la fenêtre
        (sinon Qt écraserait les lignes pour tout faire tenir)."""
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 8, 6, 0)
        box.setSpacing(12)
        for group in groups:
            box.addWidget(group)
        box.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("tabScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------ Général
    def _project_group(self) -> QGroupBox:
        group = QGroupBox("Projet REAPER")
        box = QVBoxLayout(group)
        self.project_open = QLabel()
        self.project_open.setWordWrap(True)
        self.project_open.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.project_open)
        self.project_default = _hint("")
        box.addWidget(self.project_default)
        change = QPushButton("Changer de projet…")
        change.clicked.connect(self._change_project)
        change.setEnabled(self._reaper is not None)
        box.addWidget(change)
        return group

    def _engines_group(self) -> QGroupBox:
        group = QGroupBox("Moteurs audio")
        form = QFormLayout(group)

        editions = QHBoxLayout()
        self.edition_group = QButtonGroup(self)
        for kind, ed in EDITIONS.items():
            radio = QRadioButton(ed.label)
            radio.setProperty("kind", kind)
            radio.setChecked(kind == edition(self._cfg).kind)
            self.edition_group.addButton(radio)
            editions.addWidget(radio)
        editions.addStretch(1)
        self.edition_group.buttonToggled.connect(self._on_edition)
        form.addRow("Voicemeeter", editions)
        self.host_choice = QComboBox()
        for key, info in HOSTS.items():
            self.host_choice.addItem(info.label, key)
            self.host_choice.setItemData(self.host_choice.count() - 1,
                                         f"{info.description}\nDélai : {info.latency}",
                                         Qt.ItemDataRole.ToolTipRole)
        self.host_choice.setCurrentIndex(max(0, self.host_choice.findData(host_kind(self._cfg))))
        self.host_choice.currentIndexChanged.connect(self._on_host)
        form.addRow("Effets", self.host_choice)
        restart_row = QHBoxLayout()
        self.edition_hint = _hint("")
        restart_row.addWidget(self.edition_hint, 1)
        self.restart_button = QPushButton("Redémarrer REKA")
        self.restart_button.clicked.connect(self._restart)
        restart_row.addWidget(self.restart_button)
        form.addRow(restart_row)
        if self._running_host == HOST_REAPER:
            migrate_row = QHBoxLayout()
            self.migrate_button = QPushButton("Passer au moteur REKA en gardant mes effets…")
            self.migrate_button.setToolTip(
                "Reprend les plugins VST2 / VST3 de chaque strip, avec leurs réglages, dans le "
                "moteur intégré de REKA : REAPER n'est plus nécessaire ensuite.")
            self.migrate_button.clicked.connect(self._migrate)
            migrate_row.addWidget(self.migrate_button)
            migrate_row.addStretch(1)
            form.addRow(migrate_row)
            self.migrate_status = _hint("")
            self.migrate_status.hide()
            form.addRow(self.migrate_status)

        self.vm_path = self._path_row(form, "Voicemeeter", "voicemeeter")
        self.reaper_path = self._path_row(form, "REAPER", "reaper")
        self.fl_path = self._path_row(form, "FL Studio", "flstudio")
        self.fl_project = self._path_row(form, "Projet FL", "flstudio", "project",
                                         "Projet FL Studio (*.flp)", "Aucun (FL Studio s'ouvre vide)")
        self.apo_dir = self._path_row(form, "Equalizer APO", "apo", "config_dir", None,
                                      "Dossier « config » détecté automatiquement")
        form.addRow(_hint("Laisse vide pour la détection automatique. "
                          "Pris en compte au prochain démarrage."))
        return group

    def _wizard_group(self) -> QGroupBox:
        group = QGroupBox("Assistant")
        box = QVBoxLayout(group)
        button = QPushButton("Relancer l'assistant de premiers réglages…")
        button.clicked.connect(self.wizardRequested)
        box.addWidget(button)
        box.addWidget(_hint("Micro, casque, noms des canaux, Discord et style, en six étapes."))
        return group

    def _backup_group(self) -> QGroupBox:
        group = QGroupBox("Sauvegarde de la config")
        box = QVBoxLayout(group)
        buttons = QHBoxLayout()
        self.export_button = QPushButton("Exporter…")
        self.export_button.clicked.connect(self._export_config)
        buttons.addWidget(self.export_button)
        self.import_button = QPushButton("Importer…")
        self.import_button.clicked.connect(self._import_config)
        buttons.addWidget(self.import_button)
        buttons.addStretch(1)
        box.addLayout(buttons)
        self.embed_plugins = None
        if self._running_host == HOST_REKA:
            self.embed_plugins = QCheckBox("Inclure les fichiers des plugins (VST2 / VST3)")
            self.embed_plugins.setChecked(bool(self._cfg.get("reka_host", {}).get("embed_plugins", True)))
            self.embed_plugins.setToolTip(
                "Le .reka emporte les plugins eux-mêmes : tout se réinstalle d'un coup sur un "
                "autre PC. Fichier plus gros ; les plugins payants restent liés à ta licence.")
            self.embed_plugins.toggled.connect(
                lambda on: self._cfg.setdefault("reka_host", {}).__setitem__("embed_plugins", on))
            box.addWidget(self.embed_plugins)
        self.backup_status = _hint(
            "Un seul fichier .reka avec tout : thème et couleurs, image d'arrière-plan, noms des "
            "canaux, routing, état de la console et projet REAPER (chaînes d'effets). Pour "
            "changer de PC, réinstaller Windows ou partager tes réglages. Les chemins des "
            "moteurs et les secrets Discord n'y sont pas.")
        box.addWidget(self.backup_status)
        return group

    def _export_config(self) -> None:
        name = f"{config.APP_NAME}-{config.APP_VERSION}{backup.EXTENSION}"
        path, _ = QFileDialog.getSaveFileName(self, "Exporter la config de REKA",
                                              str(Path.home() / name), backup.FILE_FILTER)
        if path:
            self.export_config(path)

    def export_config(self, path: str) -> None:
        self._save()                  # réglages en cours de saisie compris
        self.show_backup_status(True, "Export en cours…")
        self.export_button.setEnabled(False)
        self.exportRequested.emit(path)

    def _import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importer une config de REKA",
                                              str(Path.home()), backup.FILE_FILTER)
        if path:
            self.import_config(path)

    def import_config(self, path: str) -> None:
        if not self._persist:
            self.show_backup_status(False, "Mode démo : l'import est désactivé.")
            return
        try:
            data = backup.read_backup(Path(path))
        except backup.BackupError as exc:
            self.show_backup_status(False, str(exc))
            return
        warning = ""
        if data.plugins:
            warning = ("\n\nAttention : ce fichier contient des plugins, c'est-à-dire des "
                       "programmes. Importe-le seulement s'il vient de toi ou de quelqu'un de "
                       "confiance. Ils ne servent que pour les plugins absents de ce PC.")
        answer = QMessageBox.question(
            self, "Importer une config",
            f"{data.describe()}\n\nL'import remplace tes réglages actuels (thème, canaux, "
            "routing, état de la console), puis REKA redémarre. Tes réglages d'avant sont "
            f"gardés dans « {backup.PREVIOUS_NAME} », dans le dossier de REKA.{warning}"
            "\n\nContinuer ?")
        if answer == QMessageBox.StandardButton.Yes:
            self.importRequested.emit(data)

    def show_backup_status(self, ok: bool, message: str) -> None:
        self.export_button.setEnabled(True)
        self.backup_status.setText(message)
        self._set_tone(self.backup_status, "hint" if ok else "warning")

    def config_replaced(self) -> None:
        """La config vient d'être remplacée par un import : ce dialogue ne doit
        plus y écrire les réglages qu'il affiche."""
        self._replaced = True

    @staticmethod
    def _set_tone(label: QLabel, name: str) -> None:
        """Change le style d'un texte (« hint », « ok », « warning »)."""
        label.setObjectName(name)
        label.style().unpolish(label)
        label.style().polish(label)

    def _path_row(self, form: QFormLayout, label: str, section: str, key: str = "path",
                  file_filter: str | None = "Exécutable (*.exe)",
                  placeholder: str = "Détection automatique") -> QLineEdit:
        row = QHBoxLayout()
        edit = QLineEdit(str(self._cfg.get(section, {}).get(key, "") or ""))
        edit.setPlaceholderText(placeholder)
        row.addWidget(edit, 1)
        browse = QPushButton("Parcourir…")
        browse.clicked.connect(lambda: self._browse(edit, label, file_filter))
        row.addWidget(browse)
        form.addRow(label, row)
        return edit

    # -------------------------------------------------------------- Audio
    def _reaper_group(self) -> QGroupBox:
        group = QGroupBox("Carte son de REAPER")
        box = QVBoxLayout(group)
        self.device_label = QLabel()
        self.device_label.setWordWrap(True)
        box.addWidget(self.device_label)
        self.device_hint = QLabel()
        self.device_hint.setWordWrap(True)
        box.addWidget(self.device_hint)

        prefs = QPushButton("Ouvrir les préférences audio de REAPER")
        prefs.clicked.connect(self._open_reaper_prefs)
        prefs.setEnabled(self._reaper is not None)
        box.addWidget(prefs)

        self.show_reaper = QCheckBox("Afficher la fenêtre de REAPER pendant les réglages")
        self.show_reaper.setChecked(self._shown_at_open["reaper"])
        self.show_reaper.toggled.connect(lambda on: self._show_engine("reaper", on))
        box.addWidget(self.show_reaper)
        return group

    def _flstudio_group(self) -> QGroupBox:
        group = QGroupBox("FL Studio")
        box = QVBoxLayout(group)
        help_text = self._reaper.wiring_help() if hasattr(self._reaper, "wiring_help") else ""
        wiring = QLabel(help_text)
        wiring.setWordWrap(True)
        wiring.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(wiring)
        box.addWidget(_hint("Le badge FX d'une strip envoie son son à FL Studio (insert Voicemeeter). "
                            "Allume-le seulement quand la piste du mixer est câblée : sinon la strip "
                            "devient muette."))
        show = QPushButton("Afficher FL Studio")
        show.clicked.connect(lambda: self._reaper.show_app())
        box.addWidget(show)
        return group

    def _apo_group(self) -> QGroupBox:
        group = QGroupBox("Equalizer APO")
        box = QVBoxLayout(group)
        host = self._reaper
        folder = getattr(host, "config_dir", None)
        status = QLabel(f"Configuration : {folder}" if folder is not None else
                        "⚠ Equalizer APO est introuvable : installe-le, puis indique son dossier "
                        "« config » dans Réglages → Général si besoin.")
        status.setObjectName("hint" if folder is not None else "warning")
        status.setWordWrap(True)
        box.addWidget(status)
        form = QFormLayout()
        names = list(self._cfg.get("ui", {}).get("strip_names", []))
        endpoints = [e.name for e in host.endpoints()] if hasattr(host, "endpoints") else []
        self.apo_devices: list[QComboBox] = []
        for index in range(len(strip_map(self._cfg))):
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItems(endpoints)
            combo.setCurrentText(host.strip_device(index) if hasattr(host, "strip_device") else "")
            combo.lineEdit().setPlaceholderText("Périphérique Windows (où APO est installé)")
            combo.lineEdit().editingFinished.connect(
                lambda i=index, c=combo: self._set_apo_device(i, c.currentText()))
            combo.activated.connect(lambda _row, i=index, c=combo: self._set_apo_device(i, c.currentText()))
            self.apo_devices.append(combo)
            form.addRow(names[index] if index < len(names) else f"Strip {index + 1}", combo)
        box.addLayout(form)
        box.addWidget(_hint("Installe Equalizer APO sur ces périphériques (son « Configurator »). "
                            "Pour le micro, Voicemeeter doit ouvrir l'entrée en partage : MME, ou "
                            "WDM sans le mode exclusif (case ci-dessous)."))
        self.wdm_shared = QCheckBox("Entrées WDM de Voicemeeter en mode partagé (requis pour "
                                    "Equalizer APO sur le micro)")
        self.wdm_shared.setChecked(bool(self._cfg.get("voicemeeter", {}).get("wdm_shared", False)))
        self.wdm_shared.toggled.connect(self._set_wdm_shared)
        box.addWidget(self.wdm_shared)
        editor = QPushButton("Ouvrir l'éditeur d'Equalizer APO")
        editor.clicked.connect(lambda: host.show_app())
        box.addWidget(editor)
        return group

    def _devices_group(self) -> QGroupBox:
        """Périphérique de chaque entrée matérielle et de chaque sortie (bus A)."""
        group = QGroupBox("Entrées et sorties")
        box = QVBoxLayout(group)
        form = QFormLayout()
        vm_cfg = self._cfg.get("voicemeeter", {})
        names = list(self._cfg.get("ui", {}).get("strip_names", []))
        self.input_devices: dict[int, QComboBox] = {}
        for index in range(self._vm.strip_count):
            if not self._vm.is_physical(index):
                continue      # entrée virtuelle : ce sont les applications qui y jouent
            combo = self._device_combo(lambda driver, name, i=index:
                                       self._vm.set_strip_device(i, driver, name))
            self.input_devices[index] = combo
            form.addRow(f"Entrée — {names[index] if index < len(names) else f'Strip {index + 1}'}",
                        combo)
        uses: dict[str, list[str]] = {}
        uses.setdefault(str(vm_cfg.get("headphone_bus", "A1")).upper(), []).append("Casque")
        for route in vm_cfg.get("routing", []):
            uses.setdefault(str(route.get("bus", "")).upper(), []).append(str(route.get("label", "")))
        self.output_devices: dict[str, QComboBox] = {}
        for bus in self._vm.hardware_buses:
            combo = self._device_combo(lambda driver, name, b=bus:
                                       self._vm.set_bus_device(b, driver, name))
            self.output_devices[bus] = combo
            labels = [label for label in uses.get(bus, []) if label]
            form.addRow(f"Sortie {bus}" + (f" — {', '.join(labels)}" if labels else ""), combo)
        box.addLayout(form)
        refresh = QPushButton("Actualiser la liste")
        refresh.clicked.connect(self._vm.request_devices)
        box.addWidget(refresh)
        box.addWidget(_hint(
            "Choisis le micro ou la carte son de chaque entrée, et le périphérique de chaque "
            "sortie. WDM : le plus rapide ; MME : le plus compatible ; KS et ASIO : pour les "
            "cartes son qui les gèrent (ASIO en sortie : sur A1 seulement). Le changement est "
            "immédiat (coupure d'une seconde) et Voicemeeter le retient."))
        return group

    @staticmethod
    def _device_combo(setter) -> QComboBox:
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(24)
        combo.addItem("Chargement…", None)

        def on_activated(row: int) -> None:
            data = combo.itemData(row)
            if data:      # (pilote, nom) ; None = ligne d'information
                setter(data[0], data[1])

        combo.activated.connect(on_activated)
        return combo

    def _show_devices(self, report) -> None:
        def fill(combo: QComboBox, endpoints, current: str, asio: bool = True) -> None:
            combo.clear()
            combo.addItem("Aucun périphérique", ("wdm", ""))
            for endpoint in endpoints:
                if asio or endpoint.driver != "asio":
                    combo.addItem(endpoint.label, (endpoint.driver, endpoint.name))
            row = 0
            if current:
                row = next((r for r in range(1, combo.count())
                            if combo.itemData(r)[1] == current), -1)
                if row < 0:       # choisi dans Voicemeeter mais absent de la liste
                    combo.addItem(f"{current} (indisponible)", None)
                    row = combo.count() - 1
            combo.setCurrentIndex(row)

        for index, combo in self.input_devices.items():
            current = report.strip_devices[index] if index < len(report.strip_devices) else None
            fill(combo, report.inputs, current or "")
        chosen = dict(report.bus_devices)
        for bus, combo in self.output_devices.items():
            fill(combo, report.outputs, chosen.get(bus, ""), asio=bus == "A1")

    def _latency_group(self) -> QGroupBox:
        group = QGroupBox("Délai de la voix")
        box = QVBoxLayout(group)
        self.latency_info = QLabel()
        self.latency_info.setWordWrap(True)
        box.addWidget(self.latency_info)
        row = QHBoxLayout()
        row.addWidget(QLabel("Tampon de Voicemeeter"))
        self.buffer_choice = QComboBox()
        for samples, label in self.BUFFER_CHOICES:
            self.buffer_choice.addItem(label, samples)
        current = int(self._cfg.get("voicemeeter", {}).get("buffer", 0) or 0)
        self.buffer_choice.setCurrentIndex(max(0, self.buffer_choice.findData(current)))
        row.addWidget(self.buffer_choice, 1)
        self.buffer_apply = QPushButton("Appliquer")
        self.buffer_apply.clicked.connect(self._apply_buffer)
        row.addWidget(self.buffer_apply)
        box.addLayout(row)
        self.buffer_hint = _hint(
            "Plus le tampon est petit, plus la voix arrive vite (≈ 2,7 ms de moins par tranche de "
            "128 échantillons à 48 kHz), mais plus il faut de CPU : si le son craque, remonte d'un "
            "cran. Voicemeeter redémarre son moteur audio (coupure d'une seconde). Sur le micro, "
            "évite les plugins marqués d'un point ambre (anticipation).")
        box.addWidget(self.buffer_hint)
        return group

    def _options_group(self) -> QGroupBox:
        group = QGroupBox("Options")
        box = QVBoxLayout(group)
        vm_cfg, reaper_cfg = self._cfg.setdefault("voicemeeter", {}), self._cfg.setdefault("reaper", {})
        self.manage_insert = QCheckBox(
            "Faire passer les strips par leurs effets (insert Voicemeeter automatique)")
        self.manage_insert.setChecked(bool(vm_cfg.get("manage_insert", True)))
        self.manage_insert.toggled.connect(lambda on: self._set_option("voicemeeter", "manage_insert", on))
        box.addWidget(self.manage_insert)
        self.manage_routing = QCheckBox(
            "Créer une piste REAPER quand on ajoute un effet à une strip qui n'en a pas")
        self.manage_routing.setChecked(bool(reaper_cfg.get("manage_routing", True)))
        self.manage_routing.toggled.connect(lambda on: self._set_option("reaper", "manage_routing", on))
        box.addWidget(self.manage_routing)
        self.show_vm = QCheckBox("Afficher la fenêtre de Voicemeeter pendant les réglages")
        self.show_vm.setChecked(self._shown_at_open["voicemeeter"])
        self.show_vm.toggled.connect(lambda on: self._show_engine("voicemeeter", on))
        box.addWidget(self.show_vm)
        self.close_vm = QCheckBox("Fermer Voicemeeter en quittant")
        self.close_vm.setChecked(bool(vm_cfg.get("terminate_on_exit", True)))
        box.addWidget(self.close_vm)
        host_section = self._running_host if self._running_host in (HOST_REAPER, HOST_FLSTUDIO) \
            else HOST_REAPER
        self.close_reaper = QCheckBox(f"Fermer {HOSTS[host_section].label} en quittant")
        self.close_reaper.setChecked(bool(self._cfg.get(host_section, {}).get(
            "terminate_on_exit", host_section != HOST_FLSTUDIO)))
        if host_section == HOST_FLSTUDIO:
            self.close_reaper.setToolTip("Décoché : FL Studio reste ouvert et réapparaît quand tu "
                                         "quittes REKA, pour enregistrer ton projet.")
        self.close_reaper.setVisible(self._running_host in (HOST_REAPER, HOST_FLSTUDIO))
        box.addWidget(self.close_reaper)
        self._close_section = host_section
        # Options propres à REAPER / à l'insert
        self.manage_routing.setVisible(self._running_host == HOST_REAPER)
        self.manage_insert.setVisible(self._running_host in (HOST_REAPER, HOST_FLSTUDIO))
        return group

    # ---------------------------------------------------------- Interface
    def _view_group(self) -> QGroupBox:
        """Écran principal : console REKA ou écran Pulse, appliqué tout de suite."""
        group = QGroupBox("Écran principal")
        box = QVBoxLayout(group)
        box.setSpacing(6)
        ui_cfg = self._cfg.setdefault("ui", {})
        self.view_group = QButtonGroup(self)
        self.view_radios: dict[str, QRadioButton] = {}
        current = interfaces.view(ui_cfg)
        for key, label in interfaces.VIEWS.items():
            radio = QRadioButton(label)
            radio.setChecked(key == current)
            radio.toggled.connect(lambda on, key=key: on and self.set_view(key))
            self.view_group.addButton(radio)
            self.view_radios[key] = radio
            box.addWidget(radio)
            hint = _hint(interfaces.VIEW_DESCRIPTIONS[key])
            hint.setContentsMargins(24, 0, 0, 4)
            box.addWidget(hint)
        self.ask_view = QCheckBox("Me demander l'écran à chaque démarrage")
        self.ask_view.setChecked(bool(ui_cfg.get("ask_view_on_start", False)))
        self.ask_view.toggled.connect(lambda on: ui_cfg.__setitem__("ask_view_on_start", bool(on)))
        box.addWidget(self.ask_view)
        box.addWidget(_hint("Le thème, les couleurs (Apparence, Couleurs) et le fond d'écran "
                            "habillent les deux écrans : la console REKA et l'écran Pulse."))
        return group

    def set_view(self, key: str) -> None:
        """Change d'écran principal (la fenêtre bascule tout de suite, derrière les réglages)."""
        key = interfaces.choice(key, interfaces.VIEWS, interfaces.DEFAULT_VIEW)
        self._cfg.setdefault("ui", {})["view"] = key
        if not self.view_radios[key].isChecked():
            self.view_radios[key].setChecked(True)
        self.viewChanged.emit(key)

    def _interfaces_group(self) -> QGroupBox:
        group = QGroupBox("Style d'interface")
        box = QVBoxLayout(group)
        box.addWidget(_hint("Toute la console change de forme : panneaux, knobs, faders, VU-mètres, "
                            "police et fond. Choisir un style applique aussi sa disposition "
                            "conseillée, modifiable ci-dessous."))
        grid = QGridLayout()
        grid.setSpacing(10)
        self.interface_cards: dict[str, InterfaceCard] = {}
        for n, iface in enumerate(interfaces.INTERFACES.values()):
            card = InterfaceCard(iface)
            card.clicked.connect(lambda _checked=False, key=iface.key: self.set_interface(key))
            self.interface_cards[iface.key] = card
            grid.addWidget(card, n // INTERFACE_COLUMNS, n % INTERFACE_COLUMNS)
        box.addLayout(grid)
        self.interface_label = _hint("")
        box.addWidget(self.interface_label)
        self._preview_key = None          # apparence des aperçus affichés (à refaire si elle change)
        return group

    def _layout_group(self) -> QGroupBox:
        group = QGroupBox("Disposition")
        form = QFormLayout(group)
        ui_cfg = self._cfg.get("ui", {})
        self.density_choice = self._style_combo(
            {key: name for key, (name, _f) in interfaces.DENSITIES.items()},
            interfaces.choice(ui_cfg.get("density"), interfaces.DENSITIES,
                              interfaces.DEFAULT_DENSITY), "density")
        form.addRow("Densité", self.density_choice)
        self.orientation_choice = self._style_combo(
            interfaces.ORIENTATIONS,
            interfaces.choice(ui_cfg.get("orientation"), interfaces.ORIENTATIONS,
                              interfaces.DEFAULT_ORIENTATION), "orientation")
        form.addRow("Strips", self.orientation_choice)
        self.animations_choice = self._style_combo(
            interfaces.ANIMATIONS,
            interfaces.choice(ui_cfg.get("animations"), interfaces.ANIMATIONS,
                              interfaces.DEFAULT_ANIMATIONS), "animations")
        form.addRow("Animations", self.animations_choice)
        self.spectrum_box = QCheckBox("Analyseur de spectre sur chaque strip")
        self.spectrum_box.setChecked(bool(ui_cfg.get("spectrum", False)))
        self.spectrum_box.toggled.connect(lambda on: self._set_ui("spectrum", on))
        has_spectrum = bool(getattr(self._reaper, "has_spectrum", False))
        self.spectrum_box.setEnabled(has_spectrum)
        form.addRow("Spectre", self.spectrum_box)
        if not has_spectrum:
            form.addRow(_hint("L'analyseur de spectre lit le son dans REAPER ou dans le moteur "
                              "d'effets REKA (intégré) : choisis l'un d'eux dans Général → Effets "
                              "pour l'activer."))
        form.addRow(_hint("Compacte resserre les marges ; aérée laisse respirer. Horizontale range "
                          "chaque canal sur une ligne, fader et VU couchés. Animations : pulsation "
                          "du badge, fondu des messages, knob du casque, égaliseur du Lecteur 2000."))
        return group

    def _mix_group(self) -> QGroupBox:
        group = QGroupBox("Couleurs")
        box = QVBoxLayout(group)
        self.keep_colors = QCheckBox("Garder mes couleurs par-dessus le style (thème de l'onglet "
                                     "Apparence, couleurs de l'onglet Couleurs)")
        self.keep_colors.setChecked(bool(self._cfg.get("ui", {}).get("keep_colors", False)))
        self.keep_colors.toggled.connect(self._on_keep_colors)
        box.addWidget(self.keep_colors)
        self.keep_colors_hint = _hint("")
        box.addWidget(self.keep_colors_hint)
        return group

    def set_interface(self, key: str) -> bool:
        """Style d'interface choisi, avec sa disposition conseillée, appliqué tout de suite."""
        ui_cfg = self._cfg.setdefault("ui", {})
        if not interfaces.apply_interface(ui_cfg, key):
            return False
        for combo, value in ((self.density_choice, ui_cfg["density"]),
                             (self.orientation_choice, ui_cfg["orientation"])):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self.appearanceChanged.emit()
        self._show_interface()
        return True

    def _on_keep_colors(self, on: bool) -> None:
        self._set_ui("keep_colors", on)
        self._show_interface()

    def _show_interface(self) -> None:
        if not hasattr(self, "interface_cards"):
            return
        ui_cfg = self._cfg.get("ui", {})
        current = interfaces.interface(ui_cfg.get("interface"))
        for key, card in self.interface_cards.items():
            card.setChecked(key == current.key)
        orientation = interfaces.ORIENTATIONS[current.orientation].split(" (")[0].lower()
        density = interfaces.DENSITIES[current.density][0].lower()
        self.interface_label.setText(f"Style en cours : {current.name}. Disposition conseillée : "
                                     f"strips {orientation}s, densité {density}.")
        own_palette = current.has_palette
        self.keep_colors.setEnabled(own_palette)
        if not own_palette:
            self.keep_colors_hint.setText("Le style REKA suit toujours le thème et tes couleurs.")
        elif self.keep_colors.isChecked():
            self.keep_colors_hint.setText(f"Mode mixte : la forme de « {current.name} », avec ton "
                                          "thème et tes couleurs.")
        else:
            self.keep_colors_hint.setText(f"Couleurs d'origine de « {current.name} ». Coche la case "
                                          "pour garder ton thème et tes couleurs.")
        # Onglet Apparence : ce que le style remplace
        own = current.own_shapes
        for combo in (self.fader_choice, self.vu_choice):
            combo.setEnabled(not own)
            combo.setToolTip(f"Le style « {current.name} » dessine ses propres faders et VU-mètres "
                             "(onglet Interface)." if own else "")
        self.appearance_note.setVisible(own_palette and not self.keep_colors.isChecked())
        self.appearance_note.setText(f"Le style d'interface « {current.name} » impose ses couleurs : "
                                     "coche « Garder mes couleurs » dans l'onglet Interface pour "
                                     "voir ton thème.")
        self._refresh_previews()

    def _refresh_previews(self) -> None:
        """Aperçus des styles, refaits seulement si l'apparence qu'ils montrent a changé
        (thème, couleurs, police, mode mixte) et quand l'onglet Interface est affiché."""
        if not hasattr(self, "interface_cards"):
            return
        page = self.tabs.widget(self.tabs.currentIndex())
        if page is None or not page.isAncestorOf(self.interface_cards["reka"]):
            return
        ui_cfg = self._cfg.get("ui", {})
        key = repr([ui_cfg.get(k) for k in ("theme", "colors", "keep_colors", "font_family",
                                            "fader_style", "vu_style")])
        if key == self._preview_key:
            return
        self._preview_key = key
        for iface_key, card in self.interface_cards.items():
            try:
                card.set_preview(interface_preview.render(ui_cfg, iface_key))
            except Exception:                        # un aperçu raté ne bloque pas les réglages
                log.exception("Aperçu du style %s impossible", iface_key)
                card.set_preview(None)

    # ---------------------------------------------------------- Apparence
    def _presets_group(self) -> QGroupBox:
        self.presets_group = QGroupBox()
        box = QVBoxLayout(self.presets_group)
        self.preset_label = _hint("")
        box.addWidget(self.preset_label)
        row = QHBoxLayout()
        row.addWidget(QLabel("Afficher"))
        self.preset_filter = QComboBox()
        self.preset_filter.currentIndexChanged.connect(lambda _i: self._filter_presets())
        row.addWidget(self.preset_filter, 1)
        surprise = QPushButton("Thème au hasard")
        surprise.setToolTip("Applique un thème prédéfini tiré au sort")
        surprise.clicked.connect(lambda: self.random_preset())
        row.addWidget(surprise)
        box.addLayout(row)

        # Mes thèmes : éditeur de thèmes, fichiers .rekatheme
        actions = QHBoxLayout()
        create = QPushButton("Créer un thème…")
        create.setObjectName("primary")
        create.clicked.connect(lambda: self.create_theme())
        actions.addWidget(create)
        self.edit_theme_button = QPushButton("Modifier")
        self.edit_theme_button.clicked.connect(lambda: self.edit_theme(self._current_user_theme()))
        actions.addWidget(self.edit_theme_button)
        self.export_theme_button = QPushButton("Exporter…")
        self.export_theme_button.clicked.connect(self._export_theme)
        actions.addWidget(self.export_theme_button)
        importer = QPushButton("Importer…")
        importer.clicked.connect(self._import_theme)
        actions.addWidget(importer)
        self.delete_theme_button = QPushButton("Supprimer")
        self.delete_theme_button.clicked.connect(lambda: self.delete_theme(self._current_user_theme()))
        actions.addWidget(self.delete_theme_button)
        actions.addStretch(1)
        box.addLayout(actions)

        self._presets_box = box
        self._preset_holder: QWidget | None = None
        self._build_preset_sections()
        return self.presets_group

    def _build_preset_sections(self) -> None:
        """Cartes des thèmes, rangées par catégorie (refaites quand « Mes thèmes » change)."""
        groups = styles.presets_by_category()
        self.presets_group.setTitle(f"Thèmes prédéfinis ({len(styles.PRESETS)})")
        chosen = self.preset_filter.currentData()
        self.preset_filter.blockSignals(True)
        self.preset_filter.clear()
        self.preset_filter.addItem("Toutes les catégories", None)
        for category, presets in groups:
            self.preset_filter.addItem(f"{category} ({len(presets)})", category)
        self.preset_filter.setCurrentIndex(max(0, self.preset_filter.findData(chosen)))
        self.preset_filter.blockSignals(False)

        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        self.preset_cards: dict[str, PresetCard] = {}
        self.preset_sections: dict[str, tuple[QLabel, QWidget]] = {}
        for category, presets in groups:
            header = QLabel(category)
            header.setObjectName("sectionTitle")
            box.addWidget(header)
            section = QWidget()
            grid = QGridLayout(section)
            grid.setContentsMargins(0, 0, 0, 4)
            grid.setSpacing(8)
            for n, preset in enumerate(presets):
                card = PresetCard(preset)
                card.clicked.connect(lambda _checked=False, key=preset.key: self.apply_preset(key))
                self.preset_cards[preset.key] = card
                grid.addWidget(card, n // PRESET_COLUMNS, n % PRESET_COLUMNS)
            for column in range(PRESET_COLUMNS):     # cartes de même largeur d'une catégorie à l'autre
                grid.setColumnStretch(column, 1)
            box.addWidget(section)
            self.preset_sections[category] = (header, section)
        if self._preset_holder is not None:
            self._presets_box.removeWidget(self._preset_holder)
            self._preset_holder.deleteLater()
        self._preset_holder = holder
        self._presets_box.addWidget(holder)
        self._filter_presets()
        self._show_preset()

    # ------------------------------------------------------------ Mes thèmes
    def _user_themes(self) -> list[dict]:
        return styles.user_themes(self._cfg.get("ui", {}))

    def _current_user_theme(self) -> str | None:
        current = styles.current_preset(self._cfg.get("ui", {}))
        return current if current and current.startswith(styles.USER_PREFIX) else None

    def _save_user_themes(self, themes: list[dict], apply: str | None = None) -> None:
        """Enregistre « Mes thèmes », refait les cartes et applique `apply` s'il est donné."""
        ui_cfg = self._cfg.setdefault("ui", {})
        ui_cfg["custom_themes"] = [{k: t[k] for k in ("key", "name", "description", "base", "colors",
                                                       "fader_style", "vu_style")} for t in themes]
        styles.register_user_themes(styles.user_themes(ui_cfg))
        self._build_preset_sections()
        if apply is not None:
            self.apply_preset(apply, confirm=False)
        else:
            self.appearanceChanged.emit()
            self._show_preset()

    def create_theme(self, editor_hook=None) -> str | None:
        """Éditeur de thèmes pour un nouveau thème ; renvoie sa clé s'il est enregistré."""
        from ui.theme_editor import ThemeEditor

        editor = ThemeEditor(self._cfg, None, self)
        if editor_hook is not None:
            editor_hook(editor)
        elif not editor.exec():
            return None
        theme = editor.result_theme()
        self._save_user_themes(self._user_themes() + [theme], apply=theme["key"])
        return theme["key"]

    def edit_theme(self, key: str | None, editor_hook=None) -> bool:
        from ui.theme_editor import ThemeEditor

        themes = self._user_themes()
        theme = next((t for t in themes if t["key"] == key), None)
        if theme is None:
            return False
        editor = ThemeEditor(self._cfg, theme, self)
        if editor_hook is not None:
            editor_hook(editor)
        elif not editor.exec():
            return False
        edited = editor.result_theme()
        self._save_user_themes([edited if t["key"] == key else t for t in themes], apply=key)
        return True

    def delete_theme(self, key: str | None, confirm: bool = True) -> bool:
        themes = self._user_themes()
        theme = next((t for t in themes if t["key"] == key), None)
        if theme is None:
            return False
        if confirm and QMessageBox.question(
                self, "Supprimer le thème", f"Supprimer le thème « {theme['name']} » ?"
        ) != QMessageBox.StandardButton.Yes:
            return False
        current = self._cfg.get("ui", {}).get("theme") == key
        self._save_user_themes([t for t in themes if t["key"] != key],
                               apply=styles.DEFAULT_THEME if current else None)
        return True

    def export_theme_file(self, key: str, path: str) -> bool:
        theme = next((t for t in self._user_themes() if t["key"] == key), None)
        if theme is None:
            return False
        try:
            Path(path).write_bytes(styles.export_theme(theme))
        except OSError as exc:
            QMessageBox.warning(self, "Exporter le thème", f"Fichier non écrit :\n{exc}")
            return False
        return True

    def import_theme_file(self, path: str) -> str | None:
        """Ajoute le thème d'un fichier .rekatheme à « Mes thèmes » et l'applique."""
        try:
            theme = styles.import_theme(Path(path).read_bytes())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Importer un thème", f"Thème non importé : {exc}")
            return None
        themes = self._user_themes()
        theme["key"] = styles.user_theme_key(theme["name"], {t["key"] for t in themes})
        self._save_user_themes(themes + [theme], apply=theme["key"])
        return theme["key"]

    def _export_theme(self) -> None:
        key = self._current_user_theme()
        theme = next((t for t in self._user_themes() if t["key"] == key), None)
        if theme is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le thème", str(Path.home() / f"{theme['name']}{styles.THEME_FILE_SUFFIX}"),
            f"Thème REKA (*{styles.THEME_FILE_SUFFIX})")
        if path:
            self.export_theme_file(key, path)

    def _import_theme(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importer un thème", str(Path.home()),
                                              f"Thème REKA (*{styles.THEME_FILE_SUFFIX})")
        if path:
            self.import_theme_file(path)

    def _filter_presets(self) -> None:
        """Seulement les thèmes de la catégorie choisie (ou tous)."""
        chosen = self.preset_filter.currentData()
        for category, (header, holder) in self.preset_sections.items():
            visible = chosen is None or category == chosen
            header.setVisible(visible)
            holder.setVisible(visible)

    def random_preset(self, rng=None) -> str | None:
        """Applique un thème prédéfini tiré au sort (pas celui en cours), dans la
        catégorie affichée ; renvoie sa clé, None si rien n'a été appliqué."""
        import random

        chosen = self.preset_filter.currentData()
        current = styles.current_preset(self._cfg.get("ui", {}))
        keys = [key for key, preset in styles.PRESETS.items()
                if key != current and (chosen is None or preset.category == chosen)]
        if not keys:
            return None
        key = (rng or random).choice(keys)
        return key if self.apply_preset(key) else None

    def apply_preset(self, key: str, confirm: bool = True) -> bool:
        """Applique un thème prédéfini tout de suite : accent, couleurs de chaque
        élément, style des faders et des VU-mètres."""
        ui_cfg = self._cfg.setdefault("ui", {})
        if key not in styles.PRESETS:
            return False
        custom = bool(ui_cfg.get("colors")) and styles.current_preset(ui_cfg) is None
        if confirm and custom and QMessageBox.question(
                self, "Thème prédéfini",
                f"Appliquer « {styles.PRESETS[key].name} » remplace les couleurs que tu as "
                "choisies dans l'onglet Couleurs. Continuer ?") != QMessageBox.StandardButton.Yes:
            self._show_preset()
            return False
        styles.apply_preset(ui_cfg, key)
        self.appearanceChanged.emit()
        self._show_theme()
        self._show_preset()
        for combo, value in ((self.fader_choice, ui_cfg["fader_style"]),
                             (self.vu_choice, ui_cfg["vu_style"])):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self._refresh_colors()
        return True

    def _show_preset(self) -> None:
        if not hasattr(self, "preset_cards"):
            return
        mine = self._current_user_theme() is not None
        for button in (self.edit_theme_button, self.export_theme_button, self.delete_theme_button):
            button.setEnabled(mine)
            button.setToolTip("" if mine else "Applique d'abord un de tes thèmes (Mes thèmes)")
        current = styles.current_preset(self._cfg.get("ui", {}))
        for key, card in self.preset_cards.items():
            card.setChecked(key == current)
        self.preset_label.setText(
            f"{styles.PRESETS[current].name} — {styles.PRESETS[current].description}" if current
            else "Réglages personnalisés. Un thème règle la couleur d'accent, les couleurs de "
                 "chaque élément et le style des faders et des VU-mètres ; l'arrière-plan et la "
                 "police sont conservés.")

    def _theme_group(self) -> QGroupBox:
        group = QGroupBox("Thème de couleur")
        box = QVBoxLayout(group)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.theme_group = QButtonGroup(self)
        self.theme_swatches: dict[str, Swatch] = {}
        for key, (name, accent) in styles.THEMES.items():
            swatch = Swatch(key, accent, name)
            self.theme_group.addButton(swatch)
            self.theme_swatches[key] = swatch
            row.addWidget(swatch)
        self.custom_swatch = Swatch("custom", None, "Couleur personnalisée…")
        self.custom_swatch.setCheckable(False)
        self.custom_swatch.clicked.connect(self._choose_custom_theme)
        row.addWidget(self.custom_swatch)
        row.addStretch(1)
        box.addLayout(row)
        self.theme_label = _hint("")
        box.addWidget(self.theme_label)
        self.appearance_note = _hint("")
        self.appearance_note.setObjectName("warning")
        self.appearance_note.hide()
        box.addWidget(self.appearance_note)
        self.theme_group.buttonClicked.connect(lambda button: self.set_theme(button.theme))
        self._show_theme()
        return group

    def _widgets_group(self) -> QGroupBox:
        group = QGroupBox("Police et widgets")
        form = QFormLayout(group)
        self.font_choice = QFontComboBox()
        self.font_choice.setCurrentFont(styles.font(11))
        self.font_choice.setCurrentText(styles.USER_FONT)
        self.font_choice.currentFontChanged.connect(
            lambda f: self._set_ui("font_family", f.family()))
        reset_font = QPushButton("Inter")
        reset_font.setToolTip("Police d'origine")
        reset_font.clicked.connect(lambda: self.font_choice.setCurrentText(styles.DEFAULT_FONT))
        row = QHBoxLayout()
        row.addWidget(self.font_choice, 1)
        row.addWidget(reset_font)
        form.addRow("Police", row)
        self.fader_choice = self._style_combo(styles.FADER_STYLES, styles.FADER_STYLE, "fader_style")
        form.addRow("Faders", self.fader_choice)
        self.vu_choice = self._style_combo(styles.VU_STYLES, styles.VU_STYLE, "vu_style")
        form.addRow("VU-mètres", self.vu_choice)
        return group

    def _style_combo(self, choices: dict, current: str, key: str) -> QComboBox:
        combo = QComboBox()
        for value, label in choices.items():
            combo.addItem(label, value)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.currentIndexChanged.connect(lambda _i: self._set_ui(key, combo.currentData()))
        return combo

    def _names_group(self) -> QGroupBox:
        group = QGroupBox("Noms des canaux")
        form = QFormLayout(group)
        names = list(self._cfg.get("ui", {}).get("strip_names", []))
        count = int(getattr(self._vm, "strip_count", 0) or len(names))
        self.name_edits: list[QLineEdit] = []
        for index in range(count):
            edit = QLineEdit(names[index] if index < len(names) else f"Strip {index + 1}")
            edit.setMaxLength(30)
            edit.editingFinished.connect(
                lambda index=index, edit=edit: self.stripRenamed.emit(index, edit.text().strip()))
            self.name_edits.append(edit)
            form.addRow(f"Canal {index + 1}", edit)
        form.addRow(_hint("Astuce : double-clic ou clic droit sur le nom d'un canal pour le renommer."))
        return group

    def _background_group(self) -> QGroupBox:
        group = QGroupBox("Arrière-plan")
        box = QVBoxLayout(group)
        self.background_label = QLabel()
        self.background_label.setWordWrap(True)
        box.addWidget(self.background_label)
        buttons = QHBoxLayout()
        choose = QPushButton("Choisir une image…")
        choose.clicked.connect(self._choose_background)
        buttons.addWidget(choose)
        self.remove_background = QPushButton("Fond d'origine")
        self.remove_background.clicked.connect(self._clear_background)
        buttons.addWidget(self.remove_background)
        buttons.addStretch(1)
        box.addLayout(buttons)

        ui_cfg = self._cfg.setdefault("ui", {})
        self.darkness = self._slider(box, "Assombrir l'image", 0, 90,
                                     round(float(ui_cfg.get("background_darkness", 0.45)) * 100),
                                     lambda v: self._set_ui("background_darkness", v / 100))
        self.opacity = self._slider(box, "Opacité des panneaux", 40, 100,
                                    round(float(ui_cfg.get("panel_opacity", 1.0)) * 100),
                                    lambda v: self._set_ui("panel_opacity", v / 100))
        box.addWidget(_hint("Baisse l'opacité des panneaux pour voir l'image à travers les strips."))
        return group

    def _slider(self, box: QVBoxLayout, label: str, low: int, high: int, value: int,
                on_change) -> QSlider:
        row = QHBoxLayout()
        caption = QLabel(label)
        caption.setMinimumWidth(150)
        row.addWidget(caption)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(max(low, min(high, value)))
        row.addWidget(slider, 1)
        percent = QLabel(f"{slider.value()} %")
        percent.setMinimumWidth(40)
        row.addWidget(percent)
        slider.valueChanged.connect(lambda v: (percent.setText(f"{v} %"), on_change(v)))
        box.addLayout(row)
        return slider

    def _window_group(self) -> QGroupBox:
        group = QGroupBox("Fenêtre")
        box = QVBoxLayout(group)
        compact = QPushButton("Taille compacte (comme Voicemeeter)")
        compact.clicked.connect(self.windowResetRequested)
        box.addWidget(compact)
        self.minimize_to_tray = QCheckBox(
            "Réduire dans la zone de notification (à côté de l'horloge)")
        self.minimize_to_tray.setChecked(bool(self._cfg.get("ui", {}).get("minimize_to_tray", False)))
        self.minimize_to_tray.toggled.connect(lambda on: self._cfg.setdefault("ui", {})
                                              .__setitem__("minimize_to_tray", on))
        box.addWidget(self.minimize_to_tray)
        box.addWidget(_hint("REKA reste ouverte et le son continue : clique sur l'icône REKA "
                            "près de l'horloge pour la rouvrir."))
        self.show_media = QCheckBox("Afficher la musique en cours dans le Master "
                                    "(pochette, précédent / pause / suivant)")
        self.show_media.setChecked(bool(self._cfg.get("ui", {}).get("show_media", True)))
        self.show_media.toggled.connect(lambda on: self._set_ui("show_media", on))
        box.addWidget(self.show_media)
        self.show_load = QCheckBox("Afficher la charge CPU / GPU du moteur d'effets dans le Master")
        self.show_load.setChecked(bool(self._cfg.get("ui", {}).get("show_load", True)))
        self.show_load.toggled.connect(lambda on: self._set_ui("show_load", on))
        box.addWidget(self.show_load)
        box.addWidget(_hint("C'est la charge de REAPER (ou FL Studio, ou du moteur audio de Windows "
                            "pour Equalizer APO) avec tous ses plugins. Pour un plugin précis : clic "
                            "droit sur l'effet → « Mesurer sa charge CPU »."))
        return group

    # ----------------------------------------------------------- Couleurs
    def _colors_group(self) -> QGroupBox:
        group = QGroupBox("Couleur de chaque élément")
        box = QVBoxLayout(group)
        row = QHBoxLayout()
        row.addWidget(QLabel("Appliquer à"))
        self.color_scope_choice = QComboBox()
        self.color_scope_choice.addItem("Toute la console", None)
        names = list(self._cfg.get("ui", {}).get("strip_names", []))
        count = int(getattr(self._vm, "strip_count", 0) or len(names))
        for index in range(count):
            name = names[index] if index < len(names) else f"Strip {index + 1}"
            self.color_scope_choice.addItem(f"Canal {index + 1} — {name}", index)
        self.color_scope_choice.addItem("Master", styles.MASTER_SCOPE)
        self.color_scope_choice.currentIndexChanged.connect(lambda _i: self._show_colors())
        row.addWidget(self.color_scope_choice, 1)
        box.addLayout(row)
        self.color_form = QFormLayout()
        box.addLayout(self.color_form)
        self.color_buttons: dict[str, ColorButton] = {}
        self.color_resets: dict[str, QPushButton] = {}
        self.color_labels: dict[str, str] = {}
        box.addWidget(_hint("Clic sur une couleur pour la changer, « Défaut » pour revenir à celle "
                            "du thème. La couleur d'un canal passe avant celle de toute la console."))
        reset_all = QPushButton("Tout réinitialiser")
        reset_all.clicked.connect(self.reset_element_colors)
        reset_row = QHBoxLayout()
        reset_row.addStretch(1)
        reset_row.addWidget(reset_all)
        box.addLayout(reset_row)
        self._show_colors()
        return group

    def _color_elements(self, scope) -> list[tuple[str, str]]:
        """(élément, nom affiché) proposés pour une portée (console, canal, Master)."""
        routing = self._cfg.get("voicemeeter", {}).get("routing", [])
        labels = dict(styles.ELEMENT_LABELS)
        for route in range(4):
            label = routing[route].get("label", f"Envoi {route + 1}") if route < len(routing) else ""
            labels[f"send{route}"] = f"Knob {label}" if label else ""
        if scope == styles.MASTER_SCOPE:
            keys = styles.MASTER_ELEMENTS
        elif scope is None:
            keys = styles.STRIP_ELEMENTS + tuple(k for k in styles.MASTER_ELEMENTS
                                                 if k not in styles.STRIP_ELEMENTS)
        else:
            keys = styles.STRIP_ELEMENTS
        return [(key, labels[key]) for key in keys if labels.get(key)]

    def _color_scope(self):
        return self.color_scope_choice.currentData()

    def _show_colors(self) -> None:
        """Lignes des éléments de la portée choisie (console, canal, Master)."""
        while self.color_form.rowCount():
            self.color_form.removeRow(0)
        self.color_buttons, self.color_resets, self.color_labels = {}, {}, {}
        scope = self._color_scope()
        for element, label in self._color_elements(scope):
            button = ColorButton(styles.element_default(element), False, label)
            button.clicked.connect(lambda _c=False, e=element, n=label: self._choose_element_color(e, n))
            reset = QPushButton("Défaut")
            reset.setToolTip("Couleur du thème" if scope is None else "Comme toute la console")
            reset.clicked.connect(lambda _c=False, e=element: self.set_element_color(e, self._color_scope(), None))
            row = QHBoxLayout()
            row.addWidget(button)
            row.addWidget(reset)
            row.addStretch(1)
            self.color_form.addRow(label, row)
            self.color_buttons[element], self.color_resets[element] = button, reset
            self.color_labels[element] = label
        self._refresh_colors()

    def _refresh_colors(self) -> None:
        """Couleurs affichées (en place : un bouton cliqué n'est pas détruit)."""
        scope = self._color_scope()
        colors = self._cfg.get("ui", {}).get("colors", {}) or {}
        for element, button in self.color_buttons.items():
            custom = styles.color_key(element, scope) in colors
            button.color = (styles.element_color(element, scope, colors)
                            or styles.element_default(element))
            button.custom = custom
            button.update()
            self.color_resets[element].setEnabled(custom)

    def _choose_element_color(self, element: str, label: str) -> None:
        scope = self._color_scope()
        colors = self._cfg.get("ui", {}).get("colors", {}) or {}
        current = QColor(styles.element_color(element, scope, colors) or styles.element_default(element))
        color = QColorDialog.getColor(current, self, f"Couleur — {label}")
        if color.isValid():
            self.set_element_color(element, scope, color.name())

    def set_element_color(self, element: str, scope, value: str | None) -> None:
        """Couleur d'un élément (None : retour à la couleur du thème / de la console),
        appliquée tout de suite."""
        colors = self._cfg.setdefault("ui", {}).setdefault("colors", {})
        key = styles.color_key(element, scope)
        if value is None:
            colors.pop(key, None)
        elif QColor(value).isValid():
            colors[key] = QColor(value).name()
        self.appearanceChanged.emit()
        self._refresh_colors()
        self._show_preset()

    def reset_element_colors(self) -> None:
        self._cfg.setdefault("ui", {})["colors"] = {}
        self.appearanceChanged.emit()
        self._refresh_colors()
        self._show_preset()

    # ----------------------------------------------------------- À propos
    def _about_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 12, 0, 0)
        box.setSpacing(10)
        logo = QLabel()
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = QPixmap(str(config.resource_path("assets/reka_logo.png")))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaledToWidth(300, Qt.TransformationMode.SmoothTransformation))
        box.addWidget(logo)
        build = getattr(self._updater, "build", None)
        name = QLabel(f"{config.APP_NAME} {build.describe() if build else config.APP_VERSION}")
        name.setObjectName("dialogTitle")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(name)
        credits = QLabel(f"Développé par <b>{config.APP_AUTHORS}</b>")
        credits.setObjectName("credits")
        credits.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(credits)
        thanks = QLabel(f"Merci à <b>{config.APP_THANKS}</b> pour sa contribution")
        thanks.setObjectName("credits")
        thanks.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(thanks)
        about = _hint("Console de mixage pour Voicemeeter et REAPER.")
        about.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(about)
        box.addWidget(self._update_group())
        logs = QPushButton("Ouvrir le dossier des journaux")
        logs.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(config.app_data_dir()))))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(logs)
        row.addStretch(1)
        box.addLayout(row)
        box.addStretch(1)
        return page

    def _update_group(self) -> QGroupBox:
        group = QGroupBox("Mises à jour")
        box = QVBoxLayout(group)
        update_cfg = self._cfg.setdefault("update", {})
        self.auto_update = QCheckBox("Vérifier les mises à jour au démarrage")
        self.auto_update.setChecked(bool(update_cfg.get("check_on_start", True)))
        self.auto_update.toggled.connect(lambda on: update_cfg.__setitem__("check_on_start", on))
        box.addWidget(self.auto_update)
        row = QHBoxLayout()
        self.update_status = _hint("")
        row.addWidget(self.update_status, 1)
        self.check_update = QPushButton("Rechercher une mise à jour")
        self.check_update.clicked.connect(self._check_update)
        row.addWidget(self.check_update)
        self.install_update = QPushButton("Installer…")
        self.install_update.setObjectName("primary")
        self.install_update.clicked.connect(self.updateRequested)
        self.install_update.hide()
        row.addWidget(self.install_update)
        box.addLayout(row)
        enabled = self._updater is not None and self._updater.enabled
        self.auto_update.setEnabled(enabled)
        self.check_update.setEnabled(enabled)
        if not enabled:
            self.update_status.setText("Version de développement : pas de mise à jour automatique.")
        elif self._updater.latest is not None:
            self._on_update_available(self._updater.latest)
        if enabled:
            self._updater.available.connect(self._on_update_available)
            self._updater.up_to_date.connect(self._on_up_to_date)
            self._updater.failed.connect(self._on_update_failed)
        return group

    def _check_update(self) -> None:
        if self._updater is not None and self._updater.check(manual=True):
            self.check_update.setEnabled(False)
            self.update_status.setText("Recherche en cours…")

    def _on_update_available(self, update) -> None:
        self.check_update.setEnabled(True)
        self.update_status.setText(f"REKA {update.describe()} est disponible.")
        self.install_update.show()

    def _on_up_to_date(self) -> None:
        self.check_update.setEnabled(True)
        self.update_status.setText("REKA est à jour.")
        self.install_update.hide()

    def _on_update_failed(self, message: str) -> None:
        self.check_update.setEnabled(True)
        self.update_status.setText(f"Vérification impossible : {message}")

    # ------------------------------------------------------------ Discord
    def _discord_cfg(self) -> dict:
        return self._cfg.setdefault("discord", {})

    def _set_discord(self, key: str, value) -> None:
        if self._discord_cfg().get(key) != value:
            self._discord_cfg()[key] = value
            self.discordChanged.emit()
            self._show_discord_status(self._discord.status if self._discord is not None else None)

    def _presence_group(self) -> QGroupBox:
        group = QGroupBox("Rich Presence")
        box = QVBoxLayout(group)
        self.discord_presence = QCheckBox(f"Afficher « Joue à {config.APP_NAME} » sur mon profil Discord")
        self.discord_presence.setChecked(bool(self._discord_cfg().get("rich_presence", True)))
        self.discord_presence.toggled.connect(lambda on: self._set_discord("rich_presence", on))
        box.addWidget(self.discord_presence)
        form = QFormLayout()
        section = self._discord_cfg()
        self.discord_details = self._presence_line("details", str(section.get("details", "") or ""),
                                                   discord_rpc.Presence.details)
        form.addRow("Ligne 1", self.discord_details)
        self.discord_state = self._presence_line("state", str(section.get("state", "") or ""),
                                                 "Les moteurs utilisés (Voicemeeter · REAPER)")
        form.addRow("Ligne 2", self.discord_state)
        box.addLayout(form)
        box.addWidget(_hint(
            "Tes amis voient ces deux lignes sous « Joue à REKA », depuis combien de temps, et un "
            "bouton pour la télécharger. Rien d'autre n'est envoyé : ni tes canaux, ni ta musique."))
        return group

    def _presence_line(self, key: str, text: str, placeholder: str) -> QLineEdit:
        edit = QLineEdit(text)
        edit.setMaxLength(discord_rpc.TEXT_MAX)
        edit.setPlaceholderText(placeholder)
        edit.editingFinished.connect(lambda: self._set_discord(key, edit.text().strip()))
        return edit

    def _mute_group(self) -> QGroupBox:
        group = QGroupBox("Micro synchronisé")
        box = QVBoxLayout(group)
        section = self._discord_cfg()
        self.discord_mute = QCheckBox("Synchroniser le Muet d'un canal avec le micro de Discord")
        self.discord_mute.setChecked(bool(section.get("mute_sync", False)))
        self.discord_mute.toggled.connect(lambda on: self._set_discord("mute_sync", on))
        box.addWidget(self.discord_mute)
        form = QFormLayout()
        names = list(self._cfg.get("ui", {}).get("strip_names", []))
        count = int(getattr(self._vm, "strip_count", 0) or len(names))
        self.discord_strip = QComboBox()
        for index in range(count):
            self.discord_strip.addItem(names[index] if index < len(names) else f"Strip {index + 1}",
                                       index)
        try:
            chosen = int(section.get("mute_strip", 0) or 0)
        except (TypeError, ValueError):
            chosen = 0
        self.discord_strip.setCurrentIndex(max(0, self.discord_strip.findData(chosen)))
        self.discord_strip.currentIndexChanged.connect(
            lambda _row: self._set_discord("mute_strip", self.discord_strip.currentData()))
        form.addRow("Canal", self.discord_strip)
        self.discord_direction = QComboBox()
        for key, label in discord_rpc.DIRECTIONS.items():
            self.discord_direction.addItem(label, key)
        self.discord_direction.setCurrentIndex(max(0, self.discord_direction.findData(
            discord_rpc.mute_direction(self._cfg))))
        self.discord_direction.currentIndexChanged.connect(
            lambda _row: self._set_discord("mute_direction", self.discord_direction.currentData()))
        form.addRow("Sens", self.discord_direction)
        box.addLayout(form)
        box.addWidget(_hint(
            "Coupe ton micro dans REKA : le micro barré s'affiche dans Discord, et l'inverse. "
            "Au lancement, c'est l'état de REKA qui est repris. Demande ta propre application "
            "Discord (ci-dessous) : Discord réserve ce réglage au propriétaire de l'application. "
            "La Rich Presence, elle, marche sans rien régler."))
        return group

    def _discord_app_group(self) -> QGroupBox:
        group = QGroupBox("Application Discord")
        box = QVBoxLayout(group)
        section = self._discord_cfg()
        form = QFormLayout()
        self.discord_id = QLineEdit(str(section.get("client_id", "") or ""))
        self.discord_id.setPlaceholderText("Celle de REKA" if discord_rpc.REKA_CLIENT_ID
                                           else "Application ID (des chiffres)")
        self.discord_id.editingFinished.connect(
            lambda: self._set_discord("client_id", self.discord_id.text().strip()))
        form.addRow("Application ID", self.discord_id)
        self.discord_secret = QLineEdit(str(section.get("client_secret", "") or ""))
        self.discord_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.discord_secret.setPlaceholderText("Pour le micro synchronisé seulement")
        self.discord_secret.editingFinished.connect(
            lambda: self._set_discord("client_secret", self.discord_secret.text().strip()))
        form.addRow("Client Secret", self.discord_secret)
        box.addLayout(form)
        row = QHBoxLayout()
        self.discord_status = QLabel()
        self.discord_status.setWordWrap(True)
        row.addWidget(self.discord_status, 1)
        self.discord_authorize = QPushButton("Autoriser dans Discord")
        self.discord_authorize.clicked.connect(self._authorize_discord)
        row.addWidget(self.discord_authorize)
        box.addLayout(row)
        steps = QLabel(
            "Laisse vide pour la Rich Presence seule. Pour le micro synchronisé, crée ton "
            f"application (2 minutes) : <a href=\"{discord_rpc.DEVELOPER_PORTAL}\" "
            f"style=\"color: {styles.GREEN_NEON};\">"
            "discord.com/developers</a> → <b>New Application</b>, nomme-la « REKA » (c'est le nom "
            "affiché après « Joue à ») et copie son <b>Application ID</b> ici. Onglet "
            f"<b>OAuth2</b> → ajoute la redirection <b>{discord_rpc.REDIRECT_URI}</b>, "
            "puis <b>Reset Secret</b> et copie le <b>Client Secret</b> ici. Discord te demandera "
            "une fois d'autoriser REKA.")
        steps.setObjectName("hint")
        steps.setWordWrap(True)
        steps.setOpenExternalLinks(True)
        box.addWidget(steps)
        box.addWidget(_hint("Le Client Secret reste sur ce PC : il n'est jamais exporté avec la config."))
        return group

    def _authorize_discord(self) -> None:
        # Champs en cours de saisie pris en compte avant de demander l'autorisation
        self._set_discord("client_id", self.discord_id.text().strip())
        self._set_discord("client_secret", self.discord_secret.text().strip())
        if self._discord is not None:
            self._discord.authorize()

    def _show_discord_status(self, status) -> None:
        if status is None or self._discord is None or not self._discord.available:
            self.discord_status.setText("Discord n'est pas disponible dans cette session.")
            self._set_tone(self.discord_status, "hint")
            self.discord_authorize.setEnabled(False)
            return
        text = status.message + (f" Compte : {status.user}." if status.user else "")
        self.discord_status.setText(text)
        self._set_tone(self.discord_status, "warning" if status.problem
                       else "ok" if status.connected else "hint")
        self.discord_authorize.setEnabled(
            bool(self._discord_cfg().get("mute_sync")) and not status.voice)

    # ------------------------------------------------------------ actions
    def _browse(self, edit: QLineEdit, label: str, file_filter: str | None = "Exécutable (*.exe)") -> None:
        if file_filter is None:
            path = QFileDialog.getExistingDirectory(self, f"Dossier de {label}", edit.text())
        else:
            path, _ = QFileDialog.getOpenFileName(self, f"Localiser {label}", edit.text(), file_filter)
        if path:
            edit.setText(path)

    def _set_apo_device(self, index: int, name: str) -> None:
        host = self._reaper
        if hasattr(host, "strip_device") and host.strip_device(index) != name.strip():
            host.set_device(index, name)
            self.latencyChanged.emit()

    def _set_wdm_shared(self, shared: bool) -> None:
        self._cfg.setdefault("voicemeeter", {})["wdm_shared"] = shared
        if hasattr(self._vm, "set_wdm_exclusive"):
            self._vm.set_wdm_exclusive(not shared)

    def _apply_buffer(self) -> None:
        samples = int(self.buffer_choice.currentData() or 0)
        self._cfg.setdefault("voicemeeter", {})["buffer"] = samples
        if samples and hasattr(self._vm, "set_buffering"):
            self._vm.set_buffering(samples)
            self.buffer_hint.setText(f"Tampon de {samples} échantillons appliqué : Voicemeeter "
                                     "redémarre son moteur audio. Si le son craque, remonte d'un cran.")
        self.latencyChanged.emit()
        self._show_latency()

    def _show_latency(self) -> None:
        host = self._reaper
        text = host.latency_report() if host is not None else HOSTS[self._running_host].latency
        self.latency_info.setText(f"{HOSTS[self._running_host].label} — {text}")

    def _on_host(self, _index: int) -> None:
        self._cfg.setdefault("effects", {})["host"] = self.host_choice.currentData()
        self._show_edition()

    def _show_engine(self, key: str, visible: bool) -> None:
        if self._processes is not None:
            self._processes.set_window_visible(key, visible)

    def _window_visible(self, key: str) -> bool:
        query = getattr(self._processes, "is_window_visible", None)
        return bool(query(key)) if query is not None else False

    def _open_reaper_prefs(self) -> None:
        self.show_reaper.setChecked(True)
        self._reaper.open_preferences()

    def _change_project(self) -> None:
        self.projectRequested.emit()
        self._show_project(self._reaper.project_path if self._reaper is not None else "")

    def _set_option(self, section: str, key: str, value: bool) -> None:
        self._cfg.setdefault(section, {})[key] = value
        self.optionsChanged.emit()

    def _set_ui(self, key: str, value) -> None:
        self._cfg.setdefault("ui", {})[key] = value
        self.appearanceChanged.emit()
        self._show_preset()

    def _on_edition(self, button, checked: bool) -> None:
        if checked:
            self._cfg.setdefault("voicemeeter", {})["kind"] = button.property("kind")
            self._show_edition()

    def _migrate(self) -> None:
        self._save()
        self.migrate_button.setEnabled(False)
        self.show_migrate_status(True, "Lecture des effets dans REAPER…")
        self.migrateRequested.emit()

    def show_migrate_status(self, ok: bool, message: str) -> None:
        self.migrate_button.setEnabled(True)
        self.migrate_status.setText(message)
        self.migrate_status.setVisible(bool(message))
        self._set_tone(self.migrate_status, "hint" if ok else "warning")

    def _restart(self) -> None:
        self._save()
        self.restartRequested.emit()

    def _show_edition(self) -> None:
        chosen = edition(self._cfg)
        host = host_kind(self._cfg)
        edition_pending = chosen.kind != self._running_kind
        host_pending = host != self._running_host
        self.restart_button.setVisible(edition_pending or host_pending)
        if edition_pending:
            self.edition_hint.setText(
                f"Redémarre REKA pour passer à {chosen.label.split(' (')[0]}. "
                "Ferme l'autre édition de Voicemeeter si elle tourne encore.")
        elif host_pending:
            self.edition_hint.setText(f"Redémarre REKA pour utiliser {HOSTS[host].label} "
                                      "comme moteur d'effets.")
        else:
            self.edition_hint.setText(f"{chosen.label} : {len(strip_map(self._cfg))} strips, "
                                      f"effets : {HOSTS[host].label}.")

    def set_theme(self, theme: str) -> None:
        """Thème choisi (clé de styles.THEMES ou « #rrggbb »), appliqué tout de suite."""
        if styles.theme_accent(theme) is None:
            return
        self._set_ui("theme", theme)
        self._show_theme()

    def _choose_custom_theme(self) -> None:
        current = styles.theme_accent(self._cfg.get("ui", {}).get("theme")) or QColor(styles.GREEN_NEON)
        color = QColorDialog.getColor(current, self, "Couleur du thème")
        if color.isValid():
            self.set_theme(color.name())

    def _show_theme(self) -> None:
        theme = self._cfg.get("ui", {}).get("theme", styles.DEFAULT_THEME)
        if theme in styles.THEMES:
            self.theme_swatches[theme].setChecked(True)
            self.custom_swatch.color = None
            self.theme_label.setText(f"Thème : {styles.THEMES[theme][0]}")
        elif theme in styles.PALETTES:          # palette complète d'un thème prédéfini
            self.theme_group.setExclusive(False)
            for swatch in self.theme_swatches.values():
                swatch.setChecked(False)
            self.theme_group.setExclusive(True)
            self.custom_swatch.color = None
            self.theme_label.setText(f"Thème : {styles.theme_name(theme)} (fond et couleurs du thème "
                                     "prédéfini ; une pastille ne garde que la couleur d'accent)")
        else:
            self.theme_group.setExclusive(False)
            for swatch in self.theme_swatches.values():
                swatch.setChecked(False)
            self.theme_group.setExclusive(True)
            self.custom_swatch.color = theme if styles.theme_accent(theme) else None
            self.theme_label.setText(f"Thème : couleur personnalisée {theme}")
        self.custom_swatch.update()

    def _choose_background(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une image d'arrière-plan",
                                              str(Path.home()), IMAGE_FILTER)
        if path:
            self.set_background(Path(path))

    def set_background(self, source: Path) -> None:
        """Copie l'image dans %APPDATA%/REKA (elle reste valable même si
        l'original est déplacé) et l'applique."""
        target = config.app_data_dir() / f"{BACKGROUND_STEM}{source.suffix.lower()}"
        self._remove_background_files(keep=target if source.resolve() == target.resolve() else None)
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
        self._set_ui("background_image", target.name)
        self._show_background()

    def _clear_background(self) -> None:
        self._remove_background_files()
        self._set_ui("background_image", "")
        self._show_background()

    @staticmethod
    def _remove_background_files(keep: Path | None = None) -> None:
        for old in config.app_data_dir().glob(f"{BACKGROUND_STEM}.*"):
            if keep is None or old != keep:
                old.unlink(missing_ok=True)

    def _show_background(self) -> None:
        name = self._cfg.get("ui", {}).get("background_image", "")
        has_image = bool(name)
        self.background_label.setText("Image personnalisée" if has_image else "Fond d'origine REKA")
        self.remove_background.setEnabled(has_image)
        self.darkness.setEnabled(has_image)

    def _show_project(self, path: str) -> None:
        if self.project_open is None:
            return
        self.project_open.setText(f"Ouvert : {project_label(path)}" if path
                                  else "Ouvert : (en attente de REAPER)")
        default = default_project(self._cfg)
        ask = self._cfg.get("reaper", {}).get("ask_project_on_start", False)
        self.project_default.setText(
            f"Au démarrage : {project_label(default)}"
            + (" — choix demandé à chaque démarrage" if ask else ""))

    def _show_device(self, device) -> None:
        if self.device_label is None:
            return
        if device is None:
            self.device_label.setText("Carte son de REAPER : inconnue (REAPER non connecté)")
            self.device_hint.setText("")
            return
        self.device_label.setText(f"Carte son de REAPER : {device.describe()}")
        if device.is_voicemeeter_insert:
            self.device_hint.setObjectName("ok")
            self.device_hint.setText("✔ Les effets REAPER s'appliquent aux strips.")
        else:
            self.device_hint.setObjectName("warning")
            self.device_hint.setText(
                "⚠ Pour que les effets s'appliquent, choisis le pilote ASIO "
                "« Voicemeeter Insert Virtual ASIO » dans les préférences audio de REAPER.")
        self.device_hint.style().unpolish(self.device_hint)
        self.device_hint.style().polish(self.device_hint)

    def show_tab(self, title: str) -> None:
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == title:
                self.tabs.setCurrentIndex(index)
                return

    def done(self, result: int) -> None:
        self.listen_panel.flush()
        self.listen_panel.disconnect_all()
        # Les fenêtres des moteurs ne restent visibles que pendant les réglages
        # (sauf celles déjà affichées par les boutons du Master)
        for key, box in (("reaper", self.show_reaper), ("voicemeeter", self.show_vm)):
            if box is not None and box.isChecked() and not self._shown_at_open[key]:
                self._show_engine(key, False)
        connections = []
        if self._has_devices:
            connections.append((self._vm.devices_changed, self._show_devices))
        if self._discord is not None:
            connections.append((self._discord.statusChanged, self._show_discord_status))
        if self._reaper is not None:
            connections += [(self._reaper.device_changed, self._show_device),
                            (self._reaper.project_changed, self._show_project)]
        if self._updater is not None and self._updater.enabled:
            connections += [(self._updater.available, self._on_update_available),
                            (self._updater.up_to_date, self._on_up_to_date),
                            (self._updater.failed, self._on_update_failed)]
        for signal, slot in connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._save()
        super().done(result)

    def _save(self) -> None:
        if self._replaced:
            return
        self._set_discord("client_id", self.discord_id.text().strip())
        self._set_discord("client_secret", self.discord_secret.text().strip())
        self._set_discord("details", self.discord_details.text().strip())
        self._set_discord("state", self.discord_state.text().strip())
        vm_cfg, reaper_cfg = self._cfg.setdefault("voicemeeter", {}), self._cfg.setdefault("reaper", {})
        vm_cfg["path"] = self.vm_path.text().strip()
        reaper_cfg["path"] = self.reaper_path.text().strip()
        fl_cfg = self._cfg.setdefault("flstudio", {})
        fl_cfg["path"] = self.fl_path.text().strip()
        fl_cfg["project"] = self.fl_project.text().strip()
        self._cfg.setdefault("apo", {})["config_dir"] = self.apo_dir.text().strip()
        vm_cfg["terminate_on_exit"] = self.close_vm.isChecked()
        if not self.close_reaper.isHidden():
            self._cfg.setdefault(self._close_section, {})["terminate_on_exit"] = \
                self.close_reaper.isChecked()
        if not self._persist:
            return
        try:
            config.save_config(self._cfg)
        except OSError as exc:
            log.error("Réglages non sauvegardés : %s", exc)
