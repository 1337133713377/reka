"""
Aperçu d'un style d'interface (réglages → Interface) : une vraie mini-console
(deux ou trois strips et le Master, ou des lignes de rack), construite et
dessinée avec ce style le temps d'une capture, puis détruite.

L'aperçu suit la disposition conseillée du style (orientation, densité), celle
que l'on obtient en le choisissant ; les couleurs sont celles que la console
aurait (palette du style, ou thème et couleurs de l'utilisateur en mode mixte).

render_view() montre de la même façon une vue (console ou Mixes) dans le style
en cours : c'est l'aperçu du choix de la vue, au premier lancement.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QWidget

from ui import decor, interfaces, styles

PREVIEW_STRIPS = (("Micro", -14.0, True), ("Musique", -9.0, False), ("Discord", -22.0, False))
PREVIEW_EFFECTS = (("Pro-Q 4", True), ("Compresseur", True), ("Limiteur", False))
PREVIEW_ROUTES = ("A1", "B1", "B2", "A2")
PREVIEW_MIX_LABELS = ("Monitor", "Mic Out", "Discord", "Obs")
VERTICAL_SIZE = QSize(470, 640)
HORIZONTAL_SIZE = QSize(940, 420)


class _Backdrop(QWidget):
    """Fond de fenêtre du style (le même dessin que la console, sans image)."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(styles.BG_WINDOW))
        decor.paint_background(p, self.width(), self.height())


def _root(density: str) -> tuple[QWidget, QHBoxLayout, int]:
    root = _Backdrop()
    root.setStyleSheet(styles.build_stylesheet(1.0))
    outer = QHBoxLayout(root)
    gap = round(10 * interfaces.density_factor(density))
    outer.setContentsMargins(gap, gap, gap, gap)
    outer.setSpacing(gap)
    return root, outer, gap


def _master(view: str = interfaces.CONSOLE) -> QWidget:
    from ui.master_widget import MasterWidget

    master = MasterWidget()
    master.set_status(True, "REAPER connecté")
    master.set_project("Démo", "")
    master.set_engines([("voicemeeter", "Voicemeeter"), ("reaper", "REAPER")])
    master.set_headphone(-6.0)
    master.set_view(view)
    master.apply_interface()
    master.visualizer.setVisible(styles.INTERFACE.visualizer)     # figé : sans animation
    master.visualizer.set_levels((-8.0, -10.0))
    for _ in range(12):
        master.visualizer.step()
    master.set_levels((-8.0, -10.0))
    return master


def _build(orientation: str, density: str, count: int | None = None) -> QWidget:
    from ui.strip_widget import StripWidget

    horizontal = orientation == interfaces.HORIZONTAL
    root, outer, gap = _root(density)
    strips = QBoxLayout(QBoxLayout.Direction.TopToBottom if horizontal
                        else QBoxLayout.Direction.LeftToRight)
    strips.setSpacing(gap)
    outer.addLayout(strips, 1)
    count = count or (3 if horizontal else 2)
    for index, (name, level, muted) in enumerate(PREVIEW_STRIPS[:count]):
        strip = StripWidget(index, name, list(PREVIEW_ROUTES), apps_button=index == 1)
        strip.set_layout(orientation, density)
        strip.fx_list.set_effects([(fx, on, False) for fx, on in PREVIEW_EFFECTS[:3 - index]])
        strip.fader.setValue(-6.0 if index else 0.0)
        strip._show_value(strip.fader.value())
        strip.mute.setChecked(muted)
        strip.vu.set_levels((level, level - 2))
        for route, knob in enumerate(strip.knobs):
            knob.setActive(route <= index + 1)
            knob.setValue(-8.0 * route)
        strips.addWidget(strip)
    strips.addStretch(1)
    outer.addWidget(_master())
    root.resize(HORIZONTAL_SIZE if horizontal else VERTICAL_SIZE)
    return root


def _build_mixes(density: str, sends: bool = True, count: int = 2) -> QWidget:
    """Mini vue Mixes : deux sources, le panneau des mix et le Master."""
    from core.voicemeeter_ctrl import BusParams, StripParams
    from ui.mixes_view import MixesView, mix_infos

    root, outer, _gap = _root(density)
    mixes = mix_infos(list(PREVIEW_MIX_LABELS), PREVIEW_ROUTES)
    view = MixesView([name for name, _level, _muted in PREVIEW_STRIPS[:count]], mixes, sends=sends,
                     physical=[index == 0 for index in range(count)],
                     apps=[index == 1 for index in range(count)], links=[False, True])
    for index, card in enumerate(view.cards):
        name, level, muted = PREVIEW_STRIPS[index]
        routes = tuple(route <= index + 1 for route in range(len(mixes)))
        card.set_params(StripParams(0.0, False, routes,
                                    tuple(-6.0 * route - 4.0 * index for route in range(len(mixes)))))
        card.fx_list.set_effects([(fx, on, False) for fx, on in PREVIEW_EFFECTS[:3 - 2 * index]])
        card.set_levels((level, level - 2))
    view.panel.set_buses(tuple(BusParams(-3.0 * route, route == 2) for route in range(len(mixes))))
    view.panel.set_levels(tuple((-10.0 - 3 * route, -12.0 - 3 * route) if route != 2 else (-100.0, -100.0)
                                for route in range(len(mixes))))
    outer.addWidget(view, 1)
    outer.addWidget(_master(interfaces.MIXES))
    outer.activate()
    root.resize(max(root.sizeHint().width(), VERTICAL_SIZE.width()), VERTICAL_SIZE.height())
    return root


def render(ui_cfg: dict, key: str, keep_colors: bool | None = None) -> QPixmap:
    """Capture d'une mini-console dans le style `key`, à sa disposition conseillée."""
    chosen = interfaces.interface(key)
    cfg = {**ui_cfg, "orientation": chosen.orientation, "density": chosen.density,
           "animations": "off"}
    with styles.previewing(cfg, key, keep_colors):
        root = _build(chosen.orientation, chosen.density)
        root.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        root.show()
        root.layout().activate()
        pixmap = root.grab()
        root.close()
        root.deleteLater()
    return pixmap


def render_view(ui_cfg: dict, view: str, sends: bool = True) -> QPixmap:
    """Capture d'une mini-console dans la vue `view` (console ou Mixes), au style,
    au thème et à la densité en cours ; `sends` : un curseur par mix (Potato) ou un seul."""
    key = interfaces.interface(ui_cfg.get("interface")).key
    cfg = {**ui_cfg, "animations": "off"}
    density = interfaces.choice(ui_cfg.get("density"), interfaces.DENSITIES, interfaces.DEFAULT_DENSITY)
    with styles.previewing(cfg, key):
        if view == interfaces.MIXES:
            root = _build_mixes(density, sends)
        else:
            root = _build(interfaces.VERTICAL, density, count=3)
            root.layout().activate()
            root.resize(max(root.sizeHint().width(), VERTICAL_SIZE.width()), VERTICAL_SIZE.height())
        root.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        root.show()
        root.layout().activate()
        pixmap = root.grab()
        root.close()
        root.deleteLater()
    return pixmap
